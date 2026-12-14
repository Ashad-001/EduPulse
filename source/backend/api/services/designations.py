"""Guarded administrative receipt/completeness ledger. Never verifies appointments."""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from ..models import (AcademicAuthorityDesignation, DesignationEvidence,
                      DesignationRecordEvent, InstitutionMembership, AuditEvent)
from .integrations import _operator


def _recipient(scope,membership):
    if not isinstance(membership,InstitutionMembership) or membership.pk is None: raise ValidationError("Existing membership required.")
    current=InstitutionMembership.objects.select_for_update().filter(pk=membership.pk,institution=scope,status="active",institutional_role__in=["institution_admin","teacher"]).first()
    if current is None or not get_user_model().objects.select_for_update().filter(pk=current.user_id,is_active=True).exists(): raise ValidationError("An eligible current active recipient is required.")
    return current


def _record(scope,designation,*,require_recipient=True):
    if not isinstance(designation,AcademicAuthorityDesignation): raise ValidationError("Existing designation required.")
    current=AcademicAuthorityDesignation.objects.select_for_update().filter(pk=designation.pk,institution=scope).first()
    if current is None or current.status in ("withdrawn","rejected_incomplete"): raise ValidationError("An open designation in this institution is required.")
    if require_recipient: _recipient(scope,current.membership)
    return current


def _event(actor,record,kind,reason,*,evidence=None,outcome="",status):
    event=DesignationRecordEvent.objects.create(designation=record,evidence=evidence,kind=kind,reason=reason,outcome=outcome,status_after=status,actor=actor)
    AcademicAuthorityDesignation.objects.filter(pk=record.pk).update(status=status,updated_at=timezone.now())
    record.status=status
    AuditEvent.objects.create(institution_id=record.institution_id,actor=actor,action="designation."+kind,object_type="authority_designation",object_id=str(record.pk),metadata={})
    return event


@transaction.atomic
def record_designation(*,actor,institution,membership,claim_reference,claimed_effective_from=None,claimed_expires_at=None):
    actor,scope=_operator(actor,institution)
    member=_recipient(scope,membership)
    if member.user_id==actor.pk: raise PermissionDenied("Recipients cannot record their own designation.")
    record=AcademicAuthorityDesignation.objects.create(institution=scope,membership=member,claim_reference=claim_reference,claimed_effective_from=claimed_effective_from,claimed_expires_at=claimed_expires_at,recorded_by=actor)
    _event(actor,record,"recorded","claim_recorded",status="pending")
    return record


@transaction.atomic
def receive_evidence(*,actor,institution,designation,evidence_type,reference,content_hash=""):
    actor,scope=_operator(actor,institution); record=_record(scope,designation)
    if record.membership.user_id==actor.pk: raise PermissionDenied("Recipients cannot record their own evidence.")
    evidence=DesignationEvidence.objects.create(designation=record,evidence_type=evidence_type,reference=reference,content_hash=content_hash,recorded_by=actor)
    _event(actor,record,"evidence_received","receipt_recorded",evidence=evidence,status="evidence_received")
    return evidence


@transaction.atomic
def review_completeness(*,actor,institution,designation,evidence,outcome,reason):
    actor,scope=_operator(actor,institution); record=_record(scope,designation)
    if not isinstance(evidence,DesignationEvidence): raise ValidationError("Existing evidence required.")
    evidence=DesignationEvidence.objects.select_for_update().filter(pk=evidence.pk,designation=record).first()
    if evidence is None: raise ValidationError("Evidence must belong to this designation.")
    if actor.pk in (record.membership.user_id,record.recorded_by_id,evidence.recorded_by_id): raise PermissionDenied("Independent administrative review is required.")
    # This event never establishes appointing authority or a verified appointment.
    latest={}
    for review in record.events.filter(kind="completeness_reviewed").order_by("pk"):
        latest[review.evidence_id]=review.outcome
    latest[evidence.pk]=outcome
    all_complete=all(latest.get(pk)=="complete" for pk in record.evidence.values_list("pk",flat=True))
    return _event(actor,record,"completeness_reviewed",reason,evidence=evidence,outcome=outcome,status="reviewed_pending_governance" if all_complete else "evidence_received")


@transaction.atomic
def close_designation(*,actor,institution,designation,disposition):
    actor,scope=_operator(actor,institution)
    # Administrative cleanup must remain possible after recipient departure.
    record=_record(scope,designation,require_recipient=False)
    if disposition not in ("withdrawn","rejected_incomplete"): raise ValidationError("Only administrative withdrawal or incompleteness rejection is supported.")
    return _event(actor,record,disposition,"administrative_withdrawal" if disposition=="withdrawn" else "administrative_incomplete",status=disposition)
