"""Pins and append-only provenance for the Award paper-mark contract."""
from django.core.exceptions import ValidationError
from django.db import models

from .evidence_review_models import EvidenceHistory


class AwardPaperAssessment(EvidenceHistory):
    revision = models.OneToOneField("api.AssessmentDefinitionRevision", on_delete=models.PROTECT)
    assignment = models.ForeignKey("api.TeacherAssignment", on_delete=models.PROTECT)
    mark_step = models.DecimalField(max_digits=24, decimal_places=8, null=True, blank=True)


    class Meta:
        constraints = [models.CheckConstraint(
            condition=models.Q(mark_step__isnull=True) | models.Q(mark_step__gt=0), name="award_paper_positive_step",
        )]

    def clean(self):
        if self.revision_id and self.assignment_id:
            revision = self.revision
            if (revision.sequence != 1 or revision.category not in ("midterm", "final_exam")
                    or revision.score_kind != "numeric" or not revision.maximum_score or not revision.due_at
                    or revision.definition.course_offering_id != self.assignment.course_offering_id
                    or revision.definition.institution_id != self.assignment.membership.institution_id
                    or self.mark_step is not None and self.mark_step > revision.maximum_score):
                raise ValidationError("Select an assigned, numeric paper examination with a verified date and scale.")


class AwardLocalPaperRoster(EvidenceHistory):
    """Immutable local source and complete effective-enrolment attestation for one paper revision."""

    profile = models.OneToOneField(AwardPaperAssessment, on_delete=models.PROTECT)
    source = models.ForeignKey("api.IntegrationSource", on_delete=models.PROTECT)
    actor = models.ForeignKey("api.User", on_delete=models.PROTECT)
    effective_dates = models.JSONField()

    def clean(self):
        if self.profile_id and self.source_id and (
                self.profile.revision.definition.institution_id != self.source.institution_id
                or self.source.namespace != "award-local-paper-v1"):
            raise ValidationError("The attestation must match the assessment and local institutional source.")


class AwardPaperReceipt(EvidenceHistory):
    profile = models.OneToOneField(AwardPaperAssessment, on_delete=models.PROTECT)
    teacher = models.ForeignKey("api.InstitutionMembership", on_delete=models.PROTECT)
    semester = models.ForeignKey("api.AwardSemesterReceipt", on_delete=models.PROTECT)
    checkpoint = models.CharField(max_length=32)
    contract = models.CharField(max_length=32)
    digest = models.CharField(max_length=64)
    roster_digest = models.CharField(max_length=64)
    row_count = models.PositiveIntegerField()


    def clean(self):
        if self.profile_id and self.teacher_id and self.semester_id:
            if (self.profile.assignment.membership_id != self.teacher_id
                    or self.semester.source.institution_id != self.teacher.institution_id
                    or self.checkpoint not in self.semester.checkpoints):
                raise ValidationError("The paper receipt does not match the pinned institution and teacher.")


class AwardPaperItem(EvidenceHistory):
    receipt = models.ForeignKey(AwardPaperReceipt, on_delete=models.PROTECT, related_name="items")
    attempt = models.OneToOneField("api.AssessmentAttemptRevision", on_delete=models.PROTECT)
    result = models.OneToOneField("api.AssessmentResultRevision", on_delete=models.PROTECT, null=True, blank=True)

    def clean(self):
        if self.receipt_id and self.attempt_id:
            if (self.attempt.attempt.definition_revision_id != self.receipt.profile.revision_id
                    or self.attempt.author_id != self.receipt.teacher.user_id
                    or self.result_id and (
                        self.result.attempt_revision_id != self.attempt_id
                        or self.result.author_id != self.receipt.teacher.user_id
                    )):
                raise ValidationError("Paper provenance must reference the exact canonical observation.")
