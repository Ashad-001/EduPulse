"""Administrator-managed identity mapping; previews never write academic records."""
from hashlib import sha256

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from ..institutional_access import require_admin, resolve_scope
from ..models import (AcademicResourceOwnership, AcademicResourceSourceBinding, AcademicTerm,
                      AuditEvent, CourseOffering, ExternalMembershipIdentity, ExternalOfferingIdentity,
                      ExternalSourceRecord, InstitutionMembership, IntegrationSource, external_identity_key)
from . import managed_moodle as connection, managed_moodle_academic as academic
from .integrations import share_row
from .managed_moodle_transport import ManagedReader
from .managed_moodle_contract import verify_installation

OFFERING = ExternalSourceRecord.EntityType.OFFERING
MEMBERSHIP = ExternalSourceRecord.EntityType.MEMBERSHIP
MODELS = {OFFERING: ExternalOfferingIdentity, MEMBERSHIP: ExternalMembershipIdentity}
CONTEXTS = {OFFERING: "moodle:course", MEMBERSHIP: "moodle:user"}


def verified_row(institution, *, version=None, lock=False):
    row = connection.enabled_row(institution, version, lock=lock)
    if row.status != "authorized":
        raise connection.ConnectionConflict("Test the connection and verify service permissions first.")
    return row


def active_source(row, *, lock=False):
    if not row.source_id:
        raise connection.ConnectionConflict("Bind this Moodle installation before saving mappings.")
    if lock:
        share_row(IntegrationSource, row.source_id)
    source = IntegrationSource.objects.filter(pk=row.source_id, institution_id=row.institution_id,
                                               category="lms", status="active").first()
    if not source:
        raise connection.ConnectionConflict("The bound Moodle source is inactive or outside this institution.")
    return source


def verify_versions(row, mapping_version):
    if row.mapping_version != mapping_version:
        raise connection.ConnectionConflict("The source mappings changed. Reload the course preview and try again.")


def record(key, source, kind, source_id):
    match = ExternalSourceRecord.objects.filter(source=source, entity_type=kind, identity_key=key).first()
    if match and (match.external_id != source_id or match.source_context != CONTEXTS[kind]):
        raise connection.ConnectionConflict("The source identity conflicts with an existing record.")
    return match


def offering_policy(institution, *, lock=False):
    rows = AcademicResourceOwnership.objects.filter(institution=institution, resource="course_offerings")
    policy = rows.first()
    if policy and lock:
        share_row(AcademicResourceOwnership, policy.pk)
        policy = rows.first()
    return policy


def authorize_offering_policy(institution, source, *, proposal=False):
    policy = offering_policy(institution, lock=True)
    if policy and policy.ownership == "local":
        return
    if not proposal and policy and policy.ownership == "external":
        binding = AcademicResourceSourceBinding.objects.filter(ownership=policy, source=source).first()
        if binding:
            share_row(AcademicResourceSourceBinding, binding.pk)
            if AcademicResourceSourceBinding.objects.filter(pk=binding.pk, ownership=policy, source=source).exists():
                return
    raise connection.ConnectionConflict("The institution's offering ownership policy does not authorize this operation.")


def mapping(row, kind, source_id):
    if not row.source_id:
        return {"status": "unmapped", "target_id": None}
    context = CONTEXTS[kind]
    reference = record(external_identity_key(context, source_id), row.source_id, kind, source_id)
    existing = MODELS[kind].objects.filter(record=reference).first() if reference else None
    if existing is None:
        return {"status": "unmapped", "target_id": None}
    target = existing.target
    if kind == MEMBERSHIP:
        valid = target.institution_id == row.institution_id and target.status == "active" and target.user.is_active
    else:
        valid = target.academic_term.institution_id == row.institution_id
    return {"status": "mapped" if valid else "conflict", "target_id": target.pk}


def bind(*, actor, institution, version, mapping_version):
    require_admin(resolve_scope(actor, institution.pk)[1])
    observed = verified_row(institution, version=version)
    reader = ManagedReader(observed.url, connection.decrypt(observed))
    site = reader.managed_site()
    if not site["academic"]:
        raise connection.ConnectionConflict("Verify the academic preview service before binding a source.")
    if observed.installation_id or site.get("rich"):
        verify_installation(reader, site, observed.installation_id)
    with transaction.atomic():
        actor, institution = connection.authorize(actor, institution)
        row = verified_row(institution, version=version, lock=True)
        verify_versions(row, mapping_version)
        if row.source_id:
            active_source(row, lock=True)
            return connection.projection(row)
        identity = str(row.installation_id or row.url)
        namespace = "moodle-managed-" + sha256(identity.encode()).hexdigest()[:48]
        if IntegrationSource.objects.filter(institution=institution, namespace=namespace).exists():
            raise connection.ConnectionConflict("This Moodle namespace already exists. Existing sources require operator reconciliation.")
        source = IntegrationSource.objects.create(institution=institution, namespace=namespace,
                                                  display_name="Managed Moodle", category="lms")
        row.source = source
        row.mapping_version += 1
        row.save(update_fields=["source", "mapping_version"])
        AuditEvent.objects.create(institution=institution, actor=actor, action="moodle.source.bound",
                                  object_type="integration_source", object_id=str(source.pk),
                                  metadata={"source_id": source.pk})
        return connection.projection(row)


def preview(*, actor, institution, course_id):
    require_admin(resolve_scope(actor, institution.pk)[1])
    observed = verified_row(institution)
    result = academic.fetch(observed.url, connection.decrypt(observed), course_id, **connection.academic_options(observed))
    with transaction.atomic():
        _, institution = connection.authorize(actor, institution)
        share_row(type(observed), observed.pk)
        row = verified_row(institution, version=observed.version)
        if row.source_id:
            active_source(row, lock=True)
        result["course"]["mapping"] = mapping(row, OFFERING, course_id)
        for person in result["participants"]:
            person["mapping"] = mapping(row, MEMBERSHIP, person["source_id"])
        result.update(source_id=row.source_id, version=row.version, mapping_version=row.mapping_version)
        policy = offering_policy(institution)
        result["offering_ownership"] = policy.ownership if policy else "unconfigured"
        result["proposal_exists"] = proposal_exists(row, course_id)
        result["targets"] = {
            "offerings": list(CourseOffering.objects.filter(academic_term__institution=institution)
                              .order_by("title", "pk").values("id", "title", "course_code", "section")[:200]),
            "memberships": list(InstitutionMembership.objects.filter(institution=institution, status="active",
                                user__is_active=True).order_by("pk")
                                .values("id", "institutional_role", "user__first_name", "user__last_name",
                                        "user__username")[:200]),
        }
        return result


def target_for(institution, kind, target_id):
    if kind == OFFERING:
        target = CourseOffering.objects.filter(pk=target_id, academic_term__institution=institution).first()
        if target and share_row(AcademicTerm, target.academic_term_id) and share_row(CourseOffering, target.pk):
            target = CourseOffering.objects.filter(pk=target_id, academic_term__institution=institution).first()
            if target:
                return target
    else:
        target = InstitutionMembership.objects.filter(pk=target_id, institution=institution,
                                                       status="active", user__is_active=True).first()
        if target and share_row(get_user_model(), target.user_id) and share_row(InstitutionMembership, target.pk):
            target = InstitutionMembership.objects.filter(pk=target_id, institution=institution,
                                                           status="active", user__is_active=True).first()
            if target:
                return target
    raise connection.ConnectionConflict("Choose a valid target in this institution.")


def map_identity(*, actor, institution, course_id, version, mapping_version, kind, source_id, target_id):
    require_admin(resolve_scope(actor, institution.pk)[1])
    if kind not in MODELS:
        raise ValidationError("Unsupported Moodle mapping type.")
    observed = verified_row(institution, version=version)
    verified = academic.fetch(observed.url, connection.decrypt(observed), course_id, grades=False,
                              **connection.academic_options(observed))
    approved_ids = {course_id} if kind == OFFERING else {row["source_id"] for row in verified["participants"]}
    if source_id not in approved_ids:
        raise connection.ConnectionConflict("The selected source identity is outside the verified course.")
    with transaction.atomic():
        actor, institution = connection.authorize(actor, institution)
        row = verified_row(institution, version=version, lock=True)
        verify_versions(row, mapping_version)
        source = active_source(row, lock=True)
        if kind == OFFERING:
            authorize_offering_policy(institution, source)
        target = target_for(institution, kind, target_id)
        context = CONTEXTS[kind]
        reference = record(external_identity_key(context, source_id), source, kind, source_id)
        model = MODELS[kind]
        if reference and model.objects.filter(record=reference).exists():
            raise connection.ConnectionConflict("This Moodle identity is already mapped. Replacement requires reconciliation.")
        if model.objects.filter(record__source=source, target=target).exists():
            raise connection.ConnectionConflict("This institutional target is already mapped to another identity from this Moodle source.")
        if reference is None:
            reference = ExternalSourceRecord.objects.create(source=source, entity_type=kind,
                                                             source_context=context, external_id=source_id)
        mapped = model.objects.create(record=reference, target=target)
        row.mapping_version += 1
        row.save(update_fields=["mapping_version"])
        AuditEvent.objects.create(institution=institution, actor=actor, action="moodle.identity.mapped",
                                  object_type=kind, object_id=str(mapped.pk),
                                  metadata={"source_id": source.pk, "source_record_id": reference.pk,
                                            "target_id": target.pk})
        return {"id": mapped.pk, "mapping_version": row.mapping_version}


def proposal_exists(row, course_id):
    return bool(row.source_id and AuditEvent.objects.filter(
        institution_id=row.institution_id, action="moodle.offering.proposed",
        object_type="moodle_course", object_id=f"{row.source_id}-{course_id}").exists())


def propose_offering(*, actor, institution, course_id, version, mapping_version):
    require_admin(resolve_scope(actor, institution.pk)[1])
    observed = verified_row(institution, version=version)
    academic.fetch(observed.url, connection.decrypt(observed), course_id, grades=False, **connection.academic_options(observed))
    with transaction.atomic():
        actor, institution = connection.authorize(actor, institution)
        row = verified_row(institution, version=version, lock=True)
        verify_versions(row, mapping_version)
        source = active_source(row, lock=True)
        authorize_offering_policy(institution, source, proposal=True)
        if proposal_exists(row, course_id) or mapping(row, OFFERING, course_id)["status"] != "unmapped":
            raise connection.ConnectionConflict("This Moodle course is already mapped or has a recorded proposal.")
        row.mapping_version += 1
        row.save(update_fields=["mapping_version"])
        proposal = AuditEvent.objects.create(institution=institution, actor=actor, action="moodle.offering.proposed",
                                             object_type="moodle_course", object_id=f"{source.pk}-{course_id}",
                                             metadata={"source_id": source.pk})
        return {"proposal_id": proposal.pk, "mapping_version": row.mapping_version}
