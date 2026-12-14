"""Offering-scoped teacher publication and student-facing ledger reads."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, Subquery
from django.utils import timezone

from .. import models as m
from ..assessment_metadata import _decimal
from .integrations import share_row as _share


def _scope(actor, institution_id, offering_id, enrollment_id):
    if not actor or not actor.pk or not _share(m.Institution, institution_id):
        raise PermissionDenied("Current publication authority is required.")
    # Academic services acquire an exclusive institution lock for access changes.
    enrollment = m.Enrollment.objects.filter(
        pk=enrollment_id, status="active", course_offering_id=offering_id,
        course_offering__status="open", course_offering__academic_term__status="open",
        course_offering__academic_term__institution_id=institution_id,
        membership__institution_id=institution_id, membership__institution__status="active",
        membership__institutional_role="student", membership__status="active",
    ).select_related("membership").first()
    if not enrollment:
        raise PermissionDenied("Current publication authority is required.")
    for user_id in sorted({actor.pk, enrollment.membership.user_id}):
        if not _share(m.User, user_id) or not m.User.objects.filter(pk=user_id, is_active=True).exists():
            raise PermissionDenied("Current publication authority is required.")
    assignment = m.TeacherAssignment.objects.filter(
        course_offering_id=offering_id, status="active", membership__institution_id=institution_id,
        membership__user_id=actor.pk, membership__status="active", membership__institutional_role="teacher",
    ).select_related("membership", "membership__user").first()
    if not assignment:
        raise PermissionDenied("Current publication authority is required.")
    grant = m.AcademicPublicationGrant.objects.filter(membership=assignment.membership, offering_id=offering_id).first()
    if not grant or not _share(m.AcademicPublicationGrant, grant.pk):
        raise PermissionDenied("Current publication authority is required.")
    grant.refresh_from_db()
    _check_grant(grant)
    return enrollment, assignment.membership, grant


def _check_grant(grant):
    if grant.revoked_at is not None or not grant.starts_at <= timezone.now() < grant.expires_at:
        raise PermissionDenied("Current publication authority is required.")


def _bounded(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValidationError(f"A bounded {label} is required.")
    return value.strip()


def _grade(enrollment, revision_id):
    identity = m.AssessmentResult.objects.filter(
        revisions__pk=revision_id, institution_id=enrollment.membership.institution_id,
        participation__institution_id=enrollment.membership.institution_id,
        participation__enrollment=enrollment,
        participation__definition__course_offering_id=enrollment.course_offering_id,
        participation__definition__institution_id=enrollment.membership.institution_id,
    ).values_list("pk", flat=True).first()
    if identity is None:
        raise PermissionDenied("Result is outside the authorized enrollment.")
    result = m.AssessmentResult.objects.select_for_update().get(pk=identity)
    revision = m.AssessmentResultRevision.objects.select_related("definition_revision", "attempt_revision").get(
        pk=revision_id, result=result,
    )
    return result, revision


def _grade_facts(revision, score, *, academic_cutoff=None):
    if (revision.origin != "local" or not revision.author_id or revision.result_state != "graded"
            or revision.authority_state != "official" or revision.score_kind != "numeric"
            or not revision.graded_at or revision.graded_at > (academic_cutoff or timezone.now())
            or revision.definition_revision.definition_id != revision.result.participation.definition_id
            or revision.maximum_score is None or revision.maximum_score <= 0
            or revision.definition_revision.maximum_score != revision.maximum_score
            or score is None or not 0 <= score <= revision.maximum_score):
        raise ValidationError("An attributable, official numeric grade on the pinned scale is required.")


def _audit(teacher, action, row):
    m.AuditEvent.objects.create(
        institution_id=teacher.institution_id, actor_id=teacher.user_id, action=action,
        object_type=row._meta.model_name, object_id=str(row.pk),
        request_id=getattr(row, "request_id", None),
    )


@transaction.atomic
def correct_grade(*, actor, institution_id, offering_id, enrollment_id, revision_id, score):
    enrollment, teacher, grant = _scope(actor, institution_id, offering_id, enrollment_id)
    result, prior = _grade(enrollment, revision_id)
    if result.current_revision_id != prior.pk or m.AssessmentResultRevision.objects.filter(previous=prior).exists():
        raise ValidationError("Grade revision changed. Refresh before correcting.")
    score = _decimal(score)
    _grade_facts(prior, score)
    _check_grant(grant)
    corrected = m.AssessmentResultRevision.objects.create(
        result=result, previous=prior, sequence=prior.sequence+1, definition_revision=prior.definition_revision,
        attempt_revision=prior.attempt_revision, origin="local", author_id=teacher.user_id, result_state="graded",
        authority_state="official", publication="unpublished", score_kind="numeric",
        raw_score=score, maximum_score=prior.maximum_score, graded_at=timezone.now(),
    )
    m.AssessmentResult.objects.filter(pk=result.pk).update(current_revision=corrected)
    _audit(teacher, "grade.corrected", corrected)
    return corrected


def _publish(model, stream, revision, teacher, grant, *, action, expected_event_id, request_id, reason,
             academic_cutoff=None, grade_validator=None):
    reason = _bounded(reason, "publication reason", 500)
    key = "result" if model is m.GradePublicationEvent else "feedback"
    events = model.objects.filter(**{key: stream})
    retry = events.filter(request_id=request_id).first()
    _check_grant(grant)
    if retry:
        if (retry.revision_id, retry.action, retry.previous_id, retry.publisher_id, retry.reason) != (
            revision.pk, action, expected_event_id, teacher.pk, reason
        ):
            raise ValidationError("The request ID was already used with different publication facts.")
        return retry
    previous = events.order_by("-sequence").first()
    if expected_event_id != (previous.pk if previous else None):
        raise ValidationError("Publication changed. Refresh before continuing.")
    if action == "release":
        if (stream.current_revision_id != revision.pk or type(revision).objects.filter(previous=revision).exists()
                or previous and previous.action == "release" and previous.revision_id == revision.pk):
            raise ValidationError("Release requires a current, unambiguous revision not already released.")
        if model is m.GradePublicationEvent:
            if grade_validator:
                grade_validator(revision)
            else:
                _grade_facts(revision, revision.raw_score, academic_cutoff=academic_cutoff)
    elif action != "withdraw" or not previous or previous.action != "release" or previous.revision_id != revision.pk:
        raise ValidationError("Withdrawal requires the exact currently released revision.")
    event = events.create(**{key: stream}, revision=revision, previous=previous,
                          sequence=previous.sequence+1 if previous else 1, publisher=teacher, grant=grant,
                          authority_reference=grant.decision_reference, action=action, reason=reason, request_id=request_id)
    _audit(teacher, ("grade" if key == "result" else "feedback") + (".released" if action == "release" else ".withdrawn"),
           event)
    return event


@transaction.atomic
def publish_grade(*, actor, institution_id, offering_id, enrollment_id, revision_id, action, expected_event_id,
                  request_id, reason):
    enrollment, teacher, grant = _scope(actor, institution_id, offering_id, enrollment_id)
    from . import managed_moodle_import as managed

    reference = m.ManagedMoodleImportedRevision.objects.filter(
        revision_id=revision_id, commit__preview__connection__institution_id=institution_id,
    ).first() if managed.enabled() else None
    if reference:
        # The import and release paths acquire this lock before locking the result.
        connector = m.ManagedMoodleConnection.objects.select_for_update().get(pk=reference.commit.preview.connection_id)
    result, revision = _grade(enrollment, revision_id)
    if revision.origin == "imported":
        if not reference:
            raise ValidationError("Imported results require the integrated publication workflow.")

        def verify_revision(revision):
            if connector.status != "authorized" or not managed.current_visible_observation(revision):
                raise ValidationError("Confirm a current visible Moodle observation before releasing this grade.")

        return _publish(m.GradePublicationEvent, result, revision, teacher, grant, action=action,
                        expected_event_id=expected_event_id, request_id=request_id, reason=reason,
                        grade_validator=verify_revision)
    return _publish(m.GradePublicationEvent, result, revision, teacher, grant, action=action,
                    expected_event_id=expected_event_id, request_id=request_id, reason=reason)




@transaction.atomic
def _publish_award_grade(*, actor, institution_id, offering_id, enrollment_id, revision_id, academic_cutoff, request_id):
    """Only called by synchronization after validation of the immutable Award fixture pins."""
    from django.conf import settings
    from .award_semester_import import INSTITUTION, _semester_guard
    from .award_sync import enabled

    _semester_guard()
    if not enabled() or not getattr(settings, "AWARD_CHECKPOINT", None) or not m.Institution.objects.filter(
        pk=institution_id, code=INSTITUTION,
    ).exists():
        raise PermissionDenied("The academic clock is exclusive to the fictional Award semester.")
    enrollment, teacher, grant = _scope(actor, institution_id, offering_id, enrollment_id)
    result, revision = _grade(enrollment, revision_id)
    return _publish(m.GradePublicationEvent, result, revision, teacher, grant, action="release",
                    expected_event_id=None, request_id=request_id, academic_cutoff=academic_cutoff,
                    reason="Fictional source release during an Award synchronization.")

def _feedback(enrollment, revision_id):
    feedback_id = m.StudentFeedback.objects.filter(
        enrollment=enrollment, studentfeedbackrevision__pk=revision_id,
    ).values_list("pk", flat=True).first()
    if feedback_id is None:
        raise PermissionDenied("Feedback is outside the authorized enrollment.")
    feedback = m.StudentFeedback.objects.select_for_update().get(pk=feedback_id)
    revision = m.StudentFeedbackRevision.objects.get(pk=revision_id, feedback=feedback)
    return feedback, revision


@transaction.atomic
def record_feedback(*, actor, institution_id, offering_id, enrollment_id, body, previous_id=None, participation_id=None):
    enrollment, teacher, grant = _scope(actor, institution_id, offering_id, enrollment_id)
    body = _bounded(body, "feedback body", 2000)
    _check_grant(grant)
    if previous_id is not None:
        feedback, prior = _feedback(enrollment, previous_id)
        if feedback.current_revision_id != prior.pk or (
            participation_id is not None and feedback.participation_id != participation_id
        ):
            raise ValidationError("Feedback revision changed or crosses academic scope.")
    else:
        if participation_id is not None and not m.AssessmentParticipation.objects.filter(
            pk=participation_id, enrollment=enrollment, institution_id=institution_id,
            definition__institution_id=institution_id, definition__course_offering_id=offering_id,
        ).exists():
            raise PermissionDenied("Assessment feedback is outside the authorized enrollment.")
        feedback = m.StudentFeedback.objects.create(enrollment=enrollment, participation_id=participation_id)
        prior = None
    revision = m.StudentFeedbackRevision.objects.create(
        feedback=feedback, previous=prior, sequence=prior.sequence+1 if prior else 1, author=teacher,
        author_label=teacher.user.get_full_name() or "Course instructor", body=body,
    )
    m.StudentFeedback.objects.filter(pk=feedback.pk).update(current_revision=revision)
    _audit(teacher, "feedback.recorded", revision)
    return revision


@transaction.atomic
def publish_feedback(*, actor, institution_id, offering_id, enrollment_id, revision_id, action, expected_event_id,
                     request_id, reason):
    enrollment, teacher, grant = _scope(actor, institution_id, offering_id, enrollment_id)
    feedback, revision = _feedback(enrollment, revision_id)
    return _publish(m.FeedbackPublicationEvent, feedback, revision, teacher, grant, action=action,
                    expected_event_id=expected_event_id, request_id=request_id, reason=reason)


def released_grades(institution_id, offering_id, enrollment_id, now):
    return released_grades_for_enrollments(institution_id, offering_id, [enrollment_id], now)


def _released_grade_heads(institution_id, offering_id, enrollment_ids, now):
    latest = m.GradePublicationEvent.objects.filter(result_id=OuterRef("result_id")).order_by("-sequence")
    return m.GradePublicationEvent.objects.filter(
        pk=Subquery(latest.values("pk")[:1]), action="release", created_at__lte=now,
        result__institution_id=institution_id, result__participation__enrollment_id__in=enrollment_ids,
        result__participation__enrollment__course_offering_id=offering_id,
        result__participation__definition__course_offering_id=offering_id,
        result__participation__definition__institution_id=institution_id,
        result__participation__institution_id=institution_id,
        revision__result_id=F("result_id"), revision__definition_revision__definition_id=F("result__participation__definition_id"),
    )


def _fresh_source_proofs(now):
    return m.ManagedMoodlePublicationProof.objects.filter(event_id=OuterRef("pk"),
                                                          observed_at__lte=now, expires_at__gt=now)


def released_grades_for_enrollments(institution_id, offering_id, enrollment_ids, now):
    return _released_grade_heads(institution_id, offering_id, enrollment_ids, now).filter(
        Q(source_policy__isnull=True) | (Q(revision_id=F("result__current_revision_id")) & Exists(_fresh_source_proofs(now)))
    ).select_related("revision__definition_revision", "revision__attempt_revision")


def pending_source_freshness(institution_id, offering_id, enrollment_ids, now):
    return _released_grade_heads(institution_id, offering_id, enrollment_ids, now).filter(
        source_policy__isnull=False, revision_id=F("result__current_revision_id"),
    ).filter(~Exists(_fresh_source_proofs(now))).count()

def released_feedback(enrollment, now):
    latest = m.FeedbackPublicationEvent.objects.filter(feedback_id=OuterRef("feedback_id")).order_by("-sequence")
    releases = m.FeedbackPublicationEvent.objects.filter(
        pk=Subquery(latest.values("pk")[:1]), action="release", created_at__lte=now, feedback__enrollment=enrollment,
        revision__feedback_id=F("feedback_id"),
    ).select_related("revision").order_by("-created_at", "-pk")[:20]
    return [{"id": row.feedback_id, "body": row.revision.body,
             "author": row.revision.author_label, "released_at": row.created_at} for row in releases]
