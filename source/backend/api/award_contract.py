"""Version 1 contract for a bounded fictional academic source slice."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re

from django.core.exceptions import ValidationError

VERSION = "edupulse.synthetic-award.v1"
SOURCE = "award-synthetic-v1"
INSTITUTION = "AWARD-EP002"


def require(ok, message):
    if not ok:
        raise ValidationError(message)


def fields(row, names):
    require(isinstance(row, dict) and set(row) == set(names.split()), "Unexpected source fields.")


def instant(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value),
            "Use an explicit UTC source timestamp.")
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError("Invalid source time.") from exc


def number(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{1,3}(?:\.\d{1,4})?", value),
            "Use a bounded decimal string.")
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise ValidationError("Invalid numeric evidence.") from exc


def text(value, limit=100):
    require(isinstance(value, str) and value.strip() and len(value) <= limit, "Invalid source text.")


def identity(value):
    require(isinstance(value, str) and re.fullmatch(r"award-[a-z0-9-]{1,56}", value),
            "Invalid fictional source identity.")


def fixture():
    """The fixed seed identifies this recipe version and makes replay reproducible."""
    def at(day):
        return f"2026-09-{day:02d}T12:00:00Z"

    def observation(key, learner, assessment, submitted, graded, observed, score, released):
        return dict(id="award-observation-" + key, learner="award-student-" + learner,
                    assessment="award-" + assessment, submission="submitted",
                    submitted_at=at(submitted), graded_at=at(graded), observed_at=at(observed),
                    score=str(score), released_at=at(released) if released else None, coverage="confirmed")

    return dict(
        version=VERSION, source=SOURCE, seed=2002,
        institution=dict(id=INSTITUTION, name="Fictional Award Institute"),
        term=dict(id="award-term", name="Fictional semester", starts="2026-09-01", ends="2026-12-20"),
        offering=dict(id="award-offering", code="SYN101", section="A", title="Foundations Lab"),
        people=[
            dict(id="award-teacher", name="Fictional Teacher", role="teacher"),
            dict(id="award-student-a", name="Fictional Student A", role="student"),
            dict(id="award-student-b", name="Fictional Student B", role="student"),
        ],
        teacher_assignment="award-teacher", enrolments=["award-student-a", "award-student-b"],
        assessments=[
            dict(id="award-quiz", title="Foundations Quiz", category="quiz", due=at(5), maximum="10", weight="40"),
            dict(id="award-task", title="Applied Task", category="assignment", due=at(10), maximum="10", weight="60"),
        ],
        checkpoints=[at(14), at(28)],
        observations=[
            observation("a-quiz", "a", "quiz", 4, 5, 6, 0, 8),
            observation("b-quiz", "b", "quiz", 5, 6, 7, 7, 9),
            observation("b-task", "b", "task", 11, 12, 13, 8, None),
            observation("a-task", "a", "task", 10, 20, 21, 9, 22),
        ],
    )


def validate(data):
    fields(data, "version source seed institution term offering people teacher_assignment enrolments assessments checkpoints observations")
    require(data["version"] == VERSION and data["source"] == SOURCE and type(data["seed"]) is int
            and 0 <= data["seed"] < 2**32, "Unsupported source or seed.")
    ins, term, offering = (data[key] for key in ("institution", "term", "offering"))
    fields(ins, "id name")
    fields(term, "id name starts ends")
    fields(offering, "id code section title")
    require(ins["id"] == INSTITUTION and isinstance(ins["name"], str) and ins["name"].startswith("Fictional "),
            "Only the dedicated fictional institution is accepted.")
    for row, key in ((ins, "name"), (term, "name"), (offering, "title"), (offering, "code"), (offering, "section")):
        text(row[key], 16 if row is offering and key in {"code", "section"} else 100)
    identity(term["id"])
    identity(offering["id"])
    try:
        starts, ends = (date.fromisoformat(term[key]) for key in ("starts", "ends"))
    except (TypeError, ValueError) as exc:
        raise ValidationError("Invalid term dates.") from exc
    require(starts < ends, "Term end must follow start.")
    for label, count in (("people", 3), ("enrolments", 2), ("assessments", 2), ("checkpoints", 2), ("observations", 4)):
        require(isinstance(data[label], list) and len(data[label]) == count, "Unexpected slice cardinality.")
    early, late = map(instant, data["checkpoints"])
    require(starts <= early.date() < late.date() <= ends, "Checkpoints must be ordered within the term.")
    people = {}
    for row in data["people"]:
        fields(row, "id name role")
        identity(row["id"])
        text(row["name"], 100)
        require(row["id"] not in people and row["name"].startswith("Fictional ") and row["role"] in ("teacher", "student"),
                "Duplicate or non-fictional person.")
        people[row["id"]] = row["role"]
    teacher = [pk for pk, role in people.items() if role == "teacher"]
    learners = sorted(pk for pk, role in people.items() if role == "student")
    require(teacher == [data["teacher_assignment"]] and len(learners) == 2, "Invalid teaching assignment.")
    require(all(isinstance(pk, str) for pk in data["enrolments"]) and sorted(data["enrolments"]) == learners,
            "Enrolments must match the two students.")
    definitions = {}
    total_weight = Decimal(0)
    for row in data["assessments"]:
        fields(row, "id title category due maximum weight")
        identity(row["id"])
        text(row["title"])
        due = instant(row["due"])
        maximum, weight = number(row["maximum"]), number(row["weight"])
        require(row["id"] not in definitions and row["category"] in ("quiz", "assignment") and
                starts <= due.date() <= ends and maximum > 0 and weight > 0, "Invalid assessment definition.")
        definitions[row["id"]] = (due, maximum)
        total_weight += weight
    require(total_weight == 100, "Assessment weights must sum to 100 percent.")
    pairs, records = set(), set()
    for row in data["observations"]:
        fields(row, "id learner assessment submission submitted_at graded_at observed_at score released_at coverage")
        for key in ("id", "learner", "assessment"):
            identity(row[key])
        pair = (row["learner"], row["assessment"])
        require(row["id"] not in records and pair not in pairs and pair[0] in learners and pair[1] in definitions,
                "Duplicate or out-of-scope observation identity.")
        records.add(row["id"])
        pairs.add(pair)
        due, maximum = definitions[pair[1]]
        observed = instant(row["observed_at"])
        require(starts <= observed.date() <= ends and row["coverage"] in ("confirmed", "unknown"),
                "Invalid coverage or observation time.")
        state = row["submission"]
        require(state in ("submitted", "missing", "unknown", "excused", "not_yet_due"), "Unknown submission state.")
        if state == "submitted":
            submitted = instant(row["submitted_at"])
            require(starts <= submitted.date() and submitted <= observed, "Submission must precede observation.")
            if row["score"] is None:
                require(row["graded_at"] is None and row["released_at"] is None, "Ungraded work cannot be released.")
            else:
                graded = instant(row["graded_at"])
                require(number(row["score"]) <= maximum and submitted <= graded <= observed, "Invalid grade or grade time.")
                if row["released_at"] is not None:
                    released = instant(row["released_at"])
                    require(graded <= released and released.date() <= ends, "Invalid release time.")
        else:
            require(all(row[key] is None for key in ("submitted_at", "graded_at", "score", "released_at")),
                    "A non-submission cannot carry a mark.")
            if state == "missing":
                require(row["coverage"] == "confirmed" and observed > due, "Missing requires confirmed post-deadline coverage.")
            if state == "not_yet_due":
                require(observed < due, "The deadline has already passed.")
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
