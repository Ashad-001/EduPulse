"""Read-only teacher attention over institution-approved canonical evidence."""
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal

from ..offline_assessment import contracts
from ..offline_signals import engine
from .course_performance import _scope_index

RULES = (*engine.RULES[:3], "topic_weakness")
TOPIC_MINIMUM = 2
ACTIONS = {
    "declining_performance": "Review the comparable assessments with the student and ask what changed.",
    "confirmed_missing_submissions": "Check the deadline and submission obligation before discussing completion options.",
    "below_expectation": "Review the cited work against the course expectation and discuss targeted practice.",
    "topic_weakness": "Review the mapped work with the student and check understanding before planning support.",
}


@dataclass(frozen=True)
class CanonicalRecord:
    assessment_id: str
    evidence: engine.Evidence
    approved: bool
    correction_state: str


@dataclass(frozen=True)
class CanonicalSnapshot:
    institution_id: int
    offering_id: int
    enrollment_id: int
    approval_reference: str | None
    records: tuple[CanonicalRecord, ...]
    policy: dict
    context: engine.EvaluationContext
    topic_mapping_complete: bool = False


def load_canonical_snapshots(*, institution_id, offering_id, enrollment_ids):
    """Reserved for an approved feed. Draft models and source packets cannot serve it."""
    return {}


def _evaluation(category, status, reasons=()):
    return {"category": category, "status": status, "reasons": sorted(set(reasons))}


def _report(outcomes, signals, *, concerns=(), policy=None):
    reasons = sorted(set(concerns).union(reason for row in outcomes for reason in row["reasons"]))
    complete = all(row["status"] != "not_evaluated" and not row["reasons"] for row in outcomes)
    return {
        "status": "evaluated_with_signal" if signals else "evaluated_with_no_signal" if complete else "not_evaluated",
        "complete": complete, "evaluations": outcomes, "signals": signals, "concerns": reasons, "policy": policy,
        "evidence_quality": "limited" if reasons else "verified",
    }


def _abstain(reason):
    return _report([_evaluation(rule, "not_evaluated", (reason,)) for rule in RULES], [])


def _record_issue(record, definition, observation, cutoff):
    if record.approved is not True:
        return "canonical_approval_unverified"
    row = record.evidence
    if (record.correction_state not in ("current", "resolved")
            or row.revision_selected is not True or row.lineage_confirmed is not True):
        return "correction_unresolved"
    body = row.observation.payload
    definition_facts = row.definition.payload["facts"]
    facts = body["facts"]
    if definition_facts["category"] != definition.category:
        return "canonical_evidence_conflict"
    if row.kind == "attempt":
        # The engine checks obligation, the pinned deadline and fresh confirmation.
        deadline = definition_facts["deadline"]["instant"]
        if facts["submission_state"] == "not_submitted" and deadline and row.non_submission_confirmed_at:
            if datetime.fromisoformat(contracts.instant(row.non_submission_confirmed_at)) <= datetime.fromisoformat(deadline):
                return "post_deadline_confirmation_required"
        return None
    if row.kind != "result":
        return "canonical_evidence_conflict"
    if observation is None or observation.result_state in ("missing", "not_recorded"):
        return "canonical_result_unavailable"
    if observation.result_state != "released" or facts["publication"] != "published":
        return "unpublished_evidence_excluded"
    if facts["authority_state"] != "official" or facts["result_state"] != "graded":
        return "official_grade_unverified"
    if observation.released_at is None:
        return "publication_time_unknown"
    known = datetime.fromisoformat(contracts.instant(row.known_at)) if row.known_at else None
    if observation.released_at > cutoff or (known is not None and observation.released_at > known):
        return "publication_time_conflict"
    if observation.score is None or facts["raw_score"] is None:
        return "canonical_result_unavailable"
    if definition.maximum_score is None or facts["maximum_score"] is None:
        return "maximum_unknown"
    if (observation.score != Decimal(facts["raw_score"])
            or definition.maximum_score != Decimal(facts["maximum_score"])
            or definition_facts["maximum_score"] is None
            or definition.maximum_score != Decimal(definition_facts["maximum_score"])
            or not observation.provenance_ref or observation.provenance_ref != row.provenance_reference):
        return "canonical_evidence_conflict"
    if row.comparison_group != definition.comparable_series:
        return "comparability_unconfirmed"
    if row.assessment_at is None or definition.assessed_on is None:
        return "assessment_date_unknown"
    if datetime.fromisoformat(row.assessment_at).date() != definition.assessed_on:
        return "canonical_evidence_conflict"
    return None


def _signal(outcome, category, records, definitions, scope, *, topic=None):
    supports = []
    for item in outcome.evidence:
        record = records[item.reference]
        definition = definitions[record.assessment_id]
        supports.append({
            "assessment_id": definition.id, "title": definition.title, "assessment_at": item.assessment_at,
            "assessment_date": definition.assessed_on, "score": item.raw_score, "maximum_score": item.maximum_score,
            "percentage": item.normalized_percentage, "expectation": item.expectation_threshold,
            "deadline": item.deadline, "confirmation_at": item.non_submission_confirmed_at,
            "reference": item.reference, "provenance_reference": item.provenance_reference,
            "source_revision": item.source_revision,
        })
    conditions = dict(outcome.condition)
    if category == "declining_performance":
        why = (f"Each comparable result fell. The first-to-last drop was "
               f"{Decimal(conditions['observed_drop_pp']).normalize():f} percentage points "
               f"against a {conditions['drop_threshold_pp']}-point minimum.")
    elif category == "confirmed_missing_submissions":
        why = "Required work was explicitly confirmed unsubmitted after the effective deadline."
    elif category == "topic_weakness":
        why = "Repeated released results fell below expectation on assessments mapped exclusively to this topic."
    else:
        why = "The cited released results fell below the approved expectation."
    return {
        **scope, "category": category, "topic": topic, "advisory_only": True,
        "rule_id": "verified_single_topic_repeated_breach.v1" if topic else category,
        "policy_id": outcome.policy_id, "policy_version": outcome.policy_version, "policy_hash": outcome.policy_hash,
        "evaluated_at": outcome.evaluated_at, "why": why, "action": ACTIONS[category],
        "conditions": conditions, "limitations": sorted(set(outcome.limitations + outcome.missing_information)),
        "evidence": supports,
    }


def evaluate_student(course, snapshot, *, institution_id, offering_id, enrollment_id, enrollment_ids, evaluated_at):
    if course is None or snapshot is None:
        return _abstain("approved_feed_unavailable")
    scope = {"institution_id": institution_id, "offering_id": offering_id, "enrollment_id": enrollment_id}
    if (not isinstance(snapshot, CanonicalSnapshot) or enrollment_id not in enrollment_ids
            or (snapshot.institution_id, snapshot.offering_id, snapshot.enrollment_id)
            != (institution_id, offering_id, enrollment_id)):
        return _abstain("canonical_scope_conflict")
    if not isinstance(snapshot.approval_reference, str) or not snapshot.approval_reference.strip():
        return _abstain("canonical_approval_unverified")
    try:
        definitions, observations = _scope_index(course, institution_id, offering_id, enrollment_ids)
        records, binding, reverse_binding, issues = {}, {}, {}, set()
        context = replace(snapshot.context, evaluated_at=evaluated_at.isoformat())
        config, _ = engine._policy(snapshot.policy)
        start = (evaluated_at - timedelta(seconds=config["window_seconds"])).date()
        required_results = {
            assessment for (assessment, learner) in observations
            if learner == enrollment_id and definitions[assessment].category in config["categories"]
            and (definitions[assessment].assessed_on is None or start <= definitions[assessment].assessed_on <= evaluated_at.date())
        }
        supplied_results = set()
        grade_coverage = tuple(row for row in context.coverage if row.resource == "assessment_results")
        for record in snapshot.records:
            item = record.evidence
            key = contracts.reference_key(item.observation.payload["assessment_ref"])
            assessment = record.assessment_id
            if (item.reference in records or binding.setdefault(key, assessment) != assessment
                    or reverse_binding.setdefault(assessment, key) != key):
                return _abstain("canonical_evidence_conflict")
            records[item.reference] = record
            if item.kind == "result":
                supplied_results.add(assessment)
                if (len(grade_coverage) == 1 and grade_coverage[0].observed_through and item.known_at
                        and datetime.fromisoformat(contracts.instant(item.known_at)) >
                        datetime.fromisoformat(contracts.instant(grade_coverage[0].observed_through))):
                    issues.add("result_observation_uncovered")
            issue = _record_issue(record, definitions[assessment], observations.get((assessment, enrollment_id)), evaluated_at)
            if issue:
                issues.add(issue)
        if required_results - supplied_results:
            issues.add("canonical_result_unavailable")
        if issues:
            return _report([_evaluation(rule, "not_evaluated", issues) for rule in RULES], [])
        evidence = tuple(record.evidence for record in records.values())
        report = engine.evaluate(evidence, snapshot.policy, context)
        outcomes, signals = [], []
        for outcome in report.outcomes[:3]:
            category = outcome.signal_type
            status = {"attention_signal": "evaluated_with_signal", "no_signal": "evaluated_with_no_signal"}.get(
                outcome.outcome, "not_evaluated")
            # This operational surface refuses a partial rule finding when an
            # applicable observation or submission confirmation is unresolved.
            if outcome.missing_information:
                status = "not_evaluated"
            outcomes.append(_evaluation(category, status, outcome.missing_information))
            if status == "evaluated_with_signal":
                signals.append(_signal(outcome, category, records, definitions, scope))
        topic_result, topic_signals = _topics(snapshot, context, records, definitions, scope, outcomes[2])
        quality = report.by_type("evidence_quality")
        return _report([*outcomes, topic_result], [*signals, *topic_signals], concerns=quality.missing_information,
                       policy={"id": quality.policy_id, "version": quality.policy_version,
                               "evaluated_at": quality.evaluated_at})
    except (ValueError, ArithmeticError, TypeError, AttributeError, KeyError, OverflowError):
        return _abstain("canonical_evidence_conflict")


def _topics(snapshot, context, records, definitions, scope, expectation):
    groups = defaultdict(list)
    if snapshot.topic_mapping_complete is not True or expectation["status"] == "not_evaluated":
        reason = "topic_mapping_unverified" if snapshot.topic_mapping_complete is not True else "topic_grade_evidence_ineligible"
        return _evaluation("topic_weakness", "not_evaluated", (reason,)), []
    for record in records.values():
        if record.evidence.kind != "result":
            continue
        topics = definitions[record.assessment_id].verified_topics
        if len(topics) != 1 or not topics[0]:
            return _evaluation("topic_weakness", "not_evaluated", ("topic_mapping_unverified",)), []
        groups[topics[0]].append(record.evidence)
    minimum = max(TOPIC_MINIMUM, snapshot.policy["expectation_minimum_observations"])
    policy = {**snapshot.policy, "expectation_minimum_observations": minimum,
              "expectation_minimum_breaches": max(TOPIC_MINIMUM, snapshot.policy["expectation_minimum_breaches"])}
    signals, reasons = [], set()
    for topic, evidence in sorted(groups.items()):
        outcome = engine.evaluate(evidence, policy, context).by_type("below_expectation")
        if outcome.missing_information or outcome.outcome not in ("attention_signal", "no_signal"):
            reasons.update(outcome.missing_information or ("topic_evidence_insufficient",))
        elif outcome.outcome == "attention_signal":
            signals.append(_signal(outcome, "topic_weakness", records, definitions, scope, topic=topic))
    if not groups:
        reasons.add("topic_mapping_unverified")
    status = "evaluated_with_signal" if signals else "not_evaluated" if reasons else "evaluated_with_no_signal"
    return _evaluation("topic_weakness", status, reasons), signals


def course_attention(course, snapshots, *, institution_id, offering_id, enrollment_ids, evaluated_at):
    """Summarize the already-authorized roster. Never consume source-review data."""
    counts = {"evaluated": 0, "not_evaluated": 0, "students_with_signals": 0, "partial": 0}
    signals, concerns = [], set()
    if course is None or not snapshots:
        return {"status": "not_evaluated", "signals": [], "concerns": ["approved_feed_unavailable"],
                **{**counts, "not_evaluated": len(enrollment_ids)}}
    for enrollment_id in sorted(enrollment_ids):
        student = evaluate_student(course, snapshots.get(enrollment_id), institution_id=institution_id,
                                   offering_id=offering_id, enrollment_id=enrollment_id,
                                   enrollment_ids=enrollment_ids, evaluated_at=evaluated_at)
        counts["evaluated" if student["complete"] else "not_evaluated"] += 1
        counts["students_with_signals"] += bool(student["signals"])
        counts["partial"] += bool(student["signals"]) and not student["complete"]
        signals.extend(student["signals"])
        concerns.update(student["concerns"])
    status = "evaluated_with_signal" if signals else "evaluated_with_no_signal" if counts["evaluated"] and not counts["not_evaluated"] else "not_evaluated"
    return {"status": status, "signals": signals, "concerns": sorted(concerns), **counts}
