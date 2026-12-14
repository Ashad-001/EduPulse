"""Secure, tenant-scoped onboarding for explicitly bootstrapped V3 institutions."""
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.http import base36_to_int

from .. import models as m
from . import academics, institutions, ownership, managed_moodle_mapping


class ActivationToken(PasswordResetTokenGenerator):
    key_salt = "api.onboarding.institution-activation.v1"

    def check_token(self, user, token):
        if not super().check_token(user, token):
            return False
        stamp = base36_to_int(token.split("-", 1)[0])
        return 0 <= self._num_seconds(self._now()) - stamp <= 3600


activation_token = ActivationToken()


def enabled(institution):
    return (getattr(settings, "INSTITUTION_ONBOARDING_ENABLED", False)
            and m.InstitutionOnboarding.objects.filter(institution=institution).exists())


def audit(actor, institution, action, kind, target):
    m.AuditEvent.objects.create(institution=institution, actor=actor, action=action,
                                object_type=kind, object_id=str(target.pk))


@transaction.atomic
def bootstrap(*, actor, name, code, username, password):
    if not getattr(settings, "INSTITUTION_ONBOARDING_ENABLED", False):
        raise PermissionDenied("Institutional bootstrap is disabled.")
    if not isinstance(actor, m.User) or not actor.pk:
        raise PermissionDenied("A platform operator is required.")
    operator = m.User.objects.select_for_update().filter(pk=actor.pk).first()
    if not operator or not operator.is_admin():
        raise PermissionDenied("A platform operator is required.")
    if m.User.objects.filter(username=username).exists() or m.Institution.objects.filter(code=code).exists():
        raise ValidationError("Use a new administrator login and institution code.")
    admin = m.User(username=username, role=m.User.Role.ADMIN)
    validate_password(password, admin)
    admin.set_password(password)
    admin.full_clean()
    admin.save(force_insert=True)
    institution = institutions.provision_institution(actor=actor, name=name, code=code, first_administrator=admin)
    m.InstitutionOnboarding.objects.create(institution=institution)
    for resource in ("academic_terms", "course_offerings", "assessment_definitions"):
        ownership.configure_ownership(actor=actor, institution=institution, resource=resource, ownership="local")
    audit(actor, institution, "onboarding.bootstrap.completed", "institution", institution)
    return institution


def scope(actor, institution):
    actor, institution = academics._authorize(actor, institution)
    if not enabled(institution):
        raise PermissionDenied("This institution is outside the onboarding scope.")
    return actor, institution


@transaction.atomic
def update_settings(*, actor, institution, name):
    actor, institution = scope(actor, institution)
    if institution.name != name:
        institution.name = name
        institution.full_clean()
        m.Institution.objects.filter(pk=institution.pk).update(name=institution.name, updated_at=timezone.now())
        audit(actor, institution, "institution.settings.updated", "institution", institution)
    return institution


def register_person(*, actor, institution, user, role, identifier):
    membership = institutions.add_membership(actor=actor, institution=institution, user=user,
                                             institutional_role=role, student_identifier=identifier)
    if enabled(institution):
        m.InstitutionManagedAccount.objects.create(membership=membership)
    return membership


@transaction.atomic
def create_person(*, actor, institution, first_name, last_name, role, identifier):
    actor, institution = scope(actor, institution)
    if role not in (m.InstitutionMembership.Role.TEACHER, m.InstitutionMembership.Role.STUDENT):
        raise ValidationError("Select a teacher or student role.")
    user = m.User(username=f"{institution.code.lower()}-{uuid4().hex}", first_name=first_name, last_name=last_name, role=role)
    user.set_unusable_password()
    user.full_clean()
    user.save(force_insert=True)
    return register_person(actor=actor, institution=institution, user=user, role=role, identifier=identifier)


def managed_member(institution, membership_id):
    managed = m.InstitutionManagedAccount.objects.filter(membership_id=membership_id,
        membership__institution=institution, membership__institutional_role__in=["teacher", "student"]
    ).select_related("membership").first()
    if not managed:
        raise ValidationError("Account is outside this institution's managed lifecycle.")
    return managed.membership


def exclusive_account(member):
    user = m.User.objects.select_for_update().get(pk=member.user_id)
    if user.is_staff or user.is_superuser or m.InstitutionMembership.objects.filter(user=user).exclude(pk=member.pk).exists():
        raise ValidationError("Shared or platform accounts require operator review.")
    return user


@transaction.atomic
def issue_activation(*, actor, institution, membership_id):
    actor, institution = scope(actor, institution)
    member = managed_member(institution, membership_id)
    user = exclusive_account(member)
    if member.status != "active" or not user.is_active or user.has_usable_password():
        raise ValidationError("Activation is available only for pending active accounts.")
    user.set_unusable_password()
    user.save(update_fields=["password"])
    audit(actor, institution, "onboarding.activation.issued", "membership", member)
    return activation_token.make_token(user)


@transaction.atomic
def activate(*, membership_id, token, password):
    marker = m.InstitutionManagedAccount.objects.filter(membership_id=membership_id).select_related(
        "membership__institution"
    ).first()
    invalid = "This activation link is invalid, expired or already used."
    if not marker or not enabled(marker.membership.institution):
        raise ValidationError(invalid)
    institution = m.Institution.objects.select_for_update().get(pk=marker.membership.institution_id)
    member = managed_member(institution, membership_id)
    user = exclusive_account(member)
    if (institution.status != "active" or member.status != "active" or not user.is_active
            or user.has_usable_password() or not activation_token.check_token(user, token)):
        raise ValidationError(invalid)
    validate_password(password, user)
    user.set_password(password)
    user.save(update_fields=["password"])
    audit(user, institution, "onboarding.account.activated", "membership", member)
    return user.get_username()


@transaction.atomic
def deactivate(*, actor, institution, membership_id):
    actor, institution = scope(actor, institution)
    member = managed_member(institution, membership_id)
    # Browser refresh takes the session row before the user. Follow that order.
    sessions = m.BrowserRefreshSession.objects.filter(user_id=member.user_id, revoked_at__isnull=True)
    list(sessions.select_for_update().order_by("pk").values_list("pk", flat=True))
    user = exclusive_account(member)
    if member.status == "deactivated":
        return member
    institutions.deactivate_membership(actor=actor, institution=institution, membership=member)
    user.is_active = False
    user.set_unusable_password()
    user.save(update_fields=["is_active", "password"])
    sessions.update(revoked_at=timezone.now())
    audit(actor, institution, "onboarding.account.deactivated", "membership", member)
    return member


@transaction.atomic
def publication_grant(*, actor, institution, membership_id, offering_id, decision, days):
    actor, institution = scope(actor, institution)
    now = timezone.now()
    assignment = m.TeacherAssignment.objects.filter(membership_id=membership_id, course_offering_id=offering_id,
        status="active", membership__institution=institution, membership__institutional_role="teacher",
        membership__status="active", membership__user__is_active=True,
        course_offering__academic_term__institution=institution, course_offering__academic_term__status="open",
        course_offering__status="open").first()
    if not assignment:
        raise ValidationError("Select an active teacher assignment in an open offering.")
    if m.AcademicPublicationGrant.objects.filter(membership_id=membership_id, offering_id=offering_id).exists():
        raise ValidationError("An authority record already exists. Renewal requires operator review.")
    grant = m.AcademicPublicationGrant.objects.create(membership_id=membership_id, offering_id=offering_id,
        decision_reference=decision, starts_at=now, expires_at=now + timedelta(days=days))
    audit(actor, institution, "onboarding.publication.issued", "publication_grant", grant)
    return grant


@transaction.atomic
def revoke_publication(*, actor, institution, grant_id):
    actor, institution = scope(actor, institution)
    grant = m.AcademicPublicationGrant.objects.select_for_update(of=("self",)).filter(pk=grant_id,
        membership__institution=institution, offering__academic_term__institution=institution).first()
    if not grant:
        raise ValidationError("Publication grant is outside this institution.")
    if grant.revoked_at is None:
        grant.revoked_at = timezone.now()
        grant.save(update_fields=["revoked_at"])
        audit(actor, institution, "onboarding.publication.revoked", "publication_grant", grant)
    return grant


@transaction.atomic
def authorize_moodle_results(*, actor, institution, expected_source_id):
    actor, institution = scope(actor, institution)
    connector = managed_moodle_mapping.verified_row(institution, lock=True)
    source = managed_moodle_mapping.active_source(connector, lock=True)
    if source.pk != expected_source_id:
        raise ValidationError("The selected Moodle source changed. Review the connection again.")
    policy = m.AcademicResourceOwnership.objects.filter(institution=institution, resource="assessment_results").first()
    if policy:
        link = m.AcademicResourceSourceBinding.objects.filter(ownership=policy, source=source).first()
        if link and policy.ownership == "external":
            return link
    if policy or m.AssessmentResult.objects.filter(institution=institution).exists():
        raise ValidationError("An existing ownership policy or result requires operator review.")
    policy = m.AcademicResourceOwnership.objects.create(institution=institution,
        resource="assessment_results", ownership="external")
    link = m.AcademicResourceSourceBinding.objects.create(ownership=policy, source=source)
    audit(actor, institution, "onboarding.moodle.ownership_authorized", "resource_source_binding", link)
    return link
