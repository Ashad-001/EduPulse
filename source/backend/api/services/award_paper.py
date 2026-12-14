"""Award-only teacher attestation, canonical recording and separate release."""
import hashlib
import json
import re
from uuid import NAMESPACE_URL, uuid5

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException

from .. import models as m
from ..assessment_metadata import _decimal
from ..award_contract import instant
from ..institutional_access import resolve_scope
from . import academic_publication, award_local_paper, award_paper_csv as csv
from .award_semester_import import INSTITUTION, _semester_guard
from .award_sync import SOURCE, current_checkpoint
from .local_assessment_evidence import record_initial_observation
from .ownership import ownership_state, require_local_ownership

RESOURCES = ("assessment_attempts", "assessment_results")
TEMPLATE_SALT = "award-paper-template-v1"
CONFIRM_SALT = "award-paper-confirm-v1"
STATES = {"marked": "submitted", "not_submitted": "missing", "excused": "excused"}


class PaperConflict(APIException):
    status_code = 409
    default_detail = "The paper assessment, roster or existing evidence changed. Download a new template."


def enabled():
    return getattr(settings, "AWARD_PAPER_ENABLED", False)


def _scope(user, institution_id, offering_id, revision_id, checkpoint=None, *, lock=False):
    if not enabled():
        raise Http404
    _semester_guard()
    institution, teacher = resolve_scope(user, institution_id)
    if institution.code != INSTITUTION or teacher.institutional_role != "teacher":
        raise Http404
    semester = get_object_or_404(m.AwardSemesterReceipt, source__institution=institution,
                                 source__namespace=SOURCE, source__status="active")
    if lock:
        # Same first lock as Award sync. The institution lock also serializes roster changes.
        semester = m.AwardSemesterReceipt.objects.select_for_update().get(pk=semester.pk)
        institution = m.Institution.objects.select_for_update().get(pk=institution.pk)
        if not m.User.objects.select_for_update().filter(pk=user.pk, is_active=True).exists():
            raise Http404
        institution, teacher = resolve_scope(user, institution.pk)
    active = current_checkpoint(semester)
    if checkpoint is not None and checkpoint != active:
        raise Http404
    profiles = m.AwardPaperAssessment.objects.select_related(
        "revision__definition__course_offering", "assignment",
    )
    profile = get_object_or_404(profiles, revision_id=revision_id, assignment__membership=teacher,
        assignment__status="active", assignment__course_offering_id=offering_id,
        revision__definition__institution=institution, revision__definition__course_offering_id=offering_id,
        revision__definition__course_offering__status="open",
        revision__definition__course_offering__academic_term__institution=institution,
        revision__definition__course_offering__academic_term__status="open", revision__availability="available")
    if lock:
        m.AssessmentDefinition.objects.select_for_update().get(pk=profile.revision.definition_id)
        profile.revision.definition.refresh_from_db(fields=["current_revision"])
    if (profile.revision.definition.current_revision_id != profile.revision_id
            or profile.revision.due_at > instant(semester.checkpoints[active])
            or profile.revision.due_at > timezone.now()):
        raise Http404
    external = m.ExternalOfferingIdentity.objects.filter(target_id=offering_id,
        record__source=semester.source, record__entity_type="course_offering").select_related("record").first()
    source = external.record.external_id if external else award_local_paper.load_roster(institution, profile)
    return institution, teacher, semester, profile, active, source


def _roster(institution, semester, profile, active, offering_key):
    enrollments = award_local_paper.active_roster(institution, profile.assignment.course_offering_id)
    local = not isinstance(offering_key, str)
    aliases = {}
    cutoff = instant(semester.checkpoints[active])
    if local:
        dates = award_local_paper.matching_dates(offering_key, enrollments)
        if dates is None:
            raise PaperConflict("Active enrolments changed after the local roster was attested.")
        cutoff = min(cutoff, profile.revision.due_at)
    else:
        for member, alias in m.ExternalMembershipIdentity.objects.filter(
            target_id__in=enrollments.values("membership_id"), record__source=semester.source,
            record__entity_type="membership",
        ).values_list("target_id", "record__external_id"):
            if member in aliases:
                raise PaperConflict("The paper roster has ambiguous source identities.")
            aliases[member] = alias
    roster = {}
    for enrollment in enrollments:
        member = enrollment.membership
        if local:
            starts = dates[str(enrollment.pk)]
            identifier = offering_key.effective_dates[str(enrollment.pk)]["identifier"]
        else:
            alias = re.fullmatch(r"award-sem-student-([0-9]+)", aliases.get(member.pk, ""))
            if not alias:
                raise PaperConflict("An active enrolment lacks verified Award roster history.")
            suffix = alias[1]
            starts = semester.enrollment_dates.get(f"{offering_key}-student-{suffix}")
            identifier = member.student_identifier or f"CEDAR-{suffix}"
        if not starts:
            raise PaperConflict("An active enrolment lacks verified Award roster history.")
        if instant(starts) > cutoff:
            continue
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", identifier) or identifier in roster:
            raise PaperConflict("The roster needs distinct, supported institutional identifiers.")
        roster[identifier] = (enrollment, member.user.get_full_name() or identifier)
    if not roster or len(roster) > csv.MAX_ROWS:
        raise PaperConflict("The verified roster is empty or exceeds 250 eligible learners.")
    return roster


def _pin(teacher, semester, profile, active, roster, source):
    roster_pin = [[identifier, enrollment.pk, enrollment.membership_id, name]
                  for identifier, (enrollment, name) in roster.items()]
    return {
        "teacher": teacher.pk, "semester": semester.pk, "profile": profile.pk,
        "assessment": str(profile.revision_id), "definition_hash": profile.revision.content_hash,
        "checkpoint": active, "cutoff": semester.checkpoints[active], "step": csv.number(profile.mark_step),
        "roster": hashlib.sha256(json.dumps(roster_pin, ensure_ascii=True).encode("ascii")).hexdigest(),
        **({"local_roster": source.pk, "local_source": source.source_id} if not isinstance(source, str) else {}),
    }


def _checked_token(token, salt, max_age):
    try:
        return signing.loads(token, salt=salt, max_age=max_age)
    except signing.BadSignature:
        raise PaperConflict("The signed template or confirmation is invalid or expired.") from None


def _conflicts(profile, roster):
    existing = set(m.AssessmentParticipation.objects.filter(
        definition_id=profile.revision.definition_id,
        enrollment_id__in=[entry.pk for entry, _ in roster.values()],
    ).values_list("enrollment_id", flat=True))
    return {identifier for identifier, (entry, _) in roster.items() if entry.pk in existing}


def _publication_authority(teacher, offering):
    grant = m.AcademicPublicationGrant.objects.filter(membership=teacher, offering_id=offering).first()
    if not grant or grant.revoked_at or grant.starts_at > timezone.now():
        return "unavailable"
    return "expired" if grant.expires_at <= timezone.now() else "current"


def _effective_events(institution_id, offering_id, enrollments):
    events = academic_publication.released_grades_for_enrollments(institution_id, offering_id, enrollments, timezone.now())
    return {event.revision_id: event for event in events}


def _summary(context, roster, *, batch=None):
    institution, teacher, _, profile, active, _ = context
    revision = profile.revision
    batch = batch or m.AwardPaperReceipt.objects.filter(profile=profile).first()
    owned = all(ownership_state(institution, resource) == "local" for resource in RESOURCES)
    conflicts = _conflicts(profile, roster)
    items = {}
    if batch:
        for item in batch.items.select_related("attempt__attempt__participation", "result__result"):
            items[item.attempt.attempt.participation.enrollment_id] = item
    events = _effective_events(institution.pk, profile.assignment.course_offering_id,
                               [entry.pk for entry, _ in roster.values()]) if items else {}
    history = set(m.GradePublicationEvent.objects.filter(
        result_id__in=[item.result.result_id for item in items.values() if item.result_id],
    ).values_list("result_id", flat=True))
    rows = []
    for identifier, (enrollment, name) in roster.items():
        item = items.get(enrollment.pk)
        result = item.result if item else None
        state = "protected" if identifier in conflicts else "pending"
        if item:
            if result:
                if result.pk in events:
                    state = "released"
                elif result.result_id not in history and result.result.current_revision_id == result.pk:
                    state = "awaiting_publication"
            else:
                state = "excused" if item.attempt.participation_state == "excused" else "not_submitted"
        rows.append({"identifier": identifier, "name": name, "state": state,
                     "score": csv.number(result.raw_score) if result else None, "revision": result.pk if result else None})
    return {"title": revision.title, "course": revision.definition.course_offering.title,
            "maximum": csv.number(revision.maximum_score), "assessment_date": revision.due_at,
            "mark_step": csv.number(profile.mark_step), "checkpoint": active, "fictional": True,
            "batch": batch.pk if batch else None, "imported_at": batch.created_at if batch else None,
            "eligible": len(roster), "roster": rows, "questions": "unavailable",
            "can_import": owned and not batch and not conflicts,
            "import_status": "recorded" if batch else "ownership_unavailable" if not owned else "protected" if conflicts else "ready",
            "publication_authority": _publication_authority(teacher, profile.assignment.course_offering_id)}


def _context(user, institution_id, offering_id, revision_id, checkpoint, *, lock=False):
    context = _scope(user, institution_id, offering_id, revision_id, checkpoint, lock=lock)
    institution, teacher, semester, profile, active, offering_key = context
    roster = _roster(institution, semester, profile, active, offering_key)
    return context, roster, _pin(teacher, semester, profile, active, roster, offering_key)


def inspect(user, institution, offering, revision, checkpoint):
    context, roster, _ = _context(user, institution, offering, revision, checkpoint)
    return _summary(context, roster)


def template(user, institution, offering, revision, checkpoint):
    context, roster, pin = _context(user, institution, offering, revision, checkpoint)
    if not _summary(context, roster)["can_import"]:
        raise PaperConflict("This assessment is unavailable for new marks.")
    return csv.export(roster, signing.dumps(pin, salt=TEMPLATE_SALT))


def _validate(context, roster, pin, contents):
    profile = context[3]
    token, rows = csv.parse(contents)
    if _checked_token(token, TEMPLATE_SALT, 86400) != pin:
        raise PaperConflict()
    return csv.validate(rows, roster, profile.revision.maximum_score, profile.mark_step, _conflicts(profile, roster))


def preview(user, institution, offering, revision, checkpoint, contents):
    digest = csv.digest(contents)
    context, roster, pin = _context(user, institution, offering, revision, checkpoint)
    data = _validate(context, roster, pin, contents)
    ready = not data["invalid"] and not data["missing"] and _summary(context, roster)["can_import"]
    return {**data, "maximum": csv.number(context[3].revision.maximum_score),
            "confirmation": signing.dumps({"pin": pin, "sha256": digest}, salt=CONFIRM_SALT) if ready else None}


@transaction.atomic
def confirm(user, institution, offering, revision, checkpoint, contents, confirmation):
    digest = csv.digest(contents)
    context, roster, pin = _context(user, institution, offering, revision, checkpoint, lock=True)
    institution, teacher, semester, profile, active, _ = context
    signed = _checked_token(confirmation, CONFIRM_SALT, None)
    prior = m.AwardPaperReceipt.objects.filter(profile=profile).first()
    if prior:
        original = signed.get("pin", {}) if isinstance(signed, dict) else {}
        if (signed.get("sha256") == digest == prior.digest and original.get("roster") == prior.roster_digest
                and original.get("teacher") == teacher.pk == prior.teacher_id
                and original.get("profile") == profile.pk and original.get("checkpoint") == prior.checkpoint
                and original.get("local_roster") == pin.get("local_roster")
                and (pin.get("local_roster") is None or original.get("roster") == pin["roster"])):
            return _summary(context, roster, batch=prior)
        raise PaperConflict("The paper assessment already has an immutable import.")
    if _checked_token(confirmation, CONFIRM_SALT, 900) != {"pin": pin, "sha256": digest}:
        raise PaperConflict()
    for resource in RESOURCES:
        require_local_ownership(institution, resource)
    data = _validate(context, roster, pin, contents)
    if data["invalid"] or data["missing"]:
        raise PaperConflict()
    batch = m.AwardPaperReceipt.objects.create(profile=profile, teacher=teacher, semester=semester, checkpoint=active,
        contract=csv.CONTRACT, digest=digest, roster_digest=pin["roster"], row_count=data["valid"])
    for row in data["rows"]:
        score = _decimal(row["score"])
        attempt, result = record_initial_observation(
            institution=institution, enrollment=roster[row["identifier"]][0], definition=profile.revision, author=user,
            submission=STATES[row["status"]], submitted_at=None,
            graded_at=timezone.now() if score is not None else None, score=score,
        )
        m.AwardPaperItem.objects.create(receipt=batch, attempt=attempt, result=result)
    m.AuditEvent.objects.create(institution=institution, actor=user, action="paper_marks.confirmed",
                                object_type="award_paper_receipt", object_id=str(batch.pk))
    return _summary(context, roster, batch=batch)


@transaction.atomic
def release(user, institution, offering, revision, checkpoint, result_revision):
    context = _scope(user, institution, offering, revision, checkpoint, lock=True)
    institution, teacher, semester, profile, active, offering_key = context
    roster = _roster(institution, semester, profile, active, offering_key)
    item = get_object_or_404(m.AwardPaperItem.objects.select_related("result__result__participation"),
        receipt__profile=profile, receipt__semester=semester, result_id=result_revision)
    enrollment_id = item.result.result.participation.enrollment_id
    if not any(entry.pk == enrollment_id for entry, _ in roster.values()):
        raise Http404
    request_id = uuid5(NAMESPACE_URL, f"{csv.CONTRACT}:{item.receipt_id}:{result_revision}:{teacher.pk}")
    current = m.GradePublicationEvent.objects.filter(result_id=item.result.result_id).order_by("-sequence").first()
    if current and (current.request_id != request_id or current.action != "release"):
        raise PaperConflict("Publication history changed. A separate correction or withdrawal workflow is required.")
    event = academic_publication.publish_grade(actor=user, institution_id=institution.pk, offering_id=offering,
        enrollment_id=enrollment_id, revision_id=result_revision, action="release", expected_event_id=None,
        request_id=request_id,
        reason="Assigned teacher explicitly released their confirmed fictional paper mark.")
    return {"event": event.pk, "published_at": event.created_at, "workspace": _summary(context, roster)}
