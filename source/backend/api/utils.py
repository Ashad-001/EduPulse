from __future__ import annotations

from typing import List, Tuple

GRADE_POINTS = {
    "A+": 4.0,
    "A": 4.0,
    "A-": 3.7,
    "B+": 3.3,
    "B": 3.0,
    "B-": 2.7,
    "C+": 2.3,
    "C": 2.0,
    "C-": 1.7,
    "D+": 1.3,
    "D": 1.0,
    "D-": 0.7,
    "F": 0.0,
}


def calculate_gpa(courses: List[Tuple[str, float]]) -> Tuple[float, float]:
    total_quality_points = 0.0
    total_credits = 0.0
    for grade, credits in courses:
        points = GRADE_POINTS.get(grade.upper())
        if points is None:
            raise ValueError(f"Unsupported grade value: {grade}")
        total_quality_points += points * credits
        total_credits += credits
    if total_credits == 0:
        raise ValueError("Total credits cannot be zero.")
    gpa = total_quality_points / total_credits
    return round(gpa, 2), round(total_credits, 2)
