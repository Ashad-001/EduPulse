"""Explicit tenant and membership operations; no startup hooks."""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from ..models import AuditEvent, Institution, InstitutionMembership


@transaction.atomic
def provision_institution(*, actor, name, code, first_administrator, request_id=None):
    """Create one institution and membership, or commit nothing.

    Callers supply a trusted authenticated actor, never an actor ID from public
    input. Re-read and lock both existing accounts; no users or global role
    flags are created/modified by this service.
    """
    User = get_user_model()
    if not isinstance(actor, User) or not actor.is_authenticated or actor.pk is None:
        raise PermissionDenied("Platform administrator provisioning is required.")
    if not isinstance(first_administrator, User) or first_administrator.pk is None:
        raise ValidationError("The first institution administrator must be an existing active user.")
    users = {user.pk: user for user in User.objects.select_for_update().filter(pk__in=[actor.pk, first_administrator.pk]).order_by("pk")}
    current_actor = users.get(actor.pk)
    if current_actor is None or not current_actor.is_admin():
        raise PermissionDenied("Platform administrator provisioning is required.")
    administrator = users.get(first_administrator.pk)
    if administrator is None or not administrator.is_active:
        raise ValidationError("The first institution administrator must be an existing active user.")
    institution = Institution.objects.create(name=name, code=code)
    membership = InstitutionMembership.objects.create(institution=institution, user=administrator, institutional_role=InstitutionMembership.Role.ADMIN)
    AuditEvent.objects.create(institution=institution, actor=current_actor, action="institution.created", object_type="institution", object_id=str(institution.pk), request_id=request_id)
    AuditEvent.objects.create(institution=institution, actor=current_actor, action="membership.created", object_type="membership", object_id=str(membership.pk), request_id=request_id, metadata={"institutional_role": membership.institutional_role})
    return institution


@transaction.atomic
def add_membership(*, actor, institution, user, institutional_role, student_identifier=None, request_id=None):
    """Add an existing active account; ordinary admins cannot provision admins."""
    from .academics import _authorize, _fetch

    actor, scope = _authorize(actor, institution)
    if institutional_role not in (InstitutionMembership.Role.TEACHER, InstitutionMembership.Role.STUDENT):
        raise ValidationError({"institutional_role": "Only teacher and student memberships may be added here."})
    user = _fetch(get_user_model(), user, "User")
    if not user.is_active:
        raise ValidationError({"user": "An existing active user is required."})
    membership = InstitutionMembership.objects.create(
        institution=scope, user=user, institutional_role=institutional_role,
        student_identifier=student_identifier,
    )
    AuditEvent.objects.create(institution=scope, actor=actor, action="membership.created",
                              object_type="membership", object_id=str(membership.pk), request_id=request_id,
                              metadata={"institutional_role": membership.institutional_role})
    return membership


@transaction.atomic
def deactivate_membership(*, actor, institution, membership, request_id=None):
    """Preserve history and at least one usable institution administrator.

    The institution row lock serializes these lifecycle writes with academic
    writes and other membership deactivations. Inactive users do not count as
    recovery administrators. Repeated deactivation is an audited-once no-op.
    """
    from .academics import _authorize, _fetch

    actor, scope = _authorize(actor, institution)
    membership = _fetch(InstitutionMembership, membership, "Membership")
    if membership.institution_id != scope.pk:
        raise ValidationError("Membership belongs to a different institution.")
    if membership.status == InstitutionMembership.Status.DEACTIVATED:
        return membership
    if membership.institutional_role == InstitutionMembership.Role.ADMIN:
        remaining = InstitutionMembership.objects.select_for_update().filter(
            institution=scope, institutional_role=InstitutionMembership.Role.ADMIN,
            status=InstitutionMembership.Status.ACTIVE, user__is_active=True,
        ).exclude(pk=membership.pk)
        if not remaining.exists():
            raise ValidationError("The last active institution administrator cannot be deactivated.")
    membership.status = InstitutionMembership.Status.DEACTIVATED
    membership.full_clean()
    InstitutionMembership.objects.filter(pk=membership.pk).update(
        status=membership.status, deactivated_at=membership.deactivated_at,
    )
    AuditEvent.objects.create(institution=scope, actor=actor, action="membership.deactivated",
                              object_type="membership", object_id=str(membership.pk), request_id=request_id,
                              metadata={"institutional_role": membership.institutional_role})
    return membership
