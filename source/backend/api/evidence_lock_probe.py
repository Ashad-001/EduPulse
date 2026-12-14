"""Synthetic two-connection probe for the Task 72B.3 disposable schema only."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connection, connections, transaction
from django.core.exceptions import ValidationError

from .models import AcademicRecordProvenance, AuditEvent, ExternalMembershipIdentity, Institution, InstitutionMembership
from .services import integrations


def run():
    cfg = connection.settings_dict
    if (connection.vendor, cfg["HOST"], str(cfg["PORT"]), cfg["NAME"]) != (
        "mysql", "127.0.0.1", "3392", "edupulse_72b3_lock"
    ):
        raise RuntimeError("Unexpected evidence test database")
    with connection.cursor() as cursor:
        cursor.execute("SELECT @@hostname, VERSION(), @@default_storage_engine")
        host, version, engine = cursor.fetchone()
        if (host, engine) != ("edupulse-72b3-lockdb", "InnoDB") or not version.startswith("8.0.44"):
            raise RuntimeError("Unexpected evidence test server")
    user = get_user_model()
    run_id = uuid4().hex[:10]
    actor = user.objects.create_superuser(username=f"isolated-operator-{run_id}", password=None, role="admin")
    institution = Institution.objects.create(code=f"TEST72B3-{run_id}", name="Synthetic lock test")
    source = integrations.register_source(actor=actor, institution=institution, namespace="synthetic",
                                          display_name="Synthetic", category="lms")
    scope = dict(actor=actor, institution=institution)
    for writer_first in (True, False):
        member = InstitutionMembership.objects.create(
            institution=institution, user=user.objects.create_user(username=f"student-{writer_first}-{run_id}"),
            institutional_role="student",
        )
        record = integrations.register_external_record(**scope, source=source, entity_type="membership",
                                                       external_id=f"synthetic-{writer_first}")
        mapping = integrations.map_external_record(**scope, record=record, target=member)
        ready, competing, finished, release = (Event() for _ in range(4))

        def writer():
            integrations.lock_evidence_scope(institution.pk)
            if not ExternalMembershipIdentity.objects.filter(pk=mapping.pk, target=member).exists():
                return "missing"
            AcademicRecordProvenance.objects.create(institution=institution, membership=member, origin="unknown")
            return "written"

        def reverse():
            try:
                integrations.reverse_membership_mapping(
                    **scope, mapping_id=mapping.pk, record_id=record.pk, source_id=source.pk,
                    external_id=record.external_id, source_context="", target_id=member.pk, apply=True,
                )
            except ValidationError:
                return "refused"
            return "reversed"

        def first():
            try:
                with transaction.atomic():
                    result = (writer if writer_first else reverse)()
                    ready.set()
                    assert release.wait(10), "Timed out holding institution lock"
                    return result
            finally:
                connections.close_all()

        def second():
            try:
                with transaction.atomic():
                    competing.set()
                    return (reverse if writer_first else writer)()
            finally:
                finished.set()
                connections.close_all()

        with ThreadPoolExecutor(2) as pool:
            a = pool.submit(first)
            try:
                assert ready.wait(10), "First transaction did not reach lock checkpoint"
                b = pool.submit(second)
                assert competing.wait(5)
                assert not finished.wait(0.4), "Competing transaction did not wait"
            finally:
                release.set()
            assert (a.result(timeout=10), b.result(timeout=10)) == (
                ("written", "refused") if writer_first else ("reversed", "missing")
            )
        assert ExternalMembershipIdentity.objects.filter(pk=mapping.pk).exists() == writer_first
        assert AcademicRecordProvenance.objects.filter(membership=member).exists() == writer_first
        assert AuditEvent.objects.filter(action="external_identity.reversed", object_id=str(mapping.pk)).count() == (0 if writer_first else 1)
        assert type(record).objects.filter(pk=record.pk).exists()
        print("Writer first passed" if writer_first else "Reversal first passed", flush=True)
    # Reverse the unencumbered row in an outer transaction and force rollback.
    replacement = integrations.map_external_record(**scope, record=record, target=member)
    with transaction.atomic():
        integrations.reverse_membership_mapping(
            **scope, mapping_id=replacement.pk, record_id=record.pk, source_id=source.pk,
            external_id=record.external_id, source_context="", target_id=member.pk, apply=True,
        )
        assert not ExternalMembershipIdentity.objects.filter(pk=replacement.pk).exists()
        assert AuditEvent.objects.filter(action="external_identity.reversed", object_id=str(replacement.pk)).exists()
        transaction.set_rollback(True)
    assert ExternalMembershipIdentity.objects.filter(pk=replacement.pk).exists()
    assert not AuditEvent.objects.filter(action="external_identity.reversed", object_id=str(replacement.pk)).exists()
    print("Reversal and audit rolled back together", flush=True)
