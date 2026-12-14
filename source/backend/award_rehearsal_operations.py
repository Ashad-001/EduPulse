"""One-time rehearsal bootstrap through the pinned Award source importer."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.db.migrations.executor import MigrationExecutor
from django.db import connection

from api import models as m
from api.award_rehearsal_settings import verify_database
from api.services.award_semester_import import import_semester, load_semester

ACCOUNTS = {
    "award-sem-teacher-1", "award-sem-student-21", "award-sem-admin",
    "award-sem-teacher-2", "award-sem-student-23",
}
FIXTURE = Path(__file__).resolve().parents[1] / "award-fixtures" / "semester.json"
RECORDED_THROUGH = datetime(2026, 11, 26, 12, tzinfo=timezone.utc)


@transaction.atomic
def bootstrap():
    verify_database()
    credentials = json.load(sys.stdin)
    if set(credentials) != ACCOUNTS or not all(isinstance(value, str) for value in credentials.values()):
        raise ValueError("The rehearsal requires its exact fictional account allowlist.")
    executor = MigrationExecutor(connection)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()) or m.Institution.objects.exists() or m.User.objects.exists():
        raise ValueError("The migrated rehearsal database must be empty before bootstrap.")
    receipt = import_semester(load_semester(FIXTURE), recorded_through=RECORDED_THROUGH)
    for account in m.User.objects.filter(username__in=ACCOUNTS):
        validate_password(credentials[account.username], account)
        account.set_password(credentials[account.username])
        account.save(update_fields=["password"])
    admin = m.User.objects.get(username="award-sem-admin")
    grants = list(m.AcademicPublicationGrant.objects.select_related("membership__user", "offering").order_by("pk"))
    if len(grants) != 3 or not all(grant.offering_id == index for index, grant in enumerate(grants, 1)):
        raise ValueError("The exact three rehearsal grant scopes are required.")
    for grant in grants:
        audit = m.AuditEvent.objects.create(
            institution=receipt.source.institution, actor=admin, action="award.rehearsal.publication_authorized",
            object_type="academicpublicationgrant", object_id=str(grant.pk),
            metadata={"course_offering_id": grant.offering_id, "membership_id": grant.membership_id},
        )
        print("Publication grant", grant.pk, grant.membership.user.username, grant.offering.title,
              grant.starts_at.isoformat(), grant.expires_at.isoformat(), "audit", audit.pk)
    counts = tuple(model.objects.count() for model in (
        m.AssessmentAttempt, m.AssessmentResult, m.AssessmentResultRevision, m.GradePublicationEvent,
        m.AwardSupportMessage, m.AwardSyncReceipt, m.AwardGradeUpdate,
    ))
    if counts != (660, 640, 640, 440, 0, 0, 0):
        raise ValueError("The imported rehearsal differs from the Midterm baseline.")
    print("Rehearsal Midterm baseline verified", counts)
