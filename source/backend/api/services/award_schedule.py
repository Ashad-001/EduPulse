"""Student-owned schedule and reminder projection for the active academic clock."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .. import models as m
from ..award_contract import instant
from ..institutional_access import visible_enrollments
from .award_narrative import digest
from .award_schedule_import import ZONE, dates
from .award_semester_import import _semester_guard
from .award_support import _scope
from .award_sync import current_checkpoint

WEEK = timedelta(days=7)
ZONE_INFO = ZoneInfo(ZONE)
DEFAULTS = {"assessment": True, "examination": True, "class": True}
WINDOWS = {"assessment": timedelta(days=4), "examination": timedelta(days=3), "class": timedelta(hours=12)}
EXAMS = {"midterm", "final_exam", "exam"}


def _sunday(day):
    return day - timedelta(days=(day.weekday() + 1) % 7)


def _context(user, institution_id, *, lock=False):
    if not getattr(settings, "AWARD_SCHEDULE_ENABLED", False):
        raise Http404
    from ..student_workspace import v3_student_enabled
    if v3_student_enabled(institution_id):
        from .v3_student import scope
        from .integrations import share_row
        institution, learner = scope(user, institution_id)
        if lock:
            if not share_row(m.Institution, institution.pk):
                raise Http404
            m.InstitutionMembership.objects.select_for_update().get(pk=learner.pk)
            institution, learner = scope(user, institution_id)
        return institution, learner, None
    _semester_guard()
    institution, learner = _scope(user, institution_id, "student")
    semester = get_object_or_404(m.AwardSemesterReceipt, source__institution=institution)
    if lock:
        semester = m.AwardSemesterReceipt.objects.select_for_update().get(pk=semester.pk)
        m.InstitutionMembership.objects.select_for_update().get(pk=learner.pk)
        institution, learner = _scope(user, institution_id, "student")
    return institution, learner, semester


def _enrolments(institution, learner, semester, clock, *, lock=False):
    identity = m.ExternalMembershipIdentity.objects.filter(record__source=semester.source, target=learner,
        record__entity_type="membership").values_list("record__external_id", flat=True).first()
    if not identity or not identity.startswith("award-sem-student-"):
        raise Http404
    enrollments = visible_enrollments(institution, learner).select_related("course_offering__academic_term")
    references = dict(m.ExternalOfferingIdentity.objects.filter(
        record__source=semester.source, record__entity_type="course_offering",
        target_id__in=enrollments.values("course_offering_id"),
    ).values_list("target_id", "record__external_id"))
    suffix = identity.removeprefix("award-sem-student-")
    if lock:
        enrollments = enrollments.order_by("pk").select_for_update(of=("self",))
    result = {}
    for enrollment in enrollments:
        when = semester.enrollment_dates.get(f"{references.get(enrollment.course_offering_id)}-student-{suffix}")
        if when and instant(when) <= clock:
            result[enrollment.course_offering_id] = instant(when)
    return result


def _occurrences(schedule, enrolled):
    if not schedule:
        return []
    definitions = schedule.sessions.filter(offering_id__in=enrolled, offering__academic_term=schedule.term)
    rows = []
    for session in definitions.select_related("offering").prefetch_related("exceptions"):
        exceptions = {change.nominal_date: change for change in session.exceptions.all()}
        for nominal in dates(session.effective_from, session.effective_to, session.weekday):
            change = exceptions.get(nominal)
            moved = bool(change and change.status == "rescheduled")
            day = change.replacement_date if moved else nominal
            start = datetime.combine(day, change.starts if moved else session.starts, ZONE_INFO)
            end = datetime.combine(day, change.ends if moved else session.ends, ZONE_INFO)
            if start < enrolled[session.offering_id]:
                continue
            status = change.status if change else "scheduled"
            rows.append({
                "id": f"{session.source_ref}/{nominal.isoformat()}", "date": day.isoformat(),
                "nominal_date": nominal.isoformat(), "status": status, "starts_at": start.isoformat(),
                "ends_at": end.isoformat(), "offering": session.offering_id, "course": session.offering.title,
                "room": change.room if moved else session.room, "kind": session.kind,
            })
    return sorted(rows, key=lambda row: (row["starts_at"], row["id"]))


def _calendar(schedule, occurrences, clock, week):
    if not schedule:
        if week:
            raise ValidationError("The fictional timetable has not been imported.")
        return {"state": "unavailable", "sessions": []}
    earliest, latest = _sunday(schedule.term.start_date), _sunday(schedule.term.end_date)
    current = _sunday(clock.date())
    try:
        selected = date.fromisoformat(week) if week is not None else max(earliest, min(latest, current))
    except (ValueError, TypeError):
        raise ValidationError("Choose a valid Sunday in the academic term.")
    if not earliest <= selected <= latest or selected.weekday() != 6 or (week and week != selected.isoformat()):
        raise ValidationError("Choose a valid Sunday in the academic term.")
    stop = selected + WEEK
    week_start = datetime.combine(selected, datetime.min.time(), ZONE_INFO)
    return {
        "state": "available", "version": schedule.version, "week": selected.isoformat(),
        "week_end": (stop - timedelta(days=1)).isoformat(), "term_start": schedule.term.start_date.isoformat(),
        "term_end": schedule.term.end_date.isoformat(), "current_week": current.isoformat(),
        "previous": (selected - WEEK).isoformat() if selected > earliest else None,
        "next": stop.isoformat() if selected < latest else None,
        "sessions": [row for row in occurrences if row["date"] < stop.isoformat()
                     and datetime.fromisoformat(row["ends_at"]) > week_start],
    }


def _deadlines(institution, enrolled, clock):
    revisions = m.AssessmentDefinitionRevision.objects.filter(definition__institution=institution,
        definition__course_offering_id__in=enrolled, successor__isnull=True,
        publication="published", availability="available", due_precision__in=("instant", "date_only")
    ).select_related("definition__course_offering")
    for revision in revisions:
        offering = revision.definition.course_offering
        moment = revision.due_at.astimezone(ZONE_INFO) if revision.due_at else None
        day = moment.date() if moment else revision.due_date
        if not day or (moment <= clock if moment else day < clock.date()):
            continue
        category = "examination" if revision.category in EXAMS else "assessment"
        yield {
            "fingerprint": digest(["deadline", revision.definition_id, revision.pk, day, moment]),
            "category": category, "course": offering.title, "title": revision.title, "offering": offering.pk,
            "event_date": day.isoformat(), "event_at": moment.isoformat() if moment and category != "examination" else None,
            "timing": "date" if category == "examination" or not moment else "deadline",
        }, moment


def _eligible(item, moment, clock):
    window = WINDOWS[item["category"]]
    if moment:
        return clock < moment <= clock + window
    # Date-only records keep day precision. No start time is assigned.
    return clock.date() <= date.fromisoformat(item["event_date"]) <= (clock + window).date()


def _public(item):
    return {key: value for key, value in item.items() if key != "fingerprint"}


def _projection(institution, learner, semester, *, lock=False):
    if semester is None:
        checkpoint = "current"
        clock = timezone.now().astimezone(ZONE_INFO)
        enrolled = {row.course_offering_id: row for row in visible_enrollments(institution, learner)
                    .select_related("course_offering").filter(enrolled_at__lte=clock)}
        config = getattr(settings, "V3_STUDENT_TIMETABLE", {}).get(institution.pk, {})
        term = m.AcademicTerm.objects.filter(pk=config.get("term"), institution=institution).first()
        schedule = SimpleNamespace(term=term, version=config["version"]) if term else None
        occurrences = []
        for row in config.get("sessions", ()) if schedule else ():
            enrollment = enrolled.get(row["offering"])
            start, end = row["starts_at"], row["ends_at"]
            if (not enrollment or enrollment.course_offering.academic_term_id != term.pk
                    or timezone.is_naive(start) or timezone.is_naive(end) or end <= start
                    or not term.start_date <= start.astimezone(ZONE_INFO).date() <= term.end_date
                    or row["status"] not in ("scheduled", "cancelled", "rescheduled")):
                continue
            occurrences.append({**row, "starts_at": start.astimezone(ZONE_INFO).isoformat(),
                                "ends_at": end.astimezone(ZONE_INFO).isoformat(),
                                "date": start.astimezone(ZONE_INFO).date().isoformat(),
                                "course": enrollment.course_offering.title})
        occurrences.sort(key=lambda row: (row["starts_at"], row["id"]))
    else:
        checkpoint = current_checkpoint(semester)
        clock = instant(semester.checkpoints[checkpoint]).astimezone(ZONE_INFO)
        enrolled = _enrolments(institution, learner, semester, clock, lock=lock)
        schedule = m.AwardScheduleReceipt.objects.filter(semester=semester, term__institution=institution
            ).select_related("term").order_by("-version").first()
        occurrences = _occurrences(schedule, enrolled)
    future = []
    for row in occurrences:
        start = datetime.fromisoformat(row["starts_at"])
        if start <= clock or row["status"] == "cancelled":
            continue
        item = {"fingerprint": digest(["class", row["id"], row["starts_at"], row["ends_at"], row["room"]]),
            "category": "class", "title": row["kind"] or "Scheduled class", "course": row["course"],
            "offering": row["offering"], "event_at": row["starts_at"], "event_date": row["date"],
            "timing": "start", "room": row["room"]}
        future.append((item, start))
    future.extend(_deadlines(institution, enrolled, clock))
    future.sort(key=lambda entry: (entry[0]["event_date"], entry[1] or clock, entry[0]["course"], entry[0]["title"]))
    preferences = _preferences(learner)
    eligible = {item["fingerprint"]: item for item, moment in future
                if preferences[item["category"]] and _eligible(item, moment, clock)}
    return checkpoint, clock, schedule, occurrences, future, eligible


def _preferences(learner):
    saved = m.AwardReminderPreference.objects.filter(learner=learner).first()
    return {"assessment": saved.assessment, "examination": saved.examination, "class": saved.upcoming_class} if saved else DEFAULTS.copy()


def preferences(user, institution_id):
    return _preferences(_context(user, institution_id)[1])


@transaction.atomic
def set_preferences(user, institution_id, values):
    _, learner, _ = _context(user, institution_id, lock=True)
    m.AwardReminderPreference.objects.update_or_create(learner=learner, defaults={
        "assessment": values["assessment"], "examination": values["examination"], "upcoming_class": values["class"],
    })
    return values


def _inbox(learner, eligible):
    delivered = {row.fingerprint: row for row in m.AwardAcademicReminder.objects.filter(
        learner=learner, fingerprint__in=eligible)}
    return [{**_public(item), "id": delivered[key].pk, "read": delivered[key].read_at is not None, "delivered_at": delivered[key].created_at.isoformat()}
            for key, item in eligible.items() if key in delivered]


def workspace(user, institution_id, week=None):
    institution, learner, semester = _context(user, institution_id)
    checkpoint, clock, schedule, occurrences, future, eligible = _projection(institution, learner, semester)
    messages = _inbox(learner, eligible)
    upcoming = {}
    for item, _ in future:
        upcoming.setdefault(item["category"], _public(item))
    return {"checkpoint": checkpoint, "as_of": clock.isoformat(), "academic_date": clock.date().isoformat(),
            "timezone": ZONE, "timetable": _calendar(schedule, occurrences, clock, week), "upcoming": upcoming,
            "reminders": messages, "unread": sum(not row["read"] for row in messages)}


@transaction.atomic
def evaluate_reminders(user, institution_id):
    institution, learner, semester = _context(user, institution_id, lock=True)
    checkpoint, _, _, _, _, eligible = _projection(institution, learner, semester, lock=True)
    recorded = set(m.AwardAcademicReminder.objects.filter(learner=learner, fingerprint__in=eligible)
                   .values_list("fingerprint", flat=True))
    missing = [key for key in eligible if key not in recorded]
    m.AwardAcademicReminder.objects.bulk_create([m.AwardAcademicReminder(
        learner=learner, fingerprint=key, checkpoint=checkpoint) for key in missing])
    return {"created": len(missing), "reminders": _inbox(learner, eligible)}


@transaction.atomic
def mark_read(user, institution_id, item_id):
    institution, learner, semester = _context(user, institution_id, lock=True)
    _, _, _, _, _, eligible = _projection(institution, learner, semester, lock=True)
    row = get_object_or_404(m.AwardAcademicReminder, learner=learner, fingerprint__in=eligible, pk=item_id)
    m.AwardAcademicReminder.objects.filter(pk=row.pk, read_at__isnull=True).update(read_at=timezone.now())
