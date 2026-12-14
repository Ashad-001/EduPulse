"""Approved classification and immutable managed Moodle metadata observations."""
from collections import Counter
from datetime import timedelta
from decimal import Decimal
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .. import models as m
from ..assessment_metadata import CATEGORIES, _text
from . import managed_moodle as connection, managed_moodle_mapping as mapping
from .managed_moodle_contract import weight
from .moodle import MoodleUnavailable

FORMATS = {"handwritten", "online", "practical", "icpc", "presentation", "viva", "unspecified"}
FRESHNESS = timedelta(hours=24)


def latest_policy(course):
    return m.ManagedMoodleEvidencePolicy.objects.filter(course=course).order_by("-version").first()


@transaction.atomic
def approve_policy(*, actor, institution, course_id, expected_version, version, mapping_version, classifications,
                   templates=None):
    from . import managed_moodle_import as sync

    actor, institution = connection.authorize(actor, institution)
    connector = mapping.verified_row(institution, version=version, lock=True)
    mapping.verify_versions(connector, mapping_version)
    source = mapping.active_source(connector, lock=True)
    course = sync.course_binding(source, course_id)
    if not connector.installation_id or not course:
        raise connection.ConnectionConflict("An attested Moodle installation and an active mapped offering are required.")
    prior = latest_policy(course)
    if (prior.version if prior else 0) != expected_version:
        raise connection.ConnectionConflict("The academic evidence policy changed. Reload it before approval.")
    if not isinstance(classifications, dict) or not classifications or len(classifications) > 100:
        raise ValidationError("Approve between one and 100 exact activity classifications.")
    templates = {} if templates is None else templates
    if not isinstance(templates, dict) or len(templates) > 20:
        raise ValidationError("Approve at most 20 bounded reusable classification templates.")
    for label, template in templates.items():
        _text(label, 50)
        if not isinstance(template, dict) or set(template) != {"category", "series", "format"}:
            raise ValidationError("A classification template must specify category, format and series.")
    normalized = dict(prior.classifications if prior else {})
    for key, change in classifications.items():
        if not isinstance(change, dict):
            raise ValidationError("Select an exact revision and an academic classification for each activity.")
        if set(change) == {"definition_revision_id", "template", "weight"}:
            name = change["template"]
            if not isinstance(name, str) or name not in templates:
                raise ValidationError("This classification template has not been provided for approval.")
            change = {"definition_revision_id": change["definition_revision_id"], "weight": change["weight"], **templates[name]}
        if set(change) != {"definition_revision_id", "category", "format", "series", "weight"}:
            raise ValidationError("Select an exact revision and an academic classification for each activity.")
        normalized[key] = change
    if len(normalized) > 100:
        raise ValidationError("The course policy exceeds the activity limit.")
    for key, choice in normalized.items():
        if (not re.fullmatch(r"(quiz|assign):[1-9][0-9]{0,18}", key)
                or choice["category"] not in CATEGORIES or choice["category"] == "unknown"
                or not isinstance(choice["format"], str) or choice["format"] not in FORMATS
                or type(choice["definition_revision_id"]) is not int or choice["definition_revision_id"] < 1):
            raise ValidationError("An approved academic classification or revision is invalid.")
        series = _text(choice["series"], 80) if choice["series"] is not None else None
        try:
            exact_weight = weight(choice["weight"]) if choice["weight"] is not None else None
        except MoodleUnavailable as error:
            raise ValidationError(str(error)) from None
        activity_type, activity_id = key.split(":")
        binding = m.ExternalAssessmentDefinitionIdentity.objects.filter(course_binding=course, activity_type=activity_type,
            activity_id=activity_id).order_by("-version").first()
        if (not binding or binding.revision_id != choice["definition_revision_id"]
                or not m.AssessmentDefinitionRevision.objects.filter(
                    pk=binding.revision_id, definition__current_revision_id=binding.revision_id,
                    definition__institution=institution, definition__course_offering=course.target).exists()):
            raise connection.ConnectionConflict("An assessment revision or source activity binding changed.")
        normalized[key] = {**choice, "series": series, "weight": exact_weight, "binding_id": binding.pk}
    weights = [row["weight"] for row in normalized.values()]
    if any(value is not None for value in weights) and (None in weights or sum(map(Decimal, weights)) != 100):
        raise ValidationError("An approved weighting policy must explicitly total 100%.")
    if prior and prior.classifications == normalized:
        return prior
    digest = sync.content_digest([source.pk, course.pk, str(connector.installation_id), expected_version + 1, normalized])
    policy = m.ManagedMoodleEvidencePolicy.objects.create(course=course, actor=actor, version=expected_version + 1,
                                                           classifications=normalized, digest=digest)
    m.AuditEvent.objects.create(institution=institution, actor=actor, action="moodle.evidence.policy.approved",
        object_type="moodle_evidence_policy", object_id=str(policy.pk), metadata={"source_id": source.pk})
    return policy


def plan(course, source, evidence, people, activities):
    """Pin current authorized relationships before any rich observation is inserted."""
    if "rich" not in evidence:
        return {}
    from . import managed_moodle_import as sync

    rich = evidence["rich"]
    policy = latest_policy(course) if course else None
    items = []
    blocked = Counter()
    for user_id, scope in rich["learners"].items():
        enrollment = people.get(user_id, {}).get("enrollment_id")
        for row in scope["items"]:
            activity = f'{row["type"]}:{row["activity_id"]}'
            pin = activities.get(activity, {})
            classification = policy.classifications.get(activity) if policy else None
            if not enrollment:
                blocked["active_enrollment_required"] += 1
            elif not classification or (classification["binding_id"], classification["definition_revision_id"]) != (
                    pin.get("binding_id"), pin.get("revision_id")):
                blocked["classification_or_binding_required"] += 1
            else:
                facts = {**row, "learner_coverage": scope["coverage"]}
                key = sync.content_digest([source.pk, evidence["course"], user_id, row["module_id"]])
                head = m.ManagedMoodleEvidenceObservation.objects.filter(key=key).order_by("-pk").first()
                digest = sync.content_digest([key, policy.pk, enrollment, pin["revision_id"], facts])
                items.append({"key": key, "digest": digest, "head": head.pk if head else None, "user_id": user_id,
                              "enrollment": enrollment, "revision": pin["revision_id"], "facts": facts,
                              "state": "unchanged" if head and head.digest == digest else "revise" if head else "import"})
    return {"policy_id": policy.pk if policy else None, "policy_version": policy.version if policy else None,
            "policy_digest": policy.digest if policy else None,
            "reported": sum(len(scope["items"]) for scope in rich["learners"].values()), "blocked": dict(blocked),
            "items": sorted(items, key=lambda item: item["key"])}


def append(run, plan, capture):
    for item in plan.get("items", ()):
        proof = capture.get(item["user_id"], {})
        observed_at = parse_datetime(proof.get("observed_at") or "")
        response_digest = proof.get("sha256", "")
        if (not observed_at or not re.fullmatch(r"[0-9a-f]{64}", response_digest)
                or observed_at > run.confirmed_observed_at + timedelta(seconds=5)):
            raise connection.ConnectionConflict("The original Moodle metadata capture could not be verified.")
        previous = m.ManagedMoodleEvidenceObservation.objects.filter(pk=item["head"]).first()
        if previous and (observed_at < previous.observed_at
                         or item["state"] != "unchanged" and observed_at == previous.observed_at):
            raise connection.ConnectionConflict("Metadata changed without a newer source observation. Reconcile a fresh preview.")
        if item["state"] != "unchanged":
            m.ManagedMoodleEvidenceObservation.objects.create(commit=run, policy_id=plan["policy_id"],
                enrollment_id=item["enrollment"], definition_revision_id=item["revision"], previous=previous,
                key=item["key"], digest=item["digest"], response_digest=response_digest,
                observed_at=observed_at, facts=item["facts"])


def submission_state(facts, observed_at):
    native = facts["submission_state"]
    due = parse_datetime(facts["due_at"]) if facts["due_at"] else None
    submitted = parse_datetime(facts["submitted_at"]) if facts["submitted_at"] else None
    eligible = (facts["coverage"] == facts["learner_coverage"] == "complete"
                and facts["grading_scope"] == "individual" and facts["learner_visible"])
    if not eligible:
        return "unknown", due, submitted, False
    if facts["obligation"] == "excused" or native == "excused":
        return "excused", due, submitted, False
    if native in {"draft", "reopened"}:
        return native, due, submitted, False
    if facts["obligation"] != "required" or due is None or facts["deadline_basis"] == "unknown":
        return "unknown", due, submitted, False
    if native == "submitted" and submitted and submitted <= observed_at and facts["attempt_id"]:
        return ("late" if submitted > due else "on_time"), due, submitted, False
    if native == "not_submitted":
        return ("missing" if observed_at > due and facts["attempt_id"] else "unknown"), due, None, (
            observed_at < due and not facts["attempt_id"])
    return "unknown", due, submitted, False


def projections(institution_id, offering_id):
    from . import managed_moodle_import as sync, v3_mixed_intelligence as mixed

    if not getattr(settings, "MOODLE_MANAGED_EVIDENCE_ENABLED", False):
        return {}
    course = m.ExternalOfferingIdentity.objects.filter(target_id=offering_id,
        target__academic_term__institution_id=institution_id, record__source__institution_id=institution_id,
        record__entity_type=mapping.OFFERING, record__source_context=mapping.CONTEXTS[mapping.OFFERING],
        record__source__status="active", record__source__managedmoodleconnection__institution_id=institution_id,
        record__source__managedmoodleconnection__status="authorized",
        record__source__managedmoodleconnection__installation_id__isnull=False
    ).select_related("record__source__managedmoodleconnection").first()
    if not course:
        return {}
    source = course.record.source
    connector = source.managedmoodleconnection
    policy = latest_policy(course)
    run = sync.committed_course(source, course.record.external_id).first()
    if (not policy or not run or run.preview.connection_version != connector.version
            or run.preview.mapping_version != connector.mapping_version
            or run.confirmed_observed_at < timezone.now() - FRESHNESS):
        return {}
    plan = run.preview.plan.get("academic_evidence", {})
    if plan.get("policy_id") != policy.pk:
        return {}
    if m.ManagedMoodleSyncPreview.objects.filter(source=source, course_id=run.preview.course_id,
        connection_version=connector.version, mapping_version=connector.mapping_version,
        observed_at__gt=run.confirmed_observed_at).exclude(evidence=run.preview.evidence).exists():
        return {}
    by_revision, submissions = {}, {}
    expected = {item["key"]: item for item in plan["items"]}
    observations = m.ManagedMoodleEvidenceObservation.objects.filter(policy=policy, key__in=expected,
        enrollment__course_offering_id=offering_id, enrollment__status="active",
        enrollment__membership__institution_id=institution_id, enrollment__membership__status="active",
        enrollment__membership__user__is_active=True, definition_revision_id=F("definition_revision__definition__current_revision_id"),
    ).select_related("definition_revision").order_by("-pk")
    seen = set()
    for observation in observations:
        if observation.key in seen:
            continue
        seen.add(observation.key)
        item = expected[observation.key]
        if observation.digest != item["digest"]:
            continue
        observed_at = parse_datetime(run.capture.get(item["user_id"], {}).get("observed_at") or "")
        if observed_at is None or observed_at < timezone.now() - FRESHNESS:
            continue
        facts = observation.facts
        classification = policy.classifications[f'{facts["type"]}:{facts["activity_id"]}']
        state, due, submitted, planning = submission_state(facts, observed_at)
        native_activity = None
        if (facts["submission_state"] == "submitted" and facts["attempt_id"] and facts["learner_visible"]
                and facts["coverage"] == facts["learner_coverage"] == "complete"
                and facts["grading_scope"] == "individual"):
            native_activity = parse_datetime(facts["assessed_at"]) if facts["type"] == "quiz" and facts["assessed_at"] else submitted
            if native_activity and native_activity > observed_at:
                native_activity = None
        by_revision.setdefault(observation.definition_revision_id, []).append((facts, classification, due))
        submissions.setdefault(observation.enrollment_id, []).append({
            "id": observation.pk, "reference_type": "moodle_observation", "definition_id": observation.definition_revision_id,
            "title": observation.definition_revision.title, "category": classification["category"], "due": due,
            "observed_at": observed_at, "submitted_at": submitted, "state": state,
            "native_submission_state": facts["submission_state"],
            "activity_at": native_activity, "source_attempt": facts["attempt_id"], "source_digest": observation.digest,
            "learner_visible": facts["learner_visible"], "planning_eligible": planning and facts["grade_state"] == "ungraded",
            "awaiting_grading": facts["submission_state"] == "submitted" and facts["grade_state"] == "ungraded",
        })
    assessment_ids = {row["definition_revision_id"] for row in policy.classifications.values()}
    people = sum(row.get("enrollment_id") is not None for row in run.preview.plan["participants"].values())
    assessments, weights, future = {}, {}, {}
    for revision, rows in by_revision.items():
        facts, choice, _ = rows[0]
        scopes = {row["grading_scope"] for row, _, _ in rows}
        dates = {parse_datetime(row["assessed_at"]).date() if row["assessed_at"] else None for row, _, _ in rows}
        scope = next(iter(scopes)) if len(scopes) == 1 else "unknown"
        date_value = next(iter(dates)) if len(dates) == 1 else None
        complete = len(rows) == people and all(row["coverage"] == row["learner_coverage"] == "complete"
                                              and row["learner_visible"] for row, _, _ in rows)
        assessments[revision] = {"category": choice["category"], "series": choice["series"] if complete else None,
            "assessed_on": date_value if complete else None, "subtype": choice["format"],
            "submission_format": choice["format"], "grading_scope": scope}
        if (complete and scope == "individual" and choice["weight"] is not None
                and all(row["obligation"] == "required" and row["weight"] == choice["weight"] for row, _, _ in rows)):
            weights[revision] = choice["weight"]
            deadlines = {due.date() for _, _, due in rows if due is not None}
            if len(deadlines) == 1 and all(due is not None for _, _, due in rows):
                future[revision] = next(iter(deadlines))
    if set(weights) != assessment_ids or not weights or sum(map(Decimal, weights.values())) != 100 or plan.get("blocked"):
        weights, future = {}, {}
    result = {"assessments": assessments, "weights": list(weights), "weight_values": weights,
              "future": future, "submissions": submissions}
    if (getattr(settings, "MOODLE_MANAGED_DEMO_BENCHMARK_SCOPE", None) == (institution_id, offering_id)
            and connector.url == getattr(settings, "MOODLE_MANAGED_DISPOSABLE_URL", None)
            and connector.url.startswith("http://127.0.0.1:")):
        result["benchmark_policy"] = mixed.DEMO_POLICY
    return result
