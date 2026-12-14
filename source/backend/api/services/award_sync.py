"""Forward-only synchronization of the pinned Award semester."""
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException

from .. import models as m
from ..award_contract import instant
from ..award_semester import digest
from ..institutional_access import require_admin, resolve_scope
from . import academic_publication
from .integrations import share_row
from .award_semester_import import DIGEST, INSTITUTION, _semester_guard, load_semester

SOURCE = "award-synthetic-semester-v1"
NEXT = {"midterm": "week_12", "week_12": "pre_final"}
FIXTURE = Path(__file__).resolve().parents[3] / "award-fixtures" / "semester.json"


class SyncConflict(APIException):
    status_code = 409
    default_detail = "The synthetic batch or checkpoint changed. Refresh before continuing."


def enabled():
    return getattr(settings, "AWARD_SYNC_ENABLED", getattr(settings, "AWARD_SYNTHETIC_SLICE", False))


def current_checkpoint(receipt):
    if not enabled():
        return settings.AWARD_CHECKPOINT
    return (m.AwardSyncReceipt.objects.filter(semester=receipt).order_by("-pk")
            .values_list("target", flat=True).first() or settings.AWARD_CHECKPOINT)


def release_events(receipt, facts):
    """Associate immutable import pins and later append-only release links."""
    events = {row["attempt_revision"]: row["release_event"] for row in facts if row["release_event"]}
    if not enabled():
        return events
    needed = [row["result_revision"] for row in facts if row["result_revision"] and not row["release_event"]]
    events.update(m.AwardGradeUpdate.objects.filter(sync__semester=receipt, event__revision_id__in=needed)
                  .values_list("event__revision__attempt_revision_id", "event_id"))
    return events


def _scope(user, institution_id):
    if not enabled():
        raise Http404
    _semester_guard()
    institution, member = resolve_scope(user, institution_id)
    if institution.code != INSTITUTION:
        raise Http404
    require_admin(member)
    return get_object_or_404(m.AwardSemesterReceipt, source__institution=institution, source__namespace=SOURCE, digest=DIGEST)


def _visible(receipt, row, cutoff):
    return (max(row["observed_at"], row["available_at"], receipt.enrollment_dates[row["enrollment"]]) <= cutoff)


def _batch(receipt, current, target):
    lower, upper = receipt.checkpoints[current], receipt.checkpoints[target]
    visible = [row for row in receipt.observations if _visible(receipt, row, upper)]
    observations = sum(not _visible(receipt, row, lower) for row in visible)
    candidates = [row for row in visible if row["released_at"] and lower < row["released_at"] <= upper]
    return observations, candidates


def _summary(sync):
    return {"source": SOURCE, "from": sync.previous, "checkpoint": sync.target,
            "academic_cutoff": sync.academic_cutoff, "observations": sync.observations,
            "released": sync.released, "notifications": sync.awardgradeupdate_set.count(), "synchronized_at": sync.created_at,
            "fixture_digest": sync.semester.digest}


def audit_projection(receipt, checkpoint):
    if not enabled():
        return None
    sync = m.AwardSyncReceipt.objects.filter(semester=receipt, target=checkpoint).first()
    return _summary(sync) if sync else None


def _publication_readiness(receipt, unreleased):
    if not unreleased:
        return "current"

    fixture = load_semester(FIXTURE)
    _verify_pins(receipt, fixture)
    assessment_offerings = {row["id"]: row["offering"] for row in fixture["assessments"]}
    required = {assessment_offerings[row["assessment"]] for row in unreleased}
    teachers = {row["id"]: row["teacher"] for row in fixture["offerings"] if row["id"] in required}

    availability = "current"
    now = timezone.now()
    for source_offering, source_teacher in sorted(teachers.items()):
        offering_id = m.ExternalOfferingIdentity.objects.filter(
            record__source=receipt.source, record__entity_type="course_offering",
            record__external_id=source_offering,
        ).values_list("target_id", flat=True).first()
        teacher_id = m.ExternalMembershipIdentity.objects.filter(
            record__source=receipt.source, record__entity_type="membership",
            record__external_id=source_teacher,
        ).values_list("target_id", flat=True).first()
        assigned = m.TeacherAssignment.objects.filter(
            course_offering_id=offering_id, course_offering__status="open",
            course_offering__academic_term__institution=receipt.source.institution,
            course_offering__academic_term__status="open", status="active",
            membership_id=teacher_id, membership__institution=receipt.source.institution,
            membership__institutional_role="teacher", membership__status="active", membership__user__is_active=True,
        ).exists()
        if not assigned:
            return "unavailable"
        grant = m.AcademicPublicationGrant.objects.filter(membership_id=teacher_id, offering_id=offering_id).first()
        if grant is None or grant.revoked_at is not None or grant.starts_at > now:
            return "unavailable"
        if grant.expires_at <= now:
            availability = "expired"
    return availability

def preview(user, institution_id):
    receipt = _scope(user, institution_id)
    current = current_checkpoint(receipt)
    target = NEXT.get(current)
    batch = None
    if target:
        observations, candidates = _batch(receipt, current, target)
        existing = release_events(receipt, candidates)
        unreleased = [row for row in candidates if row["attempt_revision"] not in existing]
        batch = {"checkpoint": target, "academic_cutoff": receipt.checkpoints[target],
                 "observations": observations, "releases": len(unreleased),
                 "publication_authorization": _publication_readiness(receipt, unreleased)}
    return {"source": SOURCE, "checkpoint": current, "next": batch, "last_sync": audit_projection(receipt, current)}


def _verify_pins(receipt, fixture):
    facts = {row["id"]: row for row in fixture["observations"]}
    pins = {row["id"]: row for row in receipt.observations}
    if (digest(fixture) != DIGEST or fixture["source"] != SOURCE or receipt.checkpoints != fixture["checkpoints"]
            or receipt.enrollment_dates != {row["id"]: row["enrolled_at"] for row in fixture["enrollments"]}
            or len(receipt.observations) != len(facts) or pins.keys() != facts.keys()
            or len({p["attempt_revision"] for p in pins.values()}) != len(facts)):
        raise SyncConflict
    for key, source in facts.items():
        pin = pins[key]
        fields = ("assessment", "enrollment", "observed_at", "available_at", "released_at", "state", "coverage", "questions")
        if any(pin[field] != source[field] for field in fields):
            raise SyncConflict
    return facts


def _revalidate(receipt, row, source, definition):
    revision = m.AssessmentResultRevision.objects.select_related(
        "attempt_revision__attempt__participation__enrollment__membership",
        "definition_revision__definition", "result",
    ).get(pk=row["result_revision"])
    attempt = revision.attempt_revision
    enrollment = attempt.attempt.participation.enrollment
    offering = enrollment.course_offering_id
    external_offering = m.ExternalOfferingIdentity.objects.filter(
        target_id=offering, record__source=receipt.source, record__entity_type="course_offering",
        record__external_id=definition["offering"],
    ).exists()
    student_key = row["enrollment"].split("-student-")[-1]
    external_member = m.ExternalMembershipIdentity.objects.filter(
        target_id=enrollment.membership_id, record__source=receipt.source, record__entity_type="membership",
        record__external_id=f"award-sem-student-{student_key}",
    ).exists()
    if (not external_offering or not external_member or revision.result.institution_id != receipt.source.institution_id
            or revision.result.participation_id != attempt.attempt.participation_id
            or revision.definition_revision_id != attempt.attempt.definition_revision_id
            or attempt.pk != row["attempt_revision"] or attempt.attempt.current_revision_id != attempt.pk
            or revision.result.current_revision_id != revision.pk or revision.definition_revision.title != definition["title"]
            or revision.maximum_score != definition["maximum"] or revision.raw_score != source["score"]
            or revision.graded_at != instant(source["graded_at"])
            or attempt.submitted_at != instant(source["submitted_at"])):
        raise SyncConflict
    return revision, enrollment


def record_sync_audit(user, receipt, sync):
    m.AuditEvent.objects.create(institution_id=receipt.source.institution_id, actor=user,
                                action="award.semester.synchronized", object_type="awardsyncreceipt",
                                object_id=str(sync.pk), metadata={"source_id": receipt.source_id})


@transaction.atomic
def synchronize(user, institution_id, current, target):
    receipt = _scope(user, institution_id)
    if NEXT.get(current) != target or target not in receipt.checkpoints:
        raise SyncConflict
    # Every sync locks the same import receipt first. Canonical publication then
    # applies its existing institution, user, grant and result lock order.
    receipt = m.AwardSemesterReceipt.objects.select_for_update().get(pk=receipt.pk)
    if not share_row(m.Institution, institution_id) or not share_row(m.User, user.pk):
        raise Http404
    _scope(user, institution_id)
    prior = m.AwardSyncReceipt.objects.filter(semester=receipt, previous=current, target=target).first()
    if prior:
        return _summary(prior)
    if current_checkpoint(receipt) != current:
        raise SyncConflict
    fixture = load_semester(FIXTURE)
    fact_map = _verify_pins(receipt, fixture)
    definitions = {row["id"]: row for row in fixture["assessments"]}
    teachers = {row["id"]: row["teacher"] for row in fixture["offerings"]}
    observations, candidates = _batch(receipt, current, target)
    existing = release_events(receipt, candidates)
    cutoff = instant(receipt.checkpoints[target])
    released = []
    visible_updates = []
    for row in sorted(candidates, key=lambda pin: pin["result_revision"] or 0):
        source = fact_map[row["id"]]
        definition = definitions[row["assessment"]]
        if source["score"] is None or not source["graded_at"] or not source["submitted_at"]:
            raise SyncConflict
        revision, enrollment = _revalidate(receipt, row, source, definition)
        old_event = existing.get(row["attempt_revision"])
        if old_event:
            # Serialize with canonical release and withdrawal operations on this result.
            head, _ = academic_publication._grade(enrollment, revision.pk)
            if head.current_revision_id != revision.pk:
                raise SyncConflict
            if not m.GradePublicationEvent.objects.filter(pk=old_event, revision=revision, action="release").exists():
                raise SyncConflict
            effective = academic_publication.released_grades(institution_id, enrollment.course_offering_id,
                enrollment.pk, timezone.now()).filter(pk=old_event).first()
            if effective is None:
                raise SyncConflict
            visible_updates.append(effective)
            continue
        teacher = m.ExternalMembershipIdentity.objects.select_related("target__user").get(
            record__source=receipt.source, record__entity_type="membership", record__external_id=teachers[definition["offering"]],
        ).target.user
        event = academic_publication._publish_award_grade(
            actor=teacher, institution_id=institution_id, offering_id=enrollment.course_offering_id,
            enrollment_id=enrollment.pk, revision_id=revision.pk, academic_cutoff=cutoff,
            request_id=uuid5(NAMESPACE_URL, f"{SOURCE}:{receipt.digest}:{row['id']}:sync-release"),
        )
        released.append(event)
    sync = m.AwardSyncReceipt.objects.create(
        semester=receipt, actor=user, previous=current, target=target, academic_cutoff=cutoff,
        observations=observations, released=len(released),
    )
    for event in [*visible_updates, *released]:
        m.AwardGradeUpdate.objects.create(sync=sync, event=event)
    record_sync_audit(user, receipt, sync)
    return _summary(sync)


def _updates(user, institution_id, offering):
    if not enabled():
        raise Http404
    institution, member = resolve_scope(user, institution_id)
    if institution.code != INSTITUTION or member.institutional_role != m.InstitutionMembership.Role.STUDENT:
        raise Http404
    from ..institutional_access import visible_enrollments
    enrollments = visible_enrollments(institution, member)
    if offering is not None:
        enrollments = enrollments.filter(course_offering_id=offering)
    latest = m.GradePublicationEvent.objects.filter(result_id=OuterRef("event__result_id")).order_by("-sequence")
    return m.AwardGradeUpdate.objects.filter(
        sync__semester__source__institution=institution,
        event__result__participation__enrollment__in=enrollments,
        event__action="release", event__created_at__lte=timezone.now(),
    ).filter(event__pk=Subquery(latest.values("pk")[:1]))


def notifications(user, institution_id, offering=None):
    items = _updates(user, institution_id, offering)
    return {"unread": items.filter(read_at__isnull=True).count(),
            "items": [{"id": item.pk, "course": item.event.result.participation.enrollment.course_offering.title,
                       "assessment": item.event.revision.definition_revision.title, "read": item.read_at is not None,
                       "time": item.sync.created_at}
                      for item in items.select_related("sync", "event__revision__definition_revision",
                          "event__result__participation__enrollment__course_offering").order_by("-pk")[:100]]}


@transaction.atomic
def read_notification(user, institution_id, item_id):

    items = _updates(user, institution_id, None)
    if not items.filter(pk=item_id).exists():
        raise Http404
    # No writes to the release or its immutable association.
    m.AwardGradeUpdate.objects.filter(pk=item_id, read_at__isnull=True).update(read_at=timezone.now())
