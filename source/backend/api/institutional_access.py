"""Small current-state scopes used only by the institutional REST API."""
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied

from .models import CourseOffering, Enrollment, Institution, InstitutionMembership, TeacherAssignment


def resolve_scope(user, institution_id):
    # Re-read even when authentication supplied a cached/force-authenticated user.
    if not user.is_authenticated or not get_user_model().objects.filter(pk=user.pk, is_active=True).exists():
        raise PermissionDenied("An active authenticated account is required.")
    institution = get_object_or_404(Institution, pk=institution_id, status=Institution.Status.ACTIVE)
    membership = get_object_or_404(
        InstitutionMembership, institution=institution, user_id=user.pk,
        status=InstitutionMembership.Status.ACTIVE,
        institutional_role__in=InstitutionMembership.Role.values,
    )
    return institution, membership


def require_admin(membership):
    if membership.institutional_role != InstitutionMembership.Role.ADMIN:
        raise PermissionDenied("An institution administrator membership is required.")


def scoped_assignments(institution):
    # Check both sides even if a bulk/raw write previously bypassed validation.
    return TeacherAssignment.objects.filter(
        course_offering__academic_term__institution=institution,
        membership__institution=institution,
    )


def scoped_enrollments(institution):
    return Enrollment.objects.filter(
        course_offering__academic_term__institution=institution,
        membership__institution=institution,
    )


def visible_offerings(institution, membership):
    offerings = CourseOffering.objects.filter(academic_term__institution=institution)
    if membership.institutional_role == InstitutionMembership.Role.ADMIN:
        return offerings
    # Participants see current teaching/learning activity; admins retain history.
    offerings = offerings.filter(status__in=["planned", "open"], academic_term__status__in=["planned", "open"])
    if membership.institutional_role == InstitutionMembership.Role.TEACHER:
        ids = scoped_assignments(institution).filter(membership=membership, status="active").values("course_offering_id")
    else:
        ids = scoped_enrollments(institution).filter(membership=membership, status="active").values("course_offering_id")
    return offerings.filter(pk__in=ids)


def visible_assignments(institution, membership):
    assignments = scoped_assignments(institution)
    if membership.institutional_role == InstitutionMembership.Role.ADMIN:
        return assignments
    return assignments.filter(membership=membership, status="active",
                              course_offering__in=visible_offerings(institution, membership))


def visible_enrollments(institution, membership):
    enrollments = scoped_enrollments(institution)
    if membership.institutional_role == InstitutionMembership.Role.ADMIN:
        return enrollments
    enrollments = enrollments.filter(
        status="active", membership__status="active",
        membership__institutional_role=InstitutionMembership.Role.STUDENT,
        membership__user__is_active=True,
        course_offering__in=visible_offerings(institution, membership),
    )
    if membership.institutional_role == InstitutionMembership.Role.STUDENT:
        enrollments = enrollments.filter(membership=membership)
    return enrollments
