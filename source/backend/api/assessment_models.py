"""Non-operational assessment activity definitions; never student results."""
import uuid
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from .assessment_metadata import CATEGORIES, SCORE_KINDS, content_hash, metadata, snapshot
from .ingestion_models import ImmutableHistory


class AssessmentDefinition(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    institution=models.ForeignKey("api.Institution",on_delete=models.PROTECT,related_name="assessment_definitions")
    course_offering=models.ForeignKey("api.CourseOffering",on_delete=models.PROTECT,related_name="assessment_definitions")
    stage=models.CharField(max_length=8,default="draft",choices=[("draft","Non-operational draft")])
    current_revision=models.OneToOneField("api.AssessmentDefinitionRevision",null=True,blank=True,on_delete=models.PROTECT,related_name="+")
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)

    class Meta:
        constraints=[models.CheckConstraint(check=models.Q(stage="draft"),name="assessment_draft_only")]

    @property
    def origin(self):
        return "unknown"  # No source observation or origin assertion exists in this core.

    @property
    def ownership(self):
        from .services.ownership import ownership_state
        return ownership_state(self.institution_id,"assessment_definitions")  # Display only; write gates use locked reads.

    def clean(self):
        if self.course_offering_id and self.course_offering.academic_term.institution_id!=self.institution_id:
            raise ValidationError("Assessment and offering must belong to the same institution.")
        previous=type(self).objects.filter(pk=self.pk).values("institution_id","course_offering_id","current_revision_id").first() if self.pk else None
        if previous and any(previous[key]!=getattr(self,key) for key in previous): raise ValidationError("Scope is immutable; the revision service alone advances the current pointer.")
        if self.current_revision_id and self.current_revision.definition_id!=self.pk: raise ValidationError("Current revision belongs to another definition.")

    def save(self,*args,**kwargs):
        if not self._state.adding or kwargs.get("force_update") or kwargs.get("update_fields") is not None:
            raise ValidationError("Stable draft identities cannot be edited; use the transactional revision service.")
        kwargs["force_insert"]=True
        self.full_clean()
        return super().save(*args,**kwargs)


class AssessmentDefinitionRevision(ImmutableHistory):
    definition=models.ForeignKey(AssessmentDefinition,on_delete=models.PROTECT,related_name="revisions")
    sequence=models.PositiveIntegerField()
    previous=models.OneToOneField("self",null=True,blank=True,on_delete=models.PROTECT,related_name="successor")
    author=models.ForeignKey("api.User",on_delete=models.PROTECT,related_name="assessment_definition_revisions")
    title=models.CharField(max_length=200)
    category=models.CharField(max_length=16,choices=[(value,value) for value in CATEGORIES],default="unknown")
    score_kind=models.CharField(max_length=12,choices=[(value,value) for value in SCORE_KINDS],default="unknown")
    maximum_score=models.DecimalField(max_digits=24,decimal_places=8,null=True,blank=True)
    weight=models.DecimalField(max_digits=24,decimal_places=8,null=True,blank=True)
    weight_unit=models.CharField(max_length=12,null=True,blank=True,choices=[("percentage","Percentage"),("fraction","Fraction"),("relative","Relative")])
    weight_scope=models.CharField(max_length=128,null=True,blank=True)
    due_precision=models.CharField(max_length=12,default="unknown",choices=[("unknown","Unknown"),("date_only","Date only"),("instant","Aware instant")])
    due_date=models.DateField(null=True,blank=True)
    due_at=models.DateTimeField(null=True,blank=True)
    due_timezone=models.CharField(max_length=64,null=True,blank=True)
    publication=models.CharField(max_length=12,default="unknown",choices=[("unknown","Unknown"),("unpublished","Unpublished"),("published","Published")])
    availability=models.CharField(max_length=12,default="unknown",choices=[("unknown","Unknown"),("available","Available"),("unavailable","Unavailable")])
    content_hash=models.CharField(max_length=64,editable=False)
    created_at=models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["definition","sequence"],name="assessment_revision_sequence"),
            models.CheckConstraint(check=models.Q(sequence=1,previous__isnull=True) | models.Q(sequence__gt=1,previous__isnull=False),name="assessment_revision_lineage"),
            models.CheckConstraint(check=models.Q(category__in=CATEGORIES),name="assessment_category"),
            models.CheckConstraint(check=models.Q(score_kind__in=SCORE_KINDS),name="assessment_score_kind"),
            models.CheckConstraint(check=models.Q(maximum_score__isnull=True) | models.Q(score_kind="numeric",maximum_score__gt=0),name="assessment_maximum"),
            models.CheckConstraint(check=(models.Q(weight__isnull=True,weight_unit__isnull=True,weight_scope__isnull=True) |
                (models.Q(weight__gte=0,weight__isnull=False,weight_unit__isnull=False,weight_scope__isnull=False) & ~models.Q(weight_scope="") &
                 (models.Q(weight_unit="percentage",weight__lte=100)|models.Q(weight_unit="fraction",weight__lte=1)|models.Q(weight_unit="relative")))),name="assessment_weight_metadata"),
            models.CheckConstraint(check=(models.Q(due_precision="unknown",due_date__isnull=True,due_at__isnull=True,due_timezone__isnull=True) |
                (models.Q(due_precision="date_only",due_date__isnull=False,due_at__isnull=True) & (models.Q(due_timezone__isnull=True)|~models.Q(due_timezone=""))) |
                (models.Q(due_precision="instant",due_date__isnull=True,due_at__isnull=False,due_timezone__isnull=False) & ~models.Q(due_timezone=""))),name="assessment_deadline_metadata"),
            models.CheckConstraint(check=models.Q(publication__in=["unknown","unpublished","published"]),name="assessment_publication"),
            models.CheckConstraint(check=models.Q(availability__in=["unknown","available","unavailable"]),name="assessment_availability"),
        ]

    def clean_fields(self,exclude=None):
        values=metadata(snapshot(self))
        for key,value in values.items(): setattr(self,key,value)
        self.content_hash=content_hash(values)
        super().clean_fields(exclude=exclude)

    def clean(self):
        if self.previous_id and (self.previous.definition_id!=self.definition_id or self.sequence!=self.previous.sequence+1):
            raise ValidationError("A revision must immediately follow its own definition's previous revision.")

    def save(self,*args,**kwargs):
        if kwargs.get("force_update") or kwargs.get("update_fields") is not None:
            raise ValidationError("Assessment history is insert-only.")
        kwargs["force_insert"]=True  # Never permit Django's explicit-PK UPDATE fallback.
        return super().save(*args,**kwargs)


class AcademicCapabilityGrant(models.Model):
    """Reserved normalized authority facts; no production granting workflow exists.

    Disabled by default. Recorder and opaque decision reference are traceability,
    not a rule determining who may academically authorize a grant.
    """
    class Operation(models.TextChoices):
        CREATE="definition.create","Create assessment definition"
        REVISE="definition.revise","Revise assessment definition"

    membership=models.ForeignKey("api.InstitutionMembership",on_delete=models.PROTECT,related_name="academic_capabilities")
    course_offering=models.ForeignKey("api.CourseOffering",on_delete=models.PROTECT,related_name="academic_capabilities")
    operation=models.CharField(max_length=24,choices=Operation.choices)
    enabled=models.BooleanField(default=False)
    recorded_by=models.ForeignKey("api.User",on_delete=models.PROTECT,related_name="recorded_academic_capabilities")
    decision_reference=models.UUIDField()
    expires_at=models.DateTimeField(null=True,blank=True)
    revoked_at=models.DateTimeField(null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)

    class Meta:
        constraints=[
            models.UniqueConstraint(fields=["membership","course_offering","operation"],name="academic_capability_scope"),
            models.CheckConstraint(check=models.Q(operation__in=["definition.create","definition.revise"]),name="academic_capability_operation"),
            models.CheckConstraint(check=models.Q(enabled=False)|models.Q(revoked_at__isnull=True),name="academic_capability_revocation"),
        ]

    def clean(self):
        if self.membership_id and self.course_offering_id and self.membership.institution_id!=self.course_offering.academic_term.institution_id:
            raise ValidationError("Capability membership and offering must share an institution.")
        for value in (self.expires_at,self.revoked_at):
            if value is not None and timezone.is_naive(value): raise ValidationError("Capability lifecycle instants must include a timezone.")
        if self.pk:
            names=["membership_id","course_offering_id","operation","recorded_by_id","decision_reference"]
            previous=type(self).objects.filter(pk=self.pk).values(*names).first()
            if previous and any(previous[name]!=getattr(self,name) for name in names): raise ValidationError("Capability identity and decision evidence are immutable.")

    def save(self,*args,**kwargs):
        self.full_clean()
        return super().save(*args,**kwargs)
