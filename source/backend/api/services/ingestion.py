"""Controlled metadata ingestion. No providers, students, accounts or generic writes."""
from dataclasses import dataclass
from datetime import date
import secrets
import uuid
from django.contrib.auth.hashers import PBKDF2PasswordHasher
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from ..ingestion_contract import RESOURCES, bounded_text, digest, normalized_fields
from ..models import (AcademicRecordProvenance, AcademicResourceOwnership, AcademicResourceSourceBinding,
    AcademicTerm, AuditEvent, CourseOffering, ExternalSourceRecord, ExternalTermIdentity, ExternalOfferingIdentity,
    IntegrationSource, Institution, ServicePrincipal, IngestionRun, IngestionItem, IngestionReview, ProvenanceRevision,
    external_identity_key)
from .integrations import _operator, _source
from .academics import _authorize


@dataclass(frozen=True, repr=False)
class CredentialProof:
    principal_id: int
    credential_id: uuid.UUID


class IngestionConflict(ValidationError):
    """A valid request conflicts with persisted state; reconcile before retry."""


def _binding(source, resource):
    policy = AcademicResourceOwnership.objects.select_for_update().filter(institution_id=source.institution_id, resource=resource, ownership="external").first()
    binding = AcademicResourceSourceBinding.objects.select_for_update().filter(ownership=policy, source=source).first() if policy else None
    if binding is None: raise PermissionDenied("Current external source authority is required.")
    return policy, binding


def _principal_state(principal):
    source = IntegrationSource.objects.select_for_update().get(pk=principal.source_id)
    if principal.status != "active" or source.status != "active" or (principal.expires_at and principal.expires_at <= timezone.now()):
        raise PermissionDenied("Service authorization is unavailable.")
    _binding(source, principal.resource)
    return source


def _proof(proof):
    if not isinstance(proof, CredentialProof): raise PermissionDenied("Service authentication required.")
    candidate = ServicePrincipal.objects.filter(pk=proof.principal_id).values("source__institution_id").first()
    if candidate is None: raise PermissionDenied("Service authentication required.")
    scope = Institution.objects.select_for_update().filter(pk=candidate["source__institution_id"], status="active").first()
    if scope is None: raise PermissionDenied("Service authorization is unavailable.")
    principal = ServicePrincipal.objects.select_for_update().get(pk=proof.principal_id)
    if principal.credential_id != proof.credential_id: raise PermissionDenied("Credential is no longer current.")
    source = _principal_state(principal)
    return principal, source, scope


def _audit(scope, obj, action, *, actor=None, principal=None, metadata=None):
    AuditEvent.objects.create(institution=scope, actor=actor, service_principal=principal,
        action=action, object_type=obj._meta.model_name, object_id=str(obj.pk), metadata=metadata or {})


def _new_credential(principal):
    secret = secrets.token_urlsafe(32)
    hasher = PBKDF2PasswordHasher()  # Independent of the fast human-password test hasher.
    principal.credential_id = uuid.uuid4()
    principal.credential_hash = hasher.encode(secret, hasher.salt())
    principal.save()
    return "ep_ingest." + principal.credential_id.hex + "." + secret


@transaction.atomic
def provision_principal(*, actor, institution, source, resource, expires_at=None):
    actor, scope = _operator(actor, institution); source = _source(scope, source)
    if resource not in RESOURCES.values(): raise ValidationError("Unsupported service resource.")
    if expires_at is not None and (timezone.is_naive(expires_at) or expires_at <= timezone.now()): raise ValidationError("Expiry must be a future aware instant.")
    _binding(source, resource)
    principal = ServicePrincipal(source=source, resource=resource, expires_at=expires_at)
    credential = _new_credential(principal)
    _audit(scope, principal, "service_principal.provisioned", actor=actor)
    return principal, credential


def _operator_principal(actor, institution, principal):
    actor, scope = _operator(actor, institution)
    if not isinstance(principal, ServicePrincipal): raise ValidationError("Existing principal required.")
    current = ServicePrincipal.objects.select_for_update().filter(pk=principal.pk, source__institution=scope).first()
    if current is None: raise ValidationError("Principal is outside this institution.")
    return actor, scope, current


@transaction.atomic
def rotate_principal(*, actor, institution, principal):
    actor, scope, principal = _operator_principal(actor, institution, principal)
    _principal_state(principal)
    credential = _new_credential(principal)
    _audit(scope, principal, "service_principal.rotated", actor=actor)
    return principal, credential


@transaction.atomic
def revoke_principal(*, actor, institution, principal):
    actor, scope, principal = _operator_principal(actor, institution, principal)
    if principal.status == "revoked": return principal
    principal.status = "revoked"; principal.revoked_at = timezone.now(); principal.save()
    _audit(scope, principal, "service_principal.revoked", actor=actor)
    return principal


@transaction.atomic
def authenticate_credential(credential):
    try:
        if not isinstance(credential, str) or len(credential) > 160: raise ValueError
        prefix, public_id, secret = credential.split(".")
        if prefix != "ep_ingest" or len(secret) != 43: raise ValueError
        credential_id = uuid.UUID(hex=public_id)
        principal = ServicePrincipal.objects.get(credential_id=credential_id)
        if not PBKDF2PasswordHasher().verify(secret, principal.credential_hash): raise ValueError
    except (ValueError, TypeError, ServicePrincipal.DoesNotExist):
        raise PermissionDenied("Invalid service credential.") from None
    proof = CredentialProof(principal.pk, credential_id)
    _proof(proof)
    return proof


def _run(principal, source, run_id):
    try: run = IngestionRun.objects.select_for_update().filter(pk=run_id, principal=principal, source=source).first()
    except (ValueError, ValidationError): run = None
    if run is None: raise PermissionDenied("Run is unavailable.")
    return run


@transaction.atomic
def start_run(*, proof, idempotency_key):
    principal, source, scope = _proof(proof)
    bounded_text(idempotency_key, 128)
    key = digest(idempotency_key)
    existing = IngestionRun.objects.select_for_update().filter(source=source, idempotency_digest=key).first()
    if existing:
        if existing.principal_id != principal.pk or existing.idempotency_key != idempotency_key: raise IngestionConflict("Idempotency conflict.")
        return existing, True
    run = IngestionRun.objects.create(source=source, principal=principal, idempotency_key=idempotency_key, idempotency_digest=key)
    _audit(scope, run, "ingestion_run.received", principal=principal)
    return run, False


@transaction.atomic
def read_run(*, proof, run_id):
    principal, source, _ = _proof(proof)
    return _run(principal, source, run_id)


def _refresh_run(run):
    states = list(run.items.values_list("status", flat=True))
    run.received_count = len(states)
    run.validated_count = run.items.filter(validated_at__isnull=False).count()
    run.rejected_count = states.count("rejected")
    run.reviewed_count = IngestionReview.objects.filter(item__run=run).values("item_id").distinct().count()
    if run.status not in ("cancelled", "failed"):
        if run.sealed_at and all(state in ("applied", "rejected", "conflict", "failed") for state in states):
            failures = any(state != "applied" for state in states)
            run.status = "partially_failed" if failures and "applied" in states else "failed" if failures else "completed"
            run.completed_at = timezone.now()
            run.failure_code = "item_outcomes" if failures else ""
        else:
            run.status = "awaiting_review" if any(state in ("validated", "awaiting_review", "approved") for state in states) else "validating" if states else "received"
    run.save()


def _envelope(envelope):
    allowed = {"entity_type", "external_id", "source_context", "source_revision", "source_updated_at", "fields"}
    if not isinstance(envelope, dict) or set(envelope) - allowed or not {"entity_type", "external_id", "fields"}.issubset(envelope):
        raise ValidationError("Unsupported ingestion envelope.")
    entity = envelope["entity_type"]
    fields = normalized_fields(entity, envelope["fields"])
    context = envelope.get("source_context", "")
    key = external_identity_key(context, envelope["external_id"])
    revision = bounded_text(envelope.get("source_revision", ""), 128, empty=True)
    updated = envelope.get("source_updated_at")
    if updated is not None:
        try:
            bounded_text(updated, 40)
            updated = parse_datetime(updated)
            if updated is None or timezone.is_naive(updated): raise ValueError
        except (ValueError, TypeError): raise ValidationError("Source timestamp must be an aware ISO instant.") from None
    content_hash = digest(fields)
    revision_key = digest(["version", revision] if revision else ["content", content_hash])
    return entity, fields, context, key, revision, updated, content_hash, revision_key


@transaction.atomic
def receive_item(*, proof, run_id, envelope):
    principal, source, scope = _proof(proof); run = _run(principal, source, run_id)
    entity, fields, context, key, revision, updated, content_hash, revision_key = _envelope(envelope)
    if RESOURCES[entity] != principal.resource: raise PermissionDenied("Resource is outside the service grant.")
    siblings = IngestionItem.objects.select_for_update().filter(source=source, entity_type=entity, identity_key=key, revision_key=revision_key)
    existing = siblings.filter(content_hash=content_hash).first()
    if existing:
        if existing.run.principal_id != principal.pk or existing.external_id != envelope["external_id"] or existing.source_context != context: raise IngestionConflict("Observation identity conflict.")
        return existing, True
    if run.sealed_at or run.status in ("failed", "cancelled", "completed", "partially_failed"): raise IngestionConflict("Run no longer accepts observations.")
    conflict = bool(revision) and siblings.exists()
    item = IngestionItem.objects.create(run=run, source=source, entity_type=entity, source_context=context, external_id=envelope["external_id"], identity_key=key,
        source_revision=revision, revision_key=revision_key, content_hash=content_hash, fields=fields, source_updated_at=updated,
        status="conflict" if conflict else "received", reason="revision_content_conflict" if conflict else "")
    _audit(scope, item, "ingestion_item.received", principal=principal)
    _refresh_run(run)
    return item, False


def _item(run, item_id):
    item = IngestionItem.objects.select_for_update().filter(pk=item_id, run=run, source=run.source).first()
    if item is None: raise PermissionDenied("Item is unavailable.")
    return item


def _resolve(item):
    record = ExternalSourceRecord.objects.select_for_update().filter(source_id=item.source_id, entity_type=item.entity_type, identity_key=item.identity_key).first()
    if record is None or record.external_id != item.external_id or record.source_context != item.source_context:
        raise ValidationError("unresolved_identity")
    model, mapping_model, field = (AcademicTerm, ExternalTermIdentity, "academic_term") if item.entity_type == "academic_term" else (CourseOffering, ExternalOfferingIdentity, "course_offering")
    mapping = mapping_model.objects.select_for_update().filter(record=record).first()
    if mapping is None: raise ValidationError("unresolved_identity")
    target = model.objects.select_for_update().get(pk=mapping.target_id)
    target_scope = target.institution_id if item.entity_type == "academic_term" else target.academic_term.institution_id
    if target_scope != item.source.institution_id: raise ValidationError("mapping_scope_conflict")
    if target.status not in ("planned", "open") or (item.entity_type == "course_offering" and target.academic_term.status not in ("planned", "open")):
        raise ValidationError("target_lifecycle_conflict")
    return record, mapping, target, field


def _values(target, entity_type):
    if entity_type == "academic_term": return {"name": target.name, "start_date": target.start_date.isoformat(), "end_date": target.end_date.isoformat()}
    return {"title": target.title}


def _eligible(item, source):
    policy, binding = _binding(source, RESOURCES[item.entity_type])
    if digest(normalized_fields(item.entity_type, item.fields)) != item.content_hash: raise ValidationError("content_changed")
    latest = IngestionItem.objects.filter(source=source, entity_type=item.entity_type, identity_key=item.identity_key).order_by("-pk").first()
    if latest.pk != item.pk: raise ValidationError("newer_observation_exists")
    if item.reason == "revision_content_conflict": raise ValidationError("revision_content_conflict")
    record, mapping, target, field = _resolve(item)
    provenance = AcademicRecordProvenance.objects.select_for_update().filter(**{field: target}, institution_id=source.institution_id).first()
    if provenance and (provenance.origin == "local" or (provenance.origin == "imported" and provenance.source_record_id != record.pk)):
        raise ValidationError("origin_conflict")
    head = ProvenanceRevision.objects.filter(provenance=provenance).order_by("-pk").first() if provenance else None
    if head and head.source_record_id and head.source_record_id != record.pk: raise ValidationError("lineage_conflict")
    previous_source_time = head.source_updated_at if head else record.source_updated_at if provenance and provenance.origin == "imported" else None
    if previous_source_time and item.source_updated_at and item.source_updated_at <= previous_source_time: raise ValidationError("stale_source_revision")
    snapshot = {"before": _values(target, item.entity_type), "after": item.fields, "target_id": target.pk, "target_updated_at": target.updated_at.isoformat(),
        "record_id": record.pk, "mapping_id": mapping.pk, "mapping_updated_at": mapping.updated_at.isoformat(),
        "binding_id": binding.pk, "binding_updated_at": binding.updated_at.isoformat(), "policy_updated_at": policy.updated_at.isoformat(),
        "source_updated_at": source.updated_at.isoformat(), "head_id": head.pk if head else None, "observation_id": latest.pk,
        "content_hash": item.content_hash, "source_revision": item.source_revision, "entity_type": item.entity_type, "eligible": True}
    return snapshot, record, target, field, provenance, head


@transaction.atomic
def validate_item(*, proof, run_id, item_id):
    principal, source, scope = _proof(proof); run = _run(principal, source, run_id); item = _item(run, item_id)
    if run.status in ("cancelled", "failed", "completed", "partially_failed") or item.status in ("applied", "approved", "rejected", "conflict", "failed"):
        raise IngestionConflict("Item cannot be revalidated in its current state.")
    try:
        _, record, *_ = _eligible(item, source)
        item.record = record; item.status = "validated"; item.reason = ""; item.validated_at = timezone.now()
    except ValidationError as error:
        item.status = "awaiting_review" if error.messages == ["unresolved_identity"] else "conflict"
        item.reason = "unresolved_identity" if item.status == "awaiting_review" else "validation_conflict"
    item.save()
    _audit(scope, item, "ingestion_item." + item.status, principal=principal)
    _refresh_run(run)
    return item


def _review_context(actor, institution, item_id):
    actor, scope = _authorize(actor, institution)  # No global platform-role bypass.
    item = IngestionItem.objects.select_for_update().filter(pk=item_id, source__institution=scope).first()
    if item is None: raise PermissionDenied("Item is unavailable.")
    run = IngestionRun.objects.select_for_update().get(pk=item.run_id)
    principal = ServicePrincipal.objects.select_for_update().get(pk=run.principal_id)
    source = _principal_state(principal)
    if source.pk != item.source_id or run.source_id != source.pk or RESOURCES[item.entity_type] != principal.resource:
        raise PermissionDenied("Ingestion scope mismatch.")
    if run.status in ("cancelled", "failed", "completed", "partially_failed") and item.status != "applied": raise ValidationError("Run is terminal.")
    return actor, scope, source, run, item


def _preview(item, source):
    try: snapshot, *_ = _eligible(item, source)
    except ValidationError:
        snapshot = {"before": None, "after": item.fields, "entity_type": item.entity_type, "source_revision": item.source_revision, "content_hash": item.content_hash, "eligible": False}
    return dict(snapshot, preview_key=digest(snapshot))


@transaction.atomic
def review_preview(*, actor, institution, item_id):
    _, _, source, _, item = _review_context(actor, institution, item_id)
    return _preview(item, source)


@transaction.atomic
def review_item(*, actor, institution, item_id, decision, preview_key):
    actor, scope, source, run, item = _review_context(actor, institution, item_id)
    if decision not in ("approve", "reject") or item.status in ("applied", "rejected", "failed"): raise ValidationError("Review transition is invalid.")
    preview = _preview(item, source)
    if preview_key != preview.pop("preview_key"): raise ValidationError("Review preview changed; inspect again.")
    if decision == "approve" and (not preview["eligible"] or item.status not in ("validated", "awaiting_review", "approved")): raise ValidationError("Item is not eligible for approval.")
    review = IngestionReview.objects.create(item=item, reviewer=actor, decision=decision, snapshot=preview, preview_key=preview_key)
    item.status = "approved" if decision == "approve" else "rejected"; item.save()
    _audit(scope, review, "ingestion_review." + decision, actor=actor, metadata={"ingestion_item_id": item.pk})
    _refresh_run(run)
    return review


@transaction.atomic
def apply_item(*, actor, institution, item_id):
    actor, scope, source, run, item = _review_context(actor, institution, item_id)
    review = item.reviews.filter(decision="approve").order_by("-pk").first()
    if review is None: raise ValidationError("Separate approval is required.")
    if review.reviewer_id != actor.pk: raise PermissionDenied("Only the current authorized approving reviewer may apply.")
    if item.status == "applied": return ProvenanceRevision.objects.get(item=item)
    if item.status != "approved": raise ValidationError("Separate approval is required.")
    snapshot, record, target, field, provenance, head = _eligible(item, source)
    if snapshot != review.snapshot: raise ValidationError("Approval is stale; reconcile and review again.")
    if provenance is None:
        provenance = AcademicRecordProvenance.objects.create(institution=scope, **{field: target}, origin="unknown")
    if head is None:
        head = ProvenanceRevision.objects.create(provenance=provenance, origin=provenance.origin, before_values={}, after_values=snapshot["before"], content_hash=digest(snapshot["before"]))
    for name, value in item.fields.items():
        setattr(target, name, date.fromisoformat(value) if name in ("start_date", "end_date") else value)
    target.save(update_fields=set(item.fields) | {"updated_at"})
    revision = ProvenanceRevision.objects.create(provenance=provenance, previous=head, item=item, review=review, source_record=record,
        revision_key=item.revision_key, content_hash=item.content_hash, source_revision=item.source_revision, origin="imported", before_values=snapshot["before"], after_values=item.fields,
        source_updated_at=item.source_updated_at, received_at=item.received_at)
    item.status = "applied"; item.record = record; item.applied_at = timezone.now(); item.save()
    _audit(scope, revision, "ingestion_item.applied", actor=actor, metadata={"ingestion_item_id": item.pk, "review_id": review.pk})
    _refresh_run(run)
    return revision


@transaction.atomic
def finish_run(*, proof, run_id, operation, failure_code=""):
    principal, source, scope = _proof(proof); run = _run(principal, source, run_id)
    if operation not in ("seal", "cancel", "fail"): raise ValidationError("Unsupported run transition.")
    if run.status in ("completed", "partially_failed", "failed", "cancelled"): return run
    if operation == "fail" and failure_code not in ("source_unavailable", "invalid_batch", "operator_required"): raise ValidationError("Unsupported failure classification.")
    run.sealed_at = run.sealed_at or timezone.now()
    if operation in ("cancel", "fail"):
        run.status = "cancelled" if operation == "cancel" else "failed"; run.completed_at = timezone.now(); run.failure_code = failure_code
    else:
        run.items.filter(status="validated").update(status="awaiting_review")
    _refresh_run(run)
    _audit(scope, run, "ingestion_run." + operation, principal=principal)
    return run
