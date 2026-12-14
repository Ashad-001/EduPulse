"""Transactional staging governance. No canonical academic writer or API."""
import hashlib
import json
import re
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from ..evidence_review_models import (
    EvidenceReviewAuthority, ExternalAssessmentDefinitionIdentity, MoodleEvidenceApplicationReservation,
    MoodleEvidenceObservation, MoodleEvidenceReview,
)
from ..models import AcademicResourceSourceBinding, Enrollment, ExternalMembershipIdentity, ExternalOfferingIdentity
from .integrations import _audit, _operator, lock_evidence_scope

KINDS = {"quiz_attempt": "assessment_attempts", "submission": "assessment_attempts",
         "submission_state": "assessment_attempts", "result": "assessment_results"}


def _hash(value):
    return hashlib.sha256(json.dumps(value, default=str, separators=(",", ":")).encode()).hexdigest()


def _require(valid, message):
    if not valid:
        raise ValidationError(message)


def _course(scope, binding_id, course_id, extra_resource=None):
    binding = ExternalOfferingIdentity.objects.select_for_update().select_related(
        "record__source", "target__academic_term"
    ).filter(pk=binding_id).first()
    _require(binding and type(course_id) is int and course_id > 0 and binding.record.external_id == str(course_id)
             and binding.record.entity_type == "course_offering" and binding.record.source_context == ""
             and binding.record.source.institution_id == scope.pk and binding.record.source.status == "active"
             and binding.record.source.category == "lms" and binding.target.academic_term.institution_id == scope.pk
             and binding.target.status in ("planned", "open")
             and binding.target.academic_term.status in ("planned", "open"), "Course binding mismatch.")
    resources = {"course_offerings", "assessment_definitions"}
    if extra_resource:
        resources.add(extra_resource)
    policies = list(AcademicResourceSourceBinding.objects.select_for_update().filter(
        ownership__institution=scope, ownership__ownership="external", ownership__resource__in=resources,
        source_id=binding.record.source_id,
    ).order_by("pk").values_list("pk", "updated_at", "ownership__updated_at"))
    _require(len(policies) == len(resources), "Exact source ownership is required.")
    return binding, policies


@transaction.atomic
def bind_definition(*, actor, institution, course_binding_id, course_id, activity_type, activity_id,
                    module_id, definition_id, revision_id, expected_previous=None):
    actor, scope = _operator(actor, institution)
    binding, _ = _course(scope, course_binding_id, course_id)
    _require(activity_type in ("quiz", "assign") and all(type(i) is int and i > 0 for i in (activity_id, module_id)),
             "Invalid typed activity.")
    from ..assessment_models import AssessmentDefinition
    definition = AssessmentDefinition.objects.select_for_update().filter(pk=definition_id, institution=scope,
        course_offering=binding.target, current_revision_id=revision_id).first()
    _require(definition and definition.current_revision and definition.current_revision.definition_id == definition.pk
             and definition.current_revision.category == ("quiz" if activity_type == "quiz" else "assignment"),
             "Pinned definition mismatch.")
    mappings = ExternalAssessmentDefinitionIdentity.objects.filter(course_binding=binding)
    elsewhere = ExternalAssessmentDefinitionIdentity.objects.filter(
        course_binding__record__source_id=binding.record.source_id).exclude(course_binding=binding)
    _require(not elsewhere.filter(module_id=module_id).exists() and
             not elsewhere.filter(activity_type=activity_type, activity_id=activity_id).exists(),
             "Activity is already bound to another course.")
    current = mappings.filter(module_id=module_id).order_by("-version").first()
    _require((current.pk if current else None) == expected_previous, "Definition mapping changed.")
    _require(not mappings.filter(activity_type=activity_type, activity_id=activity_id).exclude(module_id=module_id).exists()
             and not mappings.filter(revision__definition=definition).exclude(module_id=module_id).exists(),
             "Conflicting identity.")
    if current:
        _require((current.activity_type, current.activity_id, current.revision.definition_id) ==
                 (activity_type, activity_id, definition.pk), "Conflicting identity.")
        _require(definition.current_revision.sequence > current.revision.sequence, "Revision must advance.")
    mapping = mappings.create(course_binding=binding, activity_type=activity_type, activity_id=activity_id,
        module_id=module_id, revision=definition.current_revision, version=current.version + 1 if current else 1,
        previous=current, recorded_by=actor)
    _audit(actor, scope, mapping, "evidence.definition_bound", "evidence_definition_binding")
    return mapping


def _scope_version(scope, mapping, member_mapping_id, enrollment_id, kind):
    binding, policies = _course(scope, mapping.course_binding_id, int(mapping.course_binding.record.external_id), KINDS[kind])
    latest = ExternalAssessmentDefinitionIdentity.objects.filter(
        course_binding=binding, module_id=mapping.module_id).order_by("-version").first()
    _require(latest.pk == mapping.pk and mapping.revision.definition.current_revision_id == mapping.revision_id,
             "Pinned definition mapping is stale.")
    member = ExternalMembershipIdentity.objects.select_for_update().select_related("record", "target").filter(
        pk=member_mapping_id, record__source_id=binding.record.source_id, record__entity_type="membership",
        record__source_context="", target__institution=scope, target__status="active",
        target__institutional_role="student", target__user__is_active=True).first()
    _require(member and re.fullmatch("[1-9][0-9]*", member.record.external_id)
             and ExternalMembershipIdentity.objects.filter(record__source_id=binding.record.source_id,
                 target_id=member.target_id).count() == 1
             and ExternalMembershipIdentity.objects.filter(record__source_id=binding.record.source_id,
                 record__external_id=member.record.external_id).count() == 1, "Student binding missing or ambiguous.")
    enrollment = Enrollment.objects.select_for_update().filter(pk=enrollment_id, course_offering=binding.target,
        membership_id=member.target_id, status="active").first()
    _require(enrollment, "Active enrollment mismatch.")
    return _hash([binding.pk, binding.updated_at, binding.target_id, binding.record.source.updated_at, policies,
                  mapping.pk, mapping.revision.content_hash, member.pk, member.updated_at, member.target_id,
                  enrollment.pk, enrollment.enrolled_at]), member.record.external_id


@transaction.atomic
def record_observation(*, institution_id, mapping_id, course_id, student_mapping_id, enrollment_id,
                       moodle_user_id, kind, provider_object_id, receipt, content_digest, observed_at,
                       authority, provider_revision="", provider_event_at=None, predecessor_id=None,
                       evidence_ready=False, snapshot_facts=None):
    """Trusted offline adapter only. The effective result object is the grade-item ID."""
    scope = lock_evidence_scope(institution_id)
    valid_object = (type(provider_object_id) is int and provider_object_id > 0) or (
        provider_object_id is None and kind == "result" and evidence_ready is False)
    _require(scope and kind in KINDS and valid_object
             and type(moodle_user_id) is int and moodle_user_id > 0, "Invalid evidence scope.")
    mapping = ExternalAssessmentDefinitionIdentity.objects.select_for_update().select_related(
        "course_binding__record", "revision__definition").filter(pk=mapping_id).first()
    _require(mapping and type(course_id) is int and mapping.course_binding.record.external_id == str(course_id)
             and (kind == "result" or (kind == "quiz_attempt") == (mapping.activity_type == "quiz")),
             "Evidence course or type mismatch.")
    scope_version, user = _scope_version(scope, mapping, student_mapping_id, enrollment_id, kind)
    _require(user == str(moodle_user_id), "External student mismatch.")
    _require(type(evidence_ready) is bool and (predecessor_id is None or
             (type(predecessor_id) is int and predecessor_id > 0))
             and isinstance(receipt, str) and 0 < len(receipt) <= 128 and isinstance(content_digest, str)
             and re.fullmatch("[0-9a-f]{64}", content_digest) and isinstance(authority, str)
             and authority in ("moodle_activity", "moodle_gradebook")
             and authority == ("moodle_gradebook" if kind == "result" else "moodle_activity")
             and isinstance(provider_revision, str) and len(provider_revision) <= 128,
             "Invalid evidence metadata.")
    _require(observed_at is not None and timezone.is_aware(observed_at) and observed_at <= timezone.now()
             and (provider_event_at is None or (timezone.is_aware(provider_event_at) and provider_event_at <= observed_at)),
             "Invalid evidence chronology.")
    # Effective results are one logical slot per activity and learner. A changed grade
    # item is still in that slot and is treated as an authority conflict.
    entity = _hash([institution_id, mapping.course_binding.record.source_id, course_id,
                    mapping.module_id, user, kind, None if kind == "result" else provider_object_id])
    receipt_key = _hash([entity, receipt])
    snapshot_facts = {} if snapshot_facts is None else snapshot_facts
    identity_parts = [receipt_key, content_digest, scope_version, authority, provider_object_id,
                      provider_revision, provider_event_at, predecessor_id, evidence_ready]
    if snapshot_facts:
        identity_parts.append(json.dumps(snapshot_facts, sort_keys=True, allow_nan=False))
    fingerprint = _hash(identity_parts)
    replay = MoodleEvidenceObservation.objects.filter(observation_key=fingerprint).first()
    if replay:
        return replay
    chain = MoodleEvidenceObservation.objects.filter(identity_key=entity)
    head = chain.order_by("-pk").first()
    same_revision = chain.filter(provider_revision=provider_revision) if provider_revision else chain.none()
    indistinguishable = same_revision.exclude(content_digest=content_digest).exists()
    candidates = chain.filter(content_digest=content_digest, scope_version=scope_version,
        provider_object_id=provider_object_id, authority=authority, provider_revision=provider_revision,
        provider_event_at=provider_event_at, previous_id=predecessor_id, evidence_ready=evidence_ready)
    same_content = next((row for row in candidates if row.snapshot_facts == snapshot_facts), None)
    receipt_collision = chain.filter(receipt_key=receipt_key).exists()
    if same_content and not indistinguishable and not receipt_collision:
        return same_content
    ordered = (not head and predecessor_id is None) or (
        head and head.status == "staged" and predecessor_id == head.pk and provider_event_at is not None
        and head.provider_event_at is not None and provider_event_at > head.provider_event_at
        and observed_at >= head.observed_at and provider_object_id == head.provider_object_id
        and authority == head.authority and (not provider_revision or provider_revision != head.provider_revision))
    return MoodleEvidenceObservation.objects.create(mapping=mapping, student_mapping_id=student_mapping_id,
        enrollment_id=enrollment_id, kind=kind, identity_key=entity, provider_object_id=provider_object_id,
        receipt_key=receipt_key, observation_key=fingerprint, content_digest=content_digest, scope_version=scope_version,
        observed_at=observed_at, provider_revision=provider_revision, provider_event_at=provider_event_at,
        authority=authority, previous=head if ordered and head else None,
        status="staged" if ordered and not receipt_collision and not indistinguishable else "quarantined",
        evidence_ready=evidence_ready, snapshot_facts=snapshot_facts)


def _review_context(actor, institution_id, observation_id):
    scope = lock_evidence_scope(institution_id)
    if scope is None or not getattr(actor, "is_authenticated", False):
        raise PermissionDenied("Institutional evidence authority required.")
    observation = MoodleEvidenceObservation.objects.select_for_update().select_related(
        "mapping__course_binding__record", "mapping__revision__definition", "mapping__course_binding__target"
    ).filter(pk=observation_id, mapping__course_binding__record__source__institution=scope).first()
    _require(observation, "Evidence scope mismatch.")
    grant = _reviewer_grant(actor, scope, observation.mapping.course_binding.target_id)
    version, _ = _scope_version(scope, observation.mapping, observation.student_mapping_id,
                                observation.enrollment_id, observation.kind)
    _require(version == observation.scope_version, "Evidence bindings changed.")
    return scope, observation, grant


def _reviewer_grant(actor, scope, offering_id):
    if not getattr(actor, "is_authenticated", False):
        raise PermissionDenied("Institutional evidence authority required.")
    grant = EvidenceReviewAuthority.objects.select_for_update().filter(
        membership__institution=scope, membership__user_id=actor.pk, membership__user__is_active=True,
        membership__status="active", offering_id=offering_id,
    ).order_by("-pk").first()
    if not grant or not grant.decision_reference or grant.revoked_at or grant.expires_at <= timezone.now():
        raise PermissionDenied("Institutional evidence authority required.")
    return grant


def _current(observation):
    _require(observation.evidence_ready and observation.status == "staged" and observation.pk == MoodleEvidenceObservation.objects.filter(
        identity_key=observation.identity_key).order_by("-pk").values_list("pk", flat=True).first()
        and timezone.now() - observation.observed_at <= timedelta(hours=1), "Evidence is stale or unresolved.")


@transaction.atomic
def decide(*, actor, institution_id, observation_id, expected_scope_version, expected_observation_key, decision):
    scope, observation, grant = _review_context(actor, institution_id, observation_id)
    _require(expected_scope_version == observation.scope_version and expected_observation_key == observation.observation_key
             and decision in ("approve", "reject", "reconcile"), "Review version or decision mismatch.")
    if decision == "approve":
        _current(observation)
    review = MoodleEvidenceReview.objects.create(observation=observation, reviewer=actor, authority=grant,
        scope_version=expected_scope_version, decision=decision)
    _audit(actor, scope, review, "evidence.review_" + decision, "moodleevidencereview")
    return review


@transaction.atomic
def reserve_application(*, actor, institution_id, observation_id, review_id):
    """Consume one valid approval without applying any academic outcome."""
    scope, observation, grant = _review_context(actor, institution_id, observation_id)
    _current(observation)
    review = MoodleEvidenceReview.objects.filter(observation=observation).order_by("-pk").first()
    _require(review and review.pk == review_id and review.decision == "approve" and review.reviewer_id == actor.pk
             and review.authority_id == grant.pk and review.scope_version == observation.scope_version,
             "Current approval required.")
    _require(not MoodleEvidenceApplicationReservation.objects.filter(observation=observation).exists(),
             "Evidence approval already reserved.")
    reservation = MoodleEvidenceApplicationReservation.objects.create(observation=observation, review=review)
    _audit(actor, scope, reservation, "evidence.application_reserved", "evidence_application_reservation")
    return reservation
