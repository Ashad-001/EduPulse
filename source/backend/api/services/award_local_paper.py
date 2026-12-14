"""Institution-attested local paper rosters, separate from imported semester mappings."""
from datetime import datetime, timezone as utc
import re
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .. import models as m
from ..award_contract import instant
from ..institutional_access import require_admin, resolve_scope, scoped_enrollments
from .award_semester_import import DIGEST, INSTITUTION, _semester_guard, cohort_student_code
from .award_sync import SOURCE
from .ownership import ownership_state

NAMESPACE = "award-local-paper-v1"
OWNERSHIP = ("course_offerings", "assessment_definitions")


def enabled():
    return getattr(settings, "AWARD_LOCAL_PAPER_ENABLED", False)


def active_roster(institution, offering_id):
    return scoped_enrollments(institution).filter(
        course_offering_id=offering_id, status="active", membership__status="active",
        membership__institutional_role="student", membership__user__is_active=True,
    ).select_related("membership__user").order_by("pk")


def _owned(institution, offering_id):
    return (all(ownership_state(institution, resource) == "local" for resource in OWNERSHIP)
            and not m.ExternalOfferingIdentity.objects.filter(target_id=offering_id).exists())


def _pins(institution):
    return m.AwardLocalPaperRoster.objects.filter(
        source__institution=institution, source__namespace=NAMESPACE, source__category="other", source__status="active",
        profile__assignment__status="active", profile__assignment__membership__institution=institution,
        profile__assignment__membership__status="active",
        profile__assignment__membership__institutional_role="teacher",
        profile__assignment__membership__user__is_active=True,
        profile__assignment__course_offering__academic_term__institution=institution,
        profile__assignment__course_offering__academic_term__status="open",
        profile__assignment__course_offering__status="open",
        profile__revision__definition__institution=institution,
    ).select_related("source", "profile__revision__definition", "profile__assignment")


def _fixed_course(pin, offering_id):
    revision = pin.profile.revision
    return (revision.definition.course_offering_id == offering_id
            and revision.definition.current_revision_id == revision.pk
            and revision.publication == "published" and revision.availability == "available")


def load_roster(institution, profile):
    if not enabled() or not _owned(institution, profile.assignment.course_offering_id):
        raise Http404
    pin = get_object_or_404(_pins(institution), profile=profile)
    if not _fixed_course(pin, profile.assignment.course_offering_id):
        raise Http404
    return pin


def _identifiers(institution, roster):
    members = [row.membership_id for row in roster if not row.membership.student_identifier]
    cohort = {}
    seen = set()
    aliases = m.ExternalMembershipIdentity.objects.filter(
        target_id__in=members, target__institution=institution, record__entity_type="membership",
        record__source__institution=institution, record__source__namespace=SOURCE, record__source__status="active",
        record__source__awardsemesterreceipt__digest=DIGEST,
    ).values_list("target_id", "record__external_id")
    for member, alias in aliases:
        if member in seen:
            cohort[member] = None
        else:
            cohort[member] = cohort_student_code(alias)
            seen.add(member)
    return {row.pk: row.membership.student_identifier or cohort.get(row.membership_id) for row in roster}


def matching_dates(pin, roster):
    pinned = pin.effective_dates
    if {str(row.pk) for row in roster} != set(pinned):
        return None
    identifiers = _identifiers(pin.source.institution, roster)
    for row in roster:
        identity = pinned[str(row.pk)]
        if (identity["membership"], identity["identifier"]) != (row.membership_id, identifiers[row.pk]):
            return None
    return {pk: identity["starts"] for pk, identity in pinned.items()}


def projected_enrollments(institution, offering_id, cutoff):
    """Return only presently active enrolments included by a matching local authority."""
    if not enabled() or not _owned(institution, offering_id):
        return None
    for pin in _pins(institution).filter(profile__assignment__course_offering_id=offering_id).order_by("pk"):
        if not _fixed_course(pin, offering_id):
            continue
        roster = list(active_roster(institution, offering_id))
        dates = matching_dates(pin, roster)
        if dates is not None:
            return {row.pk: pin.effective_dates[str(row.pk)]["identifier"] for row in roster
                    if instant(dates[str(row.pk)]) <= min(cutoff, pin.profile.revision.due_at)}
    return None


@transaction.atomic
def attest_roster(*, actor, institution_id, profile_id, effective_dates):
    """Record an exact admin-attested roster through an explicit local operation."""
    from .award_paper import PaperConflict, csv, enabled as paper_enabled

    if not enabled() or not paper_enabled():
        raise Http404
    _semester_guard()
    institution, membership = resolve_scope(actor, institution_id)
    require_admin(membership)
    if institution.code != INSTITUTION:
        raise Http404
    m.Institution.objects.select_for_update().get(pk=institution.pk)
    institution, membership = resolve_scope(actor, institution_id)
    require_admin(membership)
    profile = get_object_or_404(m.AwardPaperAssessment.objects.select_related(
        "assignment__membership__user", "revision__definition__course_offering__academic_term"),
        pk=profile_id, assignment__membership__institution=institution, assignment__status="active",
        assignment__membership__status="active", assignment__membership__institutional_role="teacher",
        assignment__membership__user__is_active=True, revision__definition__institution=institution)
    profile.full_clean()
    offering = profile.revision.definition.course_offering
    term = offering.academic_term
    if (term.institution_id != institution.pk or term.status != "open" or offering.status != "open"
            or not _owned(institution, offering.pk)
            or profile.revision.definition.current_revision_id != profile.revision_id
            or profile.revision.publication != "published" or profile.revision.availability != "available"):
        raise Http404
    roster = list(active_roster(institution, offering.pk))
    if not 0 < len(roster) <= csv.MAX_ROWS or set(effective_dates) != {row.pk for row in roster}:
        raise PaperConflict("Attest every currently active enrolment exactly once.")
    identities = _identifiers(institution, roster)
    assessment_zone = ZoneInfo(profile.revision.due_timezone)
    dates = {}
    identifiers = set()
    for row in roster:
        value = effective_dates[row.pk]
        if (not isinstance(value, datetime) or timezone.is_naive(value) or value.microsecond
                or not term.start_date <= value.astimezone(assessment_zone).date() <= term.end_date):
            raise PaperConflict("Each effective date must be an exact timezone-aware instant in the course term.")
        identifier = identities[row.pk] or ""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", identifier) or identifier in identifiers:
            raise PaperConflict("Attest distinct institutional roster identifiers.")
        identifiers.add(identifier)
        dates[str(row.pk)] = {"membership": row.membership_id, "identifier": identifier,
                              "starts": value.astimezone(utc.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    source, _ = m.IntegrationSource.objects.get_or_create(institution=institution, namespace=NAMESPACE,
        defaults={"category": "other", "display_name": "Fictional institution-attested paper assessments"})
    if source.category != "other" or source.status != "active":
        raise Http404
    prior = m.AwardLocalPaperRoster.objects.filter(profile=profile).first()
    if prior:
        if prior.source_id == source.pk and prior.actor_id == actor.pk and prior.effective_dates == dates:
            return prior
        raise PaperConflict("The local roster is already attested. This version cannot be replaced.")
    if m.AwardPaperReceipt.objects.filter(profile=profile).exists():
        raise PaperConflict("A recorded paper assessment cannot acquire new provenance.")
    pin = m.AwardLocalPaperRoster.objects.create(profile=profile, source=source, actor=actor, effective_dates=dates)
    m.AuditEvent.objects.create(institution=institution, actor=actor, action="paper_roster.attested",
        object_type="award_local_paper_roster", object_id=str(pin.pk),
        metadata={"source_id": source.pk, "course_offering_id": offering.pk})
    return pin
