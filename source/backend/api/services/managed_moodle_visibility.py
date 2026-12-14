"""Fail-closed interpretation of exact learner visibility proofs."""
from datetime import datetime
from decimal import Decimal
import re

from .moodle import MoodleUnavailable


def exact_numeric(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,8})?", value):
        raise MoodleUnavailable("Invalid Moodle visibility mark.")
    return Decimal(value)


def matches_grade(proof, grade, *, observed_at, now, maximum_age):
    """Compare a validated V3 row with the independent grade observation."""
    if (proof["visibility"] != "visible" or proof["grade_state"] != "visible"
            or proof["learner_visible"] is not True or proof["grading_scope"] != "individual"
            or proof["type"] != "assign" or grade["state"] != "visible"
            or not proof["grade_row_id"] or not proof["grade_modified_at"] or not grade["grade_modified_at"]
            or grade["score"] is None or grade["maximum"] is None):
        return False
    modified = datetime.fromisoformat(proof["grade_modified_at"])
    return (
        modified <= observed_at <= now
        and now - observed_at <= maximum_age
        and proof["type"] == grade["type"]
        and str(proof["activity_id"]) == grade["activity_id"]
        and str(proof["grade_item_id"]) == grade["source_id"]
        and modified == datetime.fromisoformat(grade["grade_modified_at"])
        and exact_numeric(proof["proof_score"]) == exact_numeric(str(grade["score"]))
        and exact_numeric(proof["proof_maximum"]) == exact_numeric(str(grade["maximum"]))
    )
