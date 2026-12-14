"""Explicit academic writes. No endpoints, startup hooks, or global-role bypass.

Planned/open terms and offerings permit roster preparation. Closed/archived
ones permit cleanup only. Duplicate participation is rejected, never implicitly
reactivated; repeated revocation/withdrawal is an idempotent no-op.
"""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from ..models import (AcademicTerm, AuditEvent, CourseOffering, Enrollment,
                      Institution, InstitutionMembership, TeacherAssignment)


def _fetch(model, instance, label):
    if not isinstance(instance, model) or instance.pk is None:
        raise ValidationError(f"{label} must be an existing record.")
    try:
        return model.objects.select_for_update().get(pk=instance.pk)
    except model.DoesNotExist:
        raise ValidationError(f"{label} does not exist.")


def _authorize(actor, institution):
    User = get_user_model()
    if not isinstance(actor, User) or actor.pk is None or not actor.is_authenticated:
        raise PermissionDenied("An active institution administrator membership is required.")
    scope = _fetch(Institution, institution, "Institution")
    try:
        current = User.objects.select_for_update().get(pk=actor.pk, is_active=True)
    except User.DoesNotExist:
        raise PermissionDenied("An active account is required.")
    membership = InstitutionMembership.objects.select_for_update().filter(
        institution=scope, user=current, status=InstitutionMembership.Status.ACTIVE,
        institutional_role=InstitutionMembership.Role.ADMIN,
    ).first()
    if scope.status != Institution.Status.ACTIVE or membership is None:
        raise PermissionDenied("An active institution administrator membership is required.")
    return current, scope


def _term(scope, term, *, writable=False):
    term = _scope_reference(scope, AcademicTerm, term, "Academic term")
    if term.institution_id != scope.pk:
        raise ValidationError("Academic term belongs to a different institution.")
    if writable and term.status not in (AcademicTerm.Status.PLANNED, AcademicTerm.Status.OPEN):
        raise ValidationError("The academic term is closed or archived.")
    return term


def _offering(scope, offering, *, writable=False):
    offering = _scope_reference(scope, CourseOffering, offering, "Course offering")
    _term(scope, offering.academic_term, writable=writable)
    if writable and offering.status not in (CourseOffering.Status.PLANNED, CourseOffering.Status.OPEN):
        raise ValidationError("The course offering is closed or archived.")
    return offering


def _scope_reference(scope, model, instance, label):
    from .integrations import share_row
    from .onboarding import enabled

    if not enabled(scope):
        return _fetch(model, instance, label)
    # Onboarding callers already hold the exclusive institution lock.
    if not isinstance(instance, model) or instance.pk is None or not share_row(model, instance.pk):
        raise ValidationError(f"{label} must be an existing record.")
    return model.objects.get(pk=instance.pk)


def _membership(scope, membership, role):
    membership = _fetch(InstitutionMembership, membership, "Membership")
    if membership.institution_id != scope.pk:
        raise ValidationError("Membership belongs to a different institution.")
    user = get_user_model().objects.select_for_update().get(pk=membership.user_id)
    if membership.status != InstitutionMembership.Status.ACTIVE or membership.institutional_role != role or not user.is_active:
        raise ValidationError("An active user and membership with the required institutional role are required.")
    return membership


def _audit(actor, scope, record, action, object_type, request_id, metadata):
    AuditEvent.objects.create(institution=scope, actor=actor, action=action,
                              object_type=object_type, object_id=str(record.pk),
                              request_id=request_id, metadata=metadata)


@transaction.atomic
def create_academic_term(*, actor, institution, code, name, start_date, end_date,
                         status=AcademicTerm.Status.PLANNED, request_id=None):
    actor, scope = _authorize(actor, institution)
    from .ownership import require_local_ownership
    require_local_ownership(scope, "academic_terms")
    term = AcademicTerm.objects.create(institution=scope, code=code, name=name,
                                       start_date=start_date, end_date=end_date, status=status)
    _audit(actor, scope, term, "academic_term.created", "academic_term", request_id, {})
    return term


@transaction.atomic
def create_course_offering(*, actor, institution, academic_term, course_code, title,
                           section, status=CourseOffering.Status.PLANNED, request_id=None):
    actor, scope = _authorize(actor, institution)
    from .ownership import require_local_ownership
    require_local_ownership(scope, "course_offerings")
    term = _term(scope, academic_term, writable=True)
    offering = CourseOffering.objects.create(academic_term=term, course_code=course_code,
                                             title=title, section=section, status=status)
    _audit(actor, scope, offering, "course_offering.created", "course_offering", request_id, {"academic_term_id": term.pk})
    return offering


@transaction.atomic
def assign_teacher(*, actor, institution, course_offering, membership, request_id=None):
    actor, scope = _authorize(actor, institution)
    offering = _offering(scope, course_offering, writable=True)
    membership = _membership(scope, membership, InstitutionMembership.Role.TEACHER)
    assignment = TeacherAssignment.objects.create(course_offering=offering, membership=membership)
    _audit(actor, scope, assignment, "teacher_assignment.created", "teacher_assignment", request_id,
           {"course_offering_id": offering.pk, "membership_id": membership.pk})
    return assignment


@transaction.atomic
def revoke_teacher_assignment(*, actor, institution, assignment, request_id=None):
    actor, scope = _authorize(actor, institution)
    assignment = _fetch(TeacherAssignment, assignment, "Teacher assignment")
    offering = _offering(scope, assignment.course_offering)
    if assignment.status == TeacherAssignment.Status.REVOKED:
        return assignment
    assignment.status = TeacherAssignment.Status.REVOKED
    assignment.save(update_fields=["status"])
    _audit(actor, scope, assignment, "teacher_assignment.revoked", "teacher_assignment", request_id,
           {"course_offering_id": offering.pk, "membership_id": assignment.membership_id})
    return assignment


@transaction.atomic
def enroll_student(*, actor, institution, course_offering, membership, request_id=None):
    actor, scope = _authorize(actor, institution)
    offering = _offering(scope, course_offering, writable=True)
    membership = _membership(scope, membership, InstitutionMembership.Role.STUDENT)
    enrollment = Enrollment.objects.create(course_offering=offering, membership=membership)
    _audit(actor, scope, enrollment, "enrollment.created", "enrollment", request_id,
           {"course_offering_id": offering.pk, "membership_id": membership.pk})
    return enrollment


@transaction.atomic
def withdraw_student(*, actor, institution, enrollment, request_id=None):
    actor, scope = _authorize(actor, institution)
    enrollment = _fetch(Enrollment, enrollment, "Enrollment")
    offering = _offering(scope, enrollment.course_offering)
    if enrollment.status == Enrollment.Status.WITHDRAWN:
        return enrollment
    if enrollment.status == Enrollment.Status.COMPLETED:
        raise ValidationError("A completed enrollment cannot be withdrawn.")
    enrollment.status = Enrollment.Status.WITHDRAWN
    enrollment.save(update_fields=["status"])
    _audit(actor, scope, enrollment, "enrollment.withdrawn", "enrollment", request_id,
           {"course_offering_id": offering.pk, "membership_id": enrollment.membership_id})
    return enrollment


def has_teacher_course_access(*, actor, institution, course_offering):
    """Current-state assignment check for future callers, including historical courses.

    Every record read by a future endpoint must separately use the same scope.
    No JWT role or cached membership is sufficient.
    """
    User = get_user_model()
    if not isinstance(actor, User) or actor.pk is None or not actor.is_authenticated:
        return False
    if not isinstance(institution, Institution) or not isinstance(course_offering, CourseOffering):
        return False
    if institution.pk is None or course_offering.pk is None:
        return False
    return TeacherAssignment.objects.filter(
        course_offering_id=course_offering.pk,
        course_offering__academic_term__institution_id=institution.pk,
        course_offering__academic_term__institution__status=Institution.Status.ACTIVE,
        membership__institution_id=institution.pk,
        membership__user_id=actor.pk, membership__user__is_active=True,
        membership__status=InstitutionMembership.Status.ACTIVE,
        membership__institutional_role=InstitutionMembership.Role.TEACHER,
        status=TeacherAssignment.Status.ACTIVE,
    ).exists()
