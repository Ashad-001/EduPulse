"""Bounded Moodle assignment publication on the canonical grade ledger."""
from datetime import datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .. import models as m
from . import managed_moodle as connection, managed_moodle_mapping as mapping
from . import managed_moodle_import as sync
from .managed_moodle_contract import read
from .managed_moodle_transport import ManagedReader
from .managed_moodle_visibility import exact_numeric, matches_grade


def enabled():
    return getattr(settings, "MOODLE_SOURCE_AUTOMATION_ACTIVATION_ENABLED", False)


def assert_policy(policy, row, source):
    course = sync.course_binding(source, policy.course.record.external_id)
    latest = m.ManagedMoodleAutomationPolicy.objects.filter(
        connection=row, course=policy.course).order_by("-version").first()
    if (not enabled() or not course or course.pk != policy.course_id or not latest or latest.pk != policy.pk
            or policy.mode != "automatic" or policy.capability_version != 3
            or policy.connection_id != row.pk or policy.installation_id != row.installation_id
            or policy.mapping_version != row.mapping_version or policy.connection_version != row.version
            or not 1 <= policy.maximum_proof_age_minutes <= 5):
        raise connection.ConnectionConflict("Moodle automation policy is inactive or stale.")
    assert_rehearsal_scope(row, course, policy.version, policy.interval_minutes, policy.maximum_proof_age_minutes)
    return course


def assert_rehearsal_scope(row, course, version, interval, proof_age):
    approval = getattr(settings, "MOODLE_SOURCE_AUTOMATION_EXACT_BATCH", None)
    if approval is not None and approval["scope"] != (
        row.institution_id, row.pk, row.version, row.mapping_version, str(row.installation_id),
        course.pk, course.target_id, course.record.external_id, version, interval, proof_age,
    ):
        raise connection.ConnectionConflict("Moodle automation scope differs from the approved rehearsal manifest.")


def publish_commit(*, policy, commit):
    """Read native proofs before locks; commit events, evidence and audits together."""
    row = mapping.verified_row(policy.connection.institution)
    source = mapping.active_source(row)
    course = assert_policy(policy, row, source)
    preview = commit.preview
    if (preview.connection_id, preview.source_id, preview.course_id) != (row.pk, source.pk, course.record.external_id):
        raise connection.ConnectionConflict("Synchronization receipt is outside the approved course.")
    reader = ManagedReader(row.url, connection.decrypt(row))
    targets = {grade["user_id"] for grade in preview.evidence["grades"] if grade["type"] == "assign"
               and grade["state"] in ("visible", "hidden")}
    captures = {target: read(reader, row.installation_id, preview.course_id, target, version=3)
                for target in sorted(targets)}
    return apply_captures(policy=policy, commit=commit, captures=captures)


@transaction.atomic
def apply_captures(*, policy, commit, captures):
    """Internal boundary. Captures must come from the validated native reader."""
    institution = policy.connection.institution
    actor, institution = connection.authorize(policy.actor, institution)
    row = mapping.verified_row(institution, lock=True)
    source = mapping.active_source(row, lock=True)
    course = assert_policy(policy, row, source)
    preview = commit.preview
    latest = sync.committed_course(source, course.record.external_id).first()
    if (not latest or latest.pk != commit.pk or preview.connection_id != row.pk
            or preview.connection_version != row.version or preview.mapping_version != row.mapping_version
            or preview.plan["course_binding_id"] != course.pk or not sync.ownership_pin(source)
            or preview.plan["ownership_binding_id"] != sync.ownership_pin(source)):
        raise connection.ConnectionConflict("Synchronization receipt no longer matches the active source scope.")
    current = sync.assess(source, preview.evidence)
    expected_context = preview.evidence.get("rich", {}).get("context_id")
    outcomes = []
    for grade, item in zip(preview.evidence["grades"], current["items"], strict=True):
        outcome = apply_grade(policy, commit, grade, item, current, captures.get(grade["user_id"]), expected_context)
        outcomes.append({"grade_key": item["key"], **outcome})
    approval = getattr(settings, "MOODLE_SOURCE_AUTOMATION_EXACT_BATCH", None)
    if approval is not None and (
        sorted(item["revision_id"] for item in outcomes if item["status"] == "release") != approval["revisions"]
        or sum(item["status"] == "withheld" for item in outcomes) != approval["withheld"]
        or any(item["status"] == "withdraw" for item in outcomes)
    ):
        raise connection.ConnectionConflict("Moodle visibility differs from the exact approved rehearsal batch.")
    if approval is not None:
        for item in outcomes:
            if item["status"] == "release":
                proof = m.ManagedMoodlePublicationProof.objects.get(pk=item["proof_id"]).evidence
                if any(proof.get(key) != value for key, value in approval["proofs"][item["revision_id"]].items()):
                    raise connection.ConnectionConflict("Moodle grade evidence changed from the approved manifest.")
    return outcomes


def apply_grade(policy, commit, grade, item, plan, capture, expected_context):
    held = lambda reason: {"status": "withheld", "reason": reason}
    if grade["type"] != "assign":
        return held("unsupported_assessment_type")
    if not expected_context or not capture or capture[0] != expected_context or capture[1]["coverage"] != "complete":
        return held("missing_or_incomplete_native_proof")
    matches = [p for p in capture[1]["items"] if p["grade_item_id"] == grade["source_id"]]
    if len(matches) != 1:
        return held("missing_or_conflicting_native_grade_item")
    proof = matches[0]
    activity = plan["activities"].get(f'assign:{grade["activity_id"]}', {})
    native_module = next((a["course_module_id"] for a in commit.preview.evidence["activities"]
                          if a["type"] == "assign" and a["source_id"] == grade["activity_id"]), None)
    if (proof["type"] != "assign" or proof["activity_id"] != grade["activity_id"]
            or not native_module or proof["module_id"] != native_module):
        return held("native_activity_mismatch")
    observed = datetime.fromisoformat(capture[2]["observed_at"])
    now = timezone.now()
    maximum_age = timedelta(minutes=policy.maximum_proof_age_minutes)
    expiry = observed + timedelta(minutes=policy.interval_minutes) + maximum_age
    if not observed <= now <= observed + maximum_age:
        return held("stale_visibility_proof")
    participant = plan["participants"].get(grade["user_id"], {})
    if participant.get("status") != "enrolled" or not activity.get("revision_id"):
        return held("active_mapping_required")
    link = m.ManagedMoodleImportedRevision.objects.filter(
        commit__preview__source=commit.preview.source, commit__preview__course_id=commit.preview.course_id,
        grade_key=item["key"], revision__result__participation__enrollment_id=participant["enrollment_id"],
        revision__definition_revision_id=activity["revision_id"],
        revision__result__current_revision_id=F("revision_id"),
    ).select_related("revision").first()
    if not link:
        return held("current_canonical_revision_required")
    revision = link.revision
    result = m.AssessmentResult.objects.select_for_update().get(pk=revision.result_id)
    if result.current_revision_id != revision.pk:
        return held("canonical_revision_changed")
    head = m.GradePublicationEvent.objects.filter(result=result).order_by("-sequence").first()
    if head and not head.source_policy_id:
        return held("manual_publication_history")
    last_proof = m.ManagedMoodlePublicationProof.objects.filter(event__result=result).order_by("-observed_at").first()
    if last_proof and last_proof.observed_at > observed:
        return held("out_of_order_visibility_proof")
    if last_proof and last_proof.observed_at == observed and last_proof.digest != capture[2]["sha256"]:
        return held("conflicting_visibility_proof_at_same_time")
    if proof["visibility"] == "hidden" and grade["state"] == "hidden":
        if not head or head.action != "release" or not last_proof or last_proof.evidence["grade_item_id"] != proof["grade_item_id"]:
            return held("no_matching_source_release")
        action, revision = "withdraw", head.revision
    elif (item["state"] == "unchanged" and proof["visibility"] == "visible"
          and matches_grade(proof, grade, observed_at=observed, now=now,
                            maximum_age=maximum_age)
          and revision.raw_score == exact_numeric(proof["proof_score"])
          and revision.maximum_score == exact_numeric(proof["proof_maximum"])):
        action = "release"
    else:
        return held("unsupported_or_conflicting_visibility")
    digest = capture[2]["sha256"]
    request_id = uuid5(NAMESPACE_URL, f"managed-moodle:{policy.pk}:{revision.pk}:{action}:{digest}")
    event = m.GradePublicationEvent.objects.filter(request_id=request_id).first()
    if event is None:
        if head and head.revision_id == revision.pk and head.action == action:
            event = head
        else:
            event = m.GradePublicationEvent.objects.create(
                result=result, revision=revision, source_policy=policy, previous=head,
                authority_reference=f"moodle-policy:{policy.pk}", action=action, request_id=request_id,
                sequence=head.sequence + 1 if head else 1, reason="Verified Moodle learner visibility policy.",
            )
            m.AuditEvent.objects.create(institution=result.institution, actor=policy.actor,
                action=f"grade.source.{action}", object_type="gradepublicationevent", object_id=str(event.pk),
                request_id=request_id)
    evidence, _ = m.ManagedMoodlePublicationProof.objects.get_or_create(
        event=event, digest=digest, defaults={"policy": policy, "sync_commit": commit, "observed_at": observed,
                                            "expires_at": expiry, "evidence": proof})
    return {"status": action, "event_id": event.pk, "revision_id": revision.pk, "proof_id": evidence.pk,
            "proof_digest": evidence.digest}
