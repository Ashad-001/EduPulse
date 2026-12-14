"""Enrollment-scoped projection of the approved academic read contract."""
from collections import defaultdict
from decimal import Decimal

from .course_performance import (
    DISTRIBUTION, MIN_CLASS_SAMPLE, _scope_index, _mean, _points, project_course,
)


def project_student(course, *, institution_id, offering_id, enrollment_ids, enrollment_id):
    enrollment_ids = frozenset(enrollment_ids)
    if enrollment_id not in enrollment_ids:
        raise ValueError("Enrollment is outside the authorized roster.")
    if course is None:
        return {"availability": "unavailable", "reason": "no_verified_feed", "coverage": None,
                "history": [], "trajectories": [], "topics": [], "class_comparisons": []}
    assessments, records = _scope_index(course, institution_id, offering_id, enrollment_ids)
    aggregate = project_course(course, institution_id=institution_id, offering_id=offering_id,
                               enrollment_ids=enrollment_ids)
    class_assessments = {item["id"]: item for item in aggregate["assessments"]}
    history, class_comparisons = [], []
    series, topics = defaultdict(list), defaultdict(list)
    for item in assessments.values():
        result = records.get((item.id, enrollment_id))
        raw = result.score if result else None
        percent = raw * 100 / item.maximum_score if raw is not None else None
        entry = {
            "id": item.id, "title": item.title, "category": item.category, "assessment_date": item.assessed_on,
            "maximum_score": _points(item.maximum_score) if item.maximum_score is not None else None,
            "status": result.result_state if result else "not_recorded",
            "score": _points(raw) if raw is not None else None,
            "percent": _points(percent) if percent is not None else None,
            "released_at": result.released_at if result else None,
            "provenance": result.provenance_ref if result and result.result_state == "released" else None,
        }
        history.append(entry)
        if item.comparable_series:
            series[(item.category, item.comparable_series)].append((entry, percent))
        if percent is not None:
            # Verified mappings apply to the whole result, not inferred
            # item-level mastery.
            for topic in set(item.verified_topics):
                topics[topic].append(item.id)
            class_result = class_assessments[item.id]
            if class_result["average_percent"] is not None:
                class_comparisons.append({"assessment_id": item.id, "title": item.title,
                                          "student_percent": _points(percent),
                                          "class_percent": class_result["average_percent"],
                                          "class_n": class_result["numeric_n"], "roster_size": len(enrollment_ids)})
    # An unknown date, non-release or missing score breaks continuity. Do not
    # bridge over it to manufacture a trajectory.
    trajectories = []
    for (category, series_id), entries in series.items():
        dates = {row["assessment_date"] for row, _ in entries}
        if len(entries) < MIN_CLASS_SAMPLE or len(dates) != len(entries) or None in dates or any(
            value is None for _, value in entries
        ):
            continue
        ordered = sorted(entries, key=lambda pair: pair[0]["assessment_date"])
        values = [value for _, value in ordered]
        delta = _points(values[-1] - values[0])
        trajectories.append({
            "series_id": series_id, "category": category, "n": len(values), "delta_points": delta,
            "direction": "improved" if delta > 0 else "declined" if delta < 0 else "unchanged",
            "average_percent": _mean(values),
            "distribution": [{"band": band, "count": sum(
                min(int(value // Decimal(25)), 3) == index for value in values
            )} for index, band in enumerate(DISTRIBUTION)],
            "points": [{key: row[key] for key in ("id", "title", "assessment_date", "percent")}
                       for row, _ in ordered],
        })
    history.sort(key=lambda row: (row["assessment_date"] is None, row["assessment_date"], row["id"]))
    return {
        "availability": "available", "reason": None, "history": history,
        "coverage": {"released": sum(row["status"] == "released" for row in history), "assessments": len(history)},
        "trajectories": trajectories, "class_comparisons": class_comparisons,
        "topics": [{"name": name, "assessments": [row for row in history if row["id"] in ids]}
                   for name, ids in sorted(topics.items())],
    }
