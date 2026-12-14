"""Fictional EP-024 extensions. Runs only inside the isolated in-memory launcher."""
from datetime import datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import connection
from django.utils import timezone

from api import models as m
from api.services import academic_publication, academics, onboarding
from api.services.v3_mixed_intelligence import DEMO_POLICY

assert connection.vendor == "sqlite" and connection.settings_dict["NAME"] in (":memory:", "file:memorydb_default?mode=memory&cache=shared")
assert inst.code == "RIDGE-V3" and records[1].course_code == "COMP225"
mixed = records[1]
academics.assign_teacher(**actor, course_offering=mixed, membership=instructor)
onboarding.publication_grant(**actor, membership_id=instructor.pk, offering_id=mixed.pk,
                             decision="Fictional EP-024 isolated publication", days=15)
roster = list(m.Enrollment.objects.filter(course_offering=mixed).order_by("membership__student_identifier"))
assert len(roster) == 9 and roster[0].membership_id == students[0].pk
zone = ZoneInfo("Asia/Bahrain")
observed = timezone.now()
pins, attempts, questions, upcoming_dates = {}, {}, {}, {}

def due(offset):
    return datetime.combine(today + timedelta(days=offset), time(14), zone)

# Each row is title, category, maximum mark, verified weight, relative date, series,
# then independently attested format or grading scope where applicable.
catalog = [
    ("Foundations quiz", "quiz", 20, 10, -29, None, {}),
    ("Handwritten design", "assignment", 40, 15, -23, None, {"submission_format": "document_or_photo"}),
    ("SQL laboratory 1", "laboratory", 100, 0, -30, "Verified SQL labs", {}),
    ("SQL laboratory 2", "laboratory", 100, 0, -21, "Verified SQL labs", {}),
    ("SQL laboratory 3", "laboratory", 35, 20, -13, "Verified SQL labs", {}),
    ("Database midterm", "midterm", 75, 20, -16, None, {}),
    ("Individual schema project", "project", 50, 15, 8, None, {"grading_scope": "individual"}),
    ("Database final examination", "final_exam", 100, 20, 18, None, {}),
    ("Individual project rehearsal 1", "project", 20, 0, -27, "Verified project rehearsals", {"grading_scope": "individual"}),
    ("Individual project rehearsal 2", "project", 20, 0, -20, "Verified project rehearsals", {"grading_scope": "individual"}),
    ("Individual project rehearsal 3", "project", 20, 0, -10, "Verified project rehearsals", {"grading_scope": "individual"}),
    ("Team database presentation", "other", 20, 0, -11, None, {"subtype": "presentation", "grading_scope": "group"}),
    ("Database design viva", "other", 20, 0, -9, None, {"subtype": "viva", "grading_scope": "individual"}),
    ("Timed query challenge", "other", 20, 0, -7, None, {"subtype": "ICPC_style", "grading_scope": "individual"}),
    ("Query practice log", "assignment", 20, 0, -19, None, {}),
    ("Schema worksheet", "assignment", 20, 0, -12, None, {}),
    ("Index review exercise", "assignment", 20, 0, -6, None, {}),
]
scores = {
    "Foundations quiz": [18, 18, 19, 16, 17, 14, 15, 16],
    "Handwritten design": [32, 25, 36, 32, 37, 30, 31, 32],
    "SQL laboratory 1": [76, 48, 86, 90, 75, 62, 70, 65],
    "SQL laboratory 2": [69, 53, 91, 74, 50, 70, 71, 65],
    "SQL laboratory 3": [21, 18, 33, 17, 28, 28, 25, 23],
    "Database midterm": [54, 40, 73, 49, 74, 72, 74, 73],
    "Individual project rehearsal 1": [18, 18, 19, 19, 17, 17, 15, 14],
    "Individual project rehearsal 2": [18, 19, 19, 18, 12, 17, 15, 14],
    "Individual project rehearsal 3": [19, 19, 19, 19, 18, 17, 16, 15],
    "Team database presentation": [17] * 8,
    "Database design viva": [16, 11, 19, 13, 15, 15, 15, 14],
    "Timed query challenge": [18, 10, 19, 11, 15, 17, 14, 16],
}
submission_states = {
    "Handwritten design": {0: "late", 1: "on_time"},
    "Query practice log": {0: "on_time", 1: "missing", 2: "unknown"},
    "Schema worksheet": {0: "late", 1: "excused"},
    "Index review exercise": {0: "on_time", 2: "missing"},
}
for title, category, maximum, weight, day, series, extra in catalog:
    definition = m.AssessmentDefinition.objects.create(institution=inst, course_offering=mixed)
    exact = m.AssessmentDefinitionRevision.objects.create(definition=definition, sequence=1,
        author=instructor.user, title=title, category=category, score_kind="numeric", maximum_score=maximum,
        weight=weight, weight_unit="percentage", weight_scope="course", due_precision="instant",
        due_at=due(day), due_timezone="Asia/Bahrain", publication="published", availability="available")
    m.AssessmentDefinition.objects.filter(pk=definition.pk).update(current_revision=exact)
    pins[exact.pk] = {"series": series, "assessed_on": today + timedelta(days=day) if day < 0 else None, **extra}
    if day > 0:
        upcoming_dates[exact.pk] = today + timedelta(days=day)
        continue
    for position, enrollment in enumerate(roster):
        mark = scores[title][position] if title in scores and position < len(scores[title]) else None
        state = submission_states.get(title, {}).get(position)
        if mark is None and state is None:
            continue
        participation = m.AssessmentParticipation.objects.create(institution=inst, enrollment=enrollment, definition=definition)
        attempt_revision = None
        if state:
            attempt = m.AssessmentAttempt.objects.create(institution=inst, participation=participation,
                definition_revision=exact, attempt_sequence=1)
            submission = "submitted" if state in ("on_time", "late") else "not_submitted" if state == "missing" else "unknown"
            submitted = (exact.due_at + timedelta(hours=1 if state == "late" else -3)) if submission == "submitted" else None
            attempt_revision = m.AssessmentAttemptRevision.objects.create(attempt=attempt, sequence=1, origin="local",
                author=instructor.user, participation_state="excused" if state == "excused" else "expected",
                submission_state=submission, submitted_at=submitted, due_context="definition",
                late_state=state if state in ("on_time", "late") else "unknown")
            m.AssessmentAttempt.objects.filter(pk=attempt.pk).update(current_revision=attempt_revision)
            attempts[attempt_revision.pk] = observed
        if mark is not None or state == "on_time":
            canonical = m.AssessmentResult.objects.create(institution=inst, participation=participation)
            record = m.AssessmentResultRevision.objects.create(result=canonical, sequence=1, origin="local",
                author=instructor.user, definition_revision=exact, attempt_revision=attempt_revision,
                result_state="graded" if mark is not None else "not_graded", authority_state="official",
                score_kind="numeric", raw_score=mark, maximum_score=maximum,
                graded_at=due(day) + timedelta(days=1) if mark is not None else None)
            m.AssessmentResult.objects.filter(pk=canonical.pk).update(current_revision=record)
            if mark is not None:
                academic_publication.publish_grade(actor=instructor.user, institution_id=inst.pk, offering_id=mixed.pk,
                    enrollment_id=enrollment.pk, revision_id=record.pk, action="release", expected_event_id=None,
                    request_id=uuid4(), reason="Fictional EP-024 release")
            if position == 1 and title == "Foundations quiz":
                questions[record.pk] = [
                    {"question": "q1", "skill": "Trace execution", "score": 9, "maximum": 10},
                    {"question": "q2", "skill": "Trace execution", "score": 9, "maximum": 10},
                ]
            if position == 1 and title == "SQL laboratory 3":
                questions[record.pk] = [
                    {"question": "p1", "skill": "Trace execution", "score": 0, "maximum": 15},
                    {"question": "p2", "skill": "Query formulation", "score": 18, "maximum": 20},
                ]
settings.V3_TEACHER_EVIDENCE_CONTEXT[(inst.pk, mixed.pk)] = {
    "assessments": pins, "weights": list(pins), "future": upcoming_dates, "verified_attempts": attempts,
    "benchmark_policy": DEMO_POLICY, "verified_questions": questions,
    "local_label": "Fictional EP-024 canonical fixture",
}
