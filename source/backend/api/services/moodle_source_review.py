"""Internal, disposable-only review intake for the Moodle authority contract."""
import json
import re
from hashlib import sha256
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.utils import timezone

from ..models import ExternalOfferingIdentity, Institution
from ..offline_assessment import moodle_authority as authority, moodle_staging as staging
from ..source_review_models import MoodleSourceReviewDecision, MoodleSourceReviewPacket, MoodleSourceReviewReceipt
from . import evidence_review as review, moodle_evidence_bridge
from .integrations import _audit, _operator, lock_evidence_scope

RUN = "72c-early-close"
MODULES = (1, 2, 3)
INSTITUTION, SOURCE, COURSE, CONTEXT, OFFERING = staging.SCOPE
DECISIONS = frozenset({"reject", "reconcile"})


class DecisionConflict(Exception):
    """The reviewer must inspect the current packet and decision history."""


@dataclass(frozen=True)
class RunAttestation:
    run: str
    moodle_user_id: int
    moodle_username: str
    edupulse_username: str
    membership_id: int
    enrollment_id: int
    reference: str


@dataclass(frozen=True)
class AttemptReceipts:
    module: int
    attempt_id: int
    started_seq: int
    grade_seq: int
    submitted_seq: int
    reconciled_seq: int


@dataclass(frozen=True)
class LedgerProvenance:
    sequence: int
    head: str
    receipts: tuple[AttemptReceipts, ...]


def _isolated_target():
    if settings.SETTINGS_MODULE == "api.workflow_innodb_test_settings":
        from ..workflow_innodb_test_settings import check_target

        check_target(connection)
        return
    moodle_evidence_bridge._isolated_target(mysql_database="edupulse_72c3_test")


def _require_attestation(attestation):
    review._require(type(attestation) is RunAttestation and
                    (attestation.run, attestation.moodle_user_id, attestation.moodle_username,
                     attestation.edupulse_username, attestation.membership_id, attestation.enrollment_id) ==
                    (RUN, 5, "evidence.fixture.a", "demo.student", 3, 1)
                    and all(type(i) is int for i in (attestation.moodle_user_id, attestation.membership_id,
                                                   attestation.enrollment_id))
                    and isinstance(attestation.reference, str) and
                    re.fullmatch(r"[A-Za-z0-9_.:/ -]{1,120}", attestation.reference)
                    and bool(attestation.reference.strip()), "Exact run-scoped attestation required.")


def _selected(snapshot, provenance):
    review._require(type(provenance) is LedgerProvenance and type(provenance.sequence) is int
                    and provenance.sequence > 0 and isinstance(provenance.head, str)
                    and re.fullmatch("[0-9a-f]{64}", provenance.head)
                    and type(provenance.receipts) is tuple and len(provenance.receipts) == len(MODULES)
                    and all(type(item) is AttemptReceipts for item in provenance.receipts),
                    "Verified ledger references required.")
    refs = {item.module: item for item in provenance.receipts}
    review._require(set(refs) == set(MODULES), "Ledger receipt scope mismatch.")
    seen = set()
    selected = {}
    for observation in snapshot.records:
        _, module, student = observation.key
        if module not in MODULES or student != 5:
            continue
        facts = json.loads(observation.facts_json)
        row, result, ref = facts["record"], facts["result"], refs[module]
        attempts = row["attempts"]
        review._require(result["state"] == "published" and len(attempts) == 1
                        and attempts[0]["state"] == "finished" and attempts[0]["sequence"] == 1
                        and attempts[0]["id"] == ref.attempt_id and attempts[0]["finished_at"] is not None,
                        "A published result and matching finished attempt are required.")
        sequences = (ref.started_seq, ref.grade_seq, ref.submitted_seq, ref.reconciled_seq)
        review._require(type(ref.module) is int and type(ref.attempt_id) is int
                        and all(type(i) is int and 0 < i <= provenance.sequence for i in sequences)
                        and ref.started_seq < min(ref.grade_seq, ref.submitted_seq)
                        and max(ref.grade_seq, ref.submitted_seq) < ref.reconciled_seq
                        and len(set(sequences)) == len(sequences) and not seen.intersection(sequences),
                        "Lifecycle receipt sequence mismatch.")
        seen.update(sequences)
        selected[module] = (observation.digest, facts)
    review._require(set(selected) == set(MODULES), "Incomplete review-packet scope.")
    return selected


def _binding(scope, offered_id, binding_id=None):
    review._require(scope.code == INSTITUTION and offered_id == OFFERING, "Review-packet scope mismatch.")
    if binding_id is None:
        binding_id = ExternalOfferingIdentity.objects.filter(target_id=offered_id, record__source_id=SOURCE,
            record__external_id=str(COURSE), record__entity_type="course_offering",
            record__source_context="").values_list("pk", flat=True).first()
    binding, _ = review._course(scope, binding_id, COURSE, extra_resource="assessment_results")
    review._require(binding.target_id == offered_id and binding.record.source_id == SOURCE
                    and binding.record.source.namespace == "moodle-local-sandbox", "Review-packet binding mismatch.")
    return binding


def _source_scope(scope, binding):
    return {
        "docker_project": "edupulse-72b3",
        "institution_id": scope.pk,
        "institution_code": scope.code,
        "source_id": binding.record.source_id,
        "source_record_id": binding.record_id,
        "course_binding_id": binding.pk,
        "offering_id": binding.target_id,
        "course_id": COURSE,
        "context_id": CONTEXT,
    }


def receive(*, actor, institution_id, offering_id, envelope, attestation, provenance):
    """Receive one validated envelope and return three packet IDs in module order.

    The internal caller verifies the ledger and operator attestation at source.
    """
    _isolated_target()
    _require_attestation(attestation)
    try:
        # Take ownership of the JSON before validation and bound the stored payload.
        encoded = json.dumps(envelope, allow_nan=False)
        review._require(len(encoded) <= 256 * 1024, "Authority envelope exceeds the intake limit.")
        envelope = json.loads(encoded)
        received = int(timezone.now().timestamp())
        snapshot = authority.validate(envelope, scope=staging.SCOPE, retrieved_at=received)
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise ValidationError("Invalid Moodle authority envelope.") from None
    selected = _selected(snapshot, provenance)
    with transaction.atomic():
        operator, scope = _operator(actor, Institution(pk=institution_id))
        binding = _binding(scope, offering_id)
        attested = {**asdict(attestation), "assurance": "operator_attested"}
        source_scope = _source_scope(scope, binding)
        lineage = {**asdict(provenance), "scope": source_scope}
        packets, pending = {}, {}
        for module in MODULES:
            content, facts = selected[module]
            logical = staging.digest([RUN, scope.pk, SOURCE, COURSE, CONTEXT, offering_id, module,
                                      attestation.moodle_user_id, "effective_grade"])
            versions = MoodleSourceReviewPacket.objects.select_for_update().filter(identity_key=logical)
            original = versions.select_related("receipt").order_by("pk").first()
            review._require(not original or (original.receipt.attestation == attested
                            and original.receipt.provenance["scope"] == source_scope), "Existing packet scope changed.")
            packet_id = versions.filter(content_digest=content).values_list("pk", flat=True).first()
            if packet_id:
                packets[module] = packet_id
            else:
                pending[module] = (logical, content, facts)
        if pending:
            receipt = MoodleSourceReviewReceipt.objects.create(
                course_binding=binding, received_by=operator, run=RUN, envelope=envelope,
                receipt_digest=staging.digest([scope.pk, binding.pk, envelope, attested, lineage]),
                attestation=attested, provenance=lineage,
                observed_at=datetime.fromtimestamp(snapshot.observed_at, UTC),
                retrieved_at=datetime.fromtimestamp(snapshot.retrieved_at, UTC),
            )
            for module, (logical, content, facts) in pending.items():
                packets[module] = MoodleSourceReviewPacket.objects.create(receipt=receipt, module_id=module,
                    identity_key=logical, content_digest=content, facts=facts).pk
        return tuple(packets[module] for module in MODULES)


def _context(actor, institution_id, offering_id, packet_id):
    scope = lock_evidence_scope(institution_id)
    if not scope or scope.code != INSTITUTION or offering_id != OFFERING:
        raise PermissionDenied("Institutional evidence authority required.")
    grant = review._reviewer_grant(actor, scope, offering_id)
    packet = MoodleSourceReviewPacket.objects.select_for_update().select_related("receipt").filter(
        pk=packet_id, receipt__course_binding__record__source__institution=scope,
        receipt__course_binding__target_id=offering_id,
    ).first()
    if not packet:
        raise PermissionDenied("Packet outside institutional review scope.")
    binding = _binding(scope, offering_id, packet.receipt.course_binding_id)
    review._require(packet.receipt.provenance["scope"] == _source_scope(scope, binding), "Packet source scope changed.")
    return scope, packet, grant


def inspect_packet(*, actor, institution_id, offering_id, packet_id):
    _isolated_target()
    with transaction.atomic():
        scope, packet, _ = _context(actor, institution_id, offering_id, packet_id)
        receipt = packet.receipt
        row, result, coverage = (packet.facts[key] for key in ("record", "result", "coverage"))
        attempt = row["attempts"][0]
        family, conflicting = _family_version(packet)
        return {
            "packet_id": packet.pk, "contract": authority.CONTRACT, "run": receipt.run,
            "institution_id": scope.pk, "source_id": SOURCE, "offering_id": offering_id,
            "course_id": COURSE, "context_id": CONTEXT, "module_id": packet.module_id,
            "activity_id": row["activity_id"], "attempt_id": attempt["id"], "attempt": attempt,
            "grade_item_id": result["grade_item_id"], "grade_row_id": result["grade_row_id"],
            "score": row["effective_score"], "maximum_score": 100,
            "release_state": result["state"], "published_at": result["published_at"],
            "provider_revision": result["provider_revision"], "historical_interval": coverage["historical_interval"],
            "coverage": coverage, "observed_at": receipt.observed_at, "retrieved_at": receipt.retrieved_at,
            "identity": receipt.attestation, "provenance": receipt.provenance,
            "source_digest": row["source_revision"], "content_digest": packet.content_digest,
            "received": True, "review_eligible": True, "approval_ready": False, "canonical_applied": False,
            "blocking_reasons": ("review_only", "historical_coverage_unknown", "first_publication_unknown",
                                 "provider_revision_unknown", "run_scoped_identity_only"),
            "requires_reconciliation": conflicting, "family_version": family,
            "decisions": [{"id": decision.pk, "decision": decision.decision, "created_at": decision.created_at,
                           "reviewer": decision.reviewer.get_full_name() or decision.reviewer.username}
                          for decision in MoodleSourceReviewDecision.objects.filter(packet=packet)
                          .select_related("reviewer").order_by("pk")],
        }


def _family_version(packet):
    versions = tuple(MoodleSourceReviewPacket.objects.filter(identity_key=packet.identity_key)
                     .order_by("pk").values_list("pk", "content_digest"))
    return sha256(json.dumps(versions).encode()).hexdigest(), len(versions) > 1


def _record_decision(actor, scope, packet, grant, decision):
    result = MoodleSourceReviewDecision.objects.create(packet=packet, reviewer=actor, authority=grant, decision=decision)
    _audit(actor, scope, result, "evidence.source_review_" + decision, "moodle_source_review_decision")
    return result


def decide(*, actor, institution_id, offering_id, packet_id, expected_digest, decision):
    _isolated_target()
    review._require(isinstance(decision, str) and decision in DECISIONS, "Only reject or reconcile is supported.")
    with transaction.atomic():
        scope, packet, grant = _context(actor, institution_id, offering_id, packet_id)
        review._require(expected_digest == packet.content_digest, "Packet version mismatch.")
        return _record_decision(actor, scope, packet, grant, decision).pk


@transaction.atomic
def confirm_decision(*, actor, institution_id, offering_id, packet_id, expected_digest,
                     expected_family, expected_head, decision):
    _isolated_target()
    review._require(isinstance(decision, str) and decision in DECISIONS, "Only reject or reconcile is supported.")
    scope, packet, grant = _context(actor, institution_id, offering_id, packet_id)
    family, conflicting = _family_version(packet)
    if expected_digest != packet.content_digest or expected_family != family:
        raise DecisionConflict
    latest = list(MoodleSourceReviewDecision.objects.select_for_update().filter(packet=packet).order_by("-pk")[:2])
    head = latest[0] if latest else None
    if expected_head != (head.pk if head else None):
        prior = latest[1].pk if len(latest) > 1 else None
        if head and prior == expected_head and head.decision == decision and head.reviewer_id == actor.pk:
            return head.pk, False
        raise DecisionConflict
    if (head and (head.decision == "reject" or head.decision == decision)) or (conflicting and decision != "reconcile"):
        raise DecisionConflict
    return _record_decision(actor, scope, packet, grant, decision).pk, True
