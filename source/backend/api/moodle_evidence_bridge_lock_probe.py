"""Concurrency probe for a freshly migrated disposable 72B.9 schema only."""
from unittest.mock import patch

from django.db import connection

from .evidence_review_lock_probe import race
from .models import AssessmentAttempt, AssessmentResult, AuditEvent, MoodleEvidenceApplicationReservation, MoodleEvidenceObservation
from .moodle_evidence_bridge_fixture import BridgeFixture
from .services import evidence_review, integrations, moodle_evidence_bridge


def run():
    if connection.vendor != "mysql":
        raise RuntimeError("InnoDB probe requires the disposable MySQL target.")
    moodle_evidence_bridge._isolated_target()
    fixture = BridgeFixture()
    fixture.prepare()
    mapping = fixture.student_maps[5]
    record, target = mapping.record, mapping.target

    def reverse():
        return integrations.reverse_membership_mapping(actor=fixture.operator, institution=fixture.institution,
            mapping_id=mapping.pk, record_id=record.pk, source_id=fixture.source.pk,
            external_id="5", source_context="", target_id=target.pk, apply=True)

    race(reverse, fixture.stage)
    assert not MoodleEvidenceObservation.objects.exists()
    assert not type(mapping).objects.filter(pk=mapping.pk).exists()
    print("PASS reversal wins; concurrent bridge stages no observations", flush=True)

    mapping = integrations.map_external_record(actor=fixture.operator, institution=fixture.institution,
        record=record, target=target)
    ids = race(fixture.stage, reverse)
    assert set(ids) == set(fixture.stage())
    assert type(mapping).objects.filter(pk=mapping.pk).exists()
    print("PASS bridge wins; concurrent reversal refuses dependent history and replay is idempotent", flush=True)

    row = MoodleEvidenceObservation.objects.get(mapping__module_id=1, kind="result", evidence_ready=True)
    scope = dict(actor=fixture.reviewer, institution_id=fixture.institution.pk, observation_id=row.pk)
    with patch("django.utils.timezone.now", return_value=fixture.now):
        review = evidence_review.decide(**scope, expected_scope_version=row.scope_version,
            expected_observation_key=row.observation_key, decision="approve")

        def reserve():
            return evidence_review.reserve_application(**scope, review_id=review.pk)

        race(reserve, reserve)
    assert MoodleEvidenceApplicationReservation.objects.count() == 1
    assert AuditEvent.objects.filter(action="evidence.application_reserved").count() == 1
    assert not AssessmentAttempt.objects.exists() and not AssessmentResult.objects.exists()
    print("PASS concurrent reservations produce one reservation, one audit event and zero canonical records", flush=True)
