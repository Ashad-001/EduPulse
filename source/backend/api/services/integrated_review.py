"""Teacher review of immutable integrated source observations."""
from decimal import Decimal
from pathlib import Path
import re

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .. import models as m
from ..institutional_access import visible_offerings
from . import integrated_receipt as receipt, mapping_batch
from .integrations import share_row

DECISIONS = ('approve', 'reject', 'request_reconciliation')


class Conflict(ValidationError):
    pass


def require(condition):
    if not condition:
        raise Conflict('Evidence integrity, mapping or decision version changed.')


def _decision_lock():
    # Acquire in this order: shared institution row, then exclusive decision
    # row. Intake and mapping writers take the institution exclusively first.
    if not share_row(m.Institution, mapping_batch.INSTITUTION):
        raise PermissionDenied
    matched = m.IntegratedInstitutionDecisionLock.objects.filter(
        institution_id=mapping_batch.INSTITUTION).update(marker=0)
    if matched != 1:
        raise PermissionDenied('Integrated decision lock is not provisioned.')


def authorize(actor, offering, *, deciding=False):
    if not getattr(settings, 'INTEGRATED_TEACHER_REVIEW_ENABLED', False) or not actor.is_authenticated:
        raise PermissionDenied
    if deciding:
        _decision_lock()
        if not share_row(m.User, actor.pk):
            raise PermissionDenied
    institution = m.Institution.objects.filter(pk=mapping_batch.INSTITUTION, code=mapping_batch.CODE, status='active').first()
    if institution is None:
        raise PermissionDenied
    member = m.InstitutionMembership.objects.filter(
        institution=institution, user_id=actor.pk, user__is_active=True,
        status='active', institutional_role='teacher').first()
    if member is None or not visible_offerings(institution, member).filter(pk=offering).exists():
        raise PermissionDenied
    grant = m.EvidenceReviewAuthority.objects.filter(
        membership=member, offering_id=offering).order_by('-pk').first()
    if grant is None or grant.revoked_at or grant.expires_at <= timezone.now() or not grant.decision_reference:
        raise PermissionDenied
    return institution, member, grant


def scoped(offering):
    return m.IntegratedResultObservation.objects.select_related(
        'receipt__intake__mapping_attestation', 'enrolment_binding__target__membership__user'
    ).filter(receipt__course_binding__target_id=offering, receipt__intake__mapping_attestation_id=receipt.ATTESTATION_ID)


def verified(item, institution):
    intake = item.receipt.intake
    attestation = intake.mapping_attestation
    require(attestation.reconciliation_digest == mapping_batch.DIGEST and attestation.source.institution_id == institution.pk)
    course = item.receipt.course_id
    facts = item.facts
    expected_offering = next((row['target'] for row in attestation.relationships
                              if row['type'] == 'offering' and row['external'] == course), None)
    expected_enrolment = next((row['external'] for row in attestation.relationships
                              if row['type'] == 'enrolment' and row['course'] == course
                              and row['member'] == facts['user_id']), None)
    require(expected_offering == item.receipt.course_binding.target_id
            and expected_enrolment == item.enrolment_binding.external_id
            and item.activity_binding.module_id == facts['module_id'])
    siblings = m.IntegratedResultObservation.objects.filter(receipt__intake=intake)
    pairs = set(siblings.values_list('activity_binding__module_id', 'activity_binding_id'))
    require(len(pairs) == 6)
    pins = dict(pairs)
    pages = []
    for page in intake.receipts.order_by('course_id'):
        require(all(re.fullmatch('[0-9a-f]{64}', digest) for digest in
                    (page.roster_body_digest, page.authority_body_digest)))
        fingerprint = receipt.contract.page_fingerprint((
            page.roster, page.authority, page.roster_body_digest, page.authority_body_digest,
            page.roster_observed_at, page.roster_retrieved_at, page.authority_observed_at, page.authority_retrieved_at))
        require(page.receipt_digest == fingerprint)
        if page.pk == item.receipt_id:
            require((page.roster_body_digest, page.authority_body_digest) ==
                    (item.receipt.roster_body_digest, item.receipt.authority_body_digest))
        pages.append(fingerprint)
    require(len(pages) == 3 and intake.package_digest == receipt._sha([
        receipt.OPERATION, mapping_batch.INSTITUTION, receipt.SOURCE_ID, receipt.ATTESTATION_ID,
        mapping_batch.BATCH, mapping_batch.VERSION, mapping_batch.DIGEST, receipt._pins(pins), pages]))
    require(facts in item.receipt.authority['items'] and item.content_digest == receipt._sha(facts)
            and item.result_state == facts['result_state']
            and item.score == (Decimal(facts['score']) if facts['score'] is not None else None)
            and item.observation_digest == receipt._sha([
                intake.package_digest, intake.scope_digest, item.receipt.course_id,
                item.enrolment_binding_id, item.activity_binding_id, item.content_digest]))
    raw = Path(settings.INTEGRATED_REVIEW_RECONCILIATION).read_bytes()
    data, relationships = mapping_batch.approved_plan(raw)
    try:
        _, _, _, scope = receipt._scope(data, relationships, institution, pins, lock=False)
        current_mapping = scope == intake.scope_digest
    except ValidationError:
        current_mapping = False
    # Retrieval order does not prove provider revision order. Multiple versions
    # for one learner/activity require reconciliation, even when scores agree.
    competing = m.IntegratedResultObservation.objects.filter(
        enrolment_binding=item.enrolment_binding,
        activity_binding__module_id=item.activity_binding.module_id).exclude(pk=item.pk).exists()
    return not current_mapping or competing or item.review_state == 'reconcile'


def history(item):
    return item.integratedevidencereviewdecision_set.order_by('sequence')


def detail(item, institution):
    reconcile = verified(item, institution)
    decisions = list(history(item).values('id', 'sequence', 'decision', 'reason', 'created_at', 'reviewer_id'))
    return dict(id=item.pk, digest=item.observation_digest, scope_digest=item.receipt.intake.scope_digest,
                mapping_version=item.receipt.intake.mapping_attestation.version,
                learner=item.enrolment_binding.target.membership.user.get_username(),
                source='Moodle', course_id=item.receipt.course_id, context_id=item.receipt.context_id,
                receipt_id=item.receipt_id, intake_id=item.receipt.intake_id,
                roster_sha256=item.receipt.roster_body_digest, authority_sha256=item.receipt.authority_body_digest,
                observed_at=item.receipt.authority_observed_at, retrieved_at=item.receipt.authority_retrieved_at,
                status=decisions[-1]['decision'] if decisions else 'pending', decisions=decisions,
                expected_head=decisions[-1]['id'] if decisions else None, facts=item.facts,
                can_approve=not reconcile and item.result_state=='released' and item.score is not None,
                reconciliation_required=reconcile)


@transaction.atomic
def decide(actor, offering, observation, values):
    institution, member, grant = authorize(actor, offering, deciding=True)
    item = scoped(offering).filter(pk=observation).first()
    if item is None:
        raise PermissionDenied
    state = detail(item, institution)
    for field in ('digest', 'scope_digest', 'mapping_version'):
        require(values[field] == state[field])
    decision, reason = values['decision'], values['reason']
    require(decision in DECISIONS and (decision == 'approve' or bool(reason.strip())))
    request_digest = receipt._sha([member.pk, offering, item.pk, {**values, 'request_id':str(values['request_id'])}])
    existing = m.IntegratedEvidenceReviewDecision.objects.filter(reviewer=member, request_id=values['request_id']).first()
    if existing:
        require(existing.request_digest == request_digest)
        return existing, False
    require(state['expected_head'] == values['expected_head'])
    require(not state['reconciliation_required'] or decision == 'request_reconciliation')
    require(decision != 'approve' or state['can_approve'])
    audit = m.AuditEvent.objects.create(institution=institution, actor=actor,
        action='integrated_evidence.review', object_type='integrated_observation', object_id=str(item.pk),
        request_id=values['request_id'], metadata={'course_offering_id':offering,'membership_id':member.pk})
    return m.IntegratedEvidenceReviewDecision.objects.create(
        observation=item, intake=item.receipt.intake, receipt=item.receipt, reviewer=member, grant=grant,
        attestation=item.receipt.intake.mapping_attestation, mapping_version=values['mapping_version'],
        scope_digest=values['scope_digest'], observation_digest=values['digest'], decision=decision, reason=reason,
        previous_id=state['expected_head'], sequence=len(state['decisions'])+1,
        request_id=values['request_id'], request_digest=request_digest, audit=audit), True
