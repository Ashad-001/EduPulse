"""Non-operational student evidence primitives. No authorized write/read workflow."""
import uuid
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from .assessment_metadata import _decimal, _text, SCORE_KINDS
from .ingestion_models import ImmutableHistory
from .models import ExternalIdentityBase


class DraftEvidenceIdentity(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    institution=models.ForeignKey("api.Institution",on_delete=models.PROTECT)
    stage=models.CharField(max_length=8,default="draft",choices=[("draft","Non-operational draft")])
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)

    class Meta:
        abstract=True

    @property
    def ownership(self): return "unconfigured"  # Participation has no independent policy; attempts/results override.

    def save(self,*args,**kwargs):
        if not self._state.adding or kwargs.get("force_update") or kwargs.get("update_fields") is not None: raise ValidationError("Evidence identities are immutable; no operational mutation workflow exists.")
        kwargs["force_insert"]=True
        self.full_clean()
        return super().save(*args,**kwargs)


class AssessmentParticipation(DraftEvidenceIdentity):
    enrollment=models.ForeignKey("api.Enrollment",on_delete=models.PROTECT)
    definition=models.ForeignKey("api.AssessmentDefinition",on_delete=models.PROTECT)

    class Meta:
        constraints=[models.UniqueConstraint(fields=["enrollment","definition"],name="participation_enrollment_def"),models.CheckConstraint(check=models.Q(stage="draft"),name="participation_draft_only")]

    def clean(self):
        if self.enrollment_id and self.definition_id:
            from .models import Enrollment, Institution
            enrollment=Enrollment.objects.select_related("membership__user","course_offering__academic_term").get(pk=self.enrollment_id); member=enrollment.membership
            if member.institution_id!=self.institution_id or self.definition.institution_id!=self.institution_id or enrollment.course_offering_id!=self.definition.course_offering_id: raise ValidationError("Participation enrollment, student, definition and institution must agree.")
            if enrollment.course_offering.academic_term.institution_id!=self.institution_id: raise ValidationError("Enrollment offering belongs to another institution.")
            if member.institutional_role!="student" or member.status!="active" or not member.user.is_active or enrollment.status!="active" or not Institution.objects.filter(pk=self.institution_id,status="active").exists(): raise ValidationError("New participation requires an existing active student enrollment and institution.")


class AssessmentAttempt(DraftEvidenceIdentity):
    participation=models.ForeignKey(AssessmentParticipation,on_delete=models.PROTECT,related_name="attempts")
    definition_revision=models.ForeignKey("api.AssessmentDefinitionRevision",on_delete=models.PROTECT)
    attempt_sequence=models.PositiveIntegerField(null=True,blank=True)
    current_revision=models.OneToOneField("api.AssessmentAttemptRevision",null=True,blank=True,on_delete=models.PROTECT,related_name="+")

    class Meta:
        constraints=[models.CheckConstraint(check=models.Q(stage="draft"),name="attempt_draft_only"),models.CheckConstraint(check=models.Q(attempt_sequence__isnull=True)|models.Q(attempt_sequence__gte=1),name="attempt_sequence_positive"),models.UniqueConstraint(fields=["participation","attempt_sequence"],name="attempt_supplied_sequence")]

    @property
    def ownership(self):
        from .services.ownership import ownership_state
        return ownership_state(self.institution_id,"assessment_attempts")  # Display only; no operational authorization.

    @property
    def origin(self):
        return self.provenance.origin if hasattr(self,"provenance") else "unknown"

    def clean(self):
        self.participation.clean()  # New identities only; historical snapshots are retained.
        if self.participation_id and self.definition_revision_id:
            if self.participation.institution_id!=self.institution_id or self.definition_revision.definition_id!=self.participation.definition_id: raise ValidationError("Attempt scope and exact definition revision must agree.")
        if self.current_revision_id and self.current_revision.attempt_id!=self.pk: raise ValidationError("Attempt head belongs to another attempt.")


class EvidenceSnapshot(ImmutableHistory):
    sequence=models.PositiveIntegerField()
    origin=models.CharField(max_length=8,default="unknown",choices=[("unknown","Unknown"),("local","Explicit local observation"),("imported","Observed import")])
    source_record=models.ForeignKey("api.ExternalSourceRecord",null=True,blank=True,on_delete=models.PROTECT,related_name="%(class)s_observations")
    source_revision=models.CharField(max_length=128,blank=True)
    author=models.ForeignKey("api.User",null=True,blank=True,on_delete=models.PROTECT,related_name="%(class)s_authored")
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract=True

    def save(self,*args,**kwargs):
        if kwargs.get("force_update") or kwargs.get("update_fields") is not None: raise ValidationError("Evidence history is insert-only.")
        kwargs["force_insert"]=True
        return super().save(*args,**kwargs)

    def validate_observation(self,target,mapping_model,previous):
        if previous is not None and (previous.sequence+1!=self.sequence or getattr(previous,self.PARENT+"_id")!=target.pk): raise ValidationError("Revision must follow its own immediate predecessor.")
        if self.source_revision: _text(self.source_revision,128)
        if self.origin=="imported":
            if not self.source_record_id: raise ValidationError("Imported observation requires observed matching typed source evidence.")
            source=self.source_record
            if source.source.institution_id!=target.institution_id or source.provenance_status=="unresolved" or not mapping_model.objects.filter(record=source,target=target).exists(): raise ValidationError("Imported observation requires observed same-institution mapped evidence.")
        elif self.source_record_id or self.source_revision: raise ValidationError("Source revision references require explicitly imported observed provenance.")
        if self.origin=="local" and not self.author_id: raise ValidationError("Explicit local observation needs attributable authorship; authorship alone never implies local origin.")


class AssessmentAttemptRevision(EvidenceSnapshot):
    PARENT="attempt"
    attempt=models.ForeignKey(AssessmentAttempt,on_delete=models.PROTECT,related_name="revisions")
    previous=models.OneToOneField("self",null=True,blank=True,on_delete=models.PROTECT,related_name="successor")
    submission_state=models.CharField(max_length=16,default="unknown",choices=[(v,v) for v in ["unknown","not_submitted","submitted"]])
    participation_state=models.CharField(max_length=12,default="unknown",choices=[(v,v) for v in ["unknown","expected","excused","exempt"]])
    submitted_at=models.DateTimeField(null=True,blank=True)
    late_state=models.CharField(max_length=12,default="unknown",choices=[(v,v) for v in ["unknown","on_time","late"]])
    due_context=models.CharField(max_length=12,default="unknown",choices=[("unknown","Unknown applicability"),("definition","Explicit pinned-definition applicability")])

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["attempt","sequence"],name="attempt_revision_sequence"),
            models.CheckConstraint(check=models.Q(sequence=1,previous__isnull=True)|models.Q(sequence__gt=1,previous__isnull=False),name="attempt_revision_lineage"),
            models.CheckConstraint(check=models.Q(submission_state__in=["unknown","not_submitted","submitted"]),name="attempt_submission_state"),
            models.CheckConstraint(check=models.Q(participation_state__in=["unknown","expected","excused","exempt"]),name="attempt_participation_state"),
            models.CheckConstraint(check=models.Q(late_state="unknown")|models.Q(late_state__in=["on_time","late"],submission_state="submitted",due_context="definition"),name="attempt_late_context"),
            models.CheckConstraint(check=models.Q(submitted_at__isnull=True)|models.Q(submission_state="submitted"),name="attempt_submission_time"),
            models.CheckConstraint(check=models.Q(due_context__in=["unknown","definition"]),name="attempt_due_context"),
            models.CheckConstraint(check=models.Q(origin="imported",source_record__isnull=False)|models.Q(origin__in=["unknown","local"],source_record__isnull=True,source_revision=""),name="attempt_origin_source"),
        ]

    def clean(self):
        self.validate_observation(self.attempt,ExternalAttemptIdentity,self.previous)
        if self.submitted_at is not None and timezone.is_naive(self.submitted_at): raise ValidationError("Submission timestamp must include its timezone.")
        if self.due_context=="definition" and self.attempt.definition_revision.due_precision=="unknown": raise ValidationError("Unknown deadlines cannot establish due context.")


class AssessmentResult(DraftEvidenceIdentity):
    participation=models.OneToOneField(AssessmentParticipation,on_delete=models.PROTECT,related_name="result")
    current_revision=models.OneToOneField("api.AssessmentResultRevision",null=True,blank=True,on_delete=models.PROTECT,related_name="+")

    class Meta:
        constraints=[models.CheckConstraint(check=models.Q(stage="draft"),name="result_draft_only")]

    @property
    def ownership(self):
        from .services.ownership import ownership_state
        return ownership_state(self.institution_id,"assessment_results")  # Independent from definition/attempt ownership.

    @property
    def origin(self): return self.provenance.origin if hasattr(self,"provenance") else "unknown"

    def clean(self):
        self.participation.clean()
        if self.participation_id and self.participation.institution_id!=self.institution_id: raise ValidationError("Result belongs to a different institution.")
        if self.current_revision_id and self.current_revision.result_id!=self.pk: raise ValidationError("Result head belongs to another result.")


class AssessmentResultRevision(EvidenceSnapshot):
    PARENT="result"
    result=models.ForeignKey(AssessmentResult,on_delete=models.PROTECT,related_name="revisions")
    previous=models.OneToOneField("self",null=True,blank=True,on_delete=models.PROTECT,related_name="successor")
    definition_revision=models.ForeignKey("api.AssessmentDefinitionRevision",on_delete=models.PROTECT)
    attempt_revision=models.ForeignKey(AssessmentAttemptRevision,null=True,blank=True,on_delete=models.PROTECT)
    result_state=models.CharField(max_length=12,default="unknown",choices=[(v,v) for v in ["unknown","not_graded","provisional","graded","excused","exempt"]])
    score_kind=models.CharField(max_length=12,default="unknown",choices=[(v,v) for v in SCORE_KINDS])
    raw_score=models.DecimalField(max_digits=24,decimal_places=8,null=True,blank=True)
    maximum_score=models.DecimalField(max_digits=24,decimal_places=8,null=True,blank=True)
    raw_label=models.CharField(max_length=128,null=True,blank=True)
    graded_at=models.DateTimeField(null=True,blank=True)
    authority_state=models.CharField(max_length=12,default="unknown",choices=[(v,v) for v in ["unknown","provisional","official"]])
    publication=models.CharField(max_length=12,default="unknown",choices=[(v,v) for v in ["unknown","unpublished","published"]])

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["result","sequence"],name="result_revision_sequence"),
            models.CheckConstraint(check=models.Q(sequence=1,previous__isnull=True)|models.Q(sequence__gt=1,previous__isnull=False),name="result_revision_lineage"),
            models.CheckConstraint(check=models.Q(result_state__in=["unknown","not_graded","provisional","graded","excused","exempt"]),name="result_state_valid"),
            models.CheckConstraint(check=models.Q(score_kind__in=SCORE_KINDS),name="result_scale_kind"),
            models.CheckConstraint(check=models.Q(raw_score__isnull=True)|models.Q(score_kind="numeric",result_state__in=["provisional","graded"],raw_label__isnull=True),name="result_numeric_context"),
            models.CheckConstraint(check=models.Q(maximum_score__isnull=True)|models.Q(score_kind="numeric",maximum_score__gt=0),name="result_maximum_positive"),
            models.CheckConstraint(check=models.Q(raw_label__isnull=True)|models.Q(score_kind__in=["letter","pass_fail","rubric","other"],result_state__in=["provisional","graded"],raw_score__isnull=True),name="result_label_context"),
            models.CheckConstraint(check=models.Q(authority_state__in=["unknown","provisional","official"]),name="result_authority_metadata"),
            models.CheckConstraint(check=models.Q(publication__in=["unknown","unpublished","published"]),name="result_publication_metadata"),
            models.CheckConstraint(check=models.Q(origin="imported",source_record__isnull=False)|models.Q(origin__in=["unknown","local"],source_record__isnull=True,source_revision=""),name="result_origin_source"),
        ]

    @property
    def student_visible(self): return False  # Metadata is not a release mechanism.

    @property
    def score_quality(self):
        if self.raw_score is None: return "unavailable"
        if self.raw_score<0: return "negative_score"
        if self.maximum_score is None: return "maximum_unknown"
        if self.raw_score>self.maximum_score: return "above_maximum"
        return "numeric_valid"  # Descriptive range check, never institutional validation.

    def clean_fields(self,exclude=None):
        for key in ("raw_score","maximum_score"): setattr(self,key,_decimal(getattr(self,key)))
        if self.raw_label is not None: _text(self.raw_label,128)
        super().clean_fields(exclude=exclude)

    def clean(self):
        self.validate_observation(self.result,ExternalResultIdentity,self.previous)
        if self.definition_revision_id and self.definition_revision.definition_id!=self.result.participation.definition_id: raise ValidationError("Result must pin a revision of its exact assessment definition.")
        if self.attempt_revision_id:
            attempt=self.attempt_revision.attempt
            if attempt.participation_id!=self.result.participation_id or attempt.definition_revision_id!=self.definition_revision_id: raise ValidationError("Explicit attempt revision and result participation/definition must agree.")
        if self.graded_at is not None and (timezone.is_naive(self.graded_at) or self.result_state not in ("graded","provisional")): raise ValidationError("Grading time needs an aware instant and an established grading state.")


class ExternalAttemptIdentity(ExternalIdentityBase):
    ENTITY_TYPE="attempt"
    target=models.ForeignKey(AssessmentAttempt,on_delete=models.PROTECT,related_name="external_identities")


class ExternalResultIdentity(ExternalIdentityBase):
    ENTITY_TYPE="result"
    target=models.ForeignKey(AssessmentResult,on_delete=models.PROTECT,related_name="external_identities")
