"""Atomic, one-time EP-015 fictional baseline bootstrap."""
from datetime import datetime, timezone as utc
import json
from pathlib import Path
import sys

from django.contrib.auth.password_validation import validate_password
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from api import models as m
from api.award_final_settings import verify_database
from api.award_semester import digest
from api.services.award_schedule_import import import_schedule, load_schedule
from api.services.award_semester_import import import_semester, load_semester
from api.services.award_sync import current_checkpoint

FIXTURES = Path(__file__).resolve().parents[1] / "award-fixtures"
RELEASE_CUT = datetime(2026, 11, 26, 12, tzinfo=utc.utc)
SCHEDULE_SHA256 = "ef4fa4ff6f1a4fe5e1fc0c643d9abd726ecd7e28cbb39947a6973e511ac7b0c8"


@transaction.atomic
def bootstrap():
    verify_database()
    academic = load_semester(FIXTURES / "semester.json")
    schedule = load_schedule(FIXTURES / "schedule-v1.json")
    credentials = json.load(sys.stdin)
    aliases = {p["id"] for p in academic["people"]}
    if digest(schedule) != SCHEDULE_SHA256 or not isinstance(credentials, dict) or set(credentials) != aliases or len(aliases) != 34:
        raise ValueError("Unexpected schedule or fictional account allowlist.")
    x = MigrationExecutor(connection)
    if (x.migration_plan(x.loader.graph.leaf_nodes()) or m.Institution.objects.exists() or m.User.objects.exists()
            or m.AwardSemesterReceipt.objects.exists()):
        raise ValueError("The migrated final database must be empty before bootstrap.")
    receipt = import_semester(academic, recorded_through=RELEASE_CUT)
    grants = m.AcademicPublicationGrant.objects.filter(offering__academic_term__institution=receipt.source.institution)
    if set(grants.values_list("offering__course_code", "membership__user__username")) != {
        ("CALC202", "award-sem-teacher-1"), ("PROG101", "award-sem-teacher-2"), ("DATA201", "award-sem-teacher-3"),
    }:
        raise ValueError("Unexpected canonical import authority.")
    # The three required authority rows back the seeded release FK. They never
    # authorize a post-bootstrap action. Close them before this transaction commits.
    if grants.filter(revoked_at__isnull=True).update(revoked_at=timezone.now()) != 3:
        raise ValueError("The exact canonical import authorities could not be closed.")
    for user in m.User.objects.filter(username__in=aliases):
        validate_password(credentials[user.username], user)
        user.set_password(credentials[user.username])
        user.save(update_fields=["password"])
    timetable = import_schedule(receipt.pk, schedule)
    roles = {role: m.InstitutionMembership.objects.filter(institutional_role=role).count()
             for role in ("student", "teacher", "institution_admin")}
    counts = tuple(obj.objects.count() for obj in (
        m.CourseOffering, m.Enrollment, m.AssessmentAttempt, m.AssessmentResult,
        m.AssessmentResultRevision, m.GradePublicationEvent, m.AwardClassSession, m.AwardClassException,
    ))
    if (roles != {"student": 30, "teacher": 3, "institution_admin": 1}
            or counts != (3, 66, 660, 640, 640, 440, 6, 2) or current_checkpoint(receipt) != "midterm"):
        raise ValueError("Canonical import differs from the final Midterm baseline.")
    print(json.dumps({"institution": receipt.source.institution_id, "semester": receipt.pk,
                      "schedule": timetable.pk, "counts": counts, "roles": roles, "active_grants": 0}))
