"""Scope and version the institutional authorization for a single Moodle course."""
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, transaction
from django.utils import timezone

from ..models import AuditEvent, ExternalOfferingIdentity, ManagedMoodleAutomationPolicy, ManagedMoodleAutomationRun
from . import managed_moodle as connection, managed_moodle_mapping as mapping
from . import managed_moodle_import as sync, managed_moodle_publication as publication
from .managed_moodle_transport import ManagedReader
from .managed_moodle_contract import read
from .moodle import MoodleUnavailable


@transaction.atomic
def change_policy(*, actor, institution, course_id, expected_version, mode,
                  interval_minutes=15, maximum_proof_age_minutes=5):
    actor, institution = connection.authorize(actor, institution)
    row = mapping.verified_row(institution, lock=True)
    source = mapping.active_source(row, lock=True)
    course = ExternalOfferingIdentity.objects.select_for_update().filter(
        record__source=source, record__external_id=str(course_id), record__source_context="moodle:course",
        target__academic_term__institution=institution,
    ).first()
    if (not course or not row.installation_id or mode not in ManagedMoodleAutomationPolicy.Mode.values
            or not 5 <= interval_minutes <= 1440 or not 1 <= maximum_proof_age_minutes <= 5):
        raise connection.ConnectionConflict("Invalid or unsupported Moodle automation policy scope.")
    previous = ManagedMoodleAutomationPolicy.objects.filter(connection=row, course=course).order_by("-version").first()
    if expected_version != (previous.version if previous else 0):
        raise connection.ConnectionConflict("Moodle automation policy changed.")
    if mode == ManagedMoodleAutomationPolicy.Mode.AUTOMATIC:
        if not getattr(settings, "MOODLE_SOURCE_AUTOMATION_ACTIVATION_ENABLED", False):
            raise connection.ConnectionConflict("Automatic grade publication has not been activated.")
        publication.assert_rehearsal_scope(row, course, expected_version + 1, interval_minutes, maximum_proof_age_minutes)
        reader = ManagedReader(row.url, connection.decrypt(row))
        read(reader, row.installation_id, version=3)
    policy = ManagedMoodleAutomationPolicy.objects.create(
        connection=row, course=course, actor=actor, version=expected_version + 1, mode=mode,
        installation_id=row.installation_id, connection_version=row.version, mapping_version=row.mapping_version,
        interval_minutes=interval_minutes, maximum_proof_age_minutes=maximum_proof_age_minutes,
    )
    AuditEvent.objects.create(institution=institution, actor=actor, action="moodle.automation.policy",
                              object_type="managedmoodleautomationpolicy", object_id=str(policy.pk))
    return policy


@transaction.atomic
def claim(policy, slot, now):
    actor, institution = connection.authorize(policy.actor, policy.connection.institution)
    row = mapping.verified_row(institution, lock=True)
    publication.assert_policy(policy, row, mapping.active_source(row, lock=True))
    runs = ManagedMoodleAutomationRun.objects.filter(policy=policy)
    run = runs.filter(slot=slot).first()
    if runs.filter(status="running", started_at__gt=now - timedelta(minutes=10)).exists():
        return None
    if run is None:
        return runs.create(policy=policy, slot=slot, started_at=now, status="running")
    if run.status == "completed" or run.attempts >= 3 or (
            run.finished_at and now - run.finished_at < timedelta(minutes=1)):
        return None
    run.attempts += 1
    run.started_at = now
    run.finished_at = None
    run.status = "running"
    run.failure = ""
    run.save(update_fields=["attempts", "started_at", "finished_at", "status", "failure"])
    return run


def execute(policy, *, slot=None):
    now = timezone.now()
    slot = slot or f"scheduled:{int(now.timestamp()) // (policy.interval_minutes * 60)}"
    run = claim(policy, slot, now)
    if not run:
        return None
    institution = policy.connection.institution
    scope = {"actor": policy.actor, "institution": institution, "course_id": policy.course.record.external_id}
    commit = None
    try:
        preview = sync.create_preview(**scope)
        with transaction.atomic():
            candidate = sync.confirm(**scope, preview_id=preview.pk, digest=preview.digest, automation_policy=policy)
            outcomes = publication.publish_commit(policy=policy, commit=candidate)
        commit = candidate
    except (MoodleUnavailable, connection.ConnectionConflict, PermissionDenied, ValidationError, DatabaseError) as error:
        ManagedMoodleAutomationRun.objects.filter(pk=run.pk, attempts=run.attempts).update(
            status="failed", finished_at=timezone.now(), failure=type(error).__name__, sync_commit=commit)
    else:
        ManagedMoodleAutomationRun.objects.filter(pk=run.pk, attempts=run.attempts).update(
            status="completed", finished_at=timezone.now(), outcomes=outcomes, sync_commit=commit)
    run.refresh_from_db()
    return run
