"""Single-learner view over the already-scoped award academic read."""

from collections import Counter
from decimal import Decimal

from .award_intelligence import _pct, validated_questions

MIN_CLASS_SAMPLE = 8


def report_projection(learner, assessments, facts, evidence, receipt):
    """Expose only one learner's rows and anonymous same-assessment aggregates."""
    timeline = []
    unresolved = Counter()
    behavior = Counter()
    for definition in assessments:
        match = next(row for row in definition["students"] if row["code"] == learner["code"])
        row = facts.get(definition.get("definition_id", definition["title"]))
        state = match["state"]
        publication = match["publication"]
        cohort = [peer["score"] for peer in definition["students"] if peer["publication"] == "released"
                  and peer["score"] is not None and peer["coverage"] == "confirmed"]
        maximum = definition["maximum"]
        own_released = publication == "released" and match["coverage"] == "confirmed"
        mean = sum(_pct(score, maximum) for score in cohort) / len(cohort) if (
            own_released and len(cohort) >= MIN_CLASS_SAMPLE) else None
        if not (own_released and match["score"] is not None):
            kind = ("future" if state == "not_yet_due" else "submitted_unresolved"
                    if state in ("late", "submitted") else state)
            unresolved[kind] += definition["weight"]
        if not definition["upcoming"]:
            behavior["past_expected"] += state != "excused"
            behavior["excused"] += state == "excused"
            behavior["unknown"] += state == "unknown"
        if row and row["coverage"] == "confirmed":
            if row["submitted_at"] and state in ("late", "submitted") and not definition["upcoming"]:
                behavior["late" if state == "late" else "on_time"] += 1
            if state == "missing" and row["canonical_submission"] == "not_submitted":
                behavior["missing"] += 1
        timeline.append({
            "title": definition["title"], "category": definition["category"], "due": definition["due"],
            "maximum": maximum, "weight": definition["weight"], "state": state,
            "score": match["score"], "publication": publication,
            "percent": float(_pct(match["score"], maximum)) if own_released and match["score"] is not None else None,
            "class_mean": float(mean) if mean is not None else None, "class_sample": len(cohort),
            "submitted": row["submitted_at"] if row else None, "graded": row["graded_at"] if row else None,
            "academic_release": row["academic_release"] if row else None, "source": row["source"] if row else None,
            "question_count": len(validated_questions(row)) if own_released and row else None,
            "coverage": row["coverage"] if row else "unknown", "revision_id": row["revision_id"] if row else None,
        })
    graded = learner["intelligence"]["standing"]
    # Keep the EP-005 arithmetic, while declining to assume unresolved weight is achievable.
    blocked = any(unresolved[key] for key in ("submitted_unresolved", "missing", "excused", "unknown"))
    projection = graded["projection"] if not blocked else None
    eligible = behavior["on_time"] + behavior["late"]
    confirmed = eligible + behavior["missing"]
    behavior_data = {**behavior, "eligible": eligible, "confirmed": confirmed,
                     "on_time_rate": 100 * behavior["on_time"] / eligible if eligible else None,
                     "details": [r for r in timeline if r["state"] in ("late", "missing", "excused", "unknown")]}
    return {"learner": learner, "timeline": timeline, "behavior": behavior_data,
            "unresolved": {key: float(unresolved.get(key, Decimal(0))) for key in
                           ("future", "submitted_unresolved", "missing", "excused", "unknown")},
            "projection": projection, "projection_blocked": blocked,
            "audit": {"source": "Fictional award semester receipt", "imported_at": receipt.created_at,
                      "observations": [{"assessment": row["assessment"], "observed": row["observed_at"],
                                        "reference": row["source_reference"], "coverage": row["coverage"],
                                        "release_recorded": row["release_recorded"],
                                        **({"paper": row["paper"]} if row.get("paper") else {})} for row in evidence]}}
