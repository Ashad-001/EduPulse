"""Internal, disposable-only bridge from Moodle v1 snapshots to review staging."""
import json
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from ..models import ExternalAssessmentDefinitionIdentity, ExternalMembershipIdentity, ExternalOfferingIdentity
from ..offline_assessment import contracts as c, moodle_staging as s
from . import evidence_review as review
from .integrations import lock_evidence_scope
from .moodle import MoodleTransport

FUNCTION = "local_edupulseevidence_get_course2_snapshot"
ORIGIN = "http://127.0.0.1:8192"
INSTITUTION, SOURCE, COURSE, CONTEXT, OFFERING = s.SCOPE


@dataclass(frozen=True)
class Attestation:
    """Trusted server-side facts tied to the digest of the exact normalized source row."""

    row_digest: str
    facts: s.Authority
    grade_item_id: int | None = None
    result_event_at: int | None = None
    result_predecessor_id: int | None = None


def _isolated_target(*, mysql_database="edupulse_72b9_test"):
    db = connection.settings_dict
    if (connection.vendor == "sqlite" and settings.SETTINGS_MODULE == "api.test_settings"
            and (db["NAME"] == ":memory:" or str(db["NAME"]).startswith("file:memorydb_default?mode=memory&"))):
        return
    review._require((connection.vendor, db["HOST"], str(db["PORT"]), db["NAME"]) ==
        ("mysql", "127.0.0.1", "3392", mysql_database), "Disposable evidence database required.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT @@hostname, @@default_storage_engine")
        review._require(cursor.fetchone() == ("edupulse-72b3-lockdb", "InnoDB"), "Disposable InnoDB server required.")


def _instant(value):
    return datetime.fromtimestamp(value, UTC) if value is not None else None


def _definition(pin):
    revision = pin.revision
    profile = "moodle-course2-evidence-v1"
    context = c.ValidationContext(INSTITUTION, INSTITUTION, str(SOURCE), "moodle-evidence-reader", profile)
    body = {
        "contract": "assessment_definition.v1", "profile_version": profile, "receipt_key": str(pin.pk),
        "source_identifier": str(SOURCE), "source_revision": None,
        "identity": {"kind": "external", "ref": {"context": pin.activity_type, "id": str(pin.activity_id)}},
        "offering_ref": {"context": "moodle-course", "id": str(COURSE)},
        "source_times": dict.fromkeys(("created_at", "updated_at", "effective_at", "observed_at")),
        "change": {"kind": "observation", "supersedes_revision": None, "retract_fields": []},
        "facts": {"title": revision.title, "category": revision.category, "source_category": None,
                  "score_kind": revision.score_kind,
                  "maximum_score": None if revision.maximum_score is None else str(revision.maximum_score),
                  "weight": None, "availability": revision.availability, "publication": revision.publication,
                  "deadline": {"precision": revision.due_precision, "date": revision.due_date.isoformat() if revision.due_date else None,
                               "instant": revision.due_at.isoformat() if revision.due_at else None,
                               "timezone": revision.due_timezone}},
        "content_hash": "0" * 64,
    }
    body["content_hash"] = c.compute_hash(body, context)
    return c.validate_definition(body, context)


def retrieve_and_stage(*, token, attest=None):
    """Call the fixed read function before opening the staging transaction."""
    _isolated_target()
    snapshot = MoodleTransport(base_url=ORIGIN, token=token, functions=(FUNCTION,))._call(FUNCTION)
    return stage_snapshot(snapshot, attest=attest)


@transaction.atomic
def stage_snapshot(snapshot, *, attest=None):
    """Stage an already received trusted snapshot atomically. No canonical writes."""
    _isolated_target()
    received = int(timezone.now().timestamp())
    binding = ExternalOfferingIdentity.objects.filter(record__source_id=SOURCE,
        record__source__namespace="moodle-local-sandbox", record__external_id=str(COURSE),
        record__entity_type="course_offering", record__source_context="", target_id=OFFERING,
        record__source__institution__code=INSTITUTION).values_list("pk", "record__source__institution_id").first()
    review._require(binding, "Pinned Moodle course binding is missing.")
    scope = lock_evidence_scope(binding[1])
    review._require(scope and scope.code == INSTITUTION, "Pinned institution is inactive or changed.")
    course, _ = review._course(scope, binding[0], COURSE)
    review._require(course.target_id == OFFERING and course.record.source_id == SOURCE
        and course.record.source.namespace == "moodle-local-sandbox", "Pinned Moodle binding changed.")

    pins, definitions, members = {}, {}, {}
    for module, (activity_type, activity_id) in s.ACTIVITIES.items():
        pin = ExternalAssessmentDefinitionIdentity.objects.select_for_update().select_related("revision__definition").filter(
            course_binding=course, module_id=module).order_by("-version").first()
        review._require(pin and (pin.activity_type, pin.activity_id) == (activity_type, activity_id)
            and pin.revision.definition.current_revision_id == pin.revision_id, "Pinned Moodle definition is stale or missing.")
        pins[module] = pin
        definitions[module] = _definition(pin)
    for student, (member, enrollment) in s.STUDENTS.items():
        mapping = ExternalMembershipIdentity.objects.filter(record__source_id=SOURCE,
            record__entity_type="membership", record__source_context="", record__external_id=str(student),
            target_id=member).first()
        review._require(mapping, "Pinned Moodle student binding is missing.")
        members[student] = mapping.pk

    def resolve(module, student):
        member, enrollment = s.STUDENTS[student]
        return (s.Binding(s.SCOPE, member, enrollment, (*s.ACTIVITIES[module], module), definitions[module],
                          str(pins[module].pk), verified=True, active=True),)

    attestations = {}

    def trusted_facts(module, student, row_digest):
        item = attest(module, student, row_digest) if attest else None
        if item is None:
            return s.Authority()
        s.require(isinstance(item, Attestation) and item.row_digest == row_digest
            and (item.grade_item_id is None or s.epoch(item.grade_item_id))
            and (item.result_event_at is None or s.epoch(item.result_event_at)), "attestation_mismatch")
        attestations[module, student] = item
        return item.facts

    staged = s.stage(snapshot, scope=s.SCOPE, retrieved_at=received, resolve=resolve, attest_row=trusted_facts)
    rows = {entry.key: json.loads(entry.payload) for entry in staged}
    finish_times = {}
    for entry in staged:
        finishes = [attempt["finished_at"] for attempt in rows[entry.key]["attempts"]
                    if attempt["state"] == "finished" and attempt["finished_at"] is not None]
        if entry.key[0] != 4 and (entry.assessment_at is not None or len(finishes) == 1):
            finish_times[entry.key] = entry.assessment_at or finishes[0]
    tied = Counter((student, finished) for (_, student), finished in finish_times.items())
    ids = []
    for entry in staged:
        module, student = entry.key
        row = rows[entry.key]
        item = attestations.get(entry.key)
        common = dict(institution_id=scope.pk, mapping_id=pins[module].pk, course_id=COURSE,
            student_mapping_id=members[student], enrollment_id=entry.binding.enrollment, moodle_user_id=student,
            observed_at=_instant(entry.observed_at))

        def save(kind, object_id, facts, *, ready=False, event_at=None, predecessor_id=None, provider_revision=""):
            content = s.digest(facts)
            receipt = s.digest([entry.version, entry.observed_at, kind, object_id])
            observation = review.record_observation(**common, kind=kind, provider_object_id=object_id, receipt=receipt,
                content_digest=content, authority="moodle_gradebook" if kind == "result" else "moodle_activity",
                evidence_ready=ready, snapshot_facts=facts, provider_event_at=_instant(event_at),
                predecessor_id=predecessor_id, provider_revision=provider_revision)
            ids.append(observation.pk)

        issues = list(entry.validation)
        if tied[student, finish_times.get(entry.key)] > 1 and module != 4:
            issues.append("tied_assessment_chronology")
        grade_item = item.grade_item_id if item else None
        if entry.result == "published" and grade_item is None:
            issues.append("grade_item_unverified")
        if entry.publication_at is not None and entry.publication_at > s.END:
            issues.append("publication_after_scenario_cutoff")
        revision = pins[module].revision
        if entry.result == "published" and (revision.publication != "published" or revision.availability != "available"):
            issues.append("definition_availability_unverified")
        if entry.result == "published" and entry.coverage == "complete" and entry.publication_at is not None and (
                entry.assessment_at is None or not entry.authority.complete_from <= entry.assessment_at
                <= entry.publication_at <= entry.authority.complete_through):
            issues.append("coverage_does_not_span_result")
        if item and item.result_event_at is not None:
            s.require(entry.publication_at is not None and item.result_event_at >= entry.publication_at,
                      "result_event_precedes_publication")
        facts = {"provider_digest": entry.provider_digest, "policy": s.POLICY, "coverage": entry.coverage,
                 "coverage_from": entry.authority.complete_from, "coverage_through": entry.authority.complete_through,
                 "validation": issues}
        show_score = entry.result == "published" and "outside_or_unknown_assignment_window" not in issues
        save("result", grade_item, {**facts, "result": entry.result, "assessment_at": entry.assessment_at,
            "published_at": entry.publication_at, "graded_at": row["graded_at"],
            "effective_score": row["effective_score"] if show_score else None, "overridden": row["overridden"]},
            ready=entry.result == "published" and entry.state == "ready_for_review" and not issues,
            event_at=item.result_event_at if item else None, predecessor_id=item.result_predecessor_id if item else None,
            provider_revision=entry.authority.provider_revision or "")
        if module == 4:
            assignment = {**facts, "submission": entry.submission, "source_state": row["submission_state"],
                          "submitted_at": row["submitted_at"], "due_at": row["effective_due_at"],
                          "cutoff_at": row["cutoff_at"], "extension_due_at": row["extension_due_at"],
                          "workflow": row["workflow"]}
            save("submission_state", module, assignment,
                 ready=entry.submission == "confirmed_non_submission" and entry.result == "unknown"
                 and revision.availability == "available" and entry.state == "ready_for_review")
            if row["submission_id"] is not None:
                save("submission", row["submission_id"], {**assignment, "sequence": row["submission_sequence"]})
        for attempt in row["attempts"]:
            save("quiz_attempt", attempt["id"], {**facts, **attempt})
    return tuple(ids)


@transaction.atomic
def review_summary(*, actor, institution_id, observation_id):
    """Provide scoped review details, withholding scores on historical or stale entries."""
    _isolated_target()
    _, observation, _ = review._review_context(actor, institution_id, observation_id)
    facts = dict(observation.snapshot_facts)
    try:
        review._current(observation)
        ready = True
    except ValidationError:
        ready = False
        facts.pop("effective_score", None)
    return {"observation_id": observation.pk, "observation_key": observation.observation_key,
            "scope_version": observation.scope_version, "definition_revision_id": observation.mapping.revision_id,
            "enrollment_id": observation.enrollment_id, "kind": observation.kind,
            "status": observation.status, "ready_for_approval": ready, "facts": facts}
