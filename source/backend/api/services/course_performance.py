"""Descriptive analytics for an explicitly verified academic feed.

Draft assessment metadata, source-review packets and Research Lab records are
outside this contract. An upstream feed must establish release and submission
authority before supplying records here.
"""
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP

MIN_CLASS_SAMPLE = 3
DISTRIBUTION = ("0–<25", "25–<50", "50–<75", "75–100")
RESULT_STATES = {"released", "unreleased", "missing"}
SUBMISSION_STATES = {"submitted", "confirmed_not_submitted", "unknown"}


@dataclass(frozen=True)
class VerifiedAssessment:
    id: str
    title: str
    category: str
    maximum_score: Decimal | None = None
    assessed_on: date | None = None
    due_date: date | None = None
    due_at: datetime | None = None
    # Equal scales alone do not establish comparability. The approved feed
    # supplies a shared series only for comparable assessment definitions.
    comparable_series: str | None = None
    verified_topics: tuple[str, ...] = ()


@dataclass(frozen=True)
class VerifiedObservation:
    assessment_id: str
    enrollment_id: int
    result_state: str
    score: Decimal | None = None
    # Confirmed non-submission requires upstream obligation, deadline and
    # coverage verification. An absent record never implies this state.
    submission_state: str = "unknown"
    released_at: datetime | None = None
    provenance_ref: str | None = None


@dataclass(frozen=True)
class VerifiedCourse:
    institution_id: int
    offering_id: int
    assessments: tuple[VerifiedAssessment, ...]
    observations: tuple[VerifiedObservation, ...]


def load_verified_course(*, institution_id, offering_id, enrollment_ids):
    """Project released, scope-pinned managed grades into the existing verified feed."""
    from django.utils import timezone
    from .academic_publication import released_grades_for_enrollments
    from .managed_moodle_import import enabled

    if not enabled() or not enrollment_ids:
        return None
    events = released_grades_for_enrollments(institution_id, offering_id, enrollment_ids, timezone.now()).filter(
        revision__origin="imported",
        revision__managedmoodleimportedrevision__commit__preview__source__institution_id=institution_id,
    ).select_related("result__participation")
    definitions, observations = {}, []
    for event in events:
        revision = event.revision
        definition = revision.definition_revision
        key = str(definition.pk)
        definitions[key] = VerifiedAssessment(key, definition.title, definition.category, definition.maximum_score)
        observations.append(VerifiedObservation(key, event.result.participation.enrollment_id, "released",
            revision.raw_score, submission_state="unknown", released_at=event.created_at,
            provenance_ref=str(revision.pk)))
    return VerifiedCourse(institution_id, offering_id, tuple(definitions.values()), tuple(observations)) if definitions else None


def _points(number):
    return float(number.quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def _mean(values):
    return _points(sum(values) / len(values))


def _scope_index(course, institution_id, offering_id, enrollment_ids):
    if (course.institution_id, course.offering_id) != (institution_id, offering_id):
        raise ValueError("Academic feed is outside the authorized course.")
    definitions = {record.id: record for record in course.assessments}
    if len(definitions) != len(course.assessments):
        raise ValueError("Duplicate assessment identity.")
    if any(item.maximum_score is not None and (not item.maximum_score.is_finite() or item.maximum_score <= 0)
           for item in definitions.values()):
        raise ValueError("Assessment maximum must be positive.")
    records = {}
    for row in course.observations:
        key = (row.assessment_id, row.enrollment_id)
        if (row.assessment_id not in definitions or row.enrollment_id not in enrollment_ids
                or key in records or row.result_state not in RESULT_STATES
                or row.submission_state not in SUBMISSION_STATES):
            raise ValueError("Academic observation is inconsistent with its scope.")
        maximum = definitions[row.assessment_id].maximum_score
        if row.score is not None and (
            row.result_state != "released" or maximum is None or not maximum.is_finite()
            or maximum <= 0 or not row.score.is_finite() or not 0 <= row.score <= maximum
        ):
            raise ValueError("Score is outside its released grading scale.")
        if row.released_at is not None and (row.result_state != "released" or row.released_at.utcoffset() is None):
            raise ValueError("Release time requires a released, timezone-aware observation.")
        records[key] = row
    return definitions, records


def project_course(course, *, institution_id, offering_id, enrollment_ids):
    enrollment_ids = frozenset(enrollment_ids)
    if course is None:
        return {"availability": "unavailable", "reason": "no_verified_feed", "roster_size": len(enrollment_ids),
                "assessments": [], "categories": [], "course_average": None, "timeline": [],
                "insights": [], "student_comparison": {}}
    definitions, records = _scope_index(course, institution_id, offering_id, enrollment_ids)
    assessments, insights, class_means = [], [], []
    comparisons = {}
    for item in definitions.values():
        counts, submissions = Counter(), Counter()
        percentages = []
        markers = Counter()
        comparison = {}
        for enrollment_id in enrollment_ids:
            result = records.get((item.id, enrollment_id))
            state = result.result_state if result else "not_recorded"
            counts[state] += 1
            submissions[result.submission_state if result else "unknown"] += 1
            raw = result.score if result else None
            percentage = None
            if raw is not None:
                value = raw * 100 / item.maximum_score
                percentages.append(value)
                markers[min(int(value // 25), 3)] += 1
                percentage = _points(value)
            comparison[enrollment_id] = {"status": state, "score": _points(raw) if raw is not None else None,
                                         "percent": percentage}
        comparisons[item.id] = comparison
        n = len(percentages)
        comparable = n >= MIN_CLASS_SAMPLE
        if comparable:
            class_means.append(sum(percentages) / n)
        expected = submissions["submitted"] + submissions["confirmed_not_submitted"]
        non_submissions = submissions["confirmed_not_submitted"]
        if non_submissions and expected >= MIN_CLASS_SAMPLE:
            insights.append({"assessment_id": item.id, "title": item.title,
                             "confirmed_non_submissions": non_submissions, "verified_expected": expected,
                             "unknown": submissions["unknown"]})
        assessments.append({
            "id": item.id, "title": item.title, "category": item.category,
            "maximum_score": _points(item.maximum_score) if item.maximum_score is not None else None,
            "assessed_on": item.assessed_on, "due_date": item.due_date, "due_at": item.due_at,
            "roster_size": len(enrollment_ids), "released": counts["released"], "unreleased": counts["unreleased"],
            "missing": counts["missing"], "not_recorded": counts["not_recorded"], "numeric_n": n,
            "average_percent": _mean(percentages) if comparable else None,
            "distribution": [{"band": band, "count": markers[index]} for index, band in enumerate(DISTRIBUTION)]
            if comparable else None,
            "participation": {"submitted": submissions["submitted"], "confirmed_not_submitted": non_submissions,
                              "verified_expected": expected, "unknown": submissions["unknown"]},
        })
    comparable = [item for item in assessments if item["average_percent"] is not None]
    dated = sorted((item for item in comparable if item["assessed_on"] is not None),
                   key=lambda item: (item["assessed_on"], item["id"]))
    course_average = ({"percent": _mean(class_means),
                       "assessments": len(comparable), "excluded_assessments": len(assessments) - len(comparable)}
                      if len(comparable) >= 2 else None)
    return {"availability": "available", "reason": None, "roster_size": len(enrollment_ids),
            "assessments": assessments, "categories": sorted({item["category"] for item in assessments}),
            "course_average": course_average,
            "timeline": [{key: item[key] for key in ("id", "title", "assessed_on", "average_percent", "numeric_n")}
                         for item in dated] if len({item["assessed_on"] for item in dated}) >= 2 else [],
            "insights": insights, "student_comparison": comparisons}
