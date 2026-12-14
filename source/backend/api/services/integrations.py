"""Operator-only configuration. No connectors, imports, accounts or role grants."""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.utils import timezone

from ..models import (AcademicRecordProvenance, AcademicResourceOwnership, AcademicResourceSourceBinding,
                      AcademicTerm, AuditEvent, CourseOffering, ExternalMembershipIdentity,
                      ExternalOfferingIdentity, ExternalSourceRecord, ExternalTermIdentity,
                      Institution, InstitutionMembership, IntegrationSource, external_identity_key)


def _operator(actor, institution):
    User = get_user_model()
    if not isinstance(actor, User) or actor.pk is None or not actor.is_authenticated:
        raise PermissionDenied("A platform administrator is required.")
    if not User.objects.filter(pk=actor.pk, is_active=True, role=User.Role.ADMIN, is_staff=True, is_superuser=True).exists():
        raise PermissionDenied("A platform administrator is required.")
    if not isinstance(institution, Institution) or institution.pk is None:
        raise ValidationError("An existing active institution is required.")
    scope = lock_evidence_scope(institution.pk)
    if scope is None:
        raise ValidationError("An existing active institution is required.")
    current = User.objects.select_for_update().filter(pk=actor.pk).first()
    if current is None or not current.is_admin():
        raise PermissionDenied("A platform administrator is required.")
    return current, scope


def lock_evidence_scope(institution_id):
    """Writers must acquire this first, then resolve mappings inside the same transaction."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("The evidence scope lock requires an active transaction.")
    return Institution.objects.select_for_update().filter(pk=institution_id, status="active").first()


def share_row(model, pk):
    """Lock a known row for validation with MySQL's SELECT-only privilege."""
    if connection.vendor == "mysql":
        quote = connection.ops.quote_name
        field = model._meta.pk
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT {quote(field.column)} FROM {quote(model._meta.db_table)} "
                           f"WHERE {quote(field.column)} = %s FOR SHARE",
                           [field.get_db_prep_value(pk, connection)])
            return cursor.fetchone() is not None
    return model.objects.select_for_update().filter(pk=pk).exists()


@transaction.atomic
def reverse_membership_mapping(*, actor, institution, mapping_id, record_id,
                               source_id, external_id, source_context, target_id,
                               apply=False):
    from ..student_assessment_models import (
        AssessmentAttemptRevision, AssessmentParticipation, AssessmentResultRevision,
    )

    actor, scope = _operator(actor, institution)
    mapping = ExternalMembershipIdentity.objects.select_for_update().filter(
        pk=mapping_id, record_id=record_id, target_id=target_id,
        target__institution=scope, record__source_id=source_id,
        record__source__institution=scope, record__entity_type="membership",
    ).first()
    if mapping is None:
        raise ValidationError("No exact membership mapping matches.")
    record = ExternalSourceRecord.objects.select_for_update().get(pk=record_id)
    if (record.external_id, record.source_context) != (external_id, source_context):
        raise ValidationError("The external reference differs.")
    if (
        AcademicRecordProvenance.objects.filter(source_record=record).exists()
        or AcademicRecordProvenance.objects.filter(membership_id=target_id).exists()
        or record.ingestion_items.exists()
        or record.ingestion_revisions.exists()
        or mapping.moodleevidenceobservation_set.exists()
        or mapping.externalenrollmentidentity_set.exists()
        or mapping.externalteacherroleidentity_set.exists()
        or AssessmentParticipation.objects.filter(enrollment__membership_id=target_id).exists()
        or AssessmentAttemptRevision.objects.filter(source_record=record).exists()
        or AssessmentResultRevision.objects.filter(source_record=record).exists()
    ):
        raise ValidationError("Dependent evidence or provenance blocks reversal.")
    if apply is not True:
        return
    _audit(actor, scope, mapping, "external_identity.reversed", "externalmembershipidentity",
           {"source_id": source_id, "source_record_id": record_id, "target_id": target_id})
    mapping.delete()


def _source(scope, source, *, active=True):
    if not isinstance(source, IntegrationSource) or source.pk is None:
        raise ValidationError("An existing integration source is required.")
    source = IntegrationSource.objects.select_for_update().filter(pk=source.pk, institution=scope).first()
    if source is None or (active and source.status != "active"):
        raise ValidationError("Select a source in this institution with an active configuration.")
    return source


def _audit(actor, scope, record, action, object_type, metadata=None):
    AuditEvent.objects.create(institution=scope, actor=actor, action=action,
                              object_type=object_type, object_id=str(record.pk), metadata=metadata or {})


@transaction.atomic
def register_source(*, actor, institution, namespace, display_name, category):
    actor, scope = _operator(actor, institution)
    source = IntegrationSource(institution=scope, namespace=namespace, display_name=display_name, category=category)
    source.save()
    _audit(actor, scope, source, "integration_source.registered", "integration_source")
    return source


@transaction.atomic
def set_source_status(*, actor, institution, source, status):
    actor, scope = _operator(actor, institution)
    source = _source(scope, source, active=False)
    if status not in IntegrationSource.Status.values:
        raise ValidationError("Select a supported source lifecycle state.")
    if source.status == "retired" and status != "retired":
        raise ValidationError("A retired source cannot be reactivated; register a new namespace.")
    if source.status == status:
        return source
    if status == "retired" and AcademicResourceSourceBinding.objects.select_for_update().filter(source=source).exists():
        raise ValidationError("Explicitly unbind this source's authoritative resources before retiring it.")
    source.status = status
    source.save()
    _audit(actor, scope, source, "integration_source." + status, "integration_source")
    return source


def _external_policy(scope, resource):
    if resource not in AcademicResourceOwnership.Resource.values:
        raise ValidationError("Unsupported academic resource.")
    policy = AcademicResourceOwnership.objects.select_for_update().filter(institution=scope, resource=resource).first()
    if policy is None or policy.ownership != "external":
        raise ValidationError("Explicit external ownership is required before binding a source.")
    return policy


@transaction.atomic
def bind_resource(*, actor, institution, resource, source, expected_source_id=None):
    actor, scope = _operator(actor, institution)
    source = _source(scope, source)
    policy = _external_policy(scope, resource)
    binding = AcademicResourceSourceBinding.objects.select_for_update().filter(ownership=policy).first()
    previous = binding.source_id if binding else None
    if binding and (type(expected_source_id) is not int or previous != expected_source_id):
        raise ValidationError("Replacing an authoritative source requires its expected current source ID.")
    if not binding and expected_source_id is not None:
        raise ValidationError("The expected source binding no longer exists.")
    if binding is None:
        binding = AcademicResourceSourceBinding(ownership=policy)
    binding.source = source
    binding.save()
    metadata = {"resource": resource, "source_id": source.pk}
    if previous is not None:
        metadata["previous_source_id"] = previous
    _audit(actor, scope, binding, "resource_source.bound", "resource_source_binding", metadata)
    return binding


@transaction.atomic
def unbind_resource(*, actor, institution, resource, expected_source_id):
    actor, scope = _operator(actor, institution)
    policy = _external_policy(scope, resource)
    binding = AcademicResourceSourceBinding.objects.select_for_update().filter(ownership=policy).first()
    if binding is None or type(expected_source_id) is not int or binding.source_id != expected_source_id:
        raise ValidationError("The expected source binding does not match current configuration.")
    _audit(actor, scope, binding, "resource_source.unbound", "resource_source_binding", {"resource": resource, "source_id": binding.source_id})
    binding.delete()


@transaction.atomic
def register_external_record(*, actor, institution, source, entity_type, external_id, source_context=""):
    actor, scope = _operator(actor, institution)
    source = _source(scope, source)
    # Typed student evidence models are schema-only. Do not expand the operator
    # registration/mapping workflow or Task 32 ingestion through new enum choices.
    if entity_type not in ("membership", "academic_term", "course_offering"):
        raise ValidationError("Unsupported external entity type.")
    key = external_identity_key(source_context, external_id)
    # Fail closed even for a hypothetical digest collision; never auto-resolve.
    if ExternalSourceRecord.objects.select_for_update().filter(source=source, entity_type=entity_type, identity_key=key).exists():
        raise ValidationError("An external reference already occupies this source/type/context identity.")
    record = ExternalSourceRecord(source=source, entity_type=entity_type, source_context=source_context, external_id=external_id)
    record.save()
    _audit(actor, scope, record, "external_record.registered", "external_source_record", {"source_id": source.pk})
    return record


@transaction.atomic
def map_external_record(*, actor, institution, record, target, expected_target_id=None):
    actor, scope = _operator(actor, institution)
    if not isinstance(record, ExternalSourceRecord) or record.pk is None:
        raise ValidationError("An existing external reference is required.")
    # Institution lock serializes all configuration changes in this tenant.
    record = ExternalSourceRecord.objects.select_for_update().filter(pk=record.pk, source__institution=scope).first()
    if record is None:
        raise ValidationError("The external reference belongs to another institution or does not exist.")
    source = _source(scope, IntegrationSource(pk=record.source_id))
    mapping_types = {
        "membership": (InstitutionMembership, ExternalMembershipIdentity),
        "academic_term": (AcademicTerm, ExternalTermIdentity),
        "course_offering": (CourseOffering, ExternalOfferingIdentity),
    }
    if record.entity_type not in mapping_types:
        raise ValidationError("This evidence entity has no operational mapping workflow.")
    target_model, mapping_model = mapping_types[record.entity_type]
    if not isinstance(target, target_model) or target.pk is None:
        raise ValidationError("Select an existing target of the exact expected entity type.")
    target = target_model.objects.select_for_update().filter(pk=target.pk).first()
    if target is None:
        raise ValidationError("The target no longer exists.")
    if isinstance(target, CourseOffering):
        term = AcademicTerm.objects.select_for_update().get(pk=target.academic_term_id)
        target_institution = term.institution_id
    else:
        target_institution = target.institution_id
    if target_institution != scope.pk:
        raise ValidationError("The target belongs to another institution.")
    if isinstance(target, InstitutionMembership):
        user = get_user_model().objects.select_for_update().get(pk=target.user_id)
        if target.status != "active" or not user.is_active:
            raise ValidationError("An active institution membership and account are required.")
    mapping = mapping_model.objects.select_for_update().filter(record=record).first()
    metadata = {"source_id": source.pk, "source_record_id": record.pk, "target_id": target.pk}
    if mapping is None:
        if expected_target_id is not None:
            raise ValidationError("The expected mapping no longer exists.")
        mapping = mapping_model.objects.create(record=record, target=target)
        action = "external_identity.mapped"
    else:
        if type(expected_target_id) is not int or mapping.target_id != expected_target_id:
            raise ValidationError("Reassignment requires the expected current target ID.")
        if mapping.target_id == target.pk:
            raise ValidationError("This reference is already mapped to that target.")
        if AcademicRecordProvenance.objects.select_for_update().filter(source_record=record).exists():
            raise ValidationError("This mapping has provenance dependents; a reviewed lineage revision workflow is required.")
        if record.ingestion_items.exists() or record.ingestion_revisions.exists():
            raise ValidationError("This mapping has ingestion history; explicit lineage reconciliation is required.")
        if isinstance(mapping, ExternalOfferingIdentity) and mapping.externalassessmentdefinitionidentity_set.exists():
            raise ValidationError("This course binding has assessment mapping history; explicit reconciliation is required.")
        if isinstance(mapping, ExternalMembershipIdentity) and mapping.moodleevidenceobservation_set.exists():
            raise ValidationError("This membership mapping has evidence history; explicit reconciliation is required.")
        if isinstance(mapping, (ExternalMembershipIdentity, ExternalOfferingIdentity)) and (
                mapping.externalenrollmentidentity_set.exists() or mapping.externalteacherroleidentity_set.exists()):
            raise ValidationError("This mapping has an attested course relationship; explicit reconciliation is required.")
        metadata["previous_target_id"] = mapping.target_id
        # Explicit compare-and-swap is the sole supported replacement path;
        # normal model.save rejects target changes. No external ID is logged.
        changed = mapping_model.objects.filter(pk=mapping.pk, target_id=expected_target_id).update(target=target, updated_at=timezone.now())
        if changed != 1:
            raise ValidationError("Mapping changed concurrently; review current state.")
        mapping.refresh_from_db()
        action = "external_identity.reassigned"
    _audit(actor, scope, mapping, action, mapping_model._meta.model_name, metadata)
    return mapping


def record_provenance(target):
    """Internal read helper; never infer origin from ownership or a mapping."""
    fields = {InstitutionMembership: "membership", AcademicTerm: "academic_term", CourseOffering: "course_offering"}
    field = fields.get(type(target))
    if field is None or target.pk is None:
        raise ValidationError("An existing supported typed record is required.")
    statement = AcademicRecordProvenance.objects.filter(**{field: target}).first()
    return {"origin": statement.origin if statement else "unknown", "source_record_id": statement.source_record_id if statement else None}
