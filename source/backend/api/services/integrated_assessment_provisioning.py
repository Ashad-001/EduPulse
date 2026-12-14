"""One exact bootstrap batch. No HTTP route, general actor, or legacy permission changes."""
from dataclasses import dataclass
import hmac
import re
from uuid import UUID

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.utils import timezone

from .. import models as m
from . import mapping_batch as stage3
from .integrated_receipt import ATTESTATION_ID, SOURCE_ID, verify_attested_relationships
from .integrated_receipt_contract import MANIFEST
from .integrations import lock_evidence_scope

ACCOUNT = 'ep-integrated-assessment-attribution'
OPERATION = 'integrated-stage5a3-assessment-batch.v1'
TTL = 180
# course, context, offering, offering binding, kind, activity, module, name, grade item
ACTIVITIES = (
    (2, 19, 1, 1, 'quiz', 1, 1, 'Derivative Basics', 2),
    (2, 19, 1, 1, 'assign', 1, 2, 'Worked Derivative', 3),
    (3, 20, 2, 2, 'quiz', 2, 3, 'Variables and Loops', 5),
    (3, 20, 2, 2, 'assign', 2, 4, 'Trace a Loop', 6),
    (4, 21, 3, 3, 'quiz', 3, 5, 'Tables and Keys', 8),
    (4, 21, 3, 3, 'assign', 3, 6, 'Design a Small Table', 9),
)


def expected_activities():
    return tuple(dict(zip(('course', 'context', 'offering', 'offering_binding', 'kind', 'activity', 'module', 'title',
        'grade_item', 'maximum', 'individual'), (*row, 10, True), strict=True)) for row in ACTIVITIES)


def batch_digest():
    return stage3.digest(stage3.canonical([OPERATION, stage3.INSTITUTION, stage3.CODE, SOURCE_ID, stage3.SOURCE,
                                           ATTESTATION_ID, stage3.BATCH, stage3.VERSION, stage3.DIGEST,
                                           MANIFEST, ACCOUNT, expected_activities()]))


@dataclass(frozen=True)
class ProvisioningAuthorization:
    operator: str
    account_id: int
    nonce: str
    expires_at: int
    signature: bytes


def authorization_message(auth):
    return stage3.canonical([OPERATION, batch_digest(), auth.operator, auth.account_id, auth.nonce, auth.expires_at])


def authorization_id(auth):
    """Store the consumption reference as the first definition's approved UUID."""
    material = stage3.canonical([OPERATION, batch_digest(), auth.nonce])
    return UUID(hex=stage3.digest(material)[:32], version=4)


def _require(ok, message):
    if not ok:
        raise ValidationError(message)


def _target():
    if getattr(settings, 'INTEGRATED_RECEIPT_MYSQL_TEST', False) is True:
        schema, host = 'edupulse_stage5a2_test', 'edupulse-stage5a2-mysql'
    else:
        schema, host = 'edupulse_integrated_demo', getattr(settings, 'INTEGRATED_ASSESSMENT_MYSQL_HOSTNAME', '')
    if not host or connection.vendor != 'mysql' or connection.settings_dict['NAME'] != schema:
        raise PermissionDenied('Exact integrated MySQL target required.')
    with connection.cursor() as cursor:
        cursor.execute('SELECT @@hostname, VERSION(), DATABASE(), @@default_storage_engine')
        if cursor.fetchone() != (host, '8.0.44', schema, 'InnoDB'):
            raise PermissionDenied('Exact integrated MySQL target required.')


def _validate_account(user):
    _require(user.username == ACCOUNT and not user.is_active and not user.has_usable_password() and not user.is_staff and
            not user.is_superuser and user.role == m.User.Role.STUDENT and not user.email and user.last_login is None and
            not user.groups.exists() and not user.user_permissions.exists() and not user.institution_memberships.exists() and
            not m.StudentProfile.objects.filter(user=user).exists() and not m.BrowserRefreshSession.objects.filter(user=user).exists(),
            'Attribution account has an interactive identity or unexpected authority.')


def _scope(reconciliation, source_reader):
    data, expected = stage3.approved_plan(reconciliation)
    institution = lock_evidence_scope(stage3.INSTITUTION)
    _require(institution is not None and institution.code == stage3.CODE, 'Exact active institution required.')
    attestation, scopes = verify_attested_relationships(data, expected, institution)
    # The batch attaches draft metadata to this institution's mapped offerings. It does not
    # set institution-wide ownership or authorize any other academic writer.
    _require(not m.AcademicResourceOwnership.objects.select_for_update().filter(institution=institution,
             resource__in=['course_offerings', 'assessment_definitions']).exists(), 'The approved ownership baseline changed.')
    for row in expected_activities():
        offering = scopes['offering'][row['course']]
        _require((offering.pk, offering.target_id, offering.record.source_id, offering.record.source_context) ==
                 (row['offering_binding'], row['offering'], SOURCE_ID, str(row['context'])), 'Exact activity offering required.')
    _require(stage3.canonical(source_reader()) == stage3.canonical(expected_activities()),
             'Verified Moodle activities differ from the approved batch.')
    return institution, attestation, scopes['offering']


def _empty(institution):
    _require(not m.AssessmentDefinition.objects.select_for_update().filter(institution=institution).exists() and
             not m.ExternalAssessmentDefinitionIdentity.objects.select_for_update().filter(
                 course_binding__record__source_id=SOURCE_ID).exists(), 'The batch already exists or conflicts with existing metadata.')


@transaction.atomic
def create_attribution(*, reconciliation, source_reader):
    if getattr(settings, 'INTEGRATED_ASSESSMENT_CREATE_ATTRIBUTION', False) is not True:
        raise PermissionDenied('Local attribution bootstrap is disabled.')
    _target()
    institution, _, _ = _scope(reconciliation, source_reader)
    _empty(institution)
    _require(not m.User.objects.filter(username=ACCOUNT).exists(), 'Attribution identity already exists.')
    user = m.User.objects.create_user(username=ACCOUNT, password=None, is_active=False, is_staff=False,
                                    is_superuser=False, role=m.User.Role.STUDENT)
    _validate_account(user)
    return user.pk


def _authorize(auth):
    key = getattr(settings, 'INTEGRATED_ASSESSMENT_BATCH_KEY', None)
    if not isinstance(key, bytes) or len(key) != 32 or type(auth) is not ProvisioningAuthorization or \
            not isinstance(auth.operator, str) or not re.fullmatch(r'S-1-\d+(?:-\d+){1,14}', auth.operator) or \
            type(auth.account_id) is not int or auth.account_id <= 0 or \
            not isinstance(auth.nonce, str) or not re.fullmatch(r'[0-9a-f]{64}', auth.nonce) or \
            type(auth.expires_at) is not int or not 0 < auth.expires_at - int(timezone.now().timestamp()) <= TTL or \
            not isinstance(auth.signature, bytes) or not hmac.compare_digest(auth.signature,
                hmac.digest(key, authorization_message(auth), 'sha256')):
        raise PermissionDenied('Exact short-lived batch authorization required.')


@transaction.atomic
def provision(*, reconciliation, source_reader, authorization):
    _target()
    _authorize(authorization)
    institution, _, offerings = _scope(reconciliation, source_reader)
    account = m.User.objects.select_for_update().filter(username=ACCOUNT).first()
    _require(account is not None and account.pk == authorization.account_id, 'The approved attribution identity is unavailable.')
    _validate_account(account)
    # The institution lock serializes contenders. The first definition's UUID is
    # a durable consumption marker without an extra row outside the approved batch.
    consumed = authorization_id(authorization)
    _require(not m.AssessmentDefinition.objects.filter(pk=consumed).exists(), 'Authorization already consumed: batch already exists or conflicts.')
    _empty(institution)
    _authorize(authorization)
    rows = []
    for index, item in enumerate(expected_activities()):
        offering = offerings[item['course']]
        identity = {'pk': consumed} if index == 0 else {}
        definition = m.AssessmentDefinition.objects.create(institution=institution, course_offering=offering.target, **identity)
        revision = m.AssessmentDefinitionRevision.objects.create(definition=definition, sequence=1, author=account,
            title=item['title'], category='quiz' if item['kind'] == 'quiz' else 'assignment', score_kind='numeric', maximum_score=10)
        changed = m.AssessmentDefinition.objects.filter(pk=definition.pk, current_revision__isnull=True).update(
            current_revision=revision, updated_at=timezone.now())
        _require(changed == 1, 'Initial definition revision pointer changed.')
        binding = m.ExternalAssessmentDefinitionIdentity.objects.create(course_binding=offering, activity_type=item['kind'],
            activity_id=item['activity'], module_id=item['module'], revision=revision, recorded_by=account, version=1)
        rows.append((str(definition.pk), revision.pk, binding.pk))
    return tuple(rows)
