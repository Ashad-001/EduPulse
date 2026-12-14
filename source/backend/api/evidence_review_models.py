"""Append-only Moodle evidence governance metadata. No canonical outcomes."""
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from .ingestion_models import ImmutableHistory


class EvidenceHistory(ImmutableHistory):
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        kwargs["force_insert"] = True
        return super().save(*args, **kwargs)


class ExternalAssessmentDefinitionIdentity(EvidenceHistory):
    course_binding = models.ForeignKey("api.ExternalOfferingIdentity", on_delete=models.PROTECT)
    activity_type = models.CharField(max_length=6, choices=[("quiz", "Quiz"), ("assign", "Assignment")])
    activity_id = models.PositiveBigIntegerField()
    module_id = models.PositiveBigIntegerField()
    revision = models.ForeignKey("api.AssessmentDefinitionRevision", on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    previous = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT)
    recorded_by = models.ForeignKey("api.User", on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["course_binding", "module_id", "version"], name="evidence_module_version"),
            models.UniqueConstraint(fields=["course_binding", "activity_type", "activity_id", "version"],
                                    name="evidence_activity_version"),
            models.UniqueConstraint(fields=["course_binding", "revision"], name="evidence_pinned_revision_unique"),
            models.CheckConstraint(condition=models.Q(activity_id__gt=0, module_id__gt=0) &
                (models.Q(version=1, previous__isnull=True) | models.Q(version__gt=1, previous__isnull=False)),
                name="evidence_definition_lineage"),
        ]

    def clean(self):
        if self.course_binding_id and self.revision_id:
            binding = self.course_binding
            definition = self.revision.definition
            if (binding.record.entity_type != "course_offering" or binding.target_id != definition.course_offering_id
                    or binding.record.source.institution_id != definition.institution_id
                    or self.revision.category != {"quiz": "quiz", "assign": "assignment"}.get(self.activity_type)):
                raise ValidationError("Definition binding crosses academic scope.")
        if self.previous_id:
            prior = self.previous
            if ((self.course_binding_id, self.activity_type, self.activity_id, self.module_id,
                 self.revision.definition_id, self.version) !=
                    (prior.course_binding_id, prior.activity_type, prior.activity_id, prior.module_id,
                     prior.revision.definition_id, prior.version + 1)
                    or self.revision.sequence <= prior.revision.sequence):
                raise ValidationError("Definition mapping lineage mismatch.")


class EvidenceReviewAuthority(EvidenceHistory):
    """An explicit institutional decision provisioned outside this task."""
    membership = models.ForeignKey("api.InstitutionMembership", on_delete=models.PROTECT)
    offering = models.ForeignKey("api.CourseOffering", on_delete=models.PROTECT)
    decision_reference = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    previous = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT)

    @transaction.atomic
    def save(self, *args, **kwargs):
        if self.membership_id and self.membership.institution.code == "EDUPULSE-INTEGRATED":
            from .services.integrations import lock_evidence_scope

            if lock_evidence_scope(self.membership.institution_id) is None:
                raise ValidationError("Active integrated institution required.")
        return super().save(*args, **kwargs)

    def clean(self):
        if self.membership_id and self.offering_id and (
                self.membership.institution_id != self.offering.academic_term.institution_id):
            raise ValidationError("Reviewer permission crosses institutions.")
        if not self.decision_reference.strip() or not self.expires_at or timezone.is_naive(self.expires_at):
            raise ValidationError("Explicit institutional provenance and aware expiry are required.")
        if self.previous_id and (
                self.previous.membership_id != self.membership_id or self.previous.offering_id != self.offering_id):
            raise ValidationError("Reviewer permission lineage mismatch.")


class MoodleEvidenceObservation(EvidenceHistory):
    mapping = models.ForeignKey(ExternalAssessmentDefinitionIdentity, on_delete=models.PROTECT)
    student_mapping = models.ForeignKey("api.ExternalMembershipIdentity", on_delete=models.PROTECT)
    enrollment = models.ForeignKey("api.Enrollment", on_delete=models.PROTECT)
    kind = models.CharField(max_length=16)
    identity_key = models.CharField(max_length=64)
    provider_object_id = models.PositiveBigIntegerField(null=True, blank=True)
    receipt_key = models.CharField(max_length=64, db_index=True)
    observation_key = models.CharField(max_length=64, unique=True)
    content_digest = models.CharField(max_length=64)
    scope_version = models.CharField(max_length=64)
    observed_at = models.DateTimeField()
    provider_revision = models.CharField(max_length=128, blank=True)
    provider_event_at = models.DateTimeField(null=True, blank=True)
    authority = models.CharField(max_length=32)
    previous = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT)
    status = models.CharField(max_length=16)
    evidence_ready = models.BooleanField(default=False)
    snapshot_facts = models.JSONField(default=dict, blank=True)

    class Meta:
        indexes = [models.Index(fields=["identity_key", "id"], name="evidence_identity_head")]


class MoodleEvidenceReview(EvidenceHistory):
    observation = models.ForeignKey(MoodleEvidenceObservation, on_delete=models.PROTECT)
    reviewer = models.ForeignKey("api.User", on_delete=models.PROTECT)
    authority = models.ForeignKey(EvidenceReviewAuthority, on_delete=models.PROTECT)
    scope_version = models.CharField(max_length=64)
    decision = models.CharField(max_length=16)


class MoodleEvidenceApplicationReservation(EvidenceHistory):
    """Single-use governance reservation. It is not an academic application."""
    observation = models.OneToOneField(MoodleEvidenceObservation, on_delete=models.PROTECT)
    review = models.OneToOneField(MoodleEvidenceReview, on_delete=models.PROTECT)
