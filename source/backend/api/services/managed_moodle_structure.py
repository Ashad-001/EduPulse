"""Explicit adoption of bounded Moodle structure into an onboarded institution."""
import re

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .. import models as m
from ..institutional_access import require_admin, resolve_scope
from . import academics, assessments, managed_moodle as connection, managed_moodle_academic as academic
from . import managed_moodle_import as sync, managed_moodle_mapping as mapping, onboarding, ownership


def proposals(row, source, snapshot):
    course_data = snapshot["course"]
    course_id = course_data["source_id"]
    result = {"offering": None, "assessments": [], "enrolments": []}
    title = course_data["title"]
    if (mapping.mapping(row, mapping.OFFERING, course_id)["status"] == "unmapped"
            and 0 < len(title) <= 200):
        shortname = (course_data.get("shortname") or "").upper()
        valid_code = re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,31}", shortname)
        result["offering"] = {"id": course_id, "title": title,
                              "code": shortname if valid_code else f"MOODLE-{course_id}"}
    course = sync.course_binding(source, course_id)
    if course:
        pins = list(m.ExternalAssessmentDefinitionIdentity.objects.filter(course_binding=course)
                    .values_list("activity_type", "activity_id", "module_id"))
        result["assessments"] = [
            {**item, "id": item["type"] + ":" + item["source_id"]}
            for item in snapshot["assessments"]
            if item["type"] in sync.CATEGORIES and item["grading_kind"] == "numeric"
            and item["course_module_id"] and item["maximum"] and 0 < len(item["name"]) <= 200
            and not any(int(item["course_module_id"]) == module
                        or (item["type"], int(item["source_id"])) == (kind, activity)
                        for kind, activity, module in pins)
        ]
        people = sync.normalized(snapshot)["people"]
        for user_id, state in sync.participant_targets(source, course, people).items():
            if state["status"] != "enrollment_required":
                continue
            member = m.InstitutionMembership.objects.filter(pk=state["membership_id"], institution_id=row.institution_id,
                    institutional_role="student", status="active", user__is_active=True).select_related("user").first()
            if member and not m.Enrollment.objects.filter(membership=member, course_offering=course.target).exists():
                result["enrolments"].append({"id": user_id, "membership_id": member.pk,
                    "recipient": member.user.get_full_name() or member.user.get_username()})
    for kind, entries in result.items():
        for item in (entries if isinstance(entries, list) else [entries] if entries else []):
            binding = [course.pk, course.target_id] if course else None
            item["digest"] = sync.content_digest([row.institution_id, row.pk, row.version, row.mapping_version,
                                                  source.pk, course_id, binding, kind, item])
    return result


@transaction.atomic
def preview(institution, snapshot):
    row = mapping.verified_row(institution, version=snapshot["version"])
    mapping.verify_versions(row, snapshot["mapping_version"])
    return {
        **proposals(row, mapping.active_source(row), snapshot),
        "terms": list(m.AcademicTerm.objects.filter(institution=institution, status="open")
                      .order_by("-start_date", "pk").values("id", "name")),
    }


def confirm(*, actor, institution, course_id, version, mapping_version, kind, source_id, digest, term_id=None):
    require_admin(resolve_scope(actor, institution.pk)[1])
    if not onboarding.enabled(institution) or not sync.enabled():
        raise connection.ConnectionConflict("Moodle structure onboarding is unavailable.")
    expected = mapping.verified_row(institution, version=version)
    mapping.verify_versions(expected, mapping_version)
    snapshot = academic.fetch(expected.url, connection.decrypt(expected), course_id, **connection.academic_options(expected))
    with transaction.atomic():
        actor, institution = onboarding.scope(actor, institution)
        row = mapping.verified_row(institution, version=version, lock=True)
        mapping.verify_versions(row, mapping_version)
        source = mapping.active_source(row, lock=True)
        options = proposals(row, source, snapshot)[kind]
        candidates = options if isinstance(options, list) else [options] if options else []
        item = next((candidate for candidate in candidates if candidate["id"] == source_id), None)
        if not item or item["digest"] != digest:
            raise connection.ConnectionConflict("This Moodle structure proposal changed or was accepted. Review a fresh preview.")
        if kind == "offering":
            term = m.AcademicTerm.objects.filter(pk=term_id, institution=institution, status="open").first()
            if not term:
                raise connection.ConnectionConflict("Select an open term in this institution.")
            offering = academics.create_course_offering(actor=actor, institution=institution,
                academic_term=term, course_code=item["code"], title=item["title"], section=f"M{course_id}", status="open")
            record = m.ExternalSourceRecord.objects.create(source=source, entity_type=mapping.OFFERING,
                source_context=mapping.CONTEXTS[mapping.OFFERING], external_id=course_id, provenance_status="verified",
                retrieved_at=parse_datetime(snapshot["retrieved_at"]), processed_at=timezone.now())
            identity = m.ExternalOfferingIdentity.objects.create(record=record, target=offering)
            m.AcademicRecordProvenance.objects.create(institution=institution, course_offering=offering,
                                                      origin="imported", source_record=record)
            target, reference = offering.pk, identity.pk
        else:
            course = sync.course_binding(source, course_id)
            if not course:
                raise connection.ConnectionConflict("The Moodle course has no current open offering.")
            if kind == "assessments":
                ownership.require_local_ownership(institution, "assessment_definitions")
                offering = academics._offering(institution, course.target, writable=True)
                fields = {"title": item["name"], "category": sync.CATEGORIES[item["type"]],
                          "score_kind": "numeric", "maximum_score": sync.provider_decimal(item["maximum"])}
                if item["due_at"]:
                    fields.update(due_precision="instant", due_at=parse_datetime(item["due_at"]), due_timezone="UTC")
                definition = assessments.record_definition(actor, institution, offering, fields)
                pin = sync.record_assessment_binding(actor, institution, row, source, course, item, definition.current_revision)
                target, reference = definition.pk, pin.pk
            else:
                member = m.InstitutionMembership(pk=item["membership_id"])
                enrolment = academics.enroll_student(actor=actor, institution=institution, course_offering=course.target,
                                                      membership=member)
                target, reference = enrolment.pk, course.pk
        if kind != "assessments":
            row.mapping_version += 1
            row.save(update_fields=["mapping_version"])
        m.AuditEvent.objects.create(institution=institution, actor=actor, action="moodle.structure.accepted",
            object_type=kind, object_id=str(target), metadata={"source_id": source.pk, "moodle_course_id": course_id,
                "moodle_identity": source_id, "typed_reference": reference, "proposal_digest": digest,
                "mapping_version": row.mapping_version, "observation_time": snapshot["retrieved_at"]})
        return {"id": target, "mapping_version": row.mapping_version}
