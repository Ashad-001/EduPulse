"""Deterministic Award scenario arithmetic, independent of the language model."""
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from math import ceil
from itertools import product

D = Decimal
HUNDRED = 100

# The immutable receipt supplies the point scale and retake rule. These
# percentage boundaries are an explicitly separate fictional planning policy.
BOUNDARIES = {"A": 93, "A-": 90, "B+": 87, "B": 83, "B-": 80, "C+": 77,
              "C": 73, "C-": 70, "D+": 67, "D": 60, "F": 0}
CATALOG = {"award-sem-offering-1": ("CALC202", "mathematics", 3),
           "award-sem-offering-2": ("PROG101", "programming", 3),
           "award-sem-offering-3": ("DATA201", "databases", 3)}


def decimal(value):
    try:
        result = D(str(value))
        if result.is_finite():
            return result
    except ArithmeticError:
        pass
    raise ValueError("Enter a finite number.")


def shown(value, places=".01"):
    if isinstance(value, Fraction):
        value = D(value.numerator) / D(value.denominator)
    return float(value.quantize(D(places), rounding=ROUND_HALF_UP)) if value is not None else None


def letter_at(percent):
    return next(letter for letter, minimum in BOUNDARIES.items() if percent >= minimum)


def latest_attempts(rows):
    return {row["course"]: row for row in sorted(rows, key=lambda item: item["term"])}


def totals(rows):
    credits = sum(row["credits"] for row in rows)
    points = sum((decimal(row["points"]) * row["credits"] for row in rows), D(0))
    return credits, points


def _course_terms(course):
    earned = graded = Fraction(0)
    unresolved = {}
    future = []
    total = Fraction(0)
    for row in course["assessments"]:
        if row["weight"] is None:
            raise ValueError("Assessment weights are incomplete.")
        weight = Fraction(decimal(row["weight"]))
        if not 0 <= weight <= 100:
            raise ValueError("An assessment weight is invalid.")
        total += weight
        maximum = row.get("planning_maximum")
        if row["state"] == "released":
            score, cap = Fraction(decimal(row["score"])), Fraction(decimal(row["maximum"]))
            if not 0 <= score <= cap or not cap:
                raise ValueError("A released mark has an invalid scale.")
            earned += weight * score / cap
            graded += weight
        elif row["state"] == "not_yet_due" and row["submission"] == "unknown" and maximum is not None:
            cap = decimal(maximum)
            if not 0 < cap <= 1000 or cap != cap.to_integral_value():
                raise ValueError("Future work requires a verified whole-mark scale.")
            future.append({**row, "maximum": int(cap), "weight": weight})
        else:
            unresolved[row["state"]] = unresolved.get(row["state"], Fraction(0)) + weight
    if total != 100:
        raise ValueError("The verified course weights do not total 100%.")
    return earned, graded, future, unresolved


def _allocate(earned, future, target):
    # Reach the threshold with whole marks. Fill heavier assessments first
    # and stop after the first partial allocation.
    remaining = max(Fraction(0), target - earned)
    marks = {}
    for row in sorted(future, key=lambda item: (-item["weight"], item["due"], item["title"])):
        unit = row["weight"] / row["maximum"]
        mark = min(row["maximum"], ceil(remaining / unit)) if unit else 0
        marks[row["title"]] = mark
        remaining = max(Fraction(0), remaining - unit * mark)
    return marks


def _weighted(earned, future, marks):
    return earned + sum((row["weight"] * marks[row["title"]] / row["maximum"] for row in future), Fraction(0))


def course_plan(course, target, adjustments=None):
    try:
        earned, graded, future, unresolved = _course_terms(course)
    except ValueError as exc:
        return {"state": "unavailable", "reason": str(exc)}
    target = Fraction(decimal(target))
    future_weight = sum((row["weight"] for row in future), Fraction(0))
    limit = earned + future_weight
    if target <= earned:
        state = "already_achieved"
    elif target > limit:
        state = "conditional_unreachable" if unresolved else "unreachable"
    else:
        state = "conditional" if unresolved else "reachable"
    ratio = min(Fraction(1), max(Fraction(0), (target - earned) / future_weight)) if future_weight else Fraction(0)
    allocation = {row["title"]: ceil(ratio * row["maximum"]) for row in future}
    if adjustments is not None:
        if set(adjustments) - set(allocation):
            raise ValueError("Adjust only listed eligible assessments.")
        for row in future:
            value = adjustments.get(row["title"], allocation[row["title"]])
            if type(value) is not int or not 0 <= value <= row["maximum"]:
                raise ValueError("Use whole marks within the assessment scale.")
            allocation[row["title"]] = value
    projection = _weighted(earned, future, allocation)
    return {"state": state, "target": shown(target), "earned": shown(earned), "graded_weight": shown(graded),
            "future_weight": shown(future_weight), "excluded": {key: shown(value) for key, value in unresolved.items()},
            "maximum": shown(limit), "projected": shown(projection), "scenario_meets_target": projection >= target,
            "required": shown(max(Fraction(0), target - earned) * HUNDRED / future_weight) if future_weight else None,
            "assessments": [{"title": row["title"], "due": row["due"], "weight": shown(row["weight"]),
                             "maximum": row["maximum"], "mark": allocation[row["title"]]} for row in future]}


def _course_options(course):
    earned, _, future, unresolved = _course_terms(course)
    limit = earned + sum((row["weight"] for row in future), Fraction(0))
    options = {}
    for boundary in BOUNDARIES.values():
        if boundary <= limit:
            marks = _allocate(earned, future, Fraction(boundary))
            outcome = _weighted(earned, future, marks)
            letter = letter_at(outcome)
            options.setdefault(letter, {"letter": letter, "outcome": outcome, "marks": marks})
    return list(options.values()), bool(unresolved)


def gpa_plan(courses, points, target, *, history=None):
    if not courses or len(courses) > 4 or any(course.get("credits") is None for course in courses):
        return {"state": "unavailable", "reason": "Verified enrollment and credits are required."}
    try:
        options = [_course_options(course) for course in courses]
    except ValueError as exc:
        return {"state": "unavailable", "reason": str(exc)}
    conditional = any(excluded for _, excluded in options)
    credits = sum(course["credits"] for course in courses)
    historical = latest_attempts(history or [])
    completed_credits, completed_points = totals(historical.values())
    for course in courses:
        historical.pop(course["code"], None)
    carry_credits, carry_points = totals(historical.values())
    combined_credits = carry_credits + credits
    target = Fraction(decimal(target))
    candidates = []
    carry_points = Fraction(carry_points)
    for grades in product(*(choices for choices, _ in options)):
        qp = sum((Fraction(decimal(points[g["letter"]])) * c["credits"] for c, g in zip(courses, grades)), Fraction(0))
        semester = qp / credits
        value = semester if history is None else (carry_points + qp) / combined_credits
        candidates.append((value, semester, grades))
    maximum = max(row[0] for row in candidates)
    minimum = min(row[0] for row in candidates)
    feasible = [row for row in candidates if row[0] >= target]
    best = min(feasible, key=lambda row: (row[0], sum(sum(g["marks"].values()) for g in row[2]))) if feasible else None
    state = ("already_achieved" if minimum >= target else "conditional" if conditional else "reachable") if best else (
        "conditional_unreachable" if conditional else "unreachable")
    if best:
        value, semester, grades = best
        scenario = [{"course": c["title"], "credits": c["credits"], "letter": g["letter"],
                     "percentage": shown(g["outcome"]), "points": float(points[g["letter"]]), "marks": g["marks"]}
                    for c, g in zip(courses, grades)]
    else:
        value, semester, scenario = None, None, []
    return {"state": state, "target": shown(target), "maximum": shown(maximum), "projected": shown(value),
            "semester": shown(semester), "scenario": scenario, "credits": credits,
            "excluded_work": conditional,
            **({"completed_gpa": shown(completed_points / completed_credits) if completed_credits else None,
                "historical_credits": completed_credits, "historical_points": shown(completed_points),
                "retained_credits": carry_credits, "retained_points": shown(carry_points),
                "required_semester": shown(max(Fraction(0), target * combined_credits - carry_points) / credits),
                "first_semester": not completed_credits,
                "completed_target_met": bool(completed_credits and Fraction(completed_points) / completed_credits >= target)} if history is not None else {})}
