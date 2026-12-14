"""Read current authority only. No capability provisioning or policy decisions."""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from ..models import AcademicCapabilityGrant, InstitutionMembership, Institution, TeacherAssignment
from .academics import _fetch, _offering
from .ownership import require_local_ownership


def assessment_actor_scope(actor,institution):
    """Caller holds an atomic transaction; this is not sufficient write authority."""
    User=get_user_model()
    if not isinstance(actor,User) or actor.pk is None or not actor.is_authenticated: raise PermissionDenied("An active institutional academic actor is required.")
    scope=_fetch(Institution,institution,"Institution")
    current=User.objects.select_for_update().filter(pk=actor.pk,is_active=True).first()
    if current is None or scope.status!="active": raise PermissionDenied("Active institutional scope is required.")
    membership=InstitutionMembership.objects.select_for_update().filter(institution=scope,user=current,status="active",institutional_role__in=["institution_admin","teacher"]).first()
    if membership is None: raise PermissionDenied("An eligible current institution membership is required.")
    return current,scope,membership


def require_assessment_capability(scope,membership,offering,operation):
    """Caller owns the institution lock in the same transaction as the write."""
    if operation not in AcademicCapabilityGrant.Operation.values: raise ValidationError("Unsupported assessment operation.")
    require_local_ownership(scope,"assessment_definitions")
    grant=AcademicCapabilityGrant.objects.select_for_update().filter(membership=membership,course_offering=offering,operation=operation,enabled=True,revoked_at__isnull=True).first()
    if grant is None: raise PermissionDenied("An explicit current offering-scoped academic capability is required.")
    # A teaching assignment is an additional current condition, never a grant.
    if membership.institutional_role=="teacher" and not TeacherAssignment.objects.select_for_update().filter(membership=membership,course_offering=offering,status="active",membership__institution=scope,course_offering__academic_term__institution=scope).exists():
        raise PermissionDenied("The teacher's current offering assignment is required.")
    # Check expiry after every authorization lock wait, including assignment.
    if grant.expires_at is not None and grant.expires_at<=timezone.now(): raise PermissionDenied("An explicit current offering-scoped academic capability is required.")


@transaction.atomic
def authorize_assessment_write(*,actor,institution,course_offering,operation):
    actor,scope,membership=assessment_actor_scope(actor,institution)
    offering=_offering(scope,course_offering,writable=True)
    require_assessment_capability(scope,membership,offering,operation)
    return actor,scope,offering
