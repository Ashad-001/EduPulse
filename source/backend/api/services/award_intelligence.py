"""Checkpoint-scoped, deterministic teacher advisory rules for the award semester."""
from collections import defaultdict
from decimal import Decimal

from ..award_contract import instant
from ..offline_signals.engine import monotonic_change

POLICY = {
    "trend_count": 3, "decline_pp": 10, "improvement_pp": 10, "strong_pct": 85,
    "late_window": 5, "late_count": 3, "late_share_pct": 40,
    "midterm_peer_count": 8, "midterm_gap_pp": 15,
    "skill_questions": 3, "skill_assessments": 2, "skill_gap_pct": 55, "skill_strength_pct": 85,
    "projection_count": 3, "projection_weight": 30, "demo_benchmark": 60,
}
LEVELS = ("Not enough evidence yet", "On track", "Watch", "Needs attention")


def conditional_outcome(points, remaining_weight, assumed_percent):
    return points + remaining_weight * assumed_percent / 100


def _pct(score, maximum):
    return Decimal(str(score)) * 100 / Decimal(str(maximum))


def _support(definition, state, row):
    return {"assessment": definition.title, "due": definition.due_at, "state": state,
            "score": row["score"], "maximum": row["maximum"], "observed": row["observed_at"],
            "submitted": row["submitted_at"], "graded": row["graded_at"], "coverage": row["coverage"]}


def validated_questions(row):
    """Return reconciled tagged marks from the pinned receipt and canonical scale."""
    questions = row["questions"]
    if not questions or len({q["question"] for q in questions}) != len(questions):
        return []
    if not all(q["skill"] and 0 <= q["score"] <= q["maximum"] and q["maximum"] > 0 for q in questions):
        return []
    if sum(q["score"] for q in questions) != row["score"] or sum(q["maximum"] for q in questions) != row["maximum"]:
        return []
    return questions


def evaluate(history, peers, cutoff):
    signals = []
    grades = [(d, s, row) for d, s, row in history if row and row["score"] is not None and
              row["maximum"] and row["maximum"] > 0 and d.due_at <= cutoff and row["coverage"] == "confirmed"]
    released = [item for item in grades if item[2]["state"] == "released"]
    quiz_history = [item for item in history if item[0].category == "quiz" and item[0].due_at <= cutoff]
    quizzes = [item for item in released if item[0].category == "quiz"]
    tail = quiz_history[-POLICY["trend_count"]:]
    comparable = (len(tail) == POLICY["trend_count"] and all(item in quizzes for item in tail) and
                  len({item[0].due_at for item in tail}) == len(tail))
    trend = [_pct(row["score"], row["maximum"]) for _, _, row in tail] if comparable else []

    def add(kind, level, reason, items, threshold, computed, limitation, **extra):
        signals.append({"type": kind, "level": level, "reason": reason, "checkpoint": cutoff,
                        "observations": [_support(*item) for item in items], "sample": len(items),
                        "threshold": threshold, "computed": computed,
                        "completeness": "Confirmed for the displayed observations",
                        "limitations": limitation, **extra})

    if comparable:
        drop = trend[0] - trend[-1]
        window = "Three consecutive comparable released quizzes"
        if monotonic_change(trend, POLICY["decline_pp"], decreasing=True):
            add("decline", LEVELS[3], f"Three quiz marks declined by {drop:.1f} percentage points.", tail,
                "At least 10 percentage points with a drop at every step", float(drop), window)
        elif monotonic_change(trend, POLICY["improvement_pp"], decreasing=False):
            add("improvement", LEVELS[1], f"Three quiz marks improved by {-drop:.1f} percentage points.", tail,
                "At least 10 percentage points with a rise at every step", float(-drop), window)
        elif trend[1] < trend[0] and trend[2] - trend[1] >= POLICY["improvement_pp"] and trend[2] >= trend[0]:
            add("recovery", LEVELS[1], "The latest quiz recovered to at least the pre-dip mark.", tail,
                "At least 10 percentage points above the dip and at least back to the pre-dip mark",
                float(trend[2] - trend[1]), window)
        if min(trend) >= POLICY["strong_pct"]:
            add("consistent_strength", LEVELS[1], "Three consecutive quiz marks were at least 85%.", tail,
                "At least 85% on each quiz", float(min(trend)), window)

    eligible = [item for item in history if item[2] and item[2]["submitted_at"] and
                item[2]["coverage"] == "confirmed" and item[1] in ("submitted", "late") and item[0].due_at <= cutoff]
    eligible = eligible[-POLICY["late_window"]:]
    late = [item for item in eligible if item[2]["submitted_at"] > item[0].due_at]
    if len(eligible) >= POLICY["late_count"] and len(late) * 100 >= len(eligible) * POLICY["late_share_pct"]:
        add("repeated_lateness", LEVELS[2], f"{len(late)} of {len(eligible)} recent eligible submissions were late.",
            eligible, "At least 40% late, minimum three submissions, latest five eligible items",
            {"late": len(late), "eligible": len(eligible)}, "Excused, unknown, missing and not-yet-due work is excluded.")

    for item in history:
        d, state, row = item
        if row and state == "missing" and row["canonical_submission"] == "not_submitted" and row["coverage"] == "confirmed" and d.due_at < instant(row["observed_at"]) <= cutoff:
            add("missing", LEVELS[3], f"{d.title} has a confirmed missing submission.", [item],
                "A passed deadline and a confirmed post-deadline non-submission", 1,
                "Covers the captured post-deadline observation only.")

    for item in released:
        d, _, row = item
        if d.category != "midterm":
            continue
        cohort = peers.get(d.pk, [])
        if len(cohort) >= POLICY["midterm_peer_count"]:
            average = sum(cohort) / len(cohort)
            gap = average - _pct(row["score"], row["maximum"])
            if gap >= POLICY["midterm_gap_pp"]:
                add("class_expectation", LEVELS[2], f"The midterm is {gap:.1f} percentage points below the class mean.", [item],
                    "At least 15 percentage points below the mean with eight released class marks",
                    {"class_mean": float(average), "gap_pp": float(gap), "class_sample": len(cohort)},
                    "Compares one pinned midterm in the assigned class. The class mean includes this result.")

    skills = defaultdict(list)
    for item in released:
        d, _, row = item
        for q in validated_questions(row):
            skills[q["skill"]].append((item, q))
    for skill, entries in sorted(skills.items()):
        distinct = {item[0].pk: item for item, _ in entries}
        if len(entries) < POLICY["skill_questions"] or len(distinct) < POLICY["skill_assessments"]:
            continue
        value = _pct(sum(q["score"] for _, q in entries), sum(q["maximum"] for _, q in entries))
        weak = value <= POLICY["skill_gap_pct"]
        if weak or value >= POLICY["skill_strength_pct"]:
            add("skill_gap" if weak else "skill_strength", LEVELS[2] if weak else LEVELS[1],
                f"{skill.capitalize()}: {value:.1f}% of tagged marks.", list(distinct.values()),
                "At most 55% for gaps or at least 85% for strengths, three questions across two assessments",
                {"percentage": float(value), "questions": len(entries)},
                "Released, reconciled question marks only. Totals-only exams provide no tags.",
                question_evidence=[{"assessment": item[0].title, "due": item[0].due_at,
                                    "question": q["question"], "score": q["score"], "maximum": q["maximum"]}
                                   for item, q in entries])

    level = (max((LEVELS.index(s["level"]) for s in signals), default=1 if comparable else 0))
    standing_grades = released
    weight = sum((d.weight for d, _, _ in standing_grades), Decimal(0))
    points = sum((_pct(row["score"], row["maximum"]) * d.weight / 100
                  for d, _, row in standing_grades), Decimal(0))
    performance = 100 * points / weight if weight else None
    projection = None
    if len(standing_grades) >= POLICY["projection_count"] and POLICY["projection_weight"] <= weight <= 100:
        projection = {"outcome": float(conditional_outcome(points, 100 - weight, performance)),
                      "benchmark": POLICY["demo_benchmark"], "graded_points": float(points),
                      "assumption": "Remaining weight earns the same percentage as graded work. Demo comparison only."}
    return {"level": LEVELS[level], "severity": level, "signals": sorted(signals, key=lambda s: -LEVELS.index(s["level"])),
            "trend_evaluable": bool(comparable), "quiz_sample": len(quizzes),
            "preparation": "Not evaluated: no verified link between an upcoming exam and prerequisite assessments.",
            "standing": {"performance": float(performance) if performance is not None else None,
                         "graded_weight": float(weight), "remaining_weight": float(100 - weight),
                         "sample": len(standing_grades), "projection": projection}}
