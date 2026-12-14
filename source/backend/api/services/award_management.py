"""Teacher-only Award actions and minimum related-history context."""
from django.conf import settings
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

from .. import models as m
from ..institutional_access import visible_enrollments, visible_offerings
from . import academic_publication
from .award_goal_history import project_history
from .award_goal_math import CATALOG
from .award_narrative import digest
from .award_semester_import import _semester_guard
from .award_support import _scope
from .award_sync import current_checkpoint
from .award_teacher import teacher_workspace

A = m.AwardSupportActivity.Action
FIELDS = {
    A.REVIEW: {"evidence"}, A.START_SUPPORT: set(), A.NOTE: {"support", "body"},
    A.FOLLOW_UP: {"support", "body", "review_on"}, A.COMPLETE: {"target"}, A.CANCEL: {"target"},
    A.FEEDBACK: {"grade", "body"}, A.RELEASE: {"target"},
}


class ActivityConflict(APIException):
    status_code = 409
    default_detail = "This request or its evidence changed. Refresh and review the current state."


def evidence_key(projected):
    report = projected["report"]
    return digest([projected["checkpoint"], projected["as_of"], report["timeline"],
                   report["learner"]["intelligence"], report["projection"]])


def _context(user, institution_id, offering_id, learner_code, checkpoint, *, lock=False):
    if not getattr(settings, "AWARD_MANAGEMENT_ENABLED", False):
        raise Http404
    _semester_guard()
    institution, teacher = _scope(user, institution_id, "teacher")
    semester = get_object_or_404(m.AwardSemesterReceipt, source__institution=institution)
    if lock:
        semester = m.AwardSemesterReceipt.objects.select_for_update().get(pk=semester.pk)
        m.Institution.objects.select_for_update().get(pk=institution.pk)
        institution, teacher = _scope(user, institution_id, "teacher")
        if checkpoint != current_checkpoint(semester):
            raise PermissionDenied("Historical checkpoint previews are read-only.")
    projected = teacher_workspace(user, institution_id, offering_id, learner_code=learner_code,
                                  preview=checkpoint, include_followup=False)
    learner = "award-sem-student-" + learner_code.removeprefix("CEDAR-")
    binding = get_object_or_404(m.ExternalMembershipIdentity, record__source=semester.source,
                                record__external_id=learner, target__institution=institution)
    enrollment = get_object_or_404(visible_enrollments(institution, teacher),
                                  course_offering_id=offering_id, membership=binding.target)
    return teacher, enrollment, semester, learner, projected


def _history(semester, enrollment, learner):
    mapping = m.ExternalOfferingIdentity.objects.filter(
        record__source=semester.source, target=enrollment.course_offering,
    ).values_list("record__external_id", flat=True).first()
    catalog = CATALOG.get(mapping)
    if not catalog or catalog[0] != enrollment.course_offering.course_code:
        return {"state": "insufficient"}
    subject = catalog[1]
    related = project_history(semester, learner)["related"]
    group = next((item for item in related if item["subject"] == subject and item["count"] >= 2), None)
    if not group:
        return {"state": "insufficient"}
    return {**{key: group[key] for key in ("subject", "count", "average", "overall", "last_term")}, "state": "available",
            "basis": "Fictional four-point scale, credit-weighted, latest attempt per course."}


def _activity(teacher, enrollment):
    return m.AwardSupportActivity.objects.filter(teacher=teacher, enrollment=enrollment)


def _support(teacher, enrollment):
    return m.AcademicIntervention.objects.filter(teacher=teacher, enrollment=enrollment)


def state(user, institution_id, offering_id, learner_code, checkpoint):
    teacher, enrollment, semester, learner, projected = _context(
        user, institution_id, offering_id, learner_code, checkpoint)
    active = projected["checkpoint"] == projected["active_checkpoint"]
    result = {"active": active}
    if m.AwardHistorySharingPolicy.objects.filter(institution_id=institution_id, enabled=True).exists():
        result["history"] = _history(semester, enrollment, learner)
    if not active:
        return result

    key = evidence_key(projected)
    activity = _activity(teacher, enrollment)
    review = activity.filter(action=A.REVIEW).order_by("-pk").first()
    released = academic_publication.released_grades(institution_id, offering_id, enrollment.pk, timezone.now())
    visible = {row["revision_id"] for row in projected["report"]["timeline"] if row["publication"] == "released"}
    grades = [{"id": event.revision_id, "assessment": event.revision.definition_revision.title,
               "score": event.revision.raw_score, "maximum": event.revision.maximum_score}
              for event in released.filter(revision_id__in=visible).order_by("-pk")]
    grant = m.AcademicPublicationGrant.objects.filter(membership=teacher, offering_id=offering_id).first()
    offering = enrollment.course_offering
    authorized = bool(grant and not grant.revoked_at and grant.starts_at <= timezone.now() < grant.expires_at
                      and offering.status == "open" and offering.academic_term.status == "open")
    actions = []
    heads = {}
    feedback_ids = activity.filter(action=A.FEEDBACK).values("feedback_revision__feedback_id")
    for feedback_id, action in m.FeedbackPublicationEvent.objects.filter(feedback_id__in=feedback_ids).order_by(
        "feedback_id", "-sequence",
    ).values_list("feedback_id", "action"):
        heads.setdefault(feedback_id, "released" if action == "release" else "withdrawn")
    for row in activity.select_related("teacher__user", "grade__definition_revision", "feedback_revision", "resolution").order_by("-pk")[:100]:
        actions.append({
            "id": row.pk, "action": row.action, "label": row.get_action_display(), "body": row.feedback_revision.body if row.action == A.FEEDBACK else row.body,
            "time": row.created_at, "checkpoint": row.checkpoint, "author": row.teacher.user.get_full_name(),
            "review_on": row.review_on, "assessment": row.grade.definition_revision.title if row.grade_id else None,
            "status": (row.resolution.action if hasattr(row, "resolution") else "open") if row.action == A.FOLLOW_UP else
                      heads.get(row.feedback_revision.feedback_id, "private") if row.action == A.FEEDBACK else None,
        })
    result.update(evidence=key, review="unreviewed" if not review else
                  "reviewed" if review.evidence == key else "changed",
                  supports=[{"id": row.pk, "label": row.concern, "time": row.created_at}
                            for row in _support(teacher, enrollment).order_by("-pk")[:30]],
                  actions=actions, grades=grades, feedback_authorized=authorized)
    return result


def _released_grade(enrollment, grade_id, projected):
    if not any(row["revision_id"] == grade_id and row["publication"] == "released"
               for row in projected["report"]["timeline"]):
        raise ActivityConflict("Select an effective released grade from this report.")
    releases = academic_publication.released_grades(enrollment.membership.institution_id,
        enrollment.course_offering_id, enrollment.pk, timezone.now())
    return get_object_or_404(releases, revision_id=grade_id).revision


@transaction.atomic
def record(user, institution_id, offering_id, learner_code, *, action, checkpoint, request_id, **values):
    if set(values) != FIELDS[action]:
        raise ValidationError("Use exactly the required fields for this action.")
    teacher, enrollment, _, _, projected = _context(
        user, institution_id, offering_id, learner_code, checkpoint, lock=True)
    requested = digest([enrollment.pk, checkpoint, action, values])
    prior = m.AwardSupportActivity.objects.filter(teacher=teacher, request_id=request_id).first()
    if prior:
        if prior.request_digest != requested or prior.enrollment_id != enrollment.pk:
            raise ActivityConflict
        return prior
    fields = {}
    if action == A.REVIEW:
        if values["evidence"] != evidence_key(projected):
            raise ActivityConflict
        fields["evidence"] = values["evidence"]
    elif action == A.START_SUPPORT:
        plan = m.AcademicIntervention.objects.create(enrollment=enrollment, teacher=teacher, request_id=request_id,
            kind=m.AcademicIntervention.Kind.CHECK_IN, concern="Private academic support",
            evidence_note=f"Checkpoint {checkpoint}", action_plan="Teacher-managed academic follow-up")
        m.AcademicInterventionEvent.objects.create(intervention=plan, actor=user, request_id=request_id,
            sequence=1, status=m.AcademicInterventionEvent.Status.ACTIVE)
        fields["intervention"] = plan
    elif action in (A.NOTE, A.FOLLOW_UP):
        fields.update(intervention=get_object_or_404(_support(teacher, enrollment), pk=values["support"]),
                      body=values["body"])
        if action == A.FOLLOW_UP:
            if values["review_on"] < timezone.localdate():
                raise ValidationError("Choose today or a future operational review date.")
            fields["review_on"] = values["review_on"]
    elif action in (A.COMPLETE, A.CANCEL):
        target = get_object_or_404(_activity(teacher, enrollment), action=A.FOLLOW_UP, pk=values["target"])
        if hasattr(target, "resolution"):
            raise ActivityConflict("The follow-up has already been resolved.")
        fields.update(parent=target, intervention=target.intervention)
    else:
        if action == A.FEEDBACK:
            grade = _released_grade(enrollment, values["grade"], projected)
            revision = academic_publication.record_feedback(actor=user, institution_id=institution_id,
                offering_id=offering_id, enrollment_id=enrollment.pk, participation_id=grade.result.participation_id,
                body=values["body"])
        else:
            target = get_object_or_404(_activity(teacher, enrollment), action=A.FEEDBACK, pk=values["target"])
            grade = _released_grade(enrollment, target.grade_id, projected)
            revision = target.feedback_revision
            academic_publication.publish_feedback(actor=user, institution_id=institution_id,
                offering_id=offering_id, enrollment_id=enrollment.pk, revision_id=revision.pk, action="release",
                expected_event_id=None, request_id=request_id, reason="Teacher explicitly released assessment feedback.")
        fields.update(grade=grade, feedback_revision=revision)
    row = m.AwardSupportActivity.objects.create(teacher=teacher, enrollment=enrollment, checkpoint=checkpoint,
        request_id=request_id, request_digest=requested, action=action, **fields)
    m.AuditEvent.objects.create(institution_id=institution_id, actor=user, request_id=request_id,
        action=f"award.management.{action}", object_type="award_support_activity", object_id=str(row.pk),
        metadata={"course_offering_id": offering_id, "membership_id": enrollment.membership_id})
    return row


def pending(user, institution_id):
    if not getattr(settings, "AWARD_MANAGEMENT_ENABLED", False):
        raise Http404
    _semester_guard()
    institution, teacher = _scope(user, institution_id, "teacher")
    semester = get_object_or_404(m.AwardSemesterReceipt, source__institution=institution)
    rows = m.AwardSupportActivity.objects.filter(teacher=teacher, action=A.FOLLOW_UP, resolution__isnull=True,
        enrollment__in=visible_enrollments(institution, teacher),
        enrollment__course_offering__in=visible_offerings(institution, teacher),
    ).select_related("enrollment__membership__user", "enrollment__course_offering").order_by("review_on", "pk")[:30]
    aliases = dict(m.ExternalMembershipIdentity.objects.filter(record__source=semester.source,
        target_id__in={row.enrollment.membership_id for row in rows},
    ).values_list("target_id", "record__external_id"))
    result = []
    for row in rows:
        alias = aliases.get(row.enrollment.membership_id, "")
        suffix = alias.removeprefix("award-sem-student-")
        if not suffix.isascii() or not suffix.isdigit():
            continue
        result.append({"id": row.pk, "learner": row.enrollment.membership.user.get_full_name(),
                       "code": "CEDAR-" + suffix, "offering": row.enrollment.course_offering_id,
                       "course": row.enrollment.course_offering.title, "review_on": row.review_on})
    return result
