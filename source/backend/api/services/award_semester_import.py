"""Import the reviewed fictional semester into the existing academic store."""

import json
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .. import models as m
from ..award_contract import instant, require
from ..award_semester import digest
from ..award_semester_export import read_csv
from .award_slice import _apply_observation, _bind, _guard

DIGEST = "2d2123e0254e127db3d983fff852599f55af9e06ddcb630c0214d0e2408e93fd"
INSTITUTION = "AWARD-EP003"


def _semester_guard():
    if settings.SETTINGS_MODULE == "api.award_runtime_settings":
        from ..award_runtime_settings import verify_database
        verify_database()
    elif settings.SETTINGS_MODULE == "api.award_rehearsal_settings":
        from ..award_rehearsal_settings import verify_database
        verify_database()
    elif settings.SETTINGS_MODULE == "api.award_final_settings":
        from ..award_final_settings import verify_database
        verify_database()
    else:
        _guard()


def load_semester(path):
    path = Path(path)
    return read_csv(path) if path.is_dir() else json.loads(path.read_bytes())


def import_semester(data, *, recorded_through=None):
    _semester_guard()
    require(digest(data) == DIGEST, "Only the reviewed fictional semester is supported.")
    if recorded_through is not None:
        require(settings.SETTINGS_MODULE in ("api.award_rehearsal_settings", "api.award_final_settings") and recorded_through <= timezone.now(),
                "A historical bootstrap cutoff requires the dedicated rehearsal or final runtime.")
    return _apply(data, recorded_through)


@transaction.atomic
def _apply(data, recorded_through):
    existing = m.AwardSemesterReceipt.objects.filter(source__institution__code=INSTITUTION).first()
    if existing:
        require(existing.digest == DIGEST, "Existing semester has a different digest.")
        return existing
    require(not m.Institution.objects.filter(code=INSTITUTION).exists(), "Fictional institution already exists.")
    institution = m.Institution.objects.create(code=INSTITUTION, name=data["institution"]["name"])
    source = m.IntegrationSource.objects.create(institution=institution, namespace=data["source"],
                                               display_name="Fictional award semester", category="other")
    spec = data["term"]
    term = m.AcademicTerm.objects.create(institution=institution, code=spec["id"], name="Fictional semester",
                                        start_date=instant(spec["starts_at"]).date(),
                                        end_date=instant(spec["ends_at"]).date(), status="open")
    _bind(source, "academic_term", spec["id"], term, m.ExternalTermIdentity)
    members = {}
    for person in data["people"]:
        role = person["role"]
        user = m.User.objects.create_user(username=person["id"], first_name=person["name"],
                                          role="admin" if role == "institution_admin" else role, password=None)
        member = m.InstitutionMembership.objects.create(institution=institution, user=user, institutional_role=role)
        _bind(source, "membership", person["id"], member, m.ExternalMembershipIdentity)
        members[person["id"]] = member
    offerings, teachers = {}, {}
    for item in data["offerings"]:
        offering = m.CourseOffering.objects.create(academic_term=term, course_code=item["code"],
                                                  title=item["title"], section="A", status="open")
        teacher = members[item["teacher"]]
        m.TeacherAssignment.objects.create(membership=teacher, course_offering=offering)
        m.AcademicPublicationGrant.objects.create(
            membership=teacher, offering=offering, decision_reference="Synthetic semester fixture release",
            starts_at=timezone.now(), expires_at=timezone.now() + timedelta(minutes=20 if recorded_through else 60),
        )
        _bind(source, "course_offering", item["id"], offering, m.ExternalOfferingIdentity)
        offerings[item["id"]] = offering
        teachers[item["id"]] = teacher
    enrollments = {}
    for item in data["enrollments"]:
        enrollments[item["id"]] = m.Enrollment.objects.create(
            membership=members[item["learner"]], course_offering=offerings[item["offering"]])
    definitions = {}
    for item in data["assessments"]:
        offering = offerings[item["offering"]]
        definition = m.AssessmentDefinition.objects.create(institution=institution, course_offering=offering)
        definitions[item["id"]] = (m.AssessmentDefinitionRevision.objects.create(
            definition=definition, sequence=1, author=teachers[item["offering"]].user,
            title=item["title"], category="final_exam" if item["category"] == "final" else item["category"], score_kind="numeric",
            maximum_score=item["maximum"], weight=item["weight"], weight_unit="percentage", weight_scope="course",
            due_precision="instant", due_at=instant(item["due_at"]), due_timezone="UTC",
            publication="published", availability="available",
        ), item)
    metadata = []
    for item in data["observations"]:
        revision, assessment = definitions[item["assessment"]]
        offering_key = assessment["offering"]
        observation = dict(item, submission="submitted" if item["state"] == "ungraded" else item["state"])
        observation["score"] = str(item["score"]) if item["score"] is not None else None
        if item["released_at"] and instant(item["released_at"]) > (recorded_through or timezone.now()):
            observation["released_at"] = None
        canonical = _apply_observation(observation, enrollments[item["enrollment"]], revision,
                                       teachers[offering_key], offerings[offering_key], institution)
        canonical.update(released_at=item["released_at"], available_at=item["available_at"], source_kind=assessment["source"],
                         enrollment=item["enrollment"], state=item["state"], questions=item["questions"])
        metadata.append(canonical)
    return m.AwardSemesterReceipt.objects.create(
        source=source, digest=DIGEST, checkpoints=data["checkpoints"], observations=metadata,
        enrollment_dates={item["id"]: item["enrolled_at"] for item in data["enrollments"]},
        history=data["history"], standings=data["standings"], grading_policy=data["grading_policy"],
    )



def cohort_student_code(source_id):
    prefix = "award-sem-student-"
    suffix = source_id.removeprefix(prefix)
    if source_id.startswith(prefix) and len(suffix) == 2 and suffix.isascii() and suffix.isdigit():
        return f"CEDAR-{suffix}"
    return None


def checkpoint(user, institution_id, offering_id, name, *, student_detail=False):
    """Read just the canonical revisions eligible at a named award cutoff."""
    from django.http import Http404
    from ..institutional_access import resolve_scope, visible_enrollments, visible_offerings

    _semester_guard()
    institution, member = resolve_scope(user, institution_id)
    if member.institutional_role not in ("teacher", "student") or not visible_offerings(
            institution, member).filter(pk=offering_id).exists():
        raise Http404
    receipt = m.AwardSemesterReceipt.objects.get(source__institution=institution)
    cutoff = receipt.checkpoints[name]
    facts = {row["attempt_revision"]: row for row in receipt.observations
             if row["available_at"] <= cutoff and row["observed_at"] <= cutoff
             and receipt.enrollment_dates[row["enrollment"]] <= cutoff}
    enrollments = visible_enrollments(institution, member).filter(course_offering_id=offering_id)
    attempts = m.AssessmentAttemptRevision.objects.filter(
        pk__in=facts, attempt__participation__enrollment__in=enrollments
    ).select_related("attempt__definition_revision", "attempt__participation").order_by("pk")
    results = m.AssessmentResultRevision.objects.filter(
        attempt_revision__in=attempts, graded_at__lte=instant(cutoff)
    )
    revisions = {item.attempt_revision_id: item for item in results}
    from .award_sync import current_checkpoint, release_events

    release_map = release_events(receipt, facts.values())
    event_ids = list(release_map.values())
    events = m.GradePublicationEvent.objects.filter(action="release", pk__in=event_ids).in_bulk()
    student = member.institutional_role == "student"
    if student_detail and not student:
        raise Http404
    if student:
        if student_detail and name != current_checkpoint(receipt):
            raise Http404
        from .academic_publication import released_grades

        scope = enrollments.get()
        active_events = set(released_grades(institution_id, offering_id, scope.pk, timezone.now())
                            .filter(pk__in=event_ids).values_list("pk", flat=True))
    rows = []
    for attempt in attempts:
        if attempt.submitted_at and attempt.submitted_at > instant(cutoff):
            continue
        fact = facts[attempt.pk]
        revision = revisions.get(attempt.pk)
        event = events.get(release_map.get(attempt.pk))
        released = bool(revision and event and event.revision_id == revision.pk
                        and fact["released_at"] and fact["released_at"] <= cutoff)
        if student:
            released = released and event.pk in active_events
        if student_detail:
            definition = attempt.attempt.definition_revision
            submission = fact["submission"]
            rows.append({
                "definition_id": str(definition.definition_id),
                "state": "released" if released else "unreleased" if revision else fact["state"],
                "score": revision.raw_score if released else None, "maximum": definition.maximum_score,
                "questions": fact["questions"] if released else [], "coverage": fact["coverage"],
                "submission": "late" if submission == "submitted" and attempt.late_state == "late" else submission,
                "submitted_at": attempt.submitted_at, "canonical_submission": attempt.submission_state,
                "observed_at": fact["observed_at"], "graded_at": revision.graded_at if released else None,
                "academic_release": fact["released_at"] if released else None,
            })
            continue
        if student and not released:
            continue
        row = dict(assessment=attempt.attempt.definition_revision.title,
                   revision_id=revision.pk if revision else None,
                   score=revision.raw_score if revision else None,
                   maximum=attempt.attempt.definition_revision.maximum_score,
                   state="released" if released else ("withheld" if revision and not fact["released_at"]
                         else "unreleased" if revision else fact["state"]),
                   questions=fact["questions"] if revision else [])
        if not student:
            row.update(enrollment_id=attempt.attempt.participation.enrollment_id,
                       definition_id=str(attempt.attempt.definition_revision.definition_id),
                       submission=fact["submission"], late_state=attempt.late_state, submitted_at=attempt.submitted_at, canonical_submission=attempt.submission_state,
                       graded_at=revision.graded_at if revision else None,
                       observed_at=fact["observed_at"], coverage=fact["coverage"],
                       source=fact["source_kind"], source_reference=fact["id"],
                       academic_release=fact["released_at"] if released else None,
                       release_recorded=event.created_at if released else None)
        rows.append(row)
    from .award_paper_projection import checkpoint_facts

    rows.extend(checkpoint_facts(receipt, institution, offering_id, name, enrollments, student=student))
    return rows
