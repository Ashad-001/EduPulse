"""Operator-approved fictional schedule. This catalog supplies no grades or academic authority."""
from datetime import datetime, timezone

INSTITUTION = "SYNTH-STUDENT-73"
USERNAME = "student73.demo"
TERM = "SYNTH-AUT26"
COURSES = (
    ("CALC101", "Calculus I", "Limits practice set", "Assignment", datetime(2026, 11, 30, 15, tzinfo=timezone.utc)),
    ("PROG101", "Programming Fundamentals", "Debugging lab", "Lab", datetime(2026, 12, 3, 15, tzinfo=timezone.utc)),
    ("DATA201", "Database Systems", "Query design exercise", "Assignment", datetime(2026, 12, 8, 15, tzinfo=timezone.utc)),
)


def upcoming_for(enrollment, now):
    from django.conf import settings
    from django.db import connection

    from .student_workspace import StudentAssessment

    db = connection.settings_dict
    if (settings.SETTINGS_MODULE, connection.vendor, db["HOST"], str(db["PORT"]), db["NAME"]) != (
        "api.student_demo_settings", "mysql", "127.0.0.1", "3392", "edupulse_73_student_demo"
    ):
        return ()
    course = enrollment.course_offering
    member = enrollment.membership
    if (member.user.username, member.institution.code, course.academic_term.code, course.section) != (
        USERNAME, INSTITUTION, TERM, "A"
    ) or course.academic_term.institution_id != member.institution_id:
        return ()
    return tuple(StudentAssessment(index, title, category, due_at=due)
                 for index, (code, name, title, category, due) in enumerate(COURSES, 1)
                 if course.course_code == code and course.title == name and now < due
                 and course.academic_term.start_date <= due.date() <= course.academic_term.end_date)
