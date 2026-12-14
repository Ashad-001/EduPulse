"""Local Stage 3B capability. Deliberately absent from HTTP and operator APIs."""
from datetime import UTC, datetime
from hashlib import sha256
import hmac
import json
import re
import secrets

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .. import models as m
from .integrations import lock_evidence_scope

INSTITUTION = 4
CODE = 'EDUPULSE-INTEGRATED'
SOURCE = 'moodle-integrated-demo'
BATCH = 'integrated-stage3b-v1'
VERSION = 1
DIGEST = '396daeb642970f070abb4e0f2feb47aad38bc7bec7fec3280b2f9b6d963827d7'
TTL_SECONDS = 180
COURSES = {
    'calc': ('Calculus I', 't1', ('a', 'b')),
    'prog': ('Programming Fundamentals', 't2', ('a', 'c')),
    'data': ('Database Systems', 't3', ('c', 'd')),
}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')


def digest(value):
    return sha256(value).hexdigest()


def approved_plan(raw):
    if digest(raw) != DIGEST:
        raise ValidationError('Reconciliation digest differs from the approved batch.')
    data = json.loads(raw)
    edu, moodle = data['edupulse'], data['moodle']
    rows = []
    for slot, source in moodle['users'].items():
        rows.append({'type': 'membership', 'external': source['id'], 'target': edu['users'][slot]['membership']})
    for key, (_, teacher, students) in COURSES.items():
        source, target = moodle['courses'][key], edu['courses'][key]
        rows.append({'type': 'offering', 'external': source['id'], 'context': source['context'], 'target': target['offering']})
        for slot in students:
            rows.append({'type': 'enrolment', 'external': source['enrolments'][slot], 'target': target['enrollments'][slot],
                         'course': source['id'], 'member': moodle['users'][slot]['id']})
        rows.append({'type': 'teacher_role', 'external': source['teacher_role_assignment'], 'target': target['assignment'],
                     'course': source['id'], 'member': moodle['users'][teacher]['id']})
    if len(rows) != 19 or edu['institution'] != INSTITUTION or any(
            len({(row['type'], row[key]) for row in rows}) != len(rows) for key in ('external', 'target')):
        raise ValidationError('Approved relationships are not one-to-one within their type.')
    return data, rows


def _now():
    return int(timezone.now().timestamp())


def _claims(rows, operator, nonce, expiry):
    return {'institution': INSTITUTION, 'institution_code': CODE, 'reconciliation': DIGEST,
            'batch': BATCH, 'version': VERSION, 'relationships': rows,
            'operator': operator, 'nonce': nonce, 'expires_at': expiry}


def _sign(key, claims):
    if not isinstance(key, bytes) or len(key) != 32:
        raise PermissionDenied('Local signing capability required.')
    return hmac.digest(key, canonical(claims), 'sha256')


@transaction.atomic
def issue(*, raw, key, operator, confirmed):
    if confirmed is not True or not isinstance(operator, str) or not re.fullmatch(r'S-1-\d+(?:-\d+){1,14}', operator):
        raise PermissionDenied('Explicitly confirmed local operator required.')
    _, rows = approved_plan(raw)
    institution = lock_evidence_scope(INSTITUTION)
    if institution is None or institution.code != CODE:
        raise PermissionDenied('Exact active institution required.')
    # Fail closed on repeat issuance, even if a previous capability expired unused.
    if m.MappingBatchAuthorization.objects.filter(institution=institution, batch=BATCH, version=VERSION).exists():
        raise PermissionDenied('An authorization already exists for this batch.')
    if m.IntegrationSource.objects.filter(institution=institution, namespace=SOURCE).exists():
        raise ValidationError('The approved source namespace is already occupied.')
    nonce = secrets.token_hex(32)
    expiry = _now() + TTL_SECONDS
    claims = _claims(rows, operator, nonce, expiry)
    proof = _sign(key, claims)
    m.MappingBatchAuthorization.objects.create(institution=institution, batch=BATCH, version=VERSION,
        operator=operator, nonce_digest=digest(nonce.encode('ascii')), claims_digest=digest(canonical(claims)),
        expires_at=datetime.fromtimestamp(expiry, UTC))
    return claims, proof


def verify_targets(data, institution, *, lock=False):
    def rows(model):
        return model.objects.select_for_update() if lock else model.objects

    def exact(model, **values):
        found = rows(model).filter(**values).first()
        if found is None:
            raise ValidationError('An approved EduPulse reference or relationship has changed.')
        return found

    edu = data['edupulse']
    if institution.pk != INSTITUTION or institution.code != CODE or institution.status != 'active':
        raise ValidationError('The approved institution is unavailable.')
    term = exact(m.AcademicTerm, pk=edu['term'], institution=institution, status='open')
    for slot, item in edu['users'].items():
        role = 'teacher' if slot.startswith('t') else 'student'
        exact(m.User, pk=item['id'], username=item['alias'], email=item['reference'] + '@example.invalid',
              role=role, is_active=True, is_staff=False, is_superuser=False)
        exact(m.InstitutionMembership, pk=item['membership'], institution=institution, user_id=item['id'],
              institutional_role=role, status='active', student_identifier=item['reference'].upper() if role == 'student' else None)
    for course, (title, teacher, students) in COURSES.items():
        item = edu['courses'][course]
        offering = exact(m.CourseOffering, pk=item['offering'], academic_term=term, title=title, status='open')
        exact(m.TeacherAssignment, pk=item['assignment'], course_offering=offering, status='active',
              membership_id=edu['users'][teacher]['membership'])
        for slot in students:
            exact(m.Enrollment, pk=item['enrollments'][slot], course_offering=offering, status='active',
                  membership_id=edu['users'][slot]['membership'])


@transaction.atomic
def activate(*, raw, key, claims, proof, verify_source):
    data, rows = approved_plan(raw)
    try:
        expected = _claims(rows, claims['operator'], claims['nonce'], claims['expires_at'])
        valid = (claims == expected and isinstance(proof, bytes) and hmac.compare_digest(proof, _sign(key, claims)) and
                 isinstance(claims['nonce'], str) and re.fullmatch(r'[0-9a-f]{64}', claims['nonce']) and
                 type(claims['expires_at']) is int)
    except (TypeError, KeyError, ValueError):
        valid = False
    if not valid:
        raise PermissionDenied('Exact signed batch authorization required.')
    institution = lock_evidence_scope(INSTITUTION)
    if institution is None or institution.code != CODE:
        raise PermissionDenied('Exact active institution required.')
    auth = m.MappingBatchAuthorization.objects.select_for_update().filter(
        institution=institution, batch=BATCH, version=VERSION, operator=claims['operator'],
        nonce_digest=digest(claims['nonce'].encode('ascii')), claims_digest=digest(canonical(claims))).first()
    if auth is None or auth.expires_at <= timezone.now() or int(auth.expires_at.timestamp()) != claims['expires_at'] or (
            m.MappingBatchAttestation.objects.filter(authorization=auth).exists()):
        raise PermissionDenied('Authorization is missing, expired or already consumed.')
    if m.IntegrationSource.objects.filter(institution=institution, namespace=SOURCE).exists():
        raise ValidationError('Conflicting source or mapping batch already exists.')
    verify_targets(data, institution, lock=True)
    if verify_source(data) is not True:
        raise ValidationError('The exact Moodle relationships could not be reverified.')
    # The source checks can take time. Expiry is checked again before the first write.
    if auth.expires_at <= timezone.now():
        raise PermissionDenied('Authorization expired during source verification.')
    source = m.IntegrationSource.objects.create(institution=institution, namespace=SOURCE,
                                                display_name='Isolated integrated Moodle', category='lms')
    bindings = {'membership': {}, 'offering': {}}
    types = {'membership': (m.ExternalMembershipIdentity, 'membership'),
             'offering': (m.ExternalOfferingIdentity, 'course_offering')}
    for row in rows:
        if row['type'] in types:
            model, kind = types[row['type']]
            record = m.ExternalSourceRecord.objects.create(source=source, entity_type=kind,
                external_id=str(row['external']), source_context=str(row.get('context', '')))
            bindings[row['type']][row['external']] = model.objects.create(record=record, target_id=row['target'])
    # This immutable OneToOne row is both the audit receipt and the consumption marker.
    attestation = m.MappingBatchAttestation.objects.create(authorization=auth, source=source, batch=BATCH,
        version=VERSION, reconciliation_digest=DIGEST, relationships=rows)
    for row in rows:
        if row['type'] in ('enrolment', 'teacher_role'):
            model = m.ExternalEnrollmentIdentity if row['type'] == 'enrolment' else m.ExternalTeacherRoleIdentity
            model.objects.create(source=source, attestation=attestation, external_id=row['external'], target_id=row['target'],
                                 course_binding=bindings['offering'][row['course']], member_binding=bindings['membership'][row['member']])
    return attestation.pk
