"""Teacher intelligence over the current canonical release ledger."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256

from django.conf import settings
from django.db.models import F, Q

from .. import models as m
from . import award_intelligence, award_narrative, course_performance, managed_moodle_import
from . import managed_moodle_mapping
from . import v3_mixed_intelligence as mixed
from .academic_publication import released_grades_for_enrollments


_UNRESOLVED_METADATA = object()


def dashboard(institution, offerings, roster, now):
    cards, attention = [], []
    for offering in offerings:
        learners = roster.filter(course_offering=offering)
        metadata = managed_metadata(institution, offering)
        rows, analysis, sync = evidence(institution, offering, learners, now, metadata=metadata)
        outcomes = offering_outcomes(institution, offering, learners, rows, now, metadata=metadata)
        for enrollment in learners.select_related("membership__user"):
            for signal in outcomes[enrollment.pk]["signals"]:
                if signal["polarity"] in ("concern", "positive"):
                    attention.append({**signal, "learner": learner_identity(enrollment),
                                      "offering": offering.pk, "course": offering.title})
        count = learners.count()
        cards.append({**course_identity(offering), "enrolments": count,
                      "verified_results": len(rows), "average": analysis["course_average"],
                      "attention": sum(has_polarity(item, "concern") for item in outcomes.values()),
                      "positive": sum(has_polarity(item, "positive") for item in outcomes.values()),
                      "not_evaluated": count - sum(evaluated(item) for item in outcomes.values()),
                      "rule_coverage": rule_coverage(outcomes.values()),
                      "evidence_version": award_narrative.digest([rows, outcomes]),
                      "last_sync": sync, "sources": sorted({row["source"] for row in rows})})
    return cards, sorted(attention, key=signal_order)


def signal_order(row):
    return row["polarity"] != "concern", row["learner"]["name"].casefold(), row["learner"]["id"], row["kind"]


def rule_coverage(outcomes):
    counts = {rule: Counter() for rule in mixed.RULES}
    for outcome in outcomes:
        for rule, state in outcome["outcomes"].items():
            counts[rule][state] += 1
    return {rule: {"eligible": seen["signal"] + seen["evaluated_no_signal"],
                   "signal": seen["signal"], "no_signal": seen["evaluated_no_signal"],
                   "insufficient": seen["insufficient_evidence"]} for rule, seen in counts.items()}


def course_identity(offering):
    return {"id": offering.pk, "title": offering.title, "code": offering.course_code, "section": offering.section,
            "term": offering.academic_term.name, "status": offering.status}


def learner_identity(enrollment):
    user = enrollment.membership.user
    return {"id": enrollment.pk, "name": user.get_full_name() or "Student",
            "identifier": enrollment.membership.student_identifier}


def local_context(institution, offering):
    return getattr(settings, "V3_TEACHER_EVIDENCE_CONTEXT", {}).get((institution.pk, offering.pk), {})


def managed_metadata(institution, offering):
    """A bound Moodle offering cannot fall back to local fixture attestations."""
    if not m.ExternalOfferingIdentity.objects.filter(
        target=offering, target__academic_term__institution=institution,
        record__source__managedmoodleconnection__institution=institution,
        record__entity_type=managed_moodle_mapping.OFFERING,
        record__source_context=managed_moodle_mapping.CONTEXTS[managed_moodle_mapping.OFFERING],
    ).exists():
        return None
    from .managed_moodle_evidence import projections

    return projections(institution.pk, offering.pk)


def context(institution, offering):
    managed = managed_metadata(institution, offering)
    return managed if managed is not None else local_context(institution, offering)


def has_polarity(outcome, polarity):
    return any(row["polarity"] == polarity for row in outcome["signals"])


def evaluated(outcome):
    return any(value != "insufficient_evidence" for kind, value in outcome["outcomes"].items()
               if mixed.RULES[kind][0] != "descriptive")


def local_submissions(institution, offering, roster, now):
    pins = local_context(institution, offering).get("verified_attempts", {})
    if not pins:
        return {}
    attempts = m.AssessmentAttemptRevision.objects.filter(
        attempt__participation__enrollment__in=roster, attempt__institution=institution,
        attempt__definition_revision__definition__course_offering=offering,
        attempt__definition_revision_id=F("attempt__participation__definition__current_revision_id"),
        attempt__current_revision_id=F("pk"),
    ).select_related("attempt__participation", "attempt__definition_revision")
    groups = defaultdict(list)
    for attempt in attempts:
        participation = attempt.attempt.participation
        groups[participation.enrollment_id, participation.definition_id].append(attempt)
    output = defaultdict(list)
    result_states = {(row["participation__enrollment_id"], row["participation__definition_id"]): row["current_revision__result_state"]
        for row in m.AssessmentResult.objects.filter(institution=institution, participation__enrollment__in=roster,
            participation__definition__course_offering=offering,
            current_revision__definition_revision_id=F("participation__definition__current_revision_id"),
            current_revision__origin="local").values("participation__enrollment_id", "participation__definition_id",
                                                       "current_revision__result_state")}
    for (enrollment, definition_id), items in groups.items():
        if len(items) != 1:
            continue
        attempt, = items
        observed = pins.get(attempt.pk)
        definition = attempt.attempt.definition_revision
        if (attempt.origin != "local" or not attempt.author_id or not isinstance(observed, datetime)
                or observed.tzinfo is None or observed > min(now, attempt.created_at)
                or definition.publication != "published" or definition.availability != "available"
                or not definition.due_at or attempt.due_context != "definition"):
            continue
        if attempt.participation_state in ("excused", "exempt"):
            state = "excused"
        elif attempt.participation_state != "expected" or definition.due_at >= observed:
            state = "unknown"
        elif attempt.submission_state == "not_submitted":
            state = "missing"
        elif attempt.submission_state == "submitted" and attempt.submitted_at and attempt.submitted_at <= observed:
            state = "late" if attempt.submitted_at > definition.due_at else "on_time"
        else:
            state = "unknown"
        output[enrollment].append({"id": attempt.pk, "definition_id": definition.pk,
            "title": definition.title, "category": definition.category, "due": definition.due_at,
            "observed_at": observed, "submitted_at": attempt.submitted_at, "state": state,
            "awaiting_grading": state in ("late", "on_time") and result_states.get((enrollment, definition_id)) == "not_graded"})
    return output


def managed_submissions(institution, offering, people, metadata, now, *, student):
    fields = ("id", "reference_type", "definition_id", "title", "category", "due", "observed_at",
              "submitted_at", "state", "awaiting_grading")
    candidates = [(pk, row) for pk, items in metadata.get("submissions", {}).items() if pk in people
                  for row in items if not student or row.get("learner_visible") is True]
    if not candidates:
        return {}
    pinned = set(m.AssessmentDefinitionRevision.objects.filter(
        pk__in={row["definition_id"] for _, row in candidates},
        definition__institution=institution, definition__course_offering=offering,
        definition__current_revision_id=F("pk"),
    ).values_list("pk", flat=True))
    result = defaultdict(list)
    for pk, row in candidates:
        observed = row["observed_at"]
        if (row["definition_id"] not in pinned or row["reference_type"] != "moodle_observation"
                or not isinstance(observed, datetime) or observed.tzinfo is None or observed > now):
            continue
        result[pk].append({**{key: row[key] for key in fields},
                           "native_submission_state": row.get("native_submission_state")})
    return result


def offering_outcomes(institution, offering, roster, rows, now, *, student=False, metadata=_UNRESOLVED_METADATA):
    people = list(roster.values_list("pk", flat=True))
    grouped = by_learner(rows)
    if metadata is _UNRESOLVED_METADATA:
        metadata = managed_metadata(institution, offering)
    if metadata is None:
        submissions = local_submissions(institution, offering, roster, now)
        policy = local_context(institution, offering).get("benchmark_policy")
    else:
        submissions = managed_submissions(institution, offering, people, metadata, now, student=student)
        policy = metadata.get("benchmark_policy")
    cohort = defaultdict(list)
    if not student:
        for row in rows:
            if row["category"] == "midterm":
                cohort[row["definition_id"]].append(row)
    decisions = {}
    for pk in people:
        decision = mixed.evaluate(grouped.get(pk, ()), policy=policy,
                                  submissions=submissions.get(pk, ()), cohort=cohort)
        if student:
            decision["outcomes"].pop("midterm_relative")
        decisions[pk] = {**decision, "submissions": submissions.get(pk, ())}
    return decisions


def evidence(institution, offering, roster, now, *, released=None, metadata=_UNRESOLVED_METADATA):
    ids = frozenset(roster.values_list("pk", flat=True))
    events = (released if released is not None else released_grades_for_enrollments(institution.pk, offering.pk, ids, now)).filter(
        revision_id=F("result__current_revision_id"), revision__result_state="graded",
        revision__definition_revision_id=F("result__participation__definition__current_revision_id"),
        revision__authority_state="official", revision__score_kind="numeric",
        revision__raw_score__gte=0, revision__maximum_score__gt=0,
        revision__raw_score__lte=F("revision__maximum_score"),
        revision__maximum_score=F("revision__definition_revision__maximum_score"),
    ).filter(Q(revision__origin="local", revision__author__isnull=False) |
             Q(revision__origin="imported", revision__source_record__source__institution=institution,
               revision__source_record__provenance_status="verified")).select_related(
        "result__participation", "revision__source_record__source", "revision__managedmoodleimportedrevision",
        "revision__attempt_revision__attempt", "revision__awardpaperitem",
    ).order_by("-created_at", "-pk")
    # Moodle attestations and local assessment series have independent provenance.
    configured = local_context(institution, offering)
    if metadata is _UNRESOLVED_METADATA:
        metadata = managed_metadata(institution, offering)
    local_dates = configured.get("assessments", {})
    managed_dates = (metadata or {}).get("assessments", {})
    activity_observations = {(owner, row["definition_id"]): row
                             for owner, records in (metadata or {}).get("submissions", {}).items()
                             for row in records}
    expected = defaultdict(list)
    for definition in m.AssessmentDefinitionRevision.objects.filter(pk__in=local_dates.keys() | managed_dates.keys(),
            definition__institution=institution, definition__course_offering=offering,
            definition__current_revision_id=F("pk")):
        for provenance, pins in (("local", local_dates), ("managed_moodle", managed_dates)):
            pin = pins.get(definition.pk, {})
            series, assessed = pin.get("series"), pin.get("assessed_on")
            if isinstance(series, str) and series and type(assessed) is date and assessed <= now.date():
                expected[provenance, pin.get("category", definition.category), series].append((assessed, definition.pk))
    trend_size = award_intelligence.POLICY["trend_count"]
    recent = {series: frozenset(pk for _, pk in sorted(pins)[-trend_size:])
              for series, pins in expected.items()}
    definitions, observations, rows = {}, [], []
    for event in events:
        revision = event.revision
        managed = hasattr(revision, "managedmoodleimportedrevision")
        if managed and not managed_moodle_import.current_visible_observation(revision):
            continue
        definition = revision.definition_revision
        provenance = "managed_moodle" if managed else revision.origin
        pins = managed_dates if managed else local_dates if revision.origin == "local" else {}
        pin = pins.get(definition.pk, {})
        category = pin.get("category", definition.category) if managed else definition.category
        series = pin.get("series")
        assessed = pin.get("assessed_on")
        if type(assessed) is not date or assessed > now.date():
            series, assessed = None, None
        if not isinstance(series, str) or not series:
            series = None
        attempt = revision.attempt_revision
        submitted = (attempt.submitted_at if attempt and attempt.submission_state == "submitted"
                     and attempt.attempt.current_revision_id == attempt.pk and attempt.submitted_at
                     and attempt.submitted_at <= now else None)
        key = str(definition.pk)
        enrollment_id = event.result.participation.enrollment_id
        native = activity_observations.get((enrollment_id, definition.pk), {}) if managed else {}
        activity_at = native.get("activity_at") if managed else submitted
        activity_reference = ({"observation": native["id"], "attempt": native["source_attempt"],
                               "digest": native["source_digest"]} if native.get("activity_at") else
                              {"attempt_revision": attempt.pk} if not managed and submitted else None)
        definitions[key] = course_performance.VerifiedAssessment(key, definition.title, category,
            definition.maximum_score, assessed_on=assessed, comparable_series=series)
        observations.append(course_performance.VerifiedObservation(key, enrollment_id, "released",
            revision.raw_score, "submitted" if submitted else "unknown", event.created_at, str(revision.pk)))
        source = revision.source_record
        rows.append({"id": revision.pk, "definition_id": definition.pk, "enrollment_id": enrollment_id,
            "title": definition.title, "category": category, "score": revision.raw_score,
            "maximum": revision.maximum_score, "percent": round(revision.raw_score * 100 / revision.maximum_score, 2),
            "released_at": event.created_at, "assessed_on": assessed, "series": series, "submitted": submitted,
            "series_source": provenance,
            "activity_at": activity_at, "activity_reference": activity_reference,
            "required_trend_ids": sorted(recent.get((provenance, category, series), ())),
            "assessment_subtype": pin.get("subtype"), "submission_format": pin.get("submission_format"),
            "grading_scope": pin.get("grading_scope", "unknown"),
            "questions": configured.get("verified_questions", {}).get(revision.pk, ()) if revision.origin == "local" else (),
            "source": ("Moodle" if managed else source.source.display_name if source else
                       "Paper assessment" if hasattr(revision, "awardpaperitem") else
                       configured.get("local_label", "Local canonical record")),
            "weight": definition.weight, "weight_unit": definition.weight_unit, "weight_scope": definition.weight_scope})
    snapshot = course_performance.VerifiedCourse(institution.pk, offering.pk, tuple(definitions.values()), tuple(observations))
    projection = course_performance.project_course(snapshot if definitions else None,
        institution_id=institution.pk, offering_id=offering.pk, enrollment_ids=ids)
    projection.pop("student_comparison", None)
    sync = m.ManagedMoodleSyncCommit.objects.filter(preview__connection__institution=institution,
        preview__plan__offering_id=offering.pk).order_by("-created_at", "-pk").values_list("created_at", flat=True).first()
    return rows, projection, sync


def by_learner(rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["enrollment_id"]].append(row)
    return grouped


def comparable_window(rows):
    return max(mixed.windows(rows), key=lambda items: (items[-1]["assessed_on"], items[-1]["definition_id"]), default=None)


def signals(rows):
    return mixed.evaluate(rows)["signals"]


def assessment_points(window):
    return [{key: row[key] for key in ("id", "title", "percent", "assessed_on")} for row in window]


def assessment_series(rows):
    windows = sorted(mixed.windows(rows), key=lambda items: (items[-1]["assessed_on"], items[-1]["definition_id"]), reverse=True)
    return [{"id": window[-1]["definition_id"], "label": window[0]["series"],
             "category": window[0]["category"], "points": assessment_points(window)} for window in windows]


def briefing(cards, support, follow_ups):
    rules = {kind: Counter() for kind in mixed.RULES}
    for row in cards:
        for kind, counts in row["rule_coverage"].items():
            rules[kind].update(counts)
    return {
        "enrolments": sum(row["enrolments"] for row in cards),
        "evaluated": sum(row["enrolments"] - row["not_evaluated"] for row in cards),
        "attention": sum(row["attention"] for row in cards),
        "positive": sum(row["positive"] for row in cards),
        "verified_results": sum(row["verified_results"] for row in cards),
        "patterns": {kind: counts["signal"] for kind, counts in rules.items() if counts["signal"]},
        "rule_coverage": {rule: {key: counts[key] for key in ("eligible", "signal", "no_signal", "insufficient")}
                          for rule, counts in rules.items()},
        "performance": [{"offering": row["id"], "average": row["average"]} for row in cards if row["average"]],
        "support": support,
        "version": award_narrative.digest({"courses": cards, "support": support, "follow_ups": follow_ups}),
    }


def support_signal(institution, enrollment, rows, advisory):
    if advisory["kind"] != "decline":
        return None
    pins = set(advisory["evidence"])
    window = sorted((row for row in rows if str(row["id"]) in pins), key=lambda row: row["assessed_on"])
    quiz = all(row["category"] == "quiz" for row in window)
    return {"institution_id": institution.pk, "offering_id": enrollment.course_offering_id,
            "enrollment_id": enrollment.pk, "category": "declining_performance", "topic": None,
            "rule_id": "comparable_quiz_decline" if quiz else "comparable_assessment_decline",
            "policy_id": "comparable-quiz-trend" if quiz else "comparable-assessment-trend", "policy_version": 1,
            "policy_hash": sha256(str(award_intelligence.POLICY["decline_pp"]).encode()).hexdigest(),
            "evidence": [{"reference": str(row["id"]), "assessment_id": row["id"], "title": row["title"],
                          "score": str(row["score"]), "maximum": str(row["maximum"]),
                          "series_source": row.get("series_source"), "series": row.get("series"),
                          "activity_reference": row.get("activity_reference"),
                          "assessed_on": row["assessed_on"].isoformat()} for row in window],
            "limitations": ["Only three comparable released assessments are assessed."],
            "why": advisory["reason"], "action": advisory["action"]}


@dataclass(frozen=True)
class VerifiedWeight:
    definition_id: int
    title: str
    maximum_score: Decimal
    weight: Decimal


def weight_policy(institution, offering, *, config=None):
    config = context(institution, offering) if config is None else config
    weights = config.get("weights")
    if not weights:
        return None
    definitions = m.AssessmentDefinitionRevision.objects.filter(pk__in=weights,
        definition__institution=institution, definition__course_offering=offering,
        definition__current_revision_id=F("pk"))
    values = config.get("weight_values")
    if values is not None:
        try:
            policy = {row.pk: VerifiedWeight(row.definition_id, row.title, row.maximum_score, Decimal(values[row.pk]))
                      for row in definitions if row.score_kind == "numeric" and row.maximum_score}
        except (InvalidOperation, KeyError, TypeError):
            return None
        if (len(policy) != len(weights) or set(policy) != set(values)
                or any(not row.weight.is_finite() or not 0 <= row.weight <= 100 for row in policy.values())
                or sum(row.weight for row in policy.values()) != 100):
            return None
        return policy

    definitions = list(definitions.filter(weight_unit="percentage", weight_scope="course"))
    if (len(definitions) != len(weights) or any(row.weight is None for row in definitions)
            or sum(row.weight for row in definitions) != 100):
        return None
    return {row.pk: row for row in definitions}


def weighted_standing(policy, rows):
    if not policy or any(row["definition_id"] not in policy for row in rows):
        return None
    weight = sum((policy[item["definition_id"]].weight for item in rows), Decimal(0))
    points = sum((item["score"] * policy[item["definition_id"]].weight / item["maximum"] for item in rows), Decimal(0))
    return {"performance": round(points * 100 / weight, 2), "graded_weight": weight,
            "earned_points": round(points, 2)} if weight else None


def what_if(institution, offering, enrollment, policy, rows, now, *, metadata=_UNRESOLVED_METADATA):
    from .award_intelligence import POLICY, conditional_outcome

    standing = weighted_standing(policy, rows)
    if not standing or len(rows) < POLICY["projection_count"] or not POLICY["projection_weight"] <= standing["graded_weight"] < 100:
        return None
    if metadata is _UNRESOLVED_METADATA:
        metadata = managed_metadata(institution, offering)
    config = local_context(institution, offering) if metadata is None else metadata
    future = config.get("future", {})
    remaining = policy.keys() - {row["definition_id"] for row in rows}
    if (not remaining or any(type(future.get(pk)) is not date or future[pk] <= now.date()
                             or not policy[pk].maximum_score or policy[pk].maximum_score <= 0 for pk in remaining)):
        return None
    if metadata is not None:
        eligible = {item["definition_id"] for item in metadata.get("submissions", {}).get(enrollment.pk, ())
                    if item.get("planning_eligible") is True and item.get("learner_visible") is True}
        if not remaining <= eligible:
            return None
    if m.AssessmentParticipation.objects.filter(enrollment=enrollment, institution=institution,
            definition_id__in=[policy[pk].definition_id for pk in remaining]).exists():
        return None
    weight = 100 - standing["graded_weight"]
    assumed = sum((item["score"] * policy[item["definition_id"]].weight / item["maximum"] for item in rows), Decimal(0))
    average = assumed * 100 / standing["graded_weight"]
    return {"outcome": round(conditional_outcome(assumed, weight, average), 2),
            "assumed_percent": round(average, 2), "remaining_weight": weight,
            "assessments": [policy[pk].title for pk in sorted(remaining)]}
