"""Append-only policy and applied provenance for the integrated canonical feed."""
import uuid

from django.core.exceptions import ValidationError
from django.db import models, transaction

from .evidence_review_models import EvidenceHistory


class IntegratedAcademicOwnershipPolicy(EvidenceHistory):
    institution = models.ForeignKey('api.Institution', on_delete=models.PROTECT)
    source = models.ForeignKey('api.IntegrationSource', on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    status = models.CharField(max_length=8, choices=[('active','Active'),('disabled','Disabled')])
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    offerings = models.JSONField()
    bindings = models.JSONField()
    ownership = models.CharField(max_length=8, default='imported', choices=[('imported','Imported results')])
    correction = models.CharField(max_length=18, default='reconciliation', choices=[('reconciliation','Reconcile')])
    withdrawal = models.CharField(max_length=24, default='separate_authorization', choices=[('separate_authorization','Separate authorization')])

    @transaction.atomic
    def save(self, *args, **kwargs):
        from .services.integrations import lock_evidence_scope

        institution = lock_evidence_scope(self.institution_id)
        if institution is None or self.source.institution_id != institution.pk:
            raise ValidationError('Policy must bind an active institution and its own source.')
        head = type(self).objects.filter(institution=institution, source=self.source).order_by('-version').first()
        if self.version != (head.version + 1 if head else 1):
            raise ValidationError('Ownership policy must follow its exact current version.')
        return super().save(*args, **kwargs)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['institution','source','version'], name='int_owner_policy_version'),
            models.CheckConstraint(condition=models.Q(version__gt=0, status__in=['active','disabled'],
                ownership='imported', correction='reconciliation', withdrawal='separate_authorization'),
                name='int_owner_policy_contract'),
            models.CheckConstraint(condition=models.Q(ends_at__isnull=True)|models.Q(ends_at__gt=models.F('starts_at')),
                name='int_owner_policy_interval'),
        ]


class IntegratedCanonicalApplication(EvidenceHistory):
    id = models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    intake = models.OneToOneField('api.IntegratedEvidenceIntake', on_delete=models.PROTECT)
    policy = models.ForeignKey(IntegratedAcademicOwnershipPolicy, on_delete=models.PROTECT)
    manifest_digest = models.CharField(max_length=64)
    authorization_digest = models.CharField(max_length=64, unique=True)
    nonce_digest = models.CharField(max_length=64, unique=True)
    operator_reference = models.CharField(max_length=128)
    authorization_expires_at = models.DateTimeField()
    audit = models.OneToOneField('api.AuditEvent', on_delete=models.PROTECT)


class IntegratedCanonicalApplicationItem(EvidenceHistory):
    application = models.ForeignKey(IntegratedCanonicalApplication, on_delete=models.PROTECT, related_name='items')
    observation = models.OneToOneField('api.IntegratedResultObservation', on_delete=models.PROTECT)
    approval = models.OneToOneField('api.IntegratedEvidenceReviewDecision', on_delete=models.PROTECT)
    attempt_revision = models.OneToOneField('api.AssessmentAttemptRevision', on_delete=models.PROTECT)
    result_revision = models.OneToOneField('api.AssessmentResultRevision', on_delete=models.PROTECT)
    item_digest = models.CharField(max_length=64, unique=True)
