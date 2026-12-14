"""Deterministic source fixture for a fictional 16-week semester."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
from pathlib import Path
from random import Random

VERSION = "edupulse.synthetic-award.semester.v1"
COURSES = (
    ("CALC202", "Calculus II", "mathematics", ("formula manipulation", "applied problems", "theory")),
    ("PROG101", "Programming Fundamentals", "programming", ("coding", "debugging", "theory")),
    ("DATA201", "Database Systems", "databases", ("SQL writing", "ERD/design", "theory")),
)
SCHEDULE = (
    (2, "quiz", 20, 5), (3, "assignment", 30, 7), (5, "quiz", 20, 5),
    (6, "assignment", 30, 7), (8, "midterm", 60, 20), (9, "quiz", 20, 5),
    (10, "assignment", 30, 7), (12, "project", 50, 14),
    (13, "quiz", 20, 5), (16, "final", 100, 25),
)
START = datetime(2026, 9, 7, tzinfo=timezone.utc)
FIRST = ("Ayla", "Basil", "Celine", "Darin", "Elin", "Farid", "Gia", "Hadi", "Inez", "Jamil")
LAST = ("Vale", "Rowan", "Linden")


def at(day, hour=16):
    return (START + timedelta(days=day, hours=hour)).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalized_bytes(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def digest(data):
    return sha256(normalized_bytes(data)).hexdigest()


def standing(rows):
    latest = {row["course"]: row for row in sorted(rows, key=lambda item: item["term"])}
    credits = sum(row["credits"] for row in latest.values())
    points = sum(Decimal(row["points"]) * row["credits"] for row in latest.values())
    return dict(gpa=str((points / credits).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)) if credits else None,
                earned_credits=sum(row["credits"] for row in latest.values() if row["letter"] != "F"))


def _marks(score, maximum, skills, profile):
    limits = [maximum // 3, maximum // 3, maximum - 2 * (maximum // 3)]
    order = {"first_weak": (1, 2, 0), "theory_weak": (0, 1, 2)}.get(profile)
    marks = [score * limit // maximum for limit in limits]
    if order:
        marks = [0, 0, 0]
        remaining = score
        for index in order:
            marks[index] = min(remaining, limits[index])
            remaining -= marks[index]
    else:
        for index in range(score - sum(marks)):
            marks[index] += 1
    return [dict(question=i + 1, skill=skill, score=marks[i], maximum=limits[i])
            for i, skill in enumerate(skills)]


def _observation(rng, student, subject, enrollment, assessment, skills, index):
    day = assessment["day"]
    state = "submitted"
    submitted = at(day - 1)
    observed = at(day + 2)
    if student in (2, 3) and assessment["category"] in ("assignment", "project"):
        submitted, observed = at(day + 2), at(day + 4)
    if (student in (9, 10) and assessment["category"] == "assignment" and index >= 3):
        state = "missing"
    if student == 17 and index == 0:
        state, observed = "excused", at(day + 6)
    if student == 18 and index < 4:
        state = "unknown"
    if student == 19 and index == 2:
        state = "ungraded"
    pct = rng.randint(73, 85)
    if student in (0, 1):
        pct = 92 - index * 5
    elif student == 4 and index == 4:
        pct = 28
    elif student in (5, 6) and subject == "programming":
        pct = 70
    elif student in (7, 8) and subject == "mathematics":
        pct = 63
    elif student in (11, 12):
        pct = 47 + index * 5
    elif student in (13, 14, 15, 16):
        pct = rng.randint(92, 100)
    if student in (20, 21) and index == 2:
        pct = 0
    maximum = assessment["maximum"]
    score = (maximum * pct + 50) // 100 if state == "submitted" else None
    graded = at(day + (3 if observed == at(day + 4) else 1)) if score is not None else None
    released = observed if score is not None and not (student == 22 and index == 2) else None
    profile = None
    if student in (5, 6) and subject == "programming":
        profile = "theory_weak"
    if student in (7, 8) and subject == "mathematics":
        profile = "first_weak"
    questions = (_marks(score, maximum, skills, profile)
                 if score is not None and assessment["question_level"] else [])
    return dict(id=f'{enrollment["id"]}-{index + 1:02d}', enrollment=enrollment["id"],
                assessment=assessment["id"], state=state, score=score,
                submitted_at=submitted if state in ("submitted", "ungraded") else None,
                graded_at=graded, observed_at=observed, released_at=released,
                coverage="unknown" if state == "unknown" else "confirmed", questions=questions,
                available_at=observed)


def generate(seed):
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("Seed must be an unsigned 32-bit integer.")
    rng = Random(seed)
    policy = json.loads(Path(__file__).with_name("award_grading.json").read_text(encoding="utf-8"))
    people = [dict(id="award-sem-admin", name="Mira Cedar", role="institution_admin")]
    people.extend(dict(id=f"award-sem-teacher-{i}", name=name, role="teacher")
                  for i, name in enumerate(("Leena Finch", "Tariq Grove", "Nora Lake"), 1))
    people.extend(dict(id=f"award-sem-student-{i + 1:02d}", name=f"{FIRST[i % 10]} {LAST[i // 10]}", role="student")
                  for i in range(30))
    history, standings = [], []
    for student in range(30):
        learner = people[4 + student]["id"]
        rows = []
        if student != 18:
            for term in range(2 + student % 5):
                for index, (_, _, subject, _) in enumerate(COURSES):
                    course = f"{subject}-foundation-{term + 1}"
                    letter = rng.choice(("A", "A-", "B+", "B", "B-", "C+"))
                    if student == 7 and subject == "mathematics":
                        letter = "D"
                    if student in (11, 12) and subject == "programming":
                        course = "programming-foundation-1"
                        letter = "D" if term == 0 else "B+"
                    rows.append(dict(id=f"{learner}-history-{term + 1}-{index}", learner=learner,
                                     course=course, subject=subject, term=term + 1, credits=3,
                                     letter=letter, points=policy["points"][letter]))
        history.extend(rows)
        standings.append(dict(learner=learner, **standing(rows)))
    offerings, enrollments, assessments, observations = [], [], [], []
    for course_index, (code, title, subject, skills) in enumerate(COURSES):
        offering = f"award-sem-offering-{course_index + 1}"
        offerings.append(dict(id=offering, code=code, title=title, subject=subject, credits=3,
                              teacher=people[course_index + 1]["id"]))
        roster = []
        for student in range(30):
            # Six of the learners take all three courses. Others each skip one.
            if student >= 6 and (student - 6) % 3 == course_index:
                continue
            member = dict(id=f"{offering}-student-{student + 1:02d}", offering=offering,
                          learner=people[4 + student]["id"], enrolled_at=at(19 if student == 17 else 0, 9))
            enrollments.append(member)
            roster.append((student, member))
        counts = {}
        for index, (week, category, maximum, weight) in enumerate(SCHEDULE):
            counts[category] = counts.get(category, 0) + 1
            day = (week - 1) * 7 + (2 if week in (8, 16) else 3)
            paper = category in ("midterm", "final")
            assessment = dict(id=f"{offering}-assessment-{index + 1:02d}", offering=offering,
                              title=f"{title} {category.title()} {counts[category]}", category=category,
                              maximum=maximum, weight=weight, day=day, due_at=at(day),
                              source="simulated_teacher_paper_marks" if paper else "simulated_academic_source",
                              question_level=(category == "quiz" or (paper and (course_index, category) != (2, "final"))))
            assessments.append(assessment)
            observations.extend(_observation(rng, student, subject, enrollment, assessment, skills, index)
                                for student, enrollment in roster)
    return dict(version=VERSION, source="award-synthetic-semester-v1", seed=seed,
                institution=dict(id="AWARD-EP003", name="Fictional Cedar Bay Institute"),
                term=dict(id="award-sem-term", starts_at=at(0, 0), ends_at=at(111, 23)),
                people=people, offerings=offerings, enrollments=enrollments, assessments=assessments,
                checkpoints={name: at(day, 23) for name, day in
                             (("week_2", 13), ("week_6", 41), ("midterm", 55), ("week_12", 83), ("pre_final", 104))},
                observations=observations, grading_policy=policy, history=history, standings=standings)
