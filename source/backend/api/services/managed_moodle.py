"""Versioned configuration only; connector operations never write academic records."""
import json

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from ..institutional_access import require_admin, resolve_scope
from ..models import AuditEvent, Institution, InstitutionMembership, ManagedMoodleConnection
from .integrations import share_row
from .managed_moodle_transport import TOKEN, ManagedReader, discover_courses, endpoint, verify_service
from .managed_moodle_contract import verify_installation
from .moodle import MoodleUnavailable


class ConnectionConflict(Exception):
    pass


def current(institution, *, lock=False):
    rows = ManagedMoodleConnection.objects.filter(institution=institution)
    return (rows.select_for_update() if lock else rows).first()


def authorize(actor, institution):
    # Lock order for connector writes: institution, actor, membership,
    # connection, then source and mapping targets. Configuration and mapping
    # writes share the same exclusive connection lock.
    share_row(Institution, institution.pk)
    share_row(get_user_model(), actor.pk)
    scope, membership = resolve_scope(actor, institution.pk)
    share_row(InstitutionMembership, membership.pk)
    scope, membership = resolve_scope(actor, institution.pk)
    require_admin(membership)
    return actor, scope


def projection(row):
    return {
        "url": row.url if row else "",
        "version": row.version if row else 0,
        "status": row.status if row else "unconfigured",
        "last_successful_test": row.last_successful_test if row else None,
        "last_successful_sync": None,
        "source_id": row.source_id if row else None,
        "mapping_version": row.mapping_version if row else 0,
        "installation_id": str(row.installation_id) if row and row.installation_id else None,
        "evidence_profile": "metadata_v2" if row and row.installation_id else "bounded",
        "rich_evidence_available": getattr(settings, "MOODLE_MANAGED_EVIDENCE_ENABLED", False),
    }


def cipher():
    try:
        return Fernet(getattr(settings, "MOODLE_MANAGED_ENCRYPTION_KEY", ""))
    except (TypeError, ValueError):
        raise MoodleUnavailable("The Moodle credential store is unavailable.") from None


def association(row):
    return [row.institution_id, row.url, row.version]


def academic_options(row):
    return {"installation_id": row.installation_id} if row.installation_id else {}


def decrypt(row):
    try:
        institution_id, url, version, token = json.loads(cipher().decrypt(row.credential.encode("ascii")))
        if [institution_id, url, version] != association(row) or not TOKEN.fullmatch(token):
            raise ValueError
        return token
    except (InvalidToken, ValueError, TypeError):
        raise MoodleUnavailable("The saved Moodle credential is unavailable.") from None


def audit(actor, row, action):
    AuditEvent.objects.create(institution_id=row.institution_id, actor=actor, action="moodle.connection." + action,
                              object_type="moodle_connection", object_id=str(row.pk))


def require_version(row, version):
    if (row.version if row else 0) != version:
        raise ConnectionConflict("This connection changed. Reload its settings and try again.")


@transaction.atomic
def configure(*, actor, institution, url, token, version, installation_id=None):
    endpoint(url)
    if not TOKEN.fullmatch(token):
        raise MoodleUnavailable("Enter a valid Moodle web service token.")
    secret_box = cipher()
    actor, institution = authorize(actor, institution)
    row = current(institution, lock=True)
    require_version(row, version)
    if installation_id and not getattr(settings, "MOODLE_MANAGED_EVIDENCE_ENABLED", False):
        raise ConnectionConflict("The rich Moodle evidence profile is unavailable.")
    if installation_id and row and (row.installation_id or row.source_id) and row.installation_id != installation_id:
        raise ConnectionConflict("A bound source keeps its installation identity. Use separate onboarding for a replacement.")
    if row and row.source_id and row.url != url:
        raise ConnectionConflict("A bound source keeps its original address. A different installation requires a separate source onboarding review.")
    if row and row.status != "disconnected" and row.url != url:
        raise ConnectionConflict("Disconnect the current Moodle instance before changing its address.")
    rotating = bool(row and row.status != "disconnected")
    row = row or ManagedMoodleConnection(institution=institution)
    if row.url != url:
        row.last_successful_test = None
    row.url, row.version, row.status = url, version + 1, "configured"
    row.installation_id = row.installation_id or installation_id
    row.credential = secret_box.encrypt(json.dumps([*association(row), token]).encode()).decode()
    if row.pk:
        fields = ["url", "version", "status", "credential", "last_successful_test"]
        if installation_id:
            fields.append("installation_id")
        row.save(update_fields=fields)
    else:
        row.save(force_insert=True)
    audit(actor, row, "rotated" if rotating else "configured")
    return projection(row)


def enabled_row(institution, version=None, *, lock=False):
    row = current(institution, lock=lock)
    if version is not None:
        require_version(row, version)
    if not row or row.status == "disconnected" or not row.credential:
        raise ConnectionConflict("Configure a Moodle connection first.")
    return row


def test_connection(*, actor, institution, version):
    row = enabled_row(institution, version)
    failure = None
    try:
        if row.installation_id:
            reader = ManagedReader(row.url, decrypt(row))
            verify_installation(reader, reader.managed_site(), row.installation_id)
            verified = True
        else:
            verified = verify_service(row.url, decrypt(row))
        status = "authorized" if verified else "authenticated"
    except MoodleUnavailable as error:
        status = "test_failed"
        failure = str(error)
    with transaction.atomic():
        actor, institution = authorize(actor, institution)
        updated = enabled_row(institution, version, lock=True)
        updated.status = status
        if status == "authorized":
            updated.last_successful_test = timezone.now()
        updated.save(update_fields=["status", "last_successful_test"])
        audit(actor, updated, status)
        return projection(updated), failure


def courses(*, actor, institution):
    row = enabled_row(institution)
    if row.status != "authorized":
        raise ConnectionConflict("Test the connection and verify the Moodle service permissions first.")
    result = (discover_courses(row.url, decrypt(row), row.installation_id)
              if row.installation_id else discover_courses(row.url, decrypt(row)))
    with transaction.atomic():
        _, institution = authorize(actor, institution)
        if enabled_row(institution, row.version).status != "authorized":
            raise ConnectionConflict("The Moodle service must be verified again.")
    return result


@transaction.atomic
def disconnect(*, actor, institution, version):
    actor, institution = authorize(actor, institution)
    row = enabled_row(institution, version, lock=True)
    row.version += 1
    row.status = "disconnected"
    row.credential = ""
    row.save(update_fields=["version", "status", "credential"])
    audit(actor, row, "disconnected")
    return projection(row)
