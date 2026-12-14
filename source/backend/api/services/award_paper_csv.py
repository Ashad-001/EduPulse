"""Versioned paper-mark transfer format. Names are display-only."""
import csv
import hashlib
import io
import re
from collections import Counter
from decimal import Decimal

from django.core.exceptions import ValidationError

CONTRACT = "edupulse_paper_marks_v1"
COLUMNS = ["institutional_id", "student_name", "mark", "status"]
MAX_BYTES = 131072
MAX_ROWS = 250


def digest(contents):
    try:
        raw = contents.encode("utf-8")
    except UnicodeError:
        raise ValidationError("Save the CSV as UTF-8.") from None
    if len(raw) > MAX_BYTES:
        raise ValidationError("Choose a CSV no larger than 128 KiB.")
    return hashlib.sha256(raw).hexdigest()


def number(value):
    if value is None:
        return None
    return "0" if value == 0 else format(value.normalize(), "f")


def safe_cell(value):
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")) else value


def export(roster, token):
    file = io.StringIO(newline="")
    writer = csv.writer(file)
    writer.writerow([CONTRACT, token])
    writer.writerow(COLUMNS)
    for identifier, (_, name) in roster.items():
        writer.writerow([safe_cell(identifier), safe_cell(name), "", "marked"])
    return file.getvalue()


def parse(contents):
    try:
        reader = csv.reader(io.StringIO(contents.removeprefix("\ufeff"), newline=""), strict=True)
        header = next(reader, [])
        if len(header) != 2 or header[0] != CONTRACT or next(reader, []) != COLUMNS:
            raise ValidationError("Use the downloaded template with its metadata row and column headings.")
        rows = []
        while True:
            line = reader.line_num + 1
            raw = next(reader, None)
            if raw is None:
                break
            if len(rows) >= MAX_ROWS:
                raise ValidationError("The CSV exceeds the supported roster limit.")
            rows.append((line, raw))
        return header[1], rows
    except csv.Error:
        raise ValidationError("Malformed CSV quoting. Check the listed template format.") from None


def validate(rows, roster, maximum, step, conflicts):
    identifiers = Counter(row[0].strip() for _, row in rows if row)
    results = []
    for line, raw in rows:
        errors = []
        identifier = raw[0].strip() if raw else ""
        name = roster[identifier][1] if identifier in roster else None
        mark, state = None, None
        if len(raw) != 4:
            errors.append("Use exactly four fields on this row.")
        else:
            _, _, value, state = [cell.strip() for cell in raw]
            if identifier not in roster:
                errors.append("Unknown student ID for this assessment roster.")
            if identifiers[identifier] > 1:
                errors.append("Duplicate student ID.")
            if identifier in conflicts:
                errors.append("Existing evidence requires a separate correction workflow.")
            if state == "marked":
                if not value:
                    errors.append("A marked paper requires a mark. Enter 0 only for an actual zero.")
                elif not re.fullmatch(r"-?[0-9]{1,16}(?:\.[0-9]{1,8})?", value):
                    errors.append("Enter a finite decimal mark using a decimal point.")
                else:
                    mark = Decimal(value)
                    if not 0 <= mark <= maximum:
                        errors.append("Mark must be between zero and the assessment maximum.")
                    elif step and mark % step:
                        errors.append(f"Use increments of {number(step)}.")
            elif state in ("excused", "not_submitted"):
                if value:
                    errors.append("Leave the mark blank for an explicit exception.")
            else:
                errors.append("Use marked, excused or not_submitted.")
        results.append({"line": line, "identifier": identifier, "name": name,
                        "score": number(mark), "status": state, "errors": errors})
    missing = [key for key in roster if key not in identifiers]
    results.extend({"line": None, "identifier": key, "name": roster[key][1], "score": None,
                    "status": None, "errors": ["Expected learner is missing from the CSV."]}
                   for key in missing)
    invalid = sum(bool(row["errors"]) and row["line"] is not None for row in results)
    return {"rows": results, "expected": len(roster), "valid": len(rows)-invalid,
            "invalid": invalid, "missing": len(missing)}
