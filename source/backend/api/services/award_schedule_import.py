"""Validate and append a full fictional schedule snapshot for the pinned semester."""
from datetime import date, time, timedelta
import json
from pathlib import Path
import re

from django.db import transaction

from .. import models as m
from ..award_contract import fields, identity, require
from ..award_semester import digest
from .award_semester_import import DIGEST, INSTITUTION, _semester_guard

CONTRACT = "edupulse.award-schedule.v1"
ZONE = "Asia/Bahrain"
SOURCE = "award-synthetic-semester-v1"
OFFERINGS = {f"award-sem-offering-{index}" for index in range(1, 4)}


def load_schedule(path):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "Duplicate schedule fields.")
        return result

    return json.loads(Path(path).read_bytes(), object_pairs_hook=unique)


def _date(raw):
    require(isinstance(raw, str) and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw)), "Invalid schedule date.")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        require(False, "Invalid schedule date.")


def _time(raw):
    require(isinstance(raw, str) and bool(re.fullmatch(r"\d{2}:\d{2}", raw)), "Invalid local schedule time.")
    try:
        return time.fromisoformat(raw)
    except ValueError:
        require(False, "Invalid local schedule time.")


def _labels(value, maximum):
    require(isinstance(value, str) and len(value) <= maximum and value.strip() == value,
            "Invalid session location or type.")
    return value


def dates(first, last, weekday):
    day = first + timedelta(days=(weekday - first.weekday()) % 7)
    while day <= last:
        yield day
        day += timedelta(days=7)


def _sessions(data, term, bindings):
    require(isinstance(data, list) and 0 < len(data) <= 60, "Invalid schedule session list.")
    sessions = {}
    for item in data:
        fields(item, "id offering weekday starts ends room kind from through")
        identity(item["id"])
        require(item["id"] not in sessions, "Duplicate session identity.")
        require(isinstance(item["offering"], str) and item["offering"] in bindings, "Unknown or foreign offering.")
        require(type(item["weekday"]) is int and item["weekday"] in (6, 0, 1, 2, 3),
                "The fictional teaching week runs Sunday through Thursday.")
        first, last = _date(item["from"]), _date(item["through"])
        starts, ends = _time(item["starts"]), _time(item["ends"])
        require(term.start_date <= first <= last <= term.end_date and starts < ends,
                "Invalid term range or disordered class time.")
        require(any(dates(first, last, item["weekday"])), "The recurrence has no dates.")
        sessions[item["id"]] = dict(offering=bindings[item["offering"]], weekday=item["weekday"],
            starts=starts, ends=ends, effective_from=first, effective_to=last,
            room=_labels(item["room"], 120), kind=_labels(item["kind"], 32))
    require({item["offering"].pk for item in sessions.values()} == {item.pk for item in bindings.values()},
            "The snapshot must cover all three fictional offerings.")
    return sessions


def _exceptions(data, sessions, term):
    require(isinstance(data, list) and len(data) <= 300, "Invalid schedule exceptions.")
    exceptions = {}
    for item in data:
        fields(item, "session date status replacement")
        require(isinstance(item["session"], str) and item["session"] in sessions, "Unknown session in exception.")
        session = sessions[item["session"]]
        day = _date(item["date"])
        key = (item["session"], day)
        require(key not in exceptions and session["effective_from"] <= day <= session["effective_to"]
                and day.weekday() == session["weekday"], "Invalid or duplicate occurrence exception.")
        replacement = item["replacement"]
        state = item["status"]
        if state == "cancelled":
            require(replacement is None, "A cancellation has no replacement.")
            exceptions[key] = {"status": state}
            continue
        require(state == "rescheduled", "Unsupported occurrence status.")
        fields(replacement, "date starts ends room")
        moved = _date(replacement["date"])
        starts, ends = _time(replacement["starts"]), _time(replacement["ends"])
        require(term.start_date <= moved <= term.end_date and moved.weekday() in (6, 0, 1, 2, 3)
                and starts < ends, "Invalid replacement date or times.")
        exceptions[key] = dict(status=state, replacement_date=moved, starts=starts,
                               ends=ends, room=_labels(replacement["room"], 120))
    return exceptions


def _validate_no_overlap(sessions, exceptions):
    windows = []
    for ref, session in sessions.items():
        for nominal in dates(session["effective_from"], session["effective_to"], session["weekday"]):
            change = exceptions.get((ref, nominal), {})
            if change.get("status") != "cancelled":
                windows.append((change.get("replacement_date", nominal), change.get("starts", session["starts"]),
                                change.get("ends", session["ends"])))
    ordered = sorted(windows)
    require(all(first[0] != second[0] or first[2] <= second[1] for first, second in zip(ordered, ordered[1:])),
            "Schedule overlaps for the cross-enrolled fictional cohort.")


@transaction.atomic
def import_schedule(semester_id, data):
    _semester_guard()
    fields(data, "contract version institution source term timezone sessions exceptions")
    require(data["contract"] == CONTRACT and type(data["version"]) is int and 1 <= data["version"] <= 10000
            and data["timezone"] == ZONE and data["institution"] == INSTITUTION and data["source"] == SOURCE,
            "Unexpected fictional schedule scope.")
    semester = m.AwardSemesterReceipt.objects.select_for_update().get(pk=semester_id)
    source = semester.source
    require(semester.digest == DIGEST and source.namespace == SOURCE and source.institution.code == INSTITUTION
            and source.institution.status == "active", "The pinned fictional semester is required.")
    require(data["term"] == "award-sem-term", "Unexpected term reference.")
    term_binding = m.ExternalTermIdentity.objects.filter(record__source=source, record__entity_type="academic_term",
        record__external_id=data["term"], target__institution=source.institution).select_related("target").first()
    require(term_binding is not None, "Missing in-scope academic term.")
    term = term_binding.target
    require((term.end_date - term.start_date).days <= 400, "Schedule term exceeds the source contract.")
    active = m.AwardScheduleReceipt.objects.filter(semester=semester).order_by("-version").first()
    same = m.AwardScheduleReceipt.objects.filter(semester=semester, version=data["version"]).first()
    fingerprint = digest(data)
    if same:
        require(same.digest == fingerprint and same.term_id == term.pk, "Schedule version has different content.")
        return same
    require(data["version"] == (active.version + 1 if active else 1), "Schedule versions must be consecutive.")
    bindings = {binding.record.external_id: binding.target for binding in m.ExternalOfferingIdentity.objects.filter(
        record__source=source, record__entity_type="course_offering", record__external_id__in=OFFERINGS,
        target__academic_term=term).select_related("record", "target")}
    require(set(bindings) == OFFERINGS and len({row.pk for row in bindings.values()}) == len(OFFERINGS),
            "Invalid fictional offering bindings.")
    sessions = _sessions(data["sessions"], term, bindings)
    if active:
        prior = dict(m.AwardClassSession.objects.filter(receipt__semester=semester)
                     .values_list("source_ref", "offering_id").distinct())
        require(all(ref not in prior or prior[ref] == item["offering"].pk for ref, item in sessions.items()),
                "A recurring source identity cannot change offering.")
    exceptions = _exceptions(data["exceptions"], sessions, term)
    _validate_no_overlap(sessions, exceptions)
    receipt = m.AwardScheduleReceipt.objects.create(semester=semester, term=term, version=data["version"],
                                                    digest=fingerprint, timezone=ZONE)
    created = {ref: m.AwardClassSession.objects.create(receipt=receipt, source_ref=ref, **item)
               for ref, item in sessions.items()}
    for (ref, day), change in exceptions.items():
        m.AwardClassException.objects.create(session=created[ref], nominal_date=day, **change)
    return receipt
