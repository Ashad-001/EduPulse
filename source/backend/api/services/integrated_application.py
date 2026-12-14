"""Apply one exact, independently approved integrated batch without releasing it."""
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
import hmac
import json
import re
import secrets
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from .. import models as m
from ..institutional_access import visible_offerings
from . import integrated_receipt as receipt, integrated_review as review, mapping_batch as mapping
from .integrations import share_row

MANIFEST_SCHEMA = 'edupulse-integrated-canonical-application-preflight.v1'
OPERATION = 'edupulse-integrated-apply.v1'
OFFERINGS = [1, 2, 3]
BINDINGS = [1, 2, 3, 4, 5, 6]


@dataclass(frozen=True)
class Authorization:
    operator: str
    nonce: str
    expires_at: int
    policy_version: int
    signature: bytes


def require(ok, message):
    if not ok:
        raise ValidationError(message)


def key():
    secret = getattr(settings, 'INTEGRATED_APPLICATION_KEY', None)
    if not isinstance(secret,bytes) or len(secret)!=32:
        raise PermissionDenied('Local application signer is unavailable.')
    return secret


def guard(raw):
    if getattr(settings,'INTEGRATED_APPLICATION_SQLITE_TEST',False) and connection.vendor=='sqlite':
        if connection.settings_dict['NAME']==':memory:':
            return key()
    if connection.vendor!='mysql':
        raise PermissionDenied('Exact application database required.')
    test=getattr(settings,'INTEGRATED_APPLICATION_MYSQL_TEST',False)
    target=('edupulse-stage5a2-mysql','edupulse_stage5a2_test','synthetic_application_runtime@%') if test else (
        getattr(settings,'INTEGRATED_APPLICATION_MYSQL_HOSTNAME',''), 'edupulse_integrated_demo',
        'edupulse_integrated_apply@%')
    with connection.cursor() as cursor:
        cursor.execute('SELECT @@hostname, DATABASE(), CURRENT_USER(), VERSION(), @@default_storage_engine, @@transaction_isolation')
        identity=cursor.fetchone()
    if (identity != (*target,'8.0.44','InnoDB','READ-COMMITTED') or not target[0]
            or (not test and mapping.digest(raw)!=getattr(settings,'INTEGRATED_APPLICATION_MANIFEST_DIGEST',None))):
        raise PermissionDenied('Exact application target and approved manifest required.')
    return key()


def parse(raw):
    require(type(raw) is bytes and 0<len(raw)<=128*1024,'Bounded manifest bytes required.')
    try:
        doc=json.loads(raw.decode(),object_pairs_hook=receipt.contract._unique,parse_constant=receipt.contract._nonfinite)
    except (ValueError,UnicodeError,RecursionError):
        raise ValidationError('Invalid application manifest.') from None
    require(isinstance(doc,dict) and doc.get('schema')==MANIFEST_SCHEMA and doc.get('status')=='proposed_not_authorized'
        and doc.get('institution')==dict(id=4,code=mapping.CODE) and doc.get('source')==dict(id=1,namespace=mapping.SOURCE),
        'Exact manifest institution and source required.')
    rows=doc.get('observations')
    require(type(rows) is list and len(rows)==12 and all(isinstance(row,dict) for row in rows)
        and [row.get('observation_id') for row in rows]==list(range(1,13)), 'Exactly observations 1–12 are required.')
    return doc,rows


def message(raw, rows, auth):
    return mapping.canonical([OPERATION,4,1,1,1,1,mapping.BATCH,mapping.DIGEST,mapping.digest(raw),
        [[r['observation_id'],r.get('observation_digest'),r.get('approval_decision_id'),r.get('decision_head_id'),
          r.get('request_digest')] for r in rows],auth.policy_version,auth.operator,auth.nonce,auth.expires_at])


def issue(*, raw, confirmed_digest, operator, policy_version):
    """Called only by a protected local operator procedure after exact digest confirmation."""
    if (not isinstance(operator,str) or not re.fullmatch(r'S-1-\d+(?:-\d+){1,14}',operator)
            or type(policy_version) is not int or policy_version<1 or confirmed_digest!=mapping.digest(raw)):
        raise PermissionDenied('Exact operator confirmation required.')
    _,rows=parse(raw)
    proof=Authorization(operator,secrets.token_hex(32),int(timezone.now().timestamp())+120,policy_version,b'')
    return replace(proof,signature=hmac.digest(key(),message(raw,rows,proof),'sha256'))


def check_token(secret, raw, rows, auth):
    if (type(auth) is not Authorization or type(auth.policy_version) is not int or auth.policy_version<1
            or not isinstance(auth.operator,str) or not re.fullmatch(r'S-1-\d+(?:-\d+){1,14}',auth.operator)
            or not isinstance(auth.nonce,str) or not re.fullmatch(r'[0-9a-f]{64}',auth.nonce)
            or type(auth.expires_at) is not int or not 0<auth.expires_at-int(timezone.now().timestamp())<=180
            or not isinstance(auth.signature,bytes)
            or not hmac.compare_digest(auth.signature,hmac.digest(secret,message(raw,rows,auth),'sha256'))):
        raise PermissionDenied('Invalid or expired exact application authorization.')


def current_policy(institution, source):
    policy=m.IntegratedAcademicOwnershipPolicy.objects.filter(institution=institution,source=source).order_by('-version').first()
    now=timezone.now()
    if (policy and policy.status=='active' and policy.starts_at<=now and (policy.ends_at is None or now<policy.ends_at)
            and mapping.canonical(policy.offerings)==mapping.canonical(OFFERINGS)
            and mapping.canonical(policy.bindings)==mapping.canonical(BINDINGS) and policy.ownership=='imported'
            and policy.correction=='reconciliation' and policy.withdrawal=='separate_authorization'):
        return policy
    return None


def verify_row(row, item, institution, intake):
    d=review.history(item).select_related('audit','reviewer__user','grant').first()
    require(d is not None and d.sequence==1 and d.previous_id is None and d.decision=='approve'
        and review.history(item).count()==1 and d.attestation_id==intake.mapping_attestation_id
        and d.mapping_version==1 and d.observation_digest==item.observation_digest and d.scope_digest==intake.scope_digest
        and d.intake_id==intake.pk and d.receipt_id==item.receipt_id, 'Exact current approval is required.')
    r=item.receipt
    enrol=item.enrolment_binding.target
    pin=item.activity_binding
    offering=enrol.course_offering_id
    _,member,grant=review.authorize(d.reviewer.user,offering)
    require(d.reviewer_id==member.pk and d.grant_id==grant.pk and r.teacher_binding.target.membership_id==member.pk,
            'Reviewer authority changed.')
    facts=item.facts
    expected=dict(observation_id=item.pk, approval_decision_id=d.pk, decision_head_id=d.pk,
        approval_audit_event_id=d.audit_id, approval_request_id=str(d.request_id), reviewer_membership_id=d.reviewer_id,
        reviewer_grant_id=d.grant_id, reviewer_user_id=member.user_id, request_digest=d.request_digest,
        observation_digest=item.observation_digest,receipt_digest=r.receipt_digest,receipt_id=r.pk,
        enrollment=enrol.pk,membership=enrol.membership_id,offering=offering,course=r.course_id,binding=pin.pk,
        revision=pin.revision_id,definition=str(pin.revision.definition_id),name=facts['name'],
        source_facts={key:value for key,value in facts.items() if key!='name'},applied_at=None)
    require(all(k in row and row[k]==v for k,v in expected.items()),'Manifest row differs from exact source and approval.')
    decision_payload=dict(digest=d.observation_digest,scope_digest=d.scope_digest,mapping_version=1,expected_head=None,
                          request_id=str(d.request_id),decision='approve',reason=d.reason)
    audit=d.audit
    require(d.request_digest==receipt._sha([member.pk,offering,item.pk,decision_payload])
        and (audit.actor_id,audit.institution_id,audit.action,audit.object_type,audit.object_id,str(audit.request_id),audit.metadata)==
        (member.user_id,institution.pk,'integrated_evidence.review','integrated_observation',str(item.pk),str(d.request_id),
         {'course_offering_id':offering,'membership_id':member.pk}), 'Approval audit or digest differs.')
    require(item.result_state=='released' and item.score is not None and not review.verified(item,institution)
        and facts['historical_coverage']=='unknown' and facts['publication_at'] is None and facts['provider_revision'] is None,
        'Missing, ambiguous or superseding source facts require reconciliation.')
    return item,d


def instant(seconds):
    return datetime.fromtimestamp(seconds,UTC)


def canonical_record(item, source, institution):
    r=item.receipt
    facts=item.facts
    pin=item.activity_binding
    enrol=item.enrolment_binding.target
    now=timezone.now()
    context=f'course:{r.course_id}:context:{r.context_id}:module:{facts["module_id"]}'
    participation=m.AssessmentParticipation.objects.create(institution=institution,enrollment=enrol,
                                                          definition=pin.revision.definition)
    attempt=m.AssessmentAttempt.objects.create(institution=institution,participation=participation,definition_revision=pin.revision)
    result=m.AssessmentResult.objects.create(institution=institution,participation=participation)
    attempt_time=facts['event_at'] if facts['activity_type']=='quiz' else facts.get('verified_submission',{}).get('occurred_at')
    require(receipt.contract.positive(attempt_time),'Verified attempt completion or submission time required.')
    attempt_id=f'{facts["activity_type"]}:{facts["attempt_or_submission_id"]}'
    result_id=f'grade-item:{facts["grade_item_id"]}:user:{facts["user_id"]}'
    def external(kind, key, timestamp):
        return m.ExternalSourceRecord.objects.create(source=source,entity_type=kind,source_context=context,
            external_id=key,provenance_status='verified',source_updated_at=instant(timestamp),
            retrieved_at=r.authority_retrieved_at,processed_at=now)
    aref=external('attempt',attempt_id,attempt_time)
    rref=external('result',result_id,facts['grade_modified_at'])
    m.ExternalAttemptIdentity.objects.create(record=aref,target=attempt)
    m.ExternalResultIdentity.objects.create(record=rref,target=result)
    arev=m.AssessmentAttemptRevision.objects.create(attempt=attempt,sequence=1,origin='imported',source_record=aref,
                                                   submission_state='submitted',submitted_at=instant(attempt_time))
    rrev=m.AssessmentResultRevision.objects.create(result=result,sequence=1,origin='imported',source_record=rref,
        definition_revision=pin.revision,attempt_revision=arev,result_state='graded',score_kind='numeric',
        raw_score=item.score,maximum_score=Decimal(facts['maximum']),graded_at=instant(facts['grade_modified_at']),
        authority_state='official',publication='unpublished')
    require(m.AssessmentAttempt.objects.filter(pk=attempt.pk,current_revision__isnull=True).update(current_revision=arev)==1
        and m.AssessmentResult.objects.filter(pk=result.pk,current_revision__isnull=True).update(current_revision=rrev)==1,
        'Canonical head installation failed.')
    m.AcademicRecordProvenance.objects.create(institution=institution,assessment_attempt=attempt,origin='imported',source_record=aref)
    m.AcademicRecordProvenance.objects.create(institution=institution,assessment_result=result,origin='imported',source_record=rref)
    return arev,rrev


def result_ids(batch):
    return tuple((str(row.result_revision.result_id),row.result_revision_id,
                  str(row.attempt_revision.attempt_id),row.attempt_revision_id)
                 for row in batch.items.select_related('result_revision','attempt_revision').order_by('observation_id'))


@transaction.atomic
def apply(*, raw, authorization):
    doc,rows=parse(raw)
    secret=guard(raw)
    check_token(secret,raw,rows,authorization)
    review._decision_lock()
    institution=m.Institution.objects.get(pk=4,code=mapping.CODE,status='active')
    intake=m.IntegratedEvidenceIntake.objects.select_related('mapping_attestation__source').get(pk=1)
    att=intake.mapping_attestation
    require(att.pk==1 and att.version==1 and att.batch==mapping.BATCH and att.source_id==1 and att.source.institution_id==4
        and att.source.namespace==mapping.SOURCE and att.source.status=='active'
        and doc.get('intake')==dict(id=1,sha256=intake.package_digest)
        and doc.get('mapping')==dict(id=1,version=1,batch=mapping.BATCH,scope_sha256=intake.scope_digest,reconciliation_sha256=mapping.DIGEST),
        'Intake or mapping attestation changed.')
    policy=current_policy(institution,att.source)
    require(policy is not None and policy.version==authorization.policy_version,'Exact active imported ownership policy required.')
    for ownership in m.AcademicResourceOwnership.objects.filter(institution=institution,resource__in=['assessment_attempts','assessment_results']):
        require(ownership.ownership=='external' and m.AcademicResourceSourceBinding.objects.filter(ownership=ownership,source=att.source).exists(),
                'Conflicting institutional academic ownership.')
    manifest_digest=mapping.digest(raw)
    signed_digest=mapping.digest(message(raw,rows,authorization))
    nonce=mapping.digest(authorization.nonce.encode())
    previous=m.IntegratedCanonicalApplication.objects.filter(intake=intake).first()
    if previous is not None:
        require((previous.manifest_digest,previous.authorization_digest,previous.nonce_digest,previous.policy_id)==
                (manifest_digest,signed_digest,nonce,policy.pk), 'Intake already applied under a different authorization.')
        ids=result_ids(previous)
        require(len(ids)==12,'Applied batch is incomplete.')
        return ids
    require(not m.IntegratedCanonicalApplication.objects.filter(nonce_digest=nonce).exists(),'Authorization already consumed.')
    source_pages=[dict(id=r.pk,course_id=r.course_id,context_id=r.context_id,sha256=r.receipt_digest,
        roster_response_sha256=r.roster_body_digest,authority_response_sha256=r.authority_body_digest)
        for r in intake.receipts.order_by('course_id')]
    require(len(source_pages)==3 and doc.get('receipts')==source_pages,'Source receipt digests changed.')
    items=list(m.IntegratedResultObservation.objects.filter(receipt__intake=intake).order_by('pk'))
    require([item.pk for item in items]==list(range(1,13)),'Unexpected observation scope.')
    pairs=[verify_row(row,item,institution,intake) for row,item in zip(rows,items,strict=True)]
    for item,_ in pairs:
        require(not m.AssessmentParticipation.objects.filter(enrollment_id=item.enrolment_binding.target_id,
            definition_id=item.activity_binding.revision.definition_id).exists(),
            'Existing canonical identity requires explicit correction reconciliation.')
    audit_user=getattr(settings,'INTEGRATED_APPLICATION_AUDIT_USER_ID',None)
    if audit_user is None or not share_row(m.User,audit_user):
        raise PermissionDenied('Exact non-interactive audit attribution required.')
    actor=m.User.objects.filter(pk=audit_user,is_active=False,is_staff=False,is_superuser=False).first()
    if (actor is None or actor.has_usable_password() or m.InstitutionMembership.objects.filter(user=actor).exists()
            or m.User.groups.through.objects.filter(user=actor).exists()
            or m.User.user_permissions.through.objects.filter(user=actor).exists()):
        raise PermissionDenied('Exact non-interactive audit attribution required.')
    check_token(secret,raw,rows,authorization)
    revisions=[canonical_record(item,att.source,institution) for item,_ in pairs]
    check_token(secret,raw,rows,authorization)
    application_id=uuid4()
    audit=m.AuditEvent.objects.create(institution=institution,actor=actor,action='integrated_evidence.applied',
        object_type='integrated_application',object_id=str(application_id),request_id=application_id,
        metadata={'source_id':att.source_id})
    batch=m.IntegratedCanonicalApplication.objects.create(id=application_id,intake=intake,policy=policy,manifest_digest=manifest_digest,
        authorization_digest=signed_digest,nonce_digest=nonce,operator_reference=authorization.operator,
        authorization_expires_at=instant(authorization.expires_at),audit=audit)
    for (item,decision),(attempt,result) in zip(pairs,revisions,strict=True):
        m.IntegratedCanonicalApplicationItem.objects.create(application=batch,observation=item,approval=decision,
            attempt_revision=attempt,result_revision=result,item_digest=receipt._sha([manifest_digest,item.observation_digest,decision.pk,result.pk]))
    check_token(secret,raw,rows,authorization)
    return result_ids(batch)


def teacher_results(actor, offering):
    institution=m.Institution.objects.filter(pk=4,code=mapping.CODE,status='active').first()
    member=m.InstitutionMembership.objects.filter(institution=institution,user_id=actor.pk,user__is_active=True,
                                                 institutional_role='teacher',status='active').first()
    if not actor.is_authenticated or not member or not visible_offerings(institution,member).filter(pk=offering).exists():
        raise PermissionDenied
    links=m.IntegratedCanonicalApplicationItem.objects.filter(application__policy__institution=institution,
        result_revision__result__participation__enrollment__course_offering_id=offering,
        result_revision__result__current_revision_id=F('result_revision_id')).select_related(
            'application','observation__receipt','result_revision__definition_revision','result_revision__result')
    now=timezone.now()
    results=[]
    for row in links.order_by('pk'):
        revision=row.result_revision
        event=m.GradePublicationEvent.objects.filter(result_id=revision.result_id).order_by('-sequence').first()
        released=event is not None and event.action=='release' and event.revision_id==revision.pk and event.created_at<=now
        results.append(dict(result_id=str(revision.result_id),revision_id=revision.pk,
            assessment=revision.definition_revision.title, score=str(revision.raw_score),
            maximum=str(revision.maximum_score),origin=revision.origin,application='applied',
            observed_at=row.observation.receipt.authority_observed_at,applied_at=row.application.created_at,
            observation_id=row.observation_id,approval_id=row.approval_id,source_id=row.application.policy.source_id,
            observation_digest=row.observation.observation_digest,receipt_digest=row.observation.receipt.receipt_digest,
            historical_coverage=row.observation.facts['historical_coverage'],
            source_publication_at=row.observation.facts['publication_at'],provider_revision=row.observation.facts['provider_revision'],
            student_release='released' if released else 'unreleased'))
    return results
