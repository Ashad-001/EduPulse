"""Validate metadata-only Moodle responses before the academic preview can use them."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import re
from uuid import UUID

from .managed_moodle_transport import ACADEMIC_EVIDENCE
from .moodle import MoodleUnavailable, identifier

ENVELOPE = {"version", "installation_id", "course_id", "context_id", "user_id", "observed_at",
            "coverage", "items", "warnings"}
IDS = {"module_id", "activity_id", "grade_item_id"}
OPTIONAL_IDS = {"grade_row_id", "attempt_id"}
TIMES = {"grade_modified_at", "submitted_at", "due_at", "assessed_at"}
ENUMS = {
    "type": {"assign", "quiz"}, "grade_state": {"visible", "hidden", "ungraded", "unknown"},
    "submission_state": {"submitted", "draft", "reopened", "not_submitted", "excused", "unknown"},
    "deadline_basis": {"activity", "override", "extension", "unknown"},
    "obligation": {"required", "excused", "unknown"}, "coverage": {"complete", "partial"},
    # Version 2 reports activity access and explicit hiding only. Positive grade
    # visibility requires a separately versioned learner-view proof contract.
    "grading_scope": {"individual", "group", "unknown"}, "visibility": {"hidden", "unknown"},
}
ITEMS = IDS | OPTIONAL_IDS | TIMES | set(ENUMS) | {"attempt_number", "learner_visible", "weight"}


def instant(value):
    if type(value) is not int or not 0 < value < 253402300800:
        raise MoodleUnavailable("Moodle returned an invalid metadata timestamp.")
    return datetime.fromtimestamp(value, timezone.utc)


def weight(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,8})?", value) or Decimal(value) > 100:
        raise MoodleUnavailable("Moodle returned an invalid assessment weight.")
    return format(Decimal(value).normalize(), "f")


def read(reader, installation_id, course_id=0, user_id=0, *, version=2):
    if version not in (2, 3):
        raise ValueError("Unsupported Moodle evidence contract version.")
    parameters = {"version": 3} if version == 3 else {}
    data = reader._call(ACADEMIC_EVIDENCE, courseid=int(course_id), userid=int(user_id), **parameters)
    if (not isinstance(data, dict) or set(data) != ENVELOPE or type(data["version"]) is not int or data["version"] != version
            or type(data["course_id"]) is not int or data["course_id"] != int(course_id)
            or type(data["user_id"]) is not int or data["user_id"] != int(user_id)
            or not isinstance(data["coverage"], str) or data["coverage"] not in ENUMS["coverage"]
            or not isinstance(data["items"], list) or len(data["items"]) > 100 or data["warnings"] != []):
        raise MoodleUnavailable("Moodle academic metadata did not match its approved response contract.")
    try:
        pinned = str(UUID(str(installation_id)))
    except (TypeError, ValueError, AttributeError):
        raise MoodleUnavailable("An independently verified Moodle installation identifier is required.") from None
    if data["installation_id"] != pinned:
        raise MoodleUnavailable("Moodle installation identity changed. The connector requires operator reconciliation.")
    observed = instant(data["observed_at"])
    if abs(datetime.now(timezone.utc) - observed) > timedelta(minutes=5):
        raise MoodleUnavailable("Moodle academic metadata observation time is outside the freshness window.")
    if not course_id:
        if data["items"] or data["context_id"] != 0 or data["coverage"] != "partial":
            raise MoodleUnavailable("Moodle returned unexpected installation identity data.")
        return None
    context = identifier(data["context_id"])
    items, modules, grade_items = [], set(), set()
    for row in data["items"]:
        positive = isinstance(row, dict) and version == 3 and row.get("visibility") == "visible"
        fields = ITEMS | {"proof_score", "proof_maximum"} if positive else ITEMS
        enums = {**ENUMS, "visibility": {"visible"}} if positive else ENUMS
        if not isinstance(row, dict) or set(row) != fields or any(
            not isinstance(row[key], str) or row[key] not in choices for key, choices in enums.items()
        ) or type(row["learner_visible"]) is not bool:
            raise MoodleUnavailable("Moodle returned unsupported academic metadata fields.")
        if positive:
            from .managed_moodle_visibility import exact_numeric
            score = exact_numeric(row["proof_score"])
            maximum = exact_numeric(row["proof_maximum"])
            if (row["type"] != "assign" or row["grade_state"] != "visible" or not row["learner_visible"]
                    or row["grading_scope"] != "individual" or row["grade_modified_at"] is None
                    or maximum <= 0 or not 0 <= score <= maximum):
                raise MoodleUnavailable("Moodle returned an inconsistent positive grade proof.")
        parsed = {**row, **{key: identifier(row[key]) for key in IDS}}
        for key in OPTIONAL_IDS:
            parsed[key] = None if row[key] is None else identifier(row[key])
        for key in TIMES:
            stamp = None if row[key] is None else instant(row[key])
            if stamp and key != "due_at" and stamp > observed:
                raise MoodleUnavailable("Moodle academic metadata contains contradictory chronology.")
            parsed[key] = stamp.isoformat() if stamp else None
        if row["attempt_number"] is not None and (type(row["attempt_number"]) is not int
                or row["attempt_number"] < 0 or not parsed["attempt_id"]):
            raise MoodleUnavailable("Moodle returned an invalid attempt identity.")
        if parsed["module_id"] in modules or parsed["grade_item_id"] in grade_items:
            raise MoodleUnavailable("Moodle returned duplicate academic metadata.")
        if row["grade_state"] == "visible" and not parsed["grade_row_id"]:
            raise MoodleUnavailable("Moodle returned a mark without an exact grade row.")
        modules.add(parsed["module_id"])
        grade_items.add(parsed["grade_item_id"])
        parsed["weight"] = None if row["weight"] is None else weight(row["weight"])
        items.append(parsed)
    digest = reader.last_response_digest
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise MoodleUnavailable("Moodle raw metadata response integrity is unavailable.")
    return context, {"coverage": data["coverage"], "items": sorted(items, key=lambda row: row["module_id"])}, {
        "observed_at": observed.isoformat(), "sha256": digest,
    }


def verify_installation(reader, site, installation_id):
    if not installation_id or not site.get("rich"):
        raise MoodleUnavailable("Verify the scoped Moodle service and its expected installation identity.")
    read(reader, installation_id)
