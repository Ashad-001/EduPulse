"""Explicit operator configuration; absence is unconfigured, never implicitly local."""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from ..models import AcademicResourceOwnership, AuditEvent, Institution


class OwnershipConflict(Exception):
    def __init__(self, resource, ownership):
        self.resource, self.ownership = resource, ownership
        self.code = "academic_ownership_" + ownership
        self.message = ("Local creation is disabled because this academic resource is managed by the institution's designated external system."
                        if ownership == "external" else "Academic resource ownership must be explicitly configured before local creation is permitted.")
        super().__init__(self.message)


def ownership_state(institution, resource):
    if resource not in AcademicResourceOwnership.Resource.values:
        raise ValidationError("Unsupported academic resource.")
    return AcademicResourceOwnership.objects.filter(institution=institution, resource=resource).values_list("ownership", flat=True).first() or "unconfigured"


def require_local_ownership(institution, resource):
    """Caller holds the institution row lock, shared with configure_ownership."""
    if resource not in AcademicResourceOwnership.Resource.values:
        raise ValidationError("Unsupported academic resource.")
    # Locking reads observe the current policy even if a caller has already
    # established a repeatable-read snapshot before acquiring the institution.
    from .integrations import share_row
    from .onboarding import enabled

    policies = AcademicResourceOwnership.objects.filter(institution=institution, resource=resource)
    if enabled(institution):
        pin = policies.values_list("pk", flat=True).first()
        state = policies.values_list("ownership", flat=True).first() if pin and share_row(AcademicResourceOwnership, pin) else None
    else:
        state = policies.select_for_update().values_list("ownership", flat=True).first()
    state = state or "unconfigured"
    if state != AcademicResourceOwnership.Ownership.LOCAL:
        raise OwnershipConflict(resource, state)


@transaction.atomic
def configure_ownership(*, actor, institution, resource, ownership):
    User = get_user_model()
    if not isinstance(actor, User) or actor.pk is None or not actor.is_authenticated:
        raise PermissionDenied("A platform administrator is required.")
    if not User.objects.filter(pk=actor.pk, is_active=True, role=User.Role.ADMIN, is_staff=True, is_superuser=True).exists():
        raise PermissionDenied("A platform administrator is required.")
    if resource not in AcademicResourceOwnership.Resource.values or ownership not in AcademicResourceOwnership.Ownership.values:
        raise ValidationError("Select an explicit supported resource and ownership state.")
    if not isinstance(institution, Institution) or institution.pk is None:
        raise ValidationError("An existing active institution is required.")
    # Same institution -> user lock order as academic creation. The institution
    # lock serializes first-time missing-policy creation and policy transitions.
    scope = Institution.objects.select_for_update().filter(pk=institution.pk, status=Institution.Status.ACTIVE).first()
    if scope is None:
        raise ValidationError("An existing active institution is required.")
    current = User.objects.select_for_update().filter(pk=actor.pk).first()
    if current is None or not current.is_admin():
        raise PermissionDenied("A platform administrator is required.")
    record = AcademicResourceOwnership.objects.select_for_update().filter(institution=scope, resource=resource).first()
    if record is not None and ownership != "external":
        from ..models import AcademicResourceSourceBinding
        if AcademicResourceSourceBinding.objects.select_for_update().filter(ownership=record).exists():
            raise ValidationError("Explicitly unbind the authoritative source before changing ownership.")
    previous = record.ownership if record else "unconfigured"
    if previous == ownership:
        return record  # Missing row already means unconfigured; no audit noise.
    if record is None:
        record = AcademicResourceOwnership(institution=scope, resource=resource)
    record.ownership = ownership
    record.save()
    AuditEvent.objects.create(institution=scope, actor=current, action="academic_ownership.configured",
        object_type="academic_ownership", object_id=str(record.pk),
        metadata={"resource": resource, "previous_ownership": previous, "ownership": ownership})
    return record
