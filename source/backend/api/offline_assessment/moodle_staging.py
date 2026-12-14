"""Pure, demo-only staging. Resolver and authority inputs belong to a trusted caller."""
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import hashlib
import json
import math
import re

from . import contracts as c
from ..offline_signals import engine

SCOPE = ("EDUPULSE-DEMO", 1, 2, 16, 1)
STUDENTS = {5: (3, 1), 6: (4, 3)}
ACTIVITIES = {1: ("quiz", 1), 2: ("quiz", 2), 3: ("quiz", 3), 4: ("assign", 1)}
POLICY = "edupulse-demo-trend-v1"
RECORD = set("""course_module_id activity_id student_id activity_type coverage submission_state
workflow result_state source_revision submission_id submission_sequence submitted_at effective_due_at
cutoff_at extension_due_at graded_at effective_score overridden attempts""".split())
ATTEMPT = {"id", "sequence", "state", "started_at", "finished_at"}
START = int(datetime(2026, 11, 23, 9, tzinfo=timezone.utc).timestamp())
END = int(datetime(2026, 11, 26, 12, tzinfo=timezone.utc).timestamp())
ASSIGN_START = START + 2 * 86400


class StagingError(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise StagingError(reason)


def epoch(value):
    return type(value) is int and 0 < value <= 253402300799


def iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat() if value is not None else None


def digest(value):
    data = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Binding:
    scope: tuple
    membership: int
    enrollment: int
    external_definition: tuple
    definition: c.Observation
    mapping_version: str
    verified: bool = False
    active: bool = False


@dataclass(frozen=True)
class Authority:
    """Attested facts independent of the v1 snapshot's observational coverage."""
    linked_attempt_id: int | None = None
    published_at: int | None = None
    source_updated_at: int | None = None
    complete_from: int | None = None
    complete_through: int | None = None
    obligation_verified: bool = False
    deadline_verified: bool = False
    exceptions_resolved: bool = False
    absence_verified: bool = False
    unpublished_verified: bool = False
    provider_revision: str | None = None
    evidence_id: str | None = None


@dataclass(frozen=True)
class Observation:
    scope: tuple
    key: tuple
    binding: Binding
    provider_digest: str
    version: str
    retrieved_at: int
    observed_at: int
    assessment_at: int | None
    publication_at: int | None
    policy_version: str
    submission: str
    result: str
    coverage: str
    validation: tuple
    state: str
    payload: str = field(repr=False)
    authority: Authority


def _record(row, observed_at, attempt_ids):
    require(type(row) is dict and row.keys() == RECORD, "unexpected_record_fields")
    module, student = row["course_module_id"], row["student_id"]
    require(type(module) is int and type(student) is int and module in ACTIVITIES and student in STUDENTS,
            "unapproved_identity")
    require(type(row["activity_id"]) is int and ACTIVITIES[module] == (row["activity_type"], row["activity_id"]),
            "activity_mismatch")
    require(isinstance(row["source_revision"], str) and re.fullmatch("[0-9a-f]{64}", row["source_revision"]),
            "invalid_provider_digest")
    for field in ("submission_id", "submission_sequence", "submitted_at", "effective_due_at",
                  "cutoff_at", "extension_due_at", "graded_at"):
        require(row[field] is None or epoch(row[field]), "invalid_optional_integer")
    require(all(row[field] is None or row[field] <= observed_at for field in ("submitted_at", "graded_at")),
            "future_event")
    require(row["coverage"] in ("unknown", "observed") and row["result_state"] in ("unknown", "ungraded", "published")
            and row["submission_state"] in ("unknown", "new", "draft", "submitted", "reopened")
            and row["workflow"] in ("unknown", "disabled", "notmarked", "inmarking", "readyforreview",
                                    "inreview", "readyforrelease", "released"), "invalid_state")
    score = row["effective_score"]
    if row["result_state"] == "published":
        require(type(score) in (int, float) and 0 <= score <= 100 and math.isfinite(score)
                and type(row["overridden"]) is bool, "invalid_published_score")
    else:
        require(score is None and row["overridden"] is None, "unpublished_score")
    require(row["submitted_at"] is None or (row["submission_state"] == "submitted" and row["submission_id"]),
            "submission_time_without_submission")
    require(row["submission_state"] != "submitted" or row["submission_id"] is not None,
            "submission_identity_missing")
    require((row["submission_id"] is None) == (row["submission_sequence"] is None), "submission_sequence_mismatch")
    attempts = row["attempts"]
    require(type(attempts) is list and len(attempts) <= 20, "attempt_limit")
    require((module == 4 and not attempts) or (module != 4 and row["submission_id"] is None
            and row["submission_state"] == "unknown"), "activity_evidence_mismatch")
    sequences = set()
    for attempt in attempts:
        require(type(attempt) is dict and attempt.keys() == ATTEMPT, "invalid_attempt_fields")
        require(all(epoch(attempt[k]) for k in ("id", "sequence", "started_at")), "invalid_attempt_identity")
        require(attempt["id"] not in attempt_ids and attempt["sequence"] not in sequences, "duplicate_attempt")
        require(attempt["state"] in ("finished", "inprogress", "overdue", "abandoned"), "invalid_attempt_state")
        finish = attempt["finished_at"]
        require(attempt["started_at"] <= observed_at and (finish is None or
                (epoch(finish) and attempt["started_at"] <= finish <= observed_at)), "invalid_attempt_time")
        attempt_ids.add(attempt["id"])
        sequences.add(attempt["sequence"])
    return module, student


def stage(snapshot, *, scope, retrieved_at, resolve, attest=None, attest_row=None):
    """Resolve exactly one typed binding per row; never use the attestation as a mapping."""
    require(type(scope) is tuple and scope == SCOPE and all(type(v) is int for v in scope[1:]), "scope_mismatch")
    require(type(snapshot) is dict and snapshot.keys() == {"schema_version", "course_id", "observed_at", "records"}
            and type(snapshot["schema_version"]) is int and snapshot["schema_version"] == 1
            and type(snapshot["course_id"]) is int and snapshot["course_id"] == 2, "snapshot_schema_or_scope")
    observed_at = snapshot["observed_at"]
    require(epoch(observed_at) and epoch(retrieved_at) and observed_at <= retrieved_at, "invalid_retrieval_time")
    records = snapshot["records"]
    require(type(records) is list and len(records) == 8, "incomplete_scope")
    seen, attempt_ids, submission_ids, evidence_ids, definitions, staged = set(), set(), set(), set(), {}, []
    for row in records:
        module, student = _record(row, observed_at, attempt_ids)
        key = (module, student)
        require(key not in seen, "duplicate_identity")
        seen.add(key)
        submission_id = row["submission_id"]
        require(submission_id is None or submission_id not in submission_ids, "duplicate_submission")
        if submission_id is not None:
            submission_ids.add(submission_id)
        candidates = tuple(resolve(module, student))
        require(len(candidates) == 1 and isinstance(candidates[0], Binding), "unresolved_or_ambiguous_mapping")
        binding = candidates[0]
        require(binding.scope == scope and binding.verified is True and binding.active is True
                and (binding.membership, binding.enrollment) == STUDENTS[student]
                and binding.external_definition == (*ACTIVITIES[module], module)
                and isinstance(binding.mapping_version, str) and 0 < len(binding.mapping_version) <= 128,
                "binding_mismatch")
        definition = binding.definition
        require(isinstance(definition, c.Observation)
                and definition.context.institution == SCOPE[0] and definition.context.source_identifier == "1"
                and definition.payload["contract"] == "assessment_definition.v1"
                and definition.identity_key is not None
                and definition.payload["identity"] == {"kind": "external",
                    "ref": {"context": row["activity_type"], "id": str(row["activity_id"])}}
                and definition.payload["offering_ref"] == {"context": "moodle-course", "id": "2"}
                and definition.payload["facts"]["category"] == ("assignment" if module == 4 else "quiz"),
                "definition_not_pinned")
        require(definitions.setdefault(module, definition.content_hash) == definition.content_hash,
                "conflicting_definition_revision")
        try:
            require(c.validate_definition(definition.payload, definition.context) == definition, "invalid_definition")
        except c.ContractError as error:
            raise StagingError("invalid_definition") from error
        if attest_row is not None:
            authority = attest_row(module, student, digest(row))
        else:
            authority = attest(module, student) if attest else Authority()
        require(isinstance(authority, Authority), "invalid_authority")
        entry = _stage_row(row, key, binding, authority, observed_at, retrieved_at)
        if authority.evidence_id is not None:
            require(authority.evidence_id not in evidence_ids, "duplicate_evidence_id")
            evidence_ids.add(authority.evidence_id)
        staged.append(entry)
    require(seen == {(m, s) for m in ACTIVITIES for s in STUDENTS}, "incomplete_scope")
    return tuple(staged)


def _stage_row(row, key, binding, authority, observed_at, retrieved_at):
    module, _ = key
    issues = []
    for value in (authority.published_at, authority.source_updated_at, authority.complete_from, authority.complete_through):
        require(value is None or (epoch(value) and value <= observed_at), "invalid_authority_time")
    require(authority.provider_revision is None or (
        isinstance(authority.provider_revision, str) and 0 < len(authority.provider_revision) <= 128),
        "invalid_provider_revision")
    require(authority.evidence_id is None or (
        isinstance(authority.evidence_id, str) and 0 < len(authority.evidence_id) <= 128),
        "invalid_evidence_identity")
    complete = authority.complete_from is not None and authority.complete_through is not None
    require(not complete or authority.complete_from <= authority.complete_through, "invalid_coverage_interval")
    coverage = "complete" if complete else (
        "incomplete" if row["coverage"] == "observed" or authority.complete_from is not None
        or authority.complete_through is not None else "unknown")
    require(not authority.unpublished_verified or row["result_state"] != "published", "publication_conflict")
    result = "unpublished" if authority.unpublished_verified is True else row["result_state"]
    submission = "observed_submission" if row["submission_state"] == "submitted" else "unknown"
    at = None
    if result == "published":
        facts = binding.definition.payload["facts"]
        if facts["score_kind"] != "numeric" or facts["maximum_score"] is None or float(facts["maximum_score"]) != 100:
            issues.append("grading_scale_unverified")
        if module != 4:
            linked = [a for a in row["attempts"] if type(authority.linked_attempt_id) is int
                      and a["id"] == authority.linked_attempt_id and a["state"] == "finished"]
            if len(linked) == 1:
                attempt = linked[0]
                at = attempt["finished_at"]
                opens = START + (module - 1) * 86400
                if at is not None and not opens <= attempt["started_at"] <= at <= opens + 28800:
                    issues.append("outside_approved_window")
            if at is None:
                issues.append("authoritative_attempt_finish_missing")
        else:
            at = row["submitted_at"]
            if at is None or not ASSIGN_START <= at <= ASSIGN_START + 32400:
                issues.append("outside_or_unknown_assignment_window")
        publication = authority.published_at
        if publication is None or at is None or publication < max(at, row["graded_at"] or at):
            issues.append("publication_chronology_unverified")
        if authority.source_updated_at is None or (publication is not None and authority.source_updated_at < publication):
            issues.append("source_update_unverified")
    if module == 4 and row["submission_state"] in ("new", "unknown") and row["submission_id"] is None:
        due, cutoff = row["effective_due_at"], row["cutoff_at"]
        deadline = binding.definition.payload["facts"]["deadline"]
        if (complete and all(flag is True for flag in (authority.obligation_verified, authority.deadline_verified,
                authority.exceptions_resolved, authority.absence_verified)) and due is not None and cutoff is not None
                and deadline["precision"] == "instant"
                and c.instant(deadline["instant"]) == c.instant(iso(due))
                and due == ASSIGN_START + 28800 and cutoff == ASSIGN_START + 32400
                and row["extension_due_at"] is None and authority.complete_from <= ASSIGN_START
                and cutoff < authority.complete_through <= observed_at
                and retrieved_at - authority.complete_through <= 3600):
            submission = "confirmed_non_submission"
    if coverage != "complete":
        issues.append("coverage_" + coverage)
    if (result == "published" or submission == "confirmed_non_submission") and not authority.evidence_id:
        issues.append("evidence_identity_unresolved")
    if result == submission == "unknown" and issues in ([], ["coverage_unknown"]):
        state = "unknown"
    else:
        state = "incomplete_evidence" if issues else "ready_for_review"
    version = digest({"row": row, "binding": binding.mapping_version, "definition": binding.definition.content_hash,
        "authority": vars(authority), "policy": POLICY})
    return Observation(SCOPE, key, binding, row["source_revision"], version, retrieved_at, observed_at,
        at, authority.published_at, POLICY, submission, result, coverage,
        tuple(issues), state, json.dumps(row, sort_keys=True), authority)


def reconcile(current, previous):
    require(current.scope == previous.scope and current.key == previous.key, "reconciliation_scope_mismatch")
    if current.version == previous.version:
        return previous
    # A payload digest and receipt time cannot order provider changes.
    return replace(current, state="needs_reconciliation",
                   validation=current.validation + ("provider_order_unverified",))


@dataclass(frozen=True)
class Review:
    reviewer: str
    scope: tuple
    version: str
    decision: str
    decided_at: int


def review(observation, *, reviewer, decision, decided_at, authorize):
    require(isinstance(reviewer, str) and 0 < len(reviewer) <= 128 and
            authorize(reviewer, observation.scope, "review_confidential_evidence") is True, "reviewer_not_authorized")
    require(epoch(decided_at) and decided_at >= observation.retrieved_at, "invalid_review_time")
    require(decision in ("approved_for_application", "rejected", "needs_reconciliation",
                         "incomplete_evidence", "unknown"), "invalid_decision")
    require(decision != "approved_for_application" or observation.state == "ready_for_review", "evidence_not_ready")
    return Review(reviewer, observation.scope, observation.version, decision, decided_at)


def _signal_row(staged, student_ref):
    row = json.loads(staged.payload)
    authority = staged.authority
    definition = staged.binding.definition
    definition_ref = definition.payload["identity"]["ref"]
    result = staged.result == "published"
    reference = {"context": "moodle-effective-result" if result else "moodle-submission-status",
                 "id": authority.evidence_id}
    cutoff_observation = authority.complete_through if not result else None
    body = {
        "contract": "assessment_result.v1" if result else "assessment_attempt.v1",
        "profile_version": definition.payload["profile_version"], "receipt_key": staged.version,
        "source_identifier": "1", "identity": {"kind": "external", "ref": reference},
        "source_revision": authority.provider_revision,
        "source_times": {"created_at": None, "updated_at": iso(authority.source_updated_at or cutoff_observation),
                         "effective_at": iso(staged.publication_at), "observed_at": iso(staged.observed_at)},
        "change": {"kind": "observation", "supersedes_revision": None, "retract_fields": []},
        "offering_ref": {"context": "moodle-course", "id": "2"}, "student_ref": student_ref,
        "assessment_ref": definition_ref,
        "applicable_definition_revision": {"definition_ref": definition_ref,
                                            "revision": {"kind": "observation_hash", "value": definition.content_hash}},
        "content_hash": "0" * 64,
    }
    if result:
        body.update(result_kind="aggregate", attempt_revision_ref=None,
                    facts={"result_state": "graded", "score_kind": "numeric",
                           "raw_score": str(row["effective_score"]), "maximum_score": "100", "raw_label": None,
                           "graded_at": iso(row["graded_at"]), "authority_state": "official",
                           "publication": "published", "correction_reason": None})
    else:
        body["facts"] = {"attempt_sequence": None, "submission_state": "not_submitted", "submitted_at": None,
                         "participation_state": "expected", "late_state": "unknown",
                         "due_context": {"kind": "definition",
                                         "definition_revision": body["applicable_definition_revision"]}}
    body["content_hash"] = c.compute_hash(body, definition.context)
    observation = c.validate(body, definition.context)
    return engine.Evidence(staged.version, observation, definition, iso(staged.assessment_at),
        iso(staged.retrieved_at), provenance="imported", provenance_reference=staged.version,
        lineage_confirmed=True, revision_selected=True, comparison_group="demo-three-quizzes", zero_based=result,
        expectation_authoritative=not result, submission_authoritative=not result, deadline_authoritative=not result,
        non_submission_confirmed_at=iso(cutoff_observation))


def evaluate_offline(staged, *, student, evaluated_at, policy, approvals, assignment=False):
    """Run a synthetic rehearsal only. Approval objects come from the institutional review contract."""
    require(type(student) is int and student in STUDENTS and epoch(evaluated_at), "invalid_evaluation_scope")
    require(policy.get("id") == POLICY and policy.get("version") == "1" and policy.get("minimum_observations") == 3
            and policy.get("decline_drop_pp") == "20" and policy.get("expectation_threshold") == "60"
            and policy.get("comparison_group") == "demo-three-quizzes", "unexpected_demo_policy")
    policy = {**policy, "categories": ("assignment",) if assignment else ("quiz",)}
    required = {4} if assignment else {1, 2, 3}
    rows = [r for r in staged if r.key[1] == student and r.key[0] in required]
    require(len(rows) == len({r.key for r in rows}), "ambiguous_staged_revision")
    approved = {r.version for r in approvals if r.scope == SCOPE and r.decision == "approved_for_application"
                and r.decided_at <= evaluated_at}
    eligible = [r for r in rows if r.state == "ready_for_review" and r.version in approved
               and r.retrieved_at <= evaluated_at and (r.publication_at is None or r.publication_at <= evaluated_at)
               and (r.submission == "confirmed_non_submission" if assignment else r.result == "published")]
    student_ref = {"context": "moodle-user", "id": str(student)}
    offering = c.reference_key({"context": "moodle-course", "id": "2"})
    coverage = ()
    if {r.key[0] for r in eligible} == required:
        first = max(r.authority.complete_from for r in eligible)
        last = min(r.authority.complete_through for r in eligible)
        success = min(r.retrieved_at for r in eligible)
        resources = ("assessment_definitions", "assessment_attempts" if assignment else "assessment_results")
        coverage = tuple(engine.Coverage(resource, SCOPE[0], "1", offering, iso(first), iso(last),
            iso(success), first <= last, True) for resource in resources)
    expected = tuple(c.reference_key(r.binding.definition.payload["identity"]["ref"]) for r in eligible) if assignment else ()
    context = engine.EvaluationContext(iso(evaluated_at), SCOPE[0], "1", c.reference_key(student_ref),
        offering, bool(rows), bool(rows), True, expected, coverage)
    return engine.evaluate(tuple(_signal_row(r, student_ref) for r in eligible), policy, context)
