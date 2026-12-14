"""Administrative appointment claims only; no mandate or capability relationship."""
import uuid
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone
from .ingestion_models import ImmutableHistory


class AcademicAuthorityDesignation(models.Model):
    class Status(models.TextChoices):
        PENDING="pending","Pending designation"
        RECEIVED="evidence_received","Evidence received"
        REVIEWED="reviewed_pending_governance","Completeness reviewed; governance pending"
        WITHDRAWN="withdrawn","Administratively withdrawn"
        REJECTED="rejected_incomplete","Rejected for administrative incompleteness"

    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    institution=models.ForeignKey("api.Institution",on_delete=models.PROTECT)
    membership=models.ForeignKey("api.InstitutionMembership",on_delete=models.PROTECT)
    claim_kind=models.CharField(max_length=24,default="initial_delegate",choices=[("initial_delegate","Claimed initial delegate")])
    claim_reference=models.UUIDField()
    claimed_effective_from=models.DateTimeField(null=True,blank=True)
    claimed_expires_at=models.DateTimeField(null=True,blank=True)
    recorded_by=models.ForeignKey("api.User",on_delete=models.PROTECT)
    status=models.CharField(max_length=32,choices=Status.choices,default=Status.PENDING)
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)

    class Meta:
        constraints=[
            models.CheckConstraint(check=models.Q(status__in=["pending","evidence_received","reviewed_pending_governance","withdrawn","rejected_incomplete"]),name="designation_record_status"),
            models.CheckConstraint(check=models.Q(claim_kind="initial_delegate"),name="designation_claim_kind"),
            models.CheckConstraint(check=models.Q(claimed_effective_from__isnull=True)|models.Q(claimed_expires_at__isnull=True)|models.Q(claimed_expires_at__gt=models.F("claimed_effective_from")),name="designation_claim_dates"),
        ]

    def clean(self):
        if self.membership_id:
            member=self.membership
            if member.institution_id!=self.institution_id or member.status!="active" or not member.user.is_active or member.institutional_role not in ("institution_admin","teacher"):
                raise ValidationError("An eligible active same-institution membership is required.")
            if member.user_id==self.recorded_by_id: raise ValidationError("Recipients cannot record their own designation.")
        for value in (self.claimed_effective_from,self.claimed_expires_at):
            if value is not None and timezone.is_naive(value): raise ValidationError("Claimed instants must include a timezone.")
        previous=type(self).objects.filter(pk=self.pk).first() if self.pk else None
        if previous:
            identity=("institution_id","membership_id","claim_kind","claim_reference","claimed_effective_from","claimed_expires_at","recorded_by_id")
            if any(getattr(previous,key)!=getattr(self,key) for key in identity): raise ValidationError("Designation identity and claim are immutable; record a new claim.")
            if self.status!=previous.status: raise ValidationError("Use the transactional record-event service to change administrative status.")
        elif self.status!="pending": raise ValidationError("New designation records must be pending.")

    def save(self,*args,**kwargs):
        self.full_clean()
        return super().save(*args,**kwargs)


class InsertOnlyDesignationHistory(ImmutableHistory):
    class Meta:
        abstract=True

    def save(self,*args,**kwargs):
        if kwargs.get("force_update") or kwargs.get("update_fields") is not None: raise ValidationError("Designation history is insert-only.")
        kwargs["force_insert"]=True
        return super().save(*args,**kwargs)


class DesignationEvidence(InsertOnlyDesignationHistory):
    class Type(models.TextChoices):
        CLAIM="appointment_claim","Appointment claim reference"
        IDENTITY="identity_reference","Identity evidence reference"
        SUPPORT="supporting_reference","Supporting evidence reference"

    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    designation=models.ForeignKey(AcademicAuthorityDesignation,on_delete=models.PROTECT,related_name="evidence")
    evidence_type=models.CharField(max_length=24,choices=Type.choices)
    reference=models.UUIDField()
    content_hash=models.CharField(max_length=64,blank=True,validators=[RegexValidator(r"\A[0-9a-f]{64}\Z","Use a lowercase SHA-256 digest.")])
    received_at=models.DateTimeField(default=timezone.now,editable=False)
    recorded_by=models.ForeignKey("api.User",on_delete=models.PROTECT)

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["designation","reference"],name="designation_evidence_reference"),
            models.CheckConstraint(check=models.Q(evidence_type__in=["appointment_claim","identity_reference","supporting_reference"]),name="designation_evidence_type"),
        ]

    def clean(self):
        if self.received_at is not None and timezone.is_naive(self.received_at): raise ValidationError("Receipt time must include a timezone.")
        if self.designation_id and AcademicAuthorityDesignation.objects.filter(pk=self.designation_id,status__in=["withdrawn","rejected_incomplete"]).exists(): raise ValidationError("Closed records cannot receive evidence.")


class DesignationRecordEvent(InsertOnlyDesignationHistory):
    class Kind(models.TextChoices):
        RECORDED="recorded","Claim recorded"
        RECEIVED="evidence_received","Evidence received"
        REVIEWED="completeness_reviewed","Evidence completeness reviewed"
        WITHDRAWN="withdrawn","Administratively withdrawn"
        REJECTED="rejected_incomplete","Rejected for incompleteness"

    designation=models.ForeignKey(AcademicAuthorityDesignation,on_delete=models.PROTECT,related_name="events")
    evidence=models.ForeignKey(DesignationEvidence,on_delete=models.PROTECT,null=True,blank=True,related_name="events")
    kind=models.CharField(max_length=24,choices=Kind.choices)
    outcome=models.CharField(max_length=16,blank=True,choices=[("complete","Administratively complete"),("incomplete","Incomplete"),("unassessable","Unassessable")])
    reason=models.CharField(max_length=32,choices=[(v,v) for v in ["claim_recorded","receipt_recorded","format_checked","fields_missing","reference_unavailable","administrative_withdrawal","administrative_incomplete"]])
    status_after=models.CharField(max_length=32,choices=AcademicAuthorityDesignation.Status.choices)
    actor=models.ForeignKey("api.User",on_delete=models.PROTECT)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[
            models.CheckConstraint(check=models.Q(kind__in=["recorded","evidence_received","completeness_reviewed","withdrawn","rejected_incomplete"]),name="designation_event_kind"),
            models.CheckConstraint(check=models.Q(status_after__in=["pending","evidence_received","reviewed_pending_governance","withdrawn","rejected_incomplete"]),name="designation_event_status"),
            models.CheckConstraint(check=(models.Q(kind="completeness_reviewed",evidence__isnull=False,outcome__in=["complete","incomplete","unassessable"])|models.Q(kind="evidence_received",evidence__isnull=False,outcome="")|models.Q(kind__in=["recorded","withdrawn","rejected_incomplete"],evidence__isnull=True,outcome="")),name="designation_event_shape"),
        ]

    def clean(self):
        if self.designation_id and AcademicAuthorityDesignation.objects.filter(pk=self.designation_id,status__in=["withdrawn","rejected_incomplete"]).exists(): raise ValidationError("Closed records cannot receive events.")
        if self.evidence_id and self.evidence.designation_id!=self.designation_id: raise ValidationError("Evidence belongs to a different designation.")
        reasons={"recorded":"claim_recorded","evidence_received":"receipt_recorded","withdrawn":"administrative_withdrawal","rejected_incomplete":"administrative_incomplete"}
        expected_status={"recorded":"pending","evidence_received":"evidence_received","withdrawn":"withdrawn","rejected_incomplete":"rejected_incomplete"}
        if self.kind in expected_status and self.status_after!=expected_status[self.kind]: raise ValidationError("Event and administrative state disagree.")
        if self.kind=="completeness_reviewed":
            reasons_by_outcome={"complete":"format_checked","incomplete":"fields_missing","unassessable":"reference_unavailable"}
            if self.reason!=reasons_by_outcome.get(self.outcome) or self.outcome not in reasons_by_outcome: raise ValidationError("Unsupported administrative completeness outcome/reason.")
            if self.status_after not in ("evidence_received","reviewed_pending_governance") or (self.outcome!="complete" and self.status_after!="evidence_received"): raise ValidationError("Review and administrative state disagree.")
            if self.actor_id in (self.designation.membership.user_id,self.designation.recorded_by_id,self.evidence.recorded_by_id): raise ValidationError("Independent administrative completeness review is required.")
        elif self.reason!=reasons.get(self.kind): raise ValidationError("Unsupported administrative event reason.")
