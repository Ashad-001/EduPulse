"""Reviewed gradebook observations for an institution's managed Moodle connection."""
from collections import Counter
from datetime import timedelta
from hashlib import sha256
import json

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .. import models as m
from ..assessment_metadata import _decimal
from ..institutional_access import require_admin, resolve_scope
from . import managed_moodle as connection, managed_moodle_academic as academic, managed_moodle_mapping as mapping
from . import managed_moodle_evidence as metadata
from .integrations import share_row
from .managed_moodle import ConnectionConflict

PREVIEW_AGE = timedelta(minutes=15)
GRADE_CONTEXT = "moodle:managed:gradebook"
CATEGORIES = {"quiz": "quiz", "assign": "assignment"}


def enabled():
    return getattr(settings, "MOODLE_MANAGED_ENABLED", False) and getattr(settings, "MOODLE_MANAGED_IMPORT_ENABLED", False)


def covers_offering(institution_id, offering_id):
    return enabled() and m.ExternalOfferingIdentity.objects.filter(
        target_id=offering_id, target__academic_term__institution_id=institution_id,
        record__source__managedmoodleconnection__institution_id=institution_id,
        record__entity_type=mapping.OFFERING, record__source_context=mapping.CONTEXTS[mapping.OFFERING],
    ).exists()


def content_digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def provider_decimal(value):
    return _decimal(str(value) if type(value) is float else value)


def source_snapshot(actor, institution, course_id):
    require_admin(resolve_scope(actor, institution.pk)[1])
    row = mapping.verified_row(institution)
    mapping.active_source(row)
    return row.version, academic.fetch(row.url, connection.decrypt(row), course_id, **connection.academic_options(row))


def normalized(snapshot):
    people = {str(row["source_id"]): [row["classifications"], row["role_data_status"], row["enrolment_status"]]
              for row in snapshot["participants"]}
    activities = [{key: row[key] for key in ("source_id", "type", "course_module_id", "maximum")}
                  for row in snapshot["assessments"]]
    grades = [{"user_id": user_id, **{key: row[key] for key in
               ("source_id", "type", "activity_id", "maximum", "score", "state", "grade_modified_at")}}
              for user_id, items in snapshot["grades"].items() for row in items]
    evidence = {"course": snapshot["course"]["source_id"], "people": people,
                "activities": sorted(activities, key=lambda row: (row["type"], row["source_id"])),
                "grades": sorted(grades, key=lambda row: (row["user_id"], row["source_id"]))}
    if "rich" in snapshot:
        evidence["rich"] = snapshot["rich"]
    return evidence


def course_binding(source, course_id):
    return m.ExternalOfferingIdentity.objects.filter(
        record__source=source, record__entity_type=mapping.OFFERING,
        record__source_context=mapping.CONTEXTS[mapping.OFFERING], record__external_id=course_id,
        target__academic_term__institution_id=source.institution_id,
        target__status="open", target__academic_term__status="open",
    ).select_related("target").first()


def ownership_pin(source):
    binding = m.AcademicResourceSourceBinding.objects.filter(
        source=source, ownership__institution_id=source.institution_id,
        ownership__resource="assessment_results", ownership__ownership="external",
    ).first()
    if binding:
        share_row(m.AcademicResourceOwnership, binding.ownership_id)
        share_row(m.AcademicResourceSourceBinding, binding.pk)
        if m.AcademicResourceSourceBinding.objects.filter(pk=binding.pk, source=source,
                ownership__ownership="external").exists():
            return binding.pk
    return None


def participant_targets(source, course, people):
    rows = {}
    for user_id, (roles, role_status, enrolment_status) in people.items():
        row = {"membership_id": None, "enrollment_id": None, "assignment_id": None, "status": "unmapped"}
        rows[user_id] = row
        who = m.ExternalMembershipIdentity.objects.filter(
            record__source=source, record__entity_type=mapping.MEMBERSHIP,
            record__source_context=mapping.CONTEXTS[mapping.MEMBERSHIP], record__external_id=user_id,
            target__institution_id=source.institution_id,
        ).select_related("target__user").first()
        if not who:
            continue
        member = who.target
        share_row(m.User, member.user_id)
        share_row(m.InstitutionMembership, member.pk)
        member.refresh_from_db()
        row["membership_id"] = member.pk
        if not course or member.status != "active" or not member.user.is_active or role_status != "valid":
            row["status"] = "unresolved"
        elif roles == ["student"] and member.institutional_role == "student" and enrolment_status == "active_reported":
            enrollment = m.Enrollment.objects.filter(course_offering=course.target, membership=member, status="active").first()
            if enrollment:
                share_row(m.Enrollment, enrollment.pk)
                enrollment.refresh_from_db()
            if enrollment and enrollment.status == "active":
                row.update(enrollment_id=enrollment.pk, status="enrolled")
            else:
                row["status"] = "enrollment_required"
        elif roles == ["teacher"] and member.institutional_role == "teacher":
            assignment = m.TeacherAssignment.objects.filter(course_offering=course.target, membership=member, status="active").first()
            if assignment:
                share_row(m.TeacherAssignment, assignment.pk)
                assignment.refresh_from_db()
            if assignment and assignment.status == "active":
                row.update(assignment_id=assignment.pk, status="assigned")
            else:
                row["status"] = "assignment_required"
        else:
            row["status"] = "role_conflict"
    return rows


def pins(course, evidence):
    output = {}
    for row in evidence["activities"]:
        key = f'{row["type"]}:{row["source_id"]}'
        pinned = None
        pin = None
        state = "binding_required"
        if course and row["course_module_id"] is not None and row["type"] in CATEGORIES:
            pin = m.ExternalAssessmentDefinitionIdentity.objects.filter(
                course_binding=course, activity_type=row["type"], activity_id=row["source_id"],
                module_id=row["course_module_id"],
            ).select_related("revision__definition").order_by("-version").first()
        if pin:
            share_row(m.AssessmentDefinition, pin.revision.definition_id)
            pin.revision.definition.refresh_from_db()
            if (pin.revision.definition.current_revision_id == pin.revision_id and row["maximum"] is not None
                    and pin.revision.score_kind == "numeric" and pin.revision.maximum_score == provider_decimal(row["maximum"])):
                pinned = pin.revision_id
                state = "bound"
            else:
                state = "assessment_revision_or_scale_conflict"
        output[key] = {"status": state, "revision_id": pinned, "binding_id": pin.pk if pin else None}
    return output


def grade_external_id(course_id, row):
    return f'course:{course_id}:item:{row["source_id"]}:user:{row["user_id"]}'


def canonical_candidate(source, course_id, row, enrollment_id, revision_id):
    revision = m.AssessmentDefinitionRevision.objects.get(pk=revision_id)
    participation = m.AssessmentParticipation.objects.filter(enrollment_id=enrollment_id,
                                                             definition_id=revision.definition_id).first()
    identity = m.ExternalResultIdentity.objects.filter(
        record__source=source, record__entity_type="result", record__source_context=GRADE_CONTEXT,
        record__external_id=grade_external_id(course_id, row),
    ).select_related("target__current_revision", "record").first()
    if not participation and not identity:
        return "import", None
    if not identity or not participation or identity.target.participation_id != participation.pk:
        return "canonical_conflict", None
    current = identity.target.current_revision
    if not current or current.source_record_id != identity.record_id or current.origin != "imported":
        return "canonical_conflict", None
    link = m.ManagedMoodleImportedRevision.objects.filter(revision=current).select_related("commit__preview").first()
    if not link:
        return "canonical_conflict", current.pk
    if current.definition_revision_id != revision_id or current.maximum_score != provider_decimal(row["maximum"]):
        return "assessment_revision_or_scale_conflict", current.pk
    if current.raw_score == provider_decimal(row["score"]):
        return "unchanged", current.pk
    previous = next((grade for grade in link.commit.preview.evidence["grades"]
                     if grade_external_id(course_id, grade) == grade_external_id(course_id, row)), None)
    if not previous or not previous["grade_modified_at"] or not row["grade_modified_at"] or (
            parse_datetime(row["grade_modified_at"]) <= parse_datetime(previous["grade_modified_at"])):
        return "source_chronology_conflict", current.pk
    return "revise", current.pk


def assess(source, evidence):
    course = course_binding(source, evidence["course"])
    if course:
        share_row(m.AcademicTerm, course.target.academic_term_id)
        share_row(m.CourseOffering, course.target_id)
        course = course_binding(source, evidence["course"])
    ownership = ownership_pin(source)
    people = participant_targets(source, course, evidence["people"])
    activities = pins(course, evidence)
    duplicates = Counter((row["user_id"], row["type"], row["activity_id"]) for row in evidence["grades"]
                         if row["type"] in CATEGORIES and row["activity_id"] is not None)
    items = []
    for row in evidence["grades"]:
        key = (row["user_id"], row["type"], row["activity_id"])
        participant = people.get(row["user_id"], {})
        enrollment = participant.get("enrollment_id")
        activity = activities.get(f'{row["type"]}:{row["activity_id"]}', {})
        revision = activity.get("revision_id")
        existing = None
        reason = row["state"]
        if reason == "visible":
            if row["type"] not in CATEGORIES:
                reason = "unsupported"
            elif duplicates[key] != 1:
                reason = "duplicate_activity_grade_items"
            elif not course or not ownership:
                reason = "course_or_source_ownership_required"
            elif not enrollment:
                reason = "active_enrollment_required"
            elif not revision:
                reason = activity.get("status", "binding_required")
            elif m.AssessmentDefinitionRevision.objects.get(pk=revision).maximum_score != provider_decimal(row["maximum"]):
                reason = "assessment_revision_or_scale_conflict"
            elif not 0 <= provider_decimal(row["score"]) <= provider_decimal(row["maximum"]):
                reason = "invalid_score"
            else:
                reason, existing = canonical_candidate(source, evidence["course"], row, enrollment, revision)
        items.append({"key": content_digest(grade_external_id(evidence["course"], row)), "user_id": row["user_id"],
                      "grade_item_id": row["source_id"], "activity_id": row["activity_id"],
                      "state": reason, "score": row["score"], "maximum": row["maximum"],
                      "enrollment_id": enrollment, "definition_revision_id": revision, "expected_head": existing})
    previous = committed_course(source, evidence["course"]).first()
    prior_context = previous.preview.evidence.get("rich", {}).get("context_id") if previous else None
    if prior_context and evidence.get("rich", {}).get("context_id") != prior_context:
        raise ConnectionConflict("The Moodle course context changed. Reconcile the source before synchronizing.")
    present = {item["key"] for item in items}
    absent = [] if previous is None else [
        {key: item[key] for key in ("key", "user_id", "grade_item_id", "activity_id")}
        for item in previous.preview.plan["items"] if item["key"] not in present
    ]
    result = {"course_binding_id": course.pk if course else None, "offering_id": course.target_id if course else None,
              "ownership_binding_id": ownership, "participants": people, "activities": activities,
              "items": items, "absent": absent}
    if ownership and "rich" in evidence:
        result["academic_evidence"] = metadata.plan(course, source, evidence, people, activities)
    return result


def committed_course(source, course_id):
    return m.ManagedMoodleSyncCommit.objects.filter(preview__source=source, preview__course_id=course_id
                                                   ).select_related("preview").order_by("-pk")


def bind_assessment(*, actor, institution, course_id, activity_type, activity_id, definition_revision_id):
    version, _, evidence, _ = pinned(actor, institution, course_id)
    activity = next((item for item in evidence["activities"] if item["type"] == activity_type
                     and item["source_id"] == activity_id), None)
    if not activity or not activity["course_module_id"] or activity["maximum"] is None:
        raise ConnectionConflict("This Moodle activity has no verified numeric scale and module.")
    with transaction.atomic():
        actor, institution = connection.authorize(actor, institution)
        row = mapping.verified_row(institution, version=version, lock=True)
        source = mapping.active_source(row, lock=True)
        course = course_binding(source, course_id)
        revision = m.AssessmentDefinitionRevision.objects.select_related("definition").filter(pk=definition_revision_id).first()
        return record_assessment_binding(actor, institution, row, source, course, activity, revision)


def record_assessment_binding(actor, institution, row, source, course, activity, revision):
    activity_type, activity_id = activity["type"], activity["source_id"]
    if not course or not revision or revision.definition.course_offering_id != course.target_id:
        raise ConnectionConflict("Choose a current assessment in the mapped offering.")
    share_row(m.AssessmentDefinition, revision.definition_id)
    revision.definition.refresh_from_db()
    if (revision.definition.institution_id != institution.pk or revision.definition.current_revision_id != revision.pk
            or revision.category != CATEGORIES[activity_type] or revision.score_kind != "numeric"
            or revision.maximum_score != provider_decimal(activity["maximum"])):
        raise ConnectionConflict("The assessment type, version or numeric scale does not match Moodle.")
    history = m.ExternalAssessmentDefinitionIdentity.objects.filter(course_binding=course)
    earlier = history.filter(activity_type=activity_type, activity_id=activity_id,
                             module_id=activity["course_module_id"]).order_by("-version").first()
    if earlier and earlier.revision_id == revision.pk:
        return earlier
    if (earlier and earlier.revision.definition_id != revision.definition_id or
            history.filter(revision__definition_id=revision.definition_id).exclude(
                activity_type=activity_type, activity_id=activity_id, module_id=activity["course_module_id"]).exists()):
        raise ConnectionConflict("Existing assessment bindings require reconciliation.")
    if earlier is None and (history.filter(module_id=activity["course_module_id"]).exists()
            or history.filter(activity_type=activity_type, activity_id=activity_id).exists()):
        raise ConnectionConflict("Existing activity identities require reconciliation.")
    pin = m.ExternalAssessmentDefinitionIdentity.objects.create(
        course_binding=course, activity_type=activity_type, activity_id=int(activity_id),
        module_id=int(activity["course_module_id"]), revision=revision,
        version=earlier.version + 1 if earlier else 1, previous=earlier, recorded_by=actor,
    )
    row.mapping_version += 1
    row.save(update_fields=["mapping_version"])
    m.AuditEvent.objects.create(institution=institution, actor=actor, action="moodle.assessment.bound",
        object_type="assessment_definition", object_id=str(revision.definition_id),
        metadata={"source_id": source.pk, "assessment_revision_id": revision.pk})
    return pin


def pinned(actor, institution, course_id):
    version, snapshot = source_snapshot(actor, institution, course_id)
    if snapshot["course"]["source_id"] != course_id:
        raise ConnectionConflict("Moodle returned a different course.")
    return version, parse_datetime(snapshot["retrieved_at"]), normalized(snapshot), snapshot.get("capture", {})


def create_preview(*, actor, institution, course_id):
    version, observed_at, evidence, capture = pinned(actor, institution, course_id)
    with transaction.atomic():
        actor, institution = connection.authorize(actor, institution)
        row = mapping.verified_row(institution, version=version, lock=True)
        source = mapping.active_source(row, lock=True)
        plan = assess(source, evidence)
        key = content_digest([row.pk, row.version, row.mapping_version, source.pk, actor.pk, evidence, plan])
        return m.ManagedMoodleSyncPreview.objects.create(connection=row, source=source, actor=actor,
            course_id=course_id, connection_version=row.version, mapping_version=row.mapping_version,
            observed_at=observed_at, evidence=evidence, plan=plan, digest=key, capture=capture)


def read_preview(actor, institution, course_id, preview_id, expected_digest):
    item = m.ManagedMoodleSyncPreview.objects.filter(
        pk=preview_id, connection__institution=institution, course_id=course_id, actor=actor,
    ).first()
    if not item or item.digest != expected_digest:
        raise ConnectionConflict("The approved Moodle preview does not match this request.")
    return item


def assessment_targets(institution, course_id):
    row = mapping.verified_row(institution)
    course = course_binding(mapping.active_source(row), course_id)
    if not course:
        return []
    return list(m.AssessmentDefinitionRevision.objects.filter(
        definition__institution=institution, definition__course_offering_id=course.target_id,
        definition__current_revision_id=F("pk"), category__in=CATEGORIES.values(),
        score_kind="numeric", maximum_score__isnull=False,
    ).order_by("title", "pk").values("id", "title", "category", "maximum_score")[:100])


def last_completed(institution, source_id):
    return m.ManagedMoodleSyncCommit.objects.filter(
        preview__connection__institution=institution, preview__source_id=source_id,
    ).order_by("-created_at", "-pk").first() if source_id else None


def history(institution):
    records = m.ManagedMoodleSyncPreview.objects.filter(connection__institution=institution).select_related(
        "source", "actor", "confirmation").order_by("-created_at", "-pk")[:50]
    previews = [{"id": row.pk, "course_id": row.course_id, "source_id": row.source_id,
             "source": row.source.display_name, "actor": row.actor.get_username(),
             "observed_at": row.observed_at, "previewed_at": row.created_at,
             "committed_at": row.confirmation.created_at if hasattr(row, "confirmation") else None,
             "status": ("confirmed" if hasattr(row, "confirmation") else
                        "expired" if timezone.now() - row.created_at > PREVIEW_AGE else "awaiting_confirmation"),
             "summary": row.confirmation.summary if hasattr(row, "confirmation") else summarize(row.plan)}
            for row in records]
    failed = m.AuditEvent.objects.filter(institution=institution, object_type="moodle_sync_failure",
                                        action__in=SYNC_FAILURES).select_related("actor").order_by("-timestamp", "-pk")[:50]
    for row in failed:
        _, course_id = row.object_id.split("-", 1)
        previews.append({"id": "failure-" + str(row.pk), "course_id": course_id, "source_id": row.metadata["source_id"],
                         "source": "Managed Moodle", "actor": row.actor.get_username(), "status": "failed",
                         "failure": SYNC_FAILURES[row.action], "previewed_at": row.timestamp, "committed_at": None,
                         "observed_at": None, "summary": None})
    runs = sorted(previews, key=lambda row: row["committed_at"] or row["previewed_at"], reverse=True)[:50]
    titles = {
        (source_id, course_id): title for source_id, course_id, title in m.ExternalOfferingIdentity.objects.filter(
            record__source__institution=institution, target__academic_term__institution=institution,
            record__entity_type=mapping.OFFERING, record__source_context=mapping.CONTEXTS[mapping.OFFERING],
            record__source_id__in={run["source_id"] for run in runs},
            record__external_id__in={run["course_id"] for run in runs},
        ).values_list("record__source_id", "record__external_id", "target__title")
    }
    for run in runs:
        run["course_title"] = titles.get((run["source_id"], run["course_id"]))
    return runs


SYNC_FAILURES = {
    "moodle.sync.source_unavailable": "Moodle retrieval failed. Check the connection and service scope.",
    "moodle.sync.validation_failed": "Verification failed. Review the source or create a new preview.",
}


def record_failure(actor, institution, course_id, *, provider=False):
    with transaction.atomic():
        actor, institution = connection.authorize(actor, institution)
        row = connection.current(institution)
        if row and row.source_id:
            m.AuditEvent.objects.create(institution=institution, actor=actor,
                action="moodle.sync.source_unavailable" if provider else "moodle.sync.validation_failed",
                object_type="moodle_sync_failure", object_id=f"{row.pk}-{course_id}", metadata={"source_id": row.source_id})


def audit_commit(actor, institution, run):
    m.AuditEvent.objects.create(institution=institution, actor=actor, action="moodle.sync.confirmed",
                                object_type="moodle_sync", object_id=str(run.pk))


def append_result(institution, source, run, row, item):
    definition = m.AssessmentDefinitionRevision.objects.get(pk=item["definition_revision_id"])
    if item["expected_head"] is None:
        part = m.AssessmentParticipation.objects.create(institution=institution,
            enrollment_id=item["enrollment_id"], definition_id=definition.definition_id)
        result = m.AssessmentResult.objects.create(institution=institution, participation=part)
        record = m.ExternalSourceRecord.objects.create(source=source, entity_type="result", source_context=GRADE_CONTEXT,
            external_id=grade_external_id(run.preview.course_id, row), provenance_status="verified",
            retrieved_at=run.confirmed_observed_at, processed_at=timezone.now(),
            source_updated_at=parse_datetime(row["grade_modified_at"]) if row["grade_modified_at"] else None)
        m.ExternalResultIdentity.objects.create(record=record, target=result)
        m.AcademicRecordProvenance.objects.create(institution=institution, assessment_result=result,
                                                  origin="imported", source_record=record)
        previous = None
    else:
        previous = m.AssessmentResultRevision.objects.select_related("source_record").get(pk=item["expected_head"])
        result, record = previous.result, previous.source_record
    revision = m.AssessmentResultRevision.objects.create(
        result=result, previous=previous, sequence=previous.sequence + 1 if previous else 1,
        origin="imported", source_record=record, definition_revision=definition, result_state="graded",
        score_kind="numeric", raw_score=provider_decimal(row["score"]), maximum_score=definition.maximum_score,
        authority_state="official", publication="unpublished",
    )
    if m.AssessmentResult.objects.filter(pk=result.pk, current_revision_id=item["expected_head"]).update(
            current_revision=revision) != 1:
        raise ConnectionConflict("A canonical result changed. Create a new Moodle preview.")
    m.ManagedMoodleImportedRevision.objects.create(commit=run, revision=revision, grade_key=item["key"],
                                                    observation_digest=content_digest(row))


def summarize(plan):
    states = Counter(item["state"] for item in plan["items"])
    skipped = sum(states[state] for state in ("hidden", "missing", "unavailable", "unsupported"))
    imported = states["import"] + states["revise"]
    result = {"processed": len(plan["items"]), "imported": imported, "new": states["import"], "revised": states["revise"],
            "unchanged": states["unchanged"], "skipped": skipped, "absent": len(plan["absent"]),
            "blocked": len(plan["items"]) - imported - states["unchanged"] - skipped, "states": dict(states)}
    if rich := plan.get("academic_evidence"):
        result["academic_evidence"] = {
            "policy_version": rich["policy_version"], "reported": rich["reported"], "blocked": rich["blocked"],
            "observations": dict(Counter(item["state"] for item in rich["items"])),
            "visibility_shadow": dict(Counter(item["facts"]["visibility"] for item in rich["items"])),
        }
    return result


def confirm(*, actor, institution, course_id, preview_id, digest, automation_policy=None):
    require_admin(resolve_scope(actor, institution.pk)[1])
    original = read_preview(actor, institution, course_id, preview_id, digest)
    previous_commit = m.ManagedMoodleSyncCommit.objects.filter(preview=original).first()
    if previous_commit:
        return previous_commit
    version, observed_at, evidence, capture = pinned(actor, institution, course_id)
    with transaction.atomic():
        actor, institution = connection.authorize(actor, institution)
        row = mapping.verified_row(institution, version=version, lock=True)
        source = mapping.active_source(row, lock=True)
        if automation_policy is not None:
            from .managed_moodle_publication import assert_policy
            course = assert_policy(automation_policy, row, source)
            if course.record.external_id != course_id:
                raise ConnectionConflict("Moodle authorization belongs to another course.")
        preview = read_preview(actor, institution, course_id, preview_id, digest)
        retry = m.ManagedMoodleSyncCommit.objects.filter(preview=preview).first()
        if retry:
            return retry
        if (preview.connection_id != row.pk or preview.source_id != source.pk or preview.connection_version != row.version
                or preview.mapping_version != row.mapping_version or timezone.now() - preview.created_at > PREVIEW_AGE
                or observed_at < preview.observed_at or preview.evidence != evidence):
            raise ConnectionConflict("Moodle evidence or connection changed. Create a new preview.")
        plan = assess(source, evidence)
        if plan != preview.plan:
            raise ConnectionConflict("Institutional bindings or canonical records changed. Create a new preview.")
        if content_digest([row.pk, row.version, row.mapping_version, source.pk, actor.pk, evidence, plan]) != preview.digest:
            raise ConnectionConflict("The stored Moodle preview no longer matches its approval.")
        latest = committed_course(source, course_id).first()
        if latest and latest.confirmed_observed_at > observed_at:
            raise ConnectionConflict("A newer Moodle sync has already been confirmed.")
        run = m.ManagedMoodleSyncCommit.objects.create(preview=preview, confirmed_observed_at=observed_at,
                                                       summary=summarize(plan), capture=capture)
        for grade, item in zip(evidence["grades"], plan["items"], strict=True):
            if item["state"] in {"import", "revise"}:
                append_result(institution, source, run, grade, item)
        metadata.append(run, plan.get("academic_evidence", {}), capture)
        audit_commit(actor, institution, run)
        return run


def current_visible_observation(revision):
    link = m.ManagedMoodleImportedRevision.objects.filter(revision=revision).select_related(
        "commit__preview__connection", "commit__preview__source").first()
    if not link:
        return False
    preview = link.commit.preview
    latest = committed_course(preview.source, preview.course_id).first()
    connector = preview.connection
    if (not latest or revision.result.current_revision_id != revision.pk
            or preview.source.status != "active"
            or revision.definition_revision.definition.current_revision_id != revision.definition_revision_id
            or connector.version != latest.preview.connection_version
            or connector.mapping_version != latest.preview.mapping_version
            or connector.status != "authorized" or ownership_pin(preview.source) != latest.preview.plan["ownership_binding_id"]):
        return False
    newer = m.ManagedMoodleSyncPreview.objects.filter(source=preview.source, course_id=preview.course_id,
        connection=connector, connection_version=connector.version, mapping_version=connector.mapping_version,
        observed_at__gt=latest.confirmed_observed_at).order_by("-observed_at", "-created_at").first()
    if newer:
        item = next((row for row in newer.plan["items"] if row["key"] == link.grade_key), None)
        if not item or item["state"] != "unchanged" or item["expected_head"] != revision.pk:
            return False
    for grade, item in zip(latest.preview.evidence["grades"], latest.preview.plan["items"], strict=True):
        if item["key"] != link.grade_key or item["state"] not in {"import", "revise", "unchanged"}:
            continue
        if (grade["state"] != "visible" or provider_decimal(grade["score"]) != revision.raw_score
                or provider_decimal(grade["maximum"]) != revision.maximum_score
                or item["enrollment_id"] != revision.result.participation.enrollment_id
                or item["definition_revision_id"] != revision.definition_revision_id):
            return False
        return ((latest.pk == link.commit_id and content_digest(grade) == link.observation_digest)
                or item["state"] == "unchanged" and item["expected_head"] == revision.pk)
    return False
