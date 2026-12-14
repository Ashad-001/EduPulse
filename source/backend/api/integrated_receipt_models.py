"""Append-only intake for the integrated Moodle demonstration."""
from django.db import models

from .evidence_review_models import EvidenceHistory


class IntegratedEvidenceIntake(EvidenceHistory):
    mapping_attestation = models.ForeignKey('api.MappingBatchAttestation', on_delete=models.PROTECT)
    operator_reference = models.CharField(max_length=128)
    authorization_nonce_digest = models.CharField(max_length=64, unique=True)
    package_digest = models.CharField(max_length=64, unique=True)
    scope_digest = models.CharField(max_length=64)


class IntegratedCourseReceipt(EvidenceHistory):
    intake = models.ForeignKey(IntegratedEvidenceIntake, on_delete=models.PROTECT, related_name='receipts')
    course_binding = models.ForeignKey('api.ExternalOfferingIdentity', on_delete=models.PROTECT)
    teacher_binding = models.ForeignKey('api.ExternalTeacherRoleIdentity', on_delete=models.PROTECT)
    course_id = models.PositiveBigIntegerField()
    context_id = models.PositiveBigIntegerField()
    roster_observed_at = models.DateTimeField()
    roster_retrieved_at = models.DateTimeField()
    authority_observed_at = models.DateTimeField()
    authority_retrieved_at = models.DateTimeField()
    roster_body_digest = models.CharField(max_length=64)
    authority_body_digest = models.CharField(max_length=64)
    receipt_digest = models.CharField(max_length=64)
    roster = models.JSONField()
    authority = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['intake', 'course_binding'], name='integrated_intake_course_once'),
            models.CheckConstraint(condition=models.Q(roster_observed_at__lte=models.F('roster_retrieved_at')) &
                models.Q(authority_observed_at__lte=models.F('authority_retrieved_at')), name='integrated_receipt_chronology'),
        ]
        indexes = [models.Index(fields=['course_binding', 'id'], name='integrated_course_head')]


class IntegratedResultObservation(EvidenceHistory):
    receipt = models.ForeignKey(IntegratedCourseReceipt, on_delete=models.PROTECT, related_name='observations')
    enrolment_binding = models.ForeignKey('api.ExternalEnrollmentIdentity', on_delete=models.PROTECT)
    activity_binding = models.ForeignKey('api.ExternalAssessmentDefinitionIdentity', on_delete=models.PROTECT)
    previous = models.OneToOneField('self', on_delete=models.PROTECT, null=True, blank=True)
    result_state = models.CharField(max_length=12, choices=[(state, state) for state in ('released', 'missing', 'ungraded', 'withheld')])
    review_state = models.CharField(max_length=9, choices=[('pending', 'Pending'), ('reconcile', 'Reconciliation required')])
    score = models.DecimalField(max_digits=24, decimal_places=8, null=True, blank=True)
    content_digest = models.CharField(max_length=64)
    observation_digest = models.CharField(max_length=64, unique=True)
    facts = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['receipt', 'enrolment_binding', 'activity_binding'], name='integrated_receipt_result_once'),
            models.CheckConstraint(condition=(models.Q(result_state='released', score__isnull=False, score__gte=0) |
                models.Q(result_state__in=['missing', 'ungraded', 'withheld'], score__isnull=True)), name='integrated_result_score_state'),
            models.CheckConstraint(condition=models.Q(review_state__in=['pending', 'reconcile']), name='integrated_result_unapproved'),
        ]
        indexes = [models.Index(fields=['enrolment_binding', 'activity_binding', 'id'], name='integrated_result_head')]


class IntegratedInstitutionDecisionLock(models.Model):
    institution = models.OneToOneField('api.Institution', primary_key=True, on_delete=models.PROTECT)
    marker = models.PositiveSmallIntegerField(default=0, editable=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(marker=0), name='int_decision_lock_marker')]


class IntegratedEvidenceReviewDecision(EvidenceHistory):
    observation = models.ForeignKey(IntegratedResultObservation, on_delete=models.PROTECT)
    intake = models.ForeignKey(IntegratedEvidenceIntake, on_delete=models.PROTECT)
    receipt = models.ForeignKey(IntegratedCourseReceipt, on_delete=models.PROTECT)
    reviewer = models.ForeignKey('api.InstitutionMembership', on_delete=models.PROTECT)
    grant = models.ForeignKey('api.EvidenceReviewAuthority', on_delete=models.PROTECT)
    attestation = models.ForeignKey('api.MappingBatchAttestation', on_delete=models.PROTECT)
    mapping_version = models.PositiveIntegerField()
    scope_digest = models.CharField(max_length=64)
    observation_digest = models.CharField(max_length=64)
    decision = models.CharField(max_length=24)
    reason = models.CharField(max_length=1000, blank=True)
    previous = models.OneToOneField('self', null=True, blank=True, on_delete=models.PROTECT)
    sequence = models.PositiveIntegerField()
    request_id = models.UUIDField()
    request_digest = models.CharField(max_length=64)
    audit = models.OneToOneField('api.AuditEvent', on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['observation', 'sequence'], name='int_review_sequence'),
            models.UniqueConstraint(fields=['reviewer', 'request_id'], name='int_review_request'),
            models.CheckConstraint(condition=models.Q(sequence=1, previous__isnull=True) |
                models.Q(sequence__gt=1, previous__isnull=False), name='int_review_lineage'),
            models.CheckConstraint(condition=models.Q(decision='approve') |
                (models.Q(decision__in=['reject', 'request_reconciliation']) & ~models.Q(reason='')),
                name='int_review_decision_reason'),
        ]
