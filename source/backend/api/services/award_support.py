"""Award-only support sending and learner-scoped delivery."""
from django.db import transaction
from django.http import Http404
from rest_framework.exceptions import APIException, ValidationError, PermissionDenied

from .. import models as m
from ..institutional_access import resolve_scope, visible_enrollments
from .award_followup import baseline_ids
from .award_sync import current_checkpoint
from .award_narrative import build_facts, digest
from .award_teacher import teacher_workspace


class SupportConflict(APIException):
    status_code = 409
    default_detail = "The evidence or send request changed. Review the message before sending again."


def _scope(user, institution_id, role):
    institution, member = resolve_scope(user, institution_id)
    if institution.code != "AWARD-EP003" or member.institutional_role != role:
        raise Http404
    return institution, member


@transaction.atomic
def send(user, institution_id, offering_id, learner_code, *, checkpoint, request_id, body, fact_set=None):
    institution, teacher = _scope(user, institution_id, "teacher")
    receipt = m.AwardSemesterReceipt.objects.filter(source__institution=institution).first()
    if receipt is None:
        raise Http404
    receipt = m.AwardSemesterReceipt.objects.select_for_update().get(pk=receipt.pk)
    if checkpoint != current_checkpoint(receipt):
        raise PermissionDenied("Support messages can only be sent at the active checkpoint.")
    m.InstitutionMembership.objects.select_for_update().get(pk=teacher.pk)
    institution, teacher = _scope(user, institution_id, "teacher")
    projected = teacher_workspace(user, institution_id, offering_id, preview=checkpoint, learner_code=learner_code, include_followup=False)
    source = receipt.source
    target = m.ExternalMembershipIdentity.objects.get(
        record__source=source, record__external_id=f"award-sem-student-{learner_code.removeprefix('CEDAR-')}"
    ).target_id
    enrollment = visible_enrollments(institution, teacher).filter(
        course_offering_id=offering_id, membership_id=target,
    ).first()
    if not enrollment:
        raise Http404
    existing = m.AcademicIntervention.objects.filter(teacher=teacher, request_id=request_id).first()
    if existing:
        message = m.AwardSupportMessage.objects.filter(intervention=existing).first()
        if (message is None or existing.enrollment_id != enrollment.pk or message.body != body
                or message.checkpoint != checkpoint or (existing.signal or {}).get("draft_fact_set") != fact_set):
            raise SupportConflict
        return message, False
    facts, limitations = build_facts(projected)
    current = digest([checkpoint, projected["as_of"], facts, limitations])
    if fact_set is not None and fact_set != current:
        raise SupportConflict
    intervention = m.AcademicIntervention.objects.create(
        enrollment=enrollment, teacher=teacher, request_id=request_id, kind=m.AcademicIntervention.Kind.CHECK_IN,
        concern="Teacher-initiated academic support", evidence_note=f"Checkpoint {checkpoint}, fact set {current}",
        action_plan=body, signal={"origin": "award_support", "draft_fact_set": fact_set,
                                  "award_baseline_revision_ids": baseline_ids(projected["report"])},
    )
    m.AcademicInterventionEvent.objects.create(
        intervention=intervention, actor=user, request_id=request_id, sequence=1,
        status=m.AcademicInterventionEvent.Status.ACTIVE,
    )
    message = m.AwardSupportMessage.objects.create(
        intervention=intervention, checkpoint=checkpoint, fact_set=current, body=body,
    )
    m.AuditEvent.objects.create(
        institution=institution, actor=user, request_id=request_id, action="award.support.sent",
        object_type="award_support_message", object_id=str(message.pk),
        metadata={"course_offering_id": offering_id, "membership_id": enrollment.membership_id},
    )
    return message, True


def _inbox(user, institution_id):
    institution, student = _scope(user, institution_id, "student")
    return m.AwardSupportMessage.objects.filter(
        intervention__enrollment__in=visible_enrollments(institution, student),
    ).select_related("intervention__teacher__user", "intervention__enrollment__course_offering", "read_receipt")


def _summary(message):
    return {"id": message.public_id, "teacher": message.intervention.teacher.user.get_full_name(),
            "course": message.intervention.enrollment.course_offering.title,
            "sent_at": message.created_at, "read": hasattr(message, "read_receipt")}


def inbox(user, institution_id, offering=None):
    messages = _inbox(user, institution_id)
    if offering is not None:
        messages = messages.filter(intervention__enrollment__course_offering_id=offering)
    return {"unread": messages.filter(read_receipt__isnull=True).count(),
            "items": [_summary(message) for message in messages[:100]]}


@transaction.atomic
def open_message(user, institution_id, message_id):
    message = _inbox(user, institution_id).filter(public_id=message_id).first()
    if message is None:
        raise Http404
    # Serialize read receipt creation on the already authorized message.
    # The immutable model validates uniqueness before inserting.
    m.AwardSupportMessage.objects.select_for_update().get(pk=message.pk)
    m.AwardSupportRead.objects.get_or_create(message=message)
    return {**_summary(message), "read": True, "body": message.body}
