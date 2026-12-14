"""Validated student-owned view of the immutable Award import receipt."""

from ..award_semester import standing
from .award_goal_math import CATALOG, decimal, latest_attempts, shown, totals


def project_history(receipt, learner):
    unavailable = {"availability": "unavailable", "courses": [], "related": [], "gpa": None, "credits": None}
    if (receipt.grading_policy.get("version") != "award-demo-4-point-v1"
            or receipt.grading_policy.get("weighting") != "credits"
            or receipt.grading_policy.get("retakes") != "latest_attempt_replaces_earlier_attempt"):
        return unavailable
    points = receipt.grading_policy["points"]
    rows = [row for row in receipt.history if row.get("learner") == learner]
    attestations = [row for row in receipt.standings if row.get("learner") == learner]
    if len(attestations) != 1:
        return unavailable
    allowed_subjects = {subject for _, subject, _ in CATALOG.values()}
    try:
        for row in rows:
            if (row["subject"] not in allowed_subjects or type(row["term"]) is not int or row["term"] < 1
                    or type(row["credits"]) is not int or not 1 <= row["credits"] <= 30
                    or not row["id"].startswith(learner + "-history-")
                    or row["course"] not in {code for code, subject, _ in CATALOG.values() if subject == row["subject"]}
                    and not (row["course"].startswith(row["subject"] + "-foundation-")
                             and row["course"].removeprefix(row["subject"] + "-foundation-").isdigit())
                    or decimal(row["points"]) != decimal(points[row["letter"]])):
                return unavailable
        if (len({(row["course"], row["term"]) for row in rows}) != len(rows)
                or len({row["id"] for row in rows}) != len(rows)):
            return unavailable
        computed = standing(rows)
        if any(computed[key] != attestations[0].get(key) for key in computed):
            return unavailable
    except (KeyError, TypeError, ValueError):
        return unavailable
    latest = latest_attempts(rows)
    credits, quality = totals(latest.values())
    related = []
    for subject in sorted(allowed_subjects):
        same = [row for row in latest.values() if row["subject"] == subject]
        if len(same) >= 2:
            n, points_sum = totals(same)
            related.append({"subject": subject, "count": len(same), "average": shown(points_sum / n),
                            "overall": shown(quality / credits), "last_term": max(row["term"] for row in same)})
    clean = [{"course": row["course"], "subject": row["subject"], "term": row["term"],
              "credits": row["credits"], "letter": row["letter"], "points": str(decimal(row["points"])),
              "included": latest[row["course"]]["term"] == row["term"]} for row in rows]
    return {"availability": "available" if rows else "no_history", "courses": clean, "related": related,
            "gpa": shown(quality / credits) if credits else None, "credits": credits, "quality_points": shown(quality)}
