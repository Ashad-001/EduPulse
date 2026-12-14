"""Exact Award Final paper configuration and separately authorized publication window."""
from datetime import datetime, timedelta, timezone as utc
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .. import models as m
from . import academics, assessments
from .award_local_paper import active_roster, attest_roster, load_roster, matching_dates
from .award_semester_import import DIGEST, INSTITUTION, _semester_guard
from .award_sync import SOURCE, current_checkpoint

OPERATOR = "award-final-platform-operator"
PUBLICATION_ACTION = "award.publication_authority.issued"
PAPER_ACTION = "award.paper_definition.configured"
PAPER_CODE = "PAPER015"
PAPER_TITLE = "Fictional Paper Assessment Lab"
ASSESSMENT = "Paper Techniques Check"
SCOPES = ((2, 1), (3, 2), (4, 3))
START = datetime(2026, 10, 1, tzinfo=utc.utc)
DUE = datetime(2026, 10, 28, 12, tzinfo=utc.utc)


def _scope(operator, request_id):
    _semester_guard()
    if not isinstance(request_id, UUID):
        raise ValidationError("Supply the exact approved request UUID.")
    scope = m.Institution.objects.select_for_update().get(pk=1, code=INSTITUTION, status="active")
    actor = m.User.objects.select_for_update().filter(pk=operator.pk, username=OPERATOR, is_active=True).first()
    if actor is None or not actor.is_admin() or not m.AuditEvent.objects.filter(
            institution=scope, actor=actor, action="award.platform_operator.provisioned").exists():
        raise PermissionDenied("The active audited Award Final operator must authorize this operation.")
    semester = m.AwardSemesterReceipt.objects.get(source__institution=scope, source__namespace=SOURCE,
                                                 source__status="active", digest=DIGEST)
    return scope, actor, semester


@transaction.atomic
def configure_paper(*, operator, administrator, teacher, request_id):
    scope, actor, semester = _scope(operator, request_id)
    if current_checkpoint(semester) != "midterm":
        raise ValidationError("The paper configuration requires the exact Midterm starting state.")
    admin, _ = academics._authorize(administrator, scope)
    if admin.username != "award-sem-admin" or teacher.username != "award-sem-teacher-1":
        raise PermissionDenied("Use the approved institution administrator and Leena's authenticated identity.")
    membership = academics._membership(
        scope, m.InstitutionMembership.objects.get(pk=2, user=teacher), "teacher")
    learners = [academics._membership(scope, m.InstitutionMembership.objects.get(
        pk=pk, user__username=alias), "student") for pk, alias in
        ((25, "award-sem-student-21"), (5, "award-sem-student-01"))]
    prior = list(m.AuditEvent.objects.filter(institution=scope, request_id=request_id))
    if prior:
        if len(prior) == 1 and prior[0].action == PAPER_ACTION and prior[0].actor_id == actor.pk:
            return m.AwardLocalPaperRoster.objects.get(pk=prior[0].object_id, actor=admin,
                profile__assignment__membership=membership, profile__revision__author=teacher)
        raise ValidationError("The request UUID is already in use.")
    if m.CourseOffering.objects.filter(academic_term__institution=scope, course_code=PAPER_CODE).exists():
        raise ValidationError("PAPER015 is already configured or conflicts with this exact operation.")
    term = m.AcademicTerm.objects.get(institution=scope, status="open",
                                    external_identities__record__source=semester.source)
    offering = academics.create_course_offering(actor=admin, institution=scope, academic_term=term,
                    course_code=PAPER_CODE, title=PAPER_TITLE, section="A", status="open")
    assignment = academics.assign_teacher(actor=admin, institution=scope, course_offering=offering,
                                         membership=membership)
    dates = {academics.enroll_student(actor=admin, institution=scope, course_offering=offering,
             membership=learner).pk: START for learner in learners}
    capability = m.AcademicCapabilityGrant.objects.create(membership=membership, course_offering=offering,
        operation="definition.create", enabled=True, recorded_by=actor, decision_reference=request_id,
        expires_at=timezone.now()+timedelta(minutes=5))
    metadata = {"membership_id": membership.pk, "course_offering_id": offering.pk}
    m.AuditEvent.objects.create(institution=scope, actor=actor, action="award.paper_definition.capability_granted",
        object_type="academic_capability", object_id=str(capability.pk), metadata=metadata)
    definition = assessments.create_definition(actor=teacher, institution=scope, course_offering=offering, metadata={
        "title": ASSESSMENT, "category": "midterm", "score_kind": "numeric", "maximum_score": "20",
        "weight": "0", "weight_unit": "percentage", "weight_scope": "course",
        "due_precision": "instant", "due_at": DUE, "due_timezone": "Asia/Bahrain",
        "publication": "published", "availability": "available",
    })
    profile = m.AwardPaperAssessment.objects.create(revision=definition.current_revision, assignment=assignment,
                                                    mark_step="0.5")
    pin = attest_roster(actor=admin, institution_id=scope.pk, profile_id=profile.pk, effective_dates=dates)
    capability.enabled = False
    capability.revoked_at = timezone.now()
    capability.save(update_fields=["enabled", "revoked_at", "updated_at"])
    m.AuditEvent.objects.create(institution=scope, actor=actor, action="award.paper_definition.capability_consumed",
        object_type="academic_capability", object_id=str(capability.pk), metadata=metadata)
    m.AuditEvent.objects.create(institution=scope, actor=actor, action=PAPER_ACTION,
        object_type="award_local_paper_roster", object_id=str(pin.pk), request_id=request_id, metadata=metadata)
    return pin


def _publication_scopes(scope, semester, paper_offering_id):
    paper = m.CourseOffering.objects.filter(pk=paper_offering_id, academic_term__institution=scope,
            course_code=PAPER_CODE, title=PAPER_TITLE, section="A", status="open").first()
    if not paper:
        raise ValidationError("The exact configured PAPER015/A offering is required.")
    profile = m.AwardPaperAssessment.objects.get(assignment__course_offering=paper, assignment__membership_id=2,
                                                 revision__title=ASSESSMENT)
    pin = load_roster(scope, profile)
    roster = list(active_roster(scope, paper.pk))
    if matching_dates(pin, roster) is None or {entry.membership_id for entry in roster} != {25, 5}:
        raise ValidationError("The approved paper roster changed.")
    for membership_id, offering_id in SCOPES:
        if (not m.ExternalOfferingIdentity.objects.filter(record__source=semester.source,
                record__external_id=f"award-sem-offering-{offering_id}", target_id=offering_id).exists()
                or not m.ExternalMembershipIdentity.objects.filter(record__source=semester.source,
                record__external_id=f"award-sem-teacher-{offering_id}", target_id=membership_id).exists()):
            raise ValidationError("A pinned original Award offering or teacher identity changed.")
    return (*SCOPES, (2, paper.pk))


@transaction.atomic
def open_publication_grants(*, operator, paper_offering_id, request_id):
    scope, actor, semester = _scope(operator, request_id)
    scopes = _publication_scopes(scope, semester, paper_offering_id)
    prior = list(m.AuditEvent.objects.filter(institution=scope, request_id=request_id).order_by("pk"))
    if prior:
        if ([(e.metadata.get("membership_id"), e.metadata.get("course_offering_id")) for e in prior] != list(scopes)
                or any(e.actor_id != actor.pk or e.action != PUBLICATION_ACTION for e in prior)):
            raise ValidationError("The request UUID is already in use.")
        return [int(e.object_id) for e in prior]
    if current_checkpoint(semester) != "midterm":
        raise ValidationError("A fresh publication window requires the approved Midterm starting state.")
    now = timezone.now()
    expiry = now + timedelta(minutes=20)
    output = []
    for membership_id, offering_id in scopes:
        if not m.TeacherAssignment.objects.filter(course_offering_id=offering_id, course_offering__status="open",
                course_offering__academic_term__institution=scope, course_offering__academic_term__status="open",
                membership_id=membership_id, membership__institution=scope, membership__institutional_role="teacher",
                membership__status="active", membership__user__is_active=True, status="active").exists():
            raise PermissionDenied("Every publisher must have the current approved teaching assignment.")
        grant = m.AcademicPublicationGrant.objects.select_for_update().filter(
            membership_id=membership_id, offering_id=offering_id).first()
        if grant is None and offering_id != paper_offering_id:
            raise ValidationError("An original grant row is missing.")
        if grant and (grant.revoked_at is None and grant.expires_at > now):
            raise ValidationError("An approved grant already has an active or scheduled window.")
        previous = {key: getattr(grant, key, None) for key in ("starts_at", "expires_at", "revoked_at")}
        prior_reference = grant.decision_reference if grant else None
        if grant is None:
            grant = m.AcademicPublicationGrant(membership_id=membership_id, offering_id=offering_id)
        grant.starts_at, grant.expires_at, grant.revoked_at = now, expiry, None
        grant.decision_reference = f"award-final:{request_id}"
        grant.save()
        values = {f"previous_{key}": value.isoformat() if value else None for key, value in previous.items()}
        m.AuditEvent.objects.create(institution=scope, actor=actor, action=PUBLICATION_ACTION,
            object_type="academic_publication_grant", object_id=str(grant.pk), request_id=request_id, metadata={
                "membership_id": membership_id, "course_offering_id": offering_id,
                "starts_at": now.isoformat(), "expires_at": expiry.isoformat(),
                "previous_decision_reference": prior_reference, **values,
            })
        output.append(grant.pk)
    return output
