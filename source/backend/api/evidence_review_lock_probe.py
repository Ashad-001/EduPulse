"""Two-connection verification for the disposable 72B.3 InnoDB instance."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from django.core.exceptions import ValidationError
from django.db import connection, connections, transaction

from .models import AuditEvent, MoodleEvidenceApplicationReservation
from .services import integrations


def check_target():
    cfg = connection.settings_dict
    if (connection.vendor, cfg["HOST"], str(cfg["PORT"]), cfg["NAME"]) != (
        "mysql", "127.0.0.1", "3392", "edupulse_72b8_test"
    ):
        raise RuntimeError("Unexpected evidence verification target.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT @@hostname, VERSION(), @@default_storage_engine")
        host, version, engine = cursor.fetchone()
    if (host, engine) != ("edupulse-72b3-lockdb", "InnoDB") or not version.startswith("8.0.44"):
        raise RuntimeError("Unexpected evidence verification server.")


def race(first, second):
    ready, starting, finished, release = (Event() for _ in range(4))

    def hold():
        try:
            with transaction.atomic():
                value = first()
                ready.set()
                if not release.wait(10):
                    raise RuntimeError("Lock check timed out.")
                return value
        finally:
            connections.close_all()

    def contend():
        try:
            starting.set()
            second()
            return "unexpected_success"
        except ValidationError:
            return "refused"
        finally:
            finished.set()
            connections.close_all()

    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(hold)
        try:
            assert ready.wait(10)
            b = pool.submit(contend)
            assert starting.wait(5)
            assert not finished.wait(0.4), "Competing operation did not wait."
        finally:
            release.set()
        value = a.result(timeout=10)
        assert b.result(timeout=10) == "refused"
        return value


def run():
    from .tests_evidence_review import EvidenceReviewTests

    check_target()
    fixture = EvidenceReviewTests()
    fixture.setUp()
    mapping = fixture.student_map

    def reverse():
        return integrations.reverse_membership_mapping(actor=fixture.operator, institution=fixture.scope,
            mapping_id=mapping.pk, record_id=mapping.record_id, source_id=fixture.source.pk,
            external_id="5", source_context="", target_id=fixture.student.pk, apply=True)

    observation = race(fixture.observe, reverse)
    assert type(mapping).objects.filter(pk=mapping.pk).exists()
    print("PASS InnoDB staging blocks concurrent exact mapping reversal", flush=True)
    review = fixture.decide(observation)
    race(lambda: fixture.reserve(observation, review), lambda: fixture.reserve(observation, review))
    assert MoodleEvidenceApplicationReservation.objects.filter(observation=observation).count() == 1
    assert AuditEvent.objects.filter(action="evidence.application_reserved").count() == 1
    print("PASS InnoDB simultaneous reservations produce one reservation and audit event", flush=True)
