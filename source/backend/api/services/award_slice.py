"""Local-only synthetic import and checkpoint reads over canonical records."""
from copy import deepcopy
from datetime import timedelta
from uuid import NAMESPACE_URL, uuid5

from django.conf import settings
from django.db import connection, transaction
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from .. import award_contract as contract
from .. import models as m
from ..institutional_access import resolve_scope, visible_enrollments, visible_offerings
from . import academic_publication
from ..award_contract import fixture  # Public entry for the bounded demonstration fixture.


def _guard():
    if (not getattr(settings, "AWARD_SYNTHETIC_SLICE", False)
            or set(settings.DATABASES) != {"default"}
            or connection.vendor != "sqlite" or connection.settings_dict["NAME"] != ":memory:"):
        raise PermissionDenied("The award slice is restricted to its isolated in-memory target.")
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA database_list")
        databases = [(name, filename) for _, name, filename in cursor.fetchall() if name != "temp"]
    if databases != [("main", "")]:
        raise PermissionDenied("The award database connection is not isolated.")


def _bind(source, kind, key, target, binding):
    reference = m.ExternalSourceRecord.objects.create(
        source=source, entity_type=kind, external_id=key,
    )
    binding.objects.create(record=reference, target=target)


def import_slice(data):
    _guard()
    data = deepcopy(data)
    digest = contract.validate(data)
    return _apply(data, digest)


@transaction.atomic
def _apply(data, digest):
    existing = m.AwardSliceReceipt.objects.filter(
        source__institution__code=contract.INSTITUTION, source__namespace=contract.SOURCE,
    ).first()
    if existing:
        contract.require(existing.digest == digest, "The same source identity has conflicting content.")
        return existing
    contract.require(not m.Institution.objects.filter(code=contract.INSTITUTION).exists(),
                     "The fictional source identity already belongs to another import.")
    institution = m.Institution.objects.create(code=contract.INSTITUTION, name=data["institution"]["name"])
    source = m.IntegrationSource.objects.create(institution=institution, namespace=contract.SOURCE,
                                               display_name="Synthetic award fixture", category="other")
    spec = data["term"]
    term = m.AcademicTerm.objects.create(institution=institution, code=spec["id"], name=spec["name"],
                                        start_date=spec["starts"], end_date=spec["ends"], status="open")
    _bind(source, "academic_term", spec["id"], term, m.ExternalTermIdentity)
    spec = data["offering"]
    offering = m.CourseOffering.objects.create(academic_term=term, course_code=spec["code"],
                                              title=spec["title"], section=spec["section"], status="open")
    _bind(source, "course_offering", spec["id"], offering, m.ExternalOfferingIdentity)
    members = {}
    for person in data["people"]:
        user = m.User.objects.create_user(username=person["id"], first_name=person["name"],
                                          role=person["role"], password=None)
        member = m.InstitutionMembership.objects.create(institution=institution, user=user,
                                                        institutional_role=person["role"])
        _bind(source, "membership", person["id"], member, m.ExternalMembershipIdentity)
        members[person["id"]] = member
    teacher = members[data["teacher_assignment"]]
    m.TeacherAssignment.objects.create(membership=teacher, course_offering=offering)
    m.AcademicPublicationGrant.objects.create(membership=teacher, offering=offering,
        decision_reference="Synthetic award fixture seeding only", expires_at=timezone.now() + timedelta(days=1))
    enrolments = {key: m.Enrollment.objects.create(membership=members[key], course_offering=offering)
                  for key in data["enrolments"]}
    definitions = {}
    for item in data["assessments"]:
        definition = m.AssessmentDefinition.objects.create(institution=institution, course_offering=offering)
        definitions[item["id"]] = m.AssessmentDefinitionRevision.objects.create(
            definition=definition, sequence=1, author=teacher.user, title=item["title"],
            category=item["category"], score_kind="numeric", maximum_score=contract.number(item["maximum"]),
            weight=contract.number(item["weight"]), weight_unit="percentage", weight_scope="course",
            due_precision="instant", due_at=contract.instant(item["due"]), due_timezone="UTC",
            publication="published", availability="available",
        )
    observations = []
    for item in data["observations"]:
        observations.append(_apply_observation(item, enrolments[item["learner"]],
                                               definitions[item["assessment"]], teacher, offering, institution))
    return m.AwardSliceReceipt.objects.create(source=source, offering=offering, digest=digest,
        contract=data["version"], seed=data["seed"], checkpoints=data["checkpoints"], observations=observations)


def _apply_observation(item, enrollment, definition, teacher, offering, institution):
    from .local_assessment_evidence import record_initial_observation

    attempt, revision = record_initial_observation(
        institution=institution, enrollment=enrollment, definition=definition, author=teacher.user,
        submission=item["submission"],
        submitted_at=contract.instant(item["submitted_at"]) if item["submitted_at"] else None,
        graded_at=contract.instant(item["graded_at"]) if item["score"] is not None else None,
        score=contract.number(item["score"]) if item["score"] is not None else None,
    )
    metadata = {key: item[key] for key in ("id", "assessment", "observed_at", "coverage", "released_at", "submission")}
    metadata.update(attempt_revision=attempt.pk, result_revision=revision.pk if revision else None, release_event=None)
    if revision is None:
        return metadata
    if item["released_at"] is not None:
        event = academic_publication.publish_grade(
            actor=teacher.user, institution_id=institution.pk, offering_id=offering.pk,
            enrollment_id=enrollment.pk, revision_id=revision.pk, action="release",
            expected_event_id=None, request_id=uuid5(NAMESPACE_URL, f"{contract.SOURCE}:{item['id']}:release"),
            reason="Fictional source release seeded by the award adapter, not a teacher interaction.",
        )
        metadata["release_event"] = event.pk
    return metadata


def checkpoint(user, institution_id, offering_id, as_of):
    """Return an authorized as-of view of canonical revisions for a pinned checkpoint."""
    _guard()
    cutoff = contract.instant(as_of)
    try:
        institution, member = resolve_scope(user, institution_id)
    except Http404 as exc:
        raise PermissionDenied("Award offering is outside the current academic scope.") from exc
    if (member.institutional_role not in ("teacher", "student")
            or not visible_offerings(institution, member).filter(pk=offering_id).exists()):
        raise PermissionDenied("Award offering is outside the current academic scope.")
    receipt = m.AwardSliceReceipt.objects.filter(
        source__institution=institution, source__namespace=contract.SOURCE, offering_id=offering_id,
    ).first()
    contract.require(receipt and as_of in receipt.checkpoints, "An exact fixture checkpoint is required.")
    teacher = member.institutional_role == "teacher"
    enrolments = visible_enrollments(institution, member).filter(course_offering_id=offering_id)
    metadata = {row["attempt_revision"]: row for row in receipt.observations if contract.instant(row["observed_at"]) <= cutoff}
    attempts = m.AssessmentAttemptRevision.objects.filter(
        pk__in=metadata, attempt__institution=institution, attempt__participation__enrollment__in=enrolments,
    ).select_related("attempt__definition_revision", "attempt__participation__enrollment__membership").order_by("pk")
    results = m.AssessmentResultRevision.objects.filter(
        pk__in=[entry["result_revision"] for entry in metadata.values() if entry["result_revision"]],
        result__institution=institution, result__participation__enrollment__in=enrolments, graded_at__lte=cutoff,
    ).in_bulk()
    releases = m.GradePublicationEvent.objects.filter(
        pk__in=[entry["release_event"] for entry in metadata.values() if entry["release_event"]], action="release",
    ).in_bulk()
    rows = []
    for attempt in attempts:
        facts = metadata[attempt.pk]
        result = results.get(facts["result_revision"])
        event = releases.get(facts["release_event"])
        is_released = bool(result and event and result.attempt_revision_id == attempt.pk
            and event.revision_id == result.pk and contract.instant(facts["released_at"]) <= cutoff)
        if not teacher and not is_released:
            continue
        state = ("released" if is_released else "withheld" if result and event is None
                 else "unreleased" if result else facts["submission"])
        if state == 'not_yet_due' and attempt.attempt.definition_revision.due_at <= cutoff:
            state = 'unknown'
        row = dict(assessment=attempt.attempt.definition_revision.title, state=state,
                   revision_id=result.pk if result else None, score=result.raw_score if result else None,
                   maximum=attempt.attempt.definition_revision.maximum_score)
        if teacher:
            row.update(learner=attempt.attempt.participation.enrollment.membership_id,
                       submission=facts["submission"], submitted_at=attempt.submitted_at, late_state=attempt.late_state,
                       graded_at=result.graded_at if result else None,
                       provenance={"source": contract.SOURCE, "reference": facts["id"],
                                   "observed_at": facts["observed_at"], "coverage": facts["coverage"]})
        if is_released:
            row["released_at"] = facts["released_at"]
        rows.append(row)
    return rows
