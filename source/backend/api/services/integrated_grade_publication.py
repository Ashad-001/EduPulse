"""Imported result delivery through the existing immutable grade ledger."""
import json
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.utils import timezone

from .. import models as m
from . import academic_publication as local, integrated_application as app
from . import integrated_receipt as receipt, integrated_review as review, mapping_batch as mapping
from .integrations import share_row

CONTRACT = 'edupulse-integrated-grade-release.v1'
REVIEWED_MANIFEST = 'a752c22d1fd4a6ec9d66cabaa917c9aa0ab54ebfa53ab852ba24e2afea149715'
TARGET_BATCH = '527608b0-8e7f-4678-b429-f733db07a8aa'


def require(value, message):
    if not value:
        raise ValidationError(message)


def enabled():
    if not getattr(settings,'INTEGRATED_IMPORTED_PUBLICATION_ENABLED',False):
        raise PermissionDenied('Integrated imported publication is disabled.')


def synthetic():
    if not getattr(settings,'INTEGRATED_PUBLICATION_TEST',False):
        return False
    name=connection.settings_dict['NAME']
    return ((connection.vendor=='mysql' and name=='edupulse_stage5a2_test') or
            (connection.vendor=='sqlite' and name==':memory:'))


def policy_digest(policy):
    fields=('institution_id','source_id','version','status','starts_at','ends_at','offerings','bindings','ownership','correction','withdrawal')
    facts={field:getattr(policy,field) for field in fields}
    for field in ('starts_at','ends_at'):
        if facts[field] is not None:
            facts[field]=facts[field].isoformat()
    return receipt._sha(facts)


def make_request(link, grant, action, head, reason, request_id):
    revision=link.result_revision
    enrol=revision.result.participation.enrollment
    batch=link.application
    policy=batch.policy
    return dict(contract=CONTRACT,action=action,institution_id=policy.institution_id,
        offering_id=enrol.course_offering_id,enrollment_id=enrol.pk,result_id=str(revision.result_id),
        revision_id=revision.pk,application_id=str(batch.pk),application_item_id=link.pk,
        application_item_digest=link.item_digest,observation_id=link.observation_id,
        observation_digest=link.observation.observation_digest,approval_id=link.approval_id,
        policy_id=policy.pk,policy_version=policy.version,policy_digest=policy_digest(policy),
        publication_grant_id=grant.pk,expected_event_id=head,reason=reason,confirmed=True,request_id=request_id)


def request_digest(actor_id, membership_id, request):
    return receipt._sha([actor_id,membership_id,request])


def approved_request(actor, member, values, digest):
    if synthetic():
        return digest in getattr(settings,'INTEGRATED_PUBLICATION_TEST_AUTHORIZED',())
    # Deployment of the endpoint and permission to release are independent.
    # Withdrawals require their own approved manifest and are never inferred.
    config=getattr(settings,'INTEGRATED_PUBLICATION_AUTHORIZED_MANIFESTS',{}).get(values['action'])
    if not config:
        return False
    path, expected=config
    raw=Path(path).read_bytes()
    if (len(raw)>128*1024 or mapping.digest(raw)!=expected or
            (values['action']=='release' and expected!=REVIEWED_MANIFEST)):
        return False
    doc=json.loads(raw,object_pairs_hook=receipt.contract._unique,parse_constant=receipt.contract._nonfinite)
    if doc.get('application_id')!=TARGET_BATCH:
        return False
    return any(entry['request_digest']==digest and entry['publisher_user_id']==actor.pk
        and entry['publisher_membership_id']==member.pk and mapping.canonical(entry['request'])==mapping.canonical(values)
        for group in doc['publisher_groups'] for entry in group['records'])


def links_for(offering):
    return m.IntegratedCanonicalApplicationItem.objects.filter(
        application__policy__institution_id=4,
        result_revision__result__participation__enrollment__course_offering_id=offering
    ).select_related('application__policy','application__intake__mapping_attestation__source','application__audit',
        'result_revision__result__participation__enrollment__membership__user','result_revision__definition_revision',
        'attempt_revision__attempt','observation__receipt','approval__reviewer__user')


def verified_application(link, institution):
    batch=link.application
    audit=batch.audit
    attestation=batch.intake.mapping_attestation
    active=app.current_policy(institution,attestation.source)
    require((synthetic() or str(batch.pk)==TARGET_BATCH) and batch.items.count()==12
        and active is not None and active.pk==batch.policy_id and active.version==1 and attestation.pk==1
        and attestation.version==1 and attestation.source_id==1 and batch.intake_id==1
        and audit.institution_id==4 and audit.action=='integrated_evidence.applied'
        and audit.object_type=='integrated_application' and audit.object_id==str(batch.pk)
        and str(audit.request_id)==str(batch.pk) and audit.metadata=={'source_id':1}
        and (synthetic() or audit.actor_id==9)
        and batch.created_at<batch.authorization_expires_at,'Committed application or ownership policy changed.')
    if synthetic():
        raw=settings.INTEGRATED_PUBLICATION_TEST_APPLICATION_MANIFEST
    else:
        raw=Path(settings.INTEGRATED_PUBLICATION_APPLICATION_MANIFEST).read_bytes()
    require(mapping.digest(raw)==batch.manifest_digest,'Exact application manifest required.')
    _,rows=app.parse(raw)
    require(1<=link.observation_id<=len(rows),'Observation is outside the application manifest.')
    item,approval=app.verify_row(rows[link.observation_id-1],link.observation,institution,batch.intake)
    revision=link.result_revision
    attempt=link.attempt_revision
    f=item.facts
    enrol=revision.result.participation.enrollment
    completion=(f['event_at'] if f['activity_type']=='quiz' else f.get('verified_submission',{}).get('occurred_at'))
    require(link.approval_id==approval.pk and link.item_digest==receipt._sha(
        [batch.manifest_digest,item.observation_digest,approval.pk,revision.pk])
        and revision.definition_revision_id==item.activity_binding.revision_id
        and revision.attempt_revision_id==attempt.pk and attempt.attempt.participation_id==revision.result.participation_id
        and attempt.attempt.current_revision_id==attempt.pk and attempt.attempt.definition_revision_id==revision.definition_revision_id
        and receipt.contract.positive(completion) and attempt.submission_state=='submitted'
        and attempt.submitted_at==app.instant(completion)
        and enrol.pk==item.enrolment_binding.target_id
        and revision.origin==attempt.origin=='imported' and revision.authority_state=='official'
        and revision.result_state=='graded' and revision.score_kind=='numeric' and revision.raw_score is not None
        and revision.maximum_score is not None
        and 0<=revision.raw_score<=revision.maximum_score and revision.raw_score==Decimal(f['score'])
        and revision.maximum_score==revision.definition_revision.maximum_score==Decimal(f['maximum'])
        and revision.graded_at==app.instant(f['grade_modified_at'])
        and f['publication_at'] is None and f['historical_coverage']=='unknown' and f['provider_revision'] is None,
        'Canonical result or application provenance changed.')
    source_context=f'course:{item.receipt.course_id}:context:{item.receipt.context_id}:module:{f["module_id"]}'
    for rev,kind,identity,field,external_id in (
        (attempt,'attempt',m.ExternalAttemptIdentity,'assessment_attempt',f'{f["activity_type"]}:{f["attempt_or_submission_id"]}'),
        (revision,'result',m.ExternalResultIdentity,'assessment_result',f'grade-item:{f["grade_item_id"]}:user:{f["user_id"]}'),
    ):
        src=rev.source_record
        target=getattr(rev,kind+'_id')
        require(src and src.source_id==1 and src.provenance_status=='verified'
            and src.entity_type==kind and src.source_context==source_context and src.external_id==external_id
            and src.retrieved_at==item.receipt.authority_retrieved_at
            and identity.objects.filter(record=src,target_id=target).exists()
            and m.AcademicRecordProvenance.objects.filter(institution=institution,origin='imported',
                source_record=src,**{field+'_id':target}).exists(),'Typed import provenance changed.')


@transaction.atomic
def publish(actor, offering, result_id, values):
    enabled()
    if not isinstance(actor,m.User) or not actor.is_authenticated or not actor.pk:
        raise PermissionDenied
    if not isinstance(values,dict) or values.get('confirmed') is not True or values.get('action') not in ('release','withdraw'):
        raise ValidationError('Explicit single-result confirmation required.')
    request_id=values.get('request_id')
    try:
        require(str(UUID(request_id))==request_id,'Canonical UUID request ID required.')
    except (TypeError,ValueError,AttributeError):
        raise ValidationError('Canonical UUID request ID required.') from None
    reason=local._bounded(values.get('reason'),'publication reason',500)
    head_reference=values.get('expected_event_id')
    require(head_reference is None or (type(head_reference) is int and head_reference>0),
            'Expected publication head must be null or a positive event ID.')
    # Global order shared with canonical application and teacher decisions.
    review._decision_lock()
    link=links_for(offering).filter(result_revision__result_id=result_id,
        result_revision_id=values.get('revision_id')).first()
    if link is None:
        raise PermissionDenied('Result is outside the assigned offering.')
    enrol,member,grant=local._scope(actor,4,offering,link.result_revision.result.participation.enrollment_id)
    if values.get('enrollment_id')!=enrol.pk:
        raise PermissionDenied('Exact authorized student enrollment required.')
    require(mapping.canonical(values)==mapping.canonical(make_request(
        link,grant,values['action'],values.get('expected_event_id'),reason,request_id)),
        'Exact canonical publication payload required.')
    digest=request_digest(actor.pk,member.pk,values)
    if not approved_request(actor,member,values,digest):
        raise PermissionDenied('Exact release or withdrawal authorization required.')
    result=link.result_revision.result
    require(share_row(m.AssessmentResult,result.pk),'Canonical result is unavailable.')
    result.refresh_from_db(fields=['current_revision_id'])
    verified_application(link,member.institution)
    prior=m.GradePublicationEvent.objects.filter(request_id=request_id).first()
    if prior:
        match=m.IntegratedGradePublicationLink.objects.filter(event=prior,application_item=link,request_digest=digest).exists()
        audits=m.AuditEvent.objects.filter(institution=member.institution,actor=actor,action='imported_grade.'+prior.action,
            object_type='gradepublicationevent',object_id=str(prior.pk),request_id=request_id)
        require(match and audits.count()==1,'Request ID was already used with different facts.')
        return prior,False
    head=m.GradePublicationEvent.objects.filter(result=result).order_by('-sequence').first()
    action=values['action']
    require(values['expected_event_id']==(head.pk if head else None),'Publication head changed.')
    if action=='withdraw':
        require(head is not None and head.action=='release' and head.revision_id==link.result_revision_id
            and m.IntegratedGradePublicationLink.objects.filter(event=head,application_item=link).exists(),
            'Withdrawal requires the exact effective imported release.')
    else:
        require(result.current_revision_id==link.result_revision_id and
            not m.AssessmentResultRevision.objects.filter(previous_id=link.result_revision_id).exists(),
            'Only the current applied revision may be released.')
        require(head is None or head.revision_id==link.result_revision_id and head.action=='withdraw',
            'Replacement requires a separately verified and applied source successor.')
    local._check_grant(grant)
    event=m.GradePublicationEvent.objects.create(result=result,revision=link.result_revision,previous=head,
        sequence=head.sequence+1 if head else 1,publisher=member,grant=grant,authority_reference=grant.decision_reference,
        action=action,reason=reason,request_id=request_id)
    m.IntegratedGradePublicationLink.objects.create(event=event,application_item=link,request_digest=digest)
    m.AuditEvent.objects.create(institution=member.institution,actor=actor,action='imported_grade.'+action,
        object_type='gradepublicationevent',object_id=str(event.pk),request_id=request_id,
        metadata={'course_offering_id':offering,'revision_id':event.revision_id})
    return event,True


def teacher_queue(actor, offering):
    enabled()
    if not isinstance(actor,m.User) or not actor.is_authenticated:
        raise PermissionDenied
    member=m.InstitutionMembership.objects.filter(institution_id=4,institution__code=mapping.CODE,institution__status='active',
        user=actor,user__is_active=True,status='active',institutional_role='teacher').first()
    if member is None or not m.TeacherAssignment.objects.filter(membership=member,course_offering_id=offering,
            course_offering__status='open',course_offering__academic_term__institution_id=4,
            course_offering__academic_term__status='open',status='active').exists():
        raise PermissionDenied
    grant=m.AcademicPublicationGrant.objects.filter(membership=member,offering_id=offering).first()
    can_publish=bool(grant and grant.revoked_at is None and grant.starts_at<=timezone.now()<grant.expires_at)
    approved={}
    config=getattr(settings,'INTEGRATED_PUBLICATION_AUTHORIZED_MANIFESTS',{}).get('release')
    if can_publish and synthetic():
        approved={value['result_id']:value for value in getattr(settings,'INTEGRATED_PUBLICATION_TEST_REQUESTS',())
                  if value['publication_grant_id']==grant.pk and approved_request(
                      actor,member,value,request_digest(actor.pk,member.pk,value))}
    elif can_publish and config:
        path,expected=config
        raw=Path(path).read_bytes()
        if len(raw)<=128*1024 and mapping.digest(raw)==expected==REVIEWED_MANIFEST:
            approved={entry['request']['result_id']:entry['request'] for group in json.loads(raw)['publisher_groups']
                      for entry in group['records'] if entry['publisher_membership_id']==member.pk}
    rows=[]
    for link in links_for(offering).order_by('observation_id'):
        rev=link.result_revision
        result=rev.result
        enrol=result.participation.enrollment
        if result.current_revision_id!=rev.pk:
            continue
        head=m.GradePublicationEvent.objects.filter(result=result).order_by('-sequence').first()
        facts=link.observation.facts
        native_grade_time=(facts.get('verified_assignment_grade') or {}).get('modified_at')
        request=approved.get(str(result.pk))
        if request and (head or request['publication_grant_id']!=grant.pk):
            request=None
        rows.append(dict(result_id=str(result.pk),revision_id=rev.pk,learner=enrol.membership.user.get_username(),
            assessment=rev.definition_revision.title,score=facts['score'],maximum=facts['maximum'],kind=facts['activity_type'],
            moodle_reference=facts['attempt_or_submission_id'],grade_item=facts['grade_item_id'],grade_row=facts['grade_row_id'],
            moodle_grade_modified_at=app.instant(facts['grade_modified_at']) if facts.get('grade_modified_at') else None,
            moodle_grading_at=app.instant(native_grade_time) if native_grade_time else None,
            moodle_first_publication_at=app.instant(facts['publication_at']) if facts.get('publication_at') else None,
            historical_coverage=facts.get('historical_coverage'),
            provider_revision=facts.get('provider_revision'),
            approval_id=link.approval_id,approved_by=link.approval.reviewer.user.get_username(),
            approved_at=link.approval.created_at,application_id=str(link.application_id),
            applied_at=link.application.created_at,state=head.action if head else 'unpublished',
            publication_at=head.created_at if head else None,release_request=request))
    return rows
