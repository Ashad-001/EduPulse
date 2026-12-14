"""Small typed metadata contract; never accepts arbitrary academic fields."""
from datetime import date
import hashlib
import json
from django.core.exceptions import ValidationError

RESOURCES = {"academic_term": "academic_terms", "course_offering": "course_offerings"}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf8")).hexdigest()


def bounded_text(value, limit, *, empty=False):
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()) or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValidationError("Invalid bounded text.")
    try: value.encode("utf8")
    except UnicodeError: raise ValidationError("Invalid Unicode text.") from None
    return value


def normalized_fields(entity_type, fields):
    if not isinstance(entity_type, str): raise ValidationError("Unsupported entity type.")
    expected = {"academic_term": {"name", "start_date", "end_date"}, "course_offering": {"title"}}.get(entity_type)
    if expected is None or not isinstance(fields, dict) or set(fields) != expected:
        raise ValidationError("Unsupported entity or fields; use the exact metadata allowlist.")
    result = dict(fields)
    if entity_type == "academic_term":
        bounded_text(result["name"], 200)
        try:
            dates = [date.fromisoformat(result[key]) for key in ("start_date", "end_date")]
            if any(result[key] != value.isoformat() for key, value in zip(("start_date", "end_date"), dates)) or dates[0] > dates[1]:
                raise ValueError
        except (TypeError, ValueError): raise ValidationError("Invalid ISO date range.") from None
    else:
        bounded_text(result["title"], 200)
    return result
