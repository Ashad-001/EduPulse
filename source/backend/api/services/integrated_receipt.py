"""Local, receipt-only authority for the exact integrated demonstration.

The trusted collector signs a capture digest, the approved attestation and the
exact assessment pins outside this service. No HTTP or canonical writer exists.
"""
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
import hmac
import re

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.utils import timezone

from .. import models as m
from ..institutional_access import visible_offerings
from . import integrated_receipt_contract as contract, mapping_batch
from .integrations import lock_evidence_scope

ATTESTATION_ID = 1
SOURCE_ID = 1
OPERATION = 'edupulse-integrated-receipt.v1'


@dataclass(frozen=True)
class ReceiptAuthorization:
    operator: str
    nonce: str
    expires_at: int
    signature: bytes


def _guard():
    key = getattr(settings, 'INTEGRATED_RECEIPT_KEY', None)
    if not isinstance(key, bytes) or len(key) != 32:
        raise PermissionDenied('Integrated receipt intake is disabled.')
    test_path = getattr(settings, 'INTEGRATED_RECEIPT_TEST_DB_NAME', None)
    if test_path and connection.vendor == 'sqlite' and connection.settings_dict['NAME'] == test_path:
        return key
    host = getattr(settings, 'INTEGRATED_RECEIPT_MYSQL_HOSTNAME', '')
    schema = 'edupulse_integrated_demo'
    if getattr(settings, 'INTEGRATED_RECEIPT_MYSQL_TEST', False) is True:
        host, schema = 'edupulse-stage5a2-mysql', 'edupulse_stage5a2_test'
    if connection.vendor != 'mysql' or connection.settings_dict['NAME'] != schema or not host:
        raise PermissionDenied('Exact integrated database required.')
    with connection.cursor() as cursor:
        cursor.execute('SELECT @@hostname, @@default_storage_engine, DATABASE()')
        if cursor.fetchone() != (host, 'InnoDB', schema):
            raise PermissionDenied('Exact integrated database required.')
    return key


def _sha(value):
    return mapping_batch.digest(mapping_batch.canonical(value))


def _pins(pins):
    contract.require(type(pins) is dict and all(type(module) is int and contract.positive(pin) for module, pin in pins.items())
        and set(pins) == {module for modules in contract.ACTIVITIES.values() for module in modules}
        and len(set(pins.values())) == 6, 'Exactly six distinct assessment binding identifiers are required.')
    return sorted(pins.items())


def candidate_digest(*, reconciliation, captures, pins, attestation_id, now):
    """Return the public confirmation digest and validated in-memory page packages."""
    if type(attestation_id) is not int or attestation_id != ATTESTATION_ID:
        raise ValidationError('Exact Stage 3B attestation required.')
    _, relationships = mapping_batch.approved_plan(reconciliation)
    page_packages = contract.prepare_captures(captures, relationships, now)
    package = _sha([OPERATION, mapping_batch.INSTITUTION, SOURCE_ID, ATTESTATION_ID, mapping_batch.BATCH, mapping_batch.VERSION,
                    mapping_batch.DIGEST, _pins(pins), [contract.page_fingerprint(page) for page in page_packages]])
    return package, page_packages


def authorization_message(authorization, package_digest):
    """Message for the protected operator signer. No signing endpoint is installed."""
    return mapping_batch.canonical([OPERATION, mapping_batch.INSTITUTION, SOURCE_ID, ATTESTATION_ID, mapping_batch.BATCH,
        mapping_batch.VERSION, mapping_batch.DIGEST, package_digest, authorization.operator, authorization.nonce, authorization.expires_at])


def _authorize(key, authorization, package, now):
    if type(authorization) is not ReceiptAuthorization or not isinstance(authorization.operator, str) or not re.fullmatch(
            r'S-1-\d+(?:-\d+){1,14}', authorization.operator) or not isinstance(authorization.nonce, str) or not re.fullmatch(
            r'[0-9a-f]{64}', authorization.nonce) or type(authorization.expires_at) is not int or not 0 < (
            authorization.expires_at - int(now.timestamp())) <= 180 or not isinstance(authorization.signature, bytes) or not hmac.compare_digest(
            hmac.digest(key, authorization_message(authorization, package), 'sha256'), authorization.signature):
        raise PermissionDenied('Exact short-lived operator authorization required.')
    return mapping_batch.digest(authorization.nonce.encode('ascii'))


def verify_attested_relationships(data, expected, institution, *, lock=True):
    """Recheck every active Stage 3B relationship while holding the institution lock."""
    def rows(model):
        return model.objects.select_for_update() if lock else model.objects

    mapping_batch.verify_targets(data, institution, lock=lock)
    attestation = rows(m.MappingBatchAttestation).select_related('authorization', 'source').filter(
        pk=ATTESTATION_ID, source_id=SOURCE_ID, source__institution=institution, source__namespace=mapping_batch.SOURCE,
        source__category='lms', source__status='active', batch=mapping_batch.BATCH, version=mapping_batch.VERSION,
        reconciliation_digest=mapping_batch.DIGEST).first()
    contract.require(attestation is not None and attestation.relationships == expected and
        (attestation.authorization.institution_id, attestation.authorization.batch, attestation.authorization.version) ==
        (institution.pk, mapping_batch.BATCH, mapping_batch.VERSION), 'Stage 3B attestation or scope changed.')
    scopes = {'membership': {}, 'offering': {}, 'enrolment': {}, 'teacher_role': {}}
    for kind, model in [('membership', m.ExternalMembershipIdentity), ('offering', m.ExternalOfferingIdentity)]:
        entity = 'membership' if kind == 'membership' else 'course_offering'
        records = list(rows(model).select_related('record').filter(record__source_id=SOURCE_ID).order_by('pk'))
        want = {str(row['external']): (row['target'], str(row.get('context', ''))) for row in expected if row['type'] == kind}
        contract.require(len(records) == len(want) and {item.record.external_id: (item.target_id, item.record.source_context)
            for item in records} == want and all(item.record.entity_type == entity for item in records), 'Identity or offering binding differs.')
        scopes[kind] = {int(item.record.external_id): item for item in records}
    for kind, model in [('enrolment', m.ExternalEnrollmentIdentity), ('teacher_role', m.ExternalTeacherRoleIdentity)]:
        records = list(rows(model).filter(source_id=SOURCE_ID).order_by('pk'))
        want = {row['external']: (row['target'], scopes['offering'][row['course']].pk, scopes['membership'][row['member']].pk,
                attestation.pk) for row in expected if row['type'] == kind}
        contract.require(len(records) == len(want) and {item.external_id: (item.target_id, item.course_binding_id,
            item.member_binding_id, item.attestation_id) for item in records} == want, 'Enrolment or teaching binding differs.')
        scopes[kind] = {item.external_id: item for item in records}
    return attestation, scopes


def _scope(data, expected, institution, pins, *, lock=True):
    attestation, scopes = verify_attested_relationships(data, expected, institution, lock=lock)
    bindings = m.ExternalAssessmentDefinitionIdentity.objects
    if lock:
        bindings = bindings.select_for_update()
    definitions = {}
    head = []
    for course, modules in contract.ACTIVITIES.items():
        course_binding = scopes['offering'][course]
        for module, (kind, activity) in modules.items():
            pin = bindings.select_related('revision__definition').filter(
                course_binding=course_binding, module_id=module).order_by('-version').first()
            contract.require(pin is not None and pin.pk == pins[module] and (pin.activity_type, pin.activity_id) == (kind, activity),
                'Assessment binding is missing, conflicting or stale.')
            revision = pin.revision
            definition = revision.definition
            contract.require(definition.institution_id == institution.pk and definition.course_offering_id == course_binding.target_id and
                definition.current_revision_id == revision.pk and revision.score_kind == 'numeric' and revision.maximum_score == 10 and
                revision.category == ('quiz' if kind == 'quiz' else 'assignment'), 'Assessment definition revision differs.')
            definitions[module] = pin
            head.append([pin.pk, pin.version, revision.pk, revision.content_hash])
    # Mapping rows are immutable through the attested pathway; include actual IDs and timesteps for the existing types.
    identity = [[kind, sorted([key, item.pk, item.target_id,
                item.updated_at.isoformat() if hasattr(item, 'updated_at') else None] for key, item in rows.items())]
                for kind, rows in sorted(scopes.items())]
    return attestation, scopes, definitions, _sha([attestation.pk, attestation.version, attestation.reconciliation_digest,
                                                  attestation.source.updated_at.isoformat(), identity, head])


def _receipts(intake):
    return tuple(intake.receipts.order_by('course_id').values_list('pk', flat=True))


@transaction.atomic
def receive(*, reconciliation, captures, pins, attestation_id, authorization):
    """Atomically retain three source receipts and twelve unapproved observations."""
    key = _guard()
    now = timezone.now()
    package, pages = candidate_digest(reconciliation=reconciliation, captures=captures, pins=pins, attestation_id=attestation_id, now=now)
    _authorize(key, authorization, package, now)
    data, expected = mapping_batch.approved_plan(reconciliation)
    institution = lock_evidence_scope(mapping_batch.INSTITUTION)
    contract.require(institution is not None, 'The approved active institution is unavailable.')
    attestation, scopes, definitions, scope_digest = _scope(data, expected, institution, pins)
    now = timezone.now()
    nonce = _authorize(key, authorization, package, now)
    contract.require(all(page[4] >= now - contract.MAX_AGE for page in pages), 'Snapshot became stale before receipt.')
    used = m.IntegratedEvidenceIntake.objects.filter(authorization_nonce_digest=nonce).first()
    if used is not None and used.package_digest != package:
        raise PermissionDenied('Operator authorization was already consumed by a different package.')
    existing = m.IntegratedEvidenceIntake.objects.filter(package_digest=package).first()
    if existing is not None:
        contract.require(existing.scope_digest == scope_digest, 'The replay scope differs.')
        return _receipts(existing)

    intake = m.IntegratedEvidenceIntake.objects.create(mapping_attestation=attestation, package_digest=package,
        scope_digest=scope_digest, operator_reference=authorization.operator, authorization_nonce_digest=nonce)
    for page in pages:
        roster, authority, rhash, ahash, robs, rret, aobs, aret = page
        course = authority['course_id']
        binding = scopes['offering'][course]
        teacher = next(row for row in scopes['teacher_role'].values() if row.course_binding_id == binding.pk)
        previous_receipt = m.IntegratedCourseReceipt.objects.filter(course_binding=binding).order_by('-pk').first()
        contract.require(previous_receipt is None or (previous_receipt.authority_observed_at < aobs and
            previous_receipt.roster_observed_at < robs), 'Stale or indistinguishably timed capture; no rows accepted.')
        receipt = m.IntegratedCourseReceipt.objects.create(intake=intake, course_binding=binding, teacher_binding=teacher,
            course_id=course, context_id=authority['context_id'], roster_observed_at=robs, roster_retrieved_at=rret,
            authority_observed_at=aobs, authority_retrieved_at=aret, roster_body_digest=rhash, authority_body_digest=ahash,
            receipt_digest=contract.page_fingerprint(page), roster=roster, authority=authority)
        enrollments = {row['user_id']: scopes['enrolment'][row['enrolment_id']] for row in roster['items']}
        for facts in authority['items']:
            enrolment = enrollments[facts['user_id']]
            activity = definitions[facts['module_id']]
            revision = activity.revision
            contract.require(facts['name'] == revision.title, 'Activity title differs from the exact pinned definition.')
            content = _sha(facts)
            previous = m.IntegratedResultObservation.objects.filter(enrolment_binding=enrolment,
                receipt__course_binding=binding, activity_binding__module_id=activity.module_id).order_by('-pk').first()
            reconcile = previous is not None and (previous.content_digest != content or previous.review_state == 'reconcile' or
                previous.activity_binding_id != activity.pk)
            m.IntegratedResultObservation.objects.create(receipt=receipt, enrolment_binding=enrolment, activity_binding=activity,
                previous=previous, result_state=facts['result_state'], review_state='reconcile' if reconcile else 'pending',
                score=None if facts['score'] is None else Decimal(facts['score']), content_digest=content,
                observation_digest=_sha([package, scope_digest, course, enrolment.pk, activity.pk, content]), facts=facts)
    return _receipts(intake)


@transaction.atomic
def inspect_for_review(*, actor, institution_id, offering_id, observation_id, expected_version, expected_digest,
                       expected_scope_digest, reconciliation):
    """Only a current assigned reviewer can inspect an exact current version. No approval is provided."""
    _guard()
    if (type(institution_id) is not int or institution_id != mapping_batch.INSTITUTION or
            type(expected_version) is not int or expected_version != mapping_batch.VERSION or
            not isinstance(actor, m.User) or not actor.is_authenticated or actor.pk is None):
        raise PermissionDenied('Exact review scope required.')
    institution = lock_evidence_scope(institution_id)
    if institution is None:
        raise PermissionDenied('Exact review scope required.')
    member = m.InstitutionMembership.objects.filter(institution=institution, user_id=actor.pk, user__is_active=True,
        status='active', institutional_role='teacher').first()
    if member is None or not visible_offerings(institution, member).filter(pk=offering_id).exists():
        raise PermissionDenied('Exact assigned review scope required.')
    grant = m.EvidenceReviewAuthority.objects.select_for_update().filter(membership=member, offering_id=offering_id).order_by('-pk').first()
    if grant is None or grant.revoked_at or grant.expires_at <= timezone.now() or not grant.decision_reference:
        raise PermissionDenied('Current offering-scoped reviewer authority required.')
    item = m.IntegratedResultObservation.objects.select_related('receipt__intake').filter(pk=observation_id,
        receipt__course_binding__target_id=offering_id, receipt__intake__mapping_attestation_id=ATTESTATION_ID).first()
    contract.require(item is not None and item.observation_digest == expected_digest and
        item.receipt.intake.scope_digest == expected_scope_digest, 'Exact current evidence digest and mapping scope required.')
    data, expected = mapping_batch.approved_plan(reconciliation)
    pins = dict(m.IntegratedResultObservation.objects.filter(receipt__intake=item.receipt.intake).values_list(
        'activity_binding__module_id', 'activity_binding_id'))
    _pins(pins)
    _, _, _, current_scope = _scope(data, expected, institution, pins)
    latest = m.IntegratedResultObservation.objects.filter(enrolment_binding=item.enrolment_binding,
        activity_binding__module_id=item.activity_binding.module_id).order_by('-pk').first()
    contract.require(current_scope == expected_scope_digest and latest.pk == item.pk and
        item.receipt.authority_observed_at >= timezone.now() - contract.MAX_AGE, 'Evidence version is stale or its mapping changed.')
    return {'observation_id': item.pk, 'digest': item.observation_digest, 'scope_digest': current_scope,
            'review_state': item.review_state, 'authoritative_facts': item.facts}
