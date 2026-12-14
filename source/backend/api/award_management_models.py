"""Institution history opt-in and append-only teacher support actions."""
import uuid

from django.core.exceptions import ValidationError
from django.db import models

from .evidence_review_models import EvidenceHistory


class AwardHistorySharingPolicy(models.Model):
    institution = models.OneToOneField("api.Institution", on_delete=models.PROTECT)
    enabled = models.BooleanField(default=False)


class AwardSupportActivity(EvidenceHistory):
    class Action(models.TextChoices):
        REVIEW = "review", "Report reviewed"
        START_SUPPORT = "start_support", "Support record opened"
        NOTE = "note", "Private note added"
        FOLLOW_UP = "follow_up", "Follow-up planned"
        COMPLETE = "complete", "Follow-up completed"
        CANCEL = "cancel", "Follow-up cancelled"
        FEEDBACK = "feedback", "Assessment feedback recorded"
        RELEASE = "release", "Assessment feedback released"

    teacher = models.ForeignKey("api.InstitutionMembership", on_delete=models.PROTECT)
    enrollment = models.ForeignKey("api.Enrollment", on_delete=models.PROTECT)
    intervention = models.ForeignKey("api.AcademicIntervention", null=True, blank=True, on_delete=models.PROTECT)
    parent = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="resolution")
    grade = models.ForeignKey("api.AssessmentResultRevision", null=True, blank=True, on_delete=models.PROTECT)
    feedback_revision = models.ForeignKey("api.StudentFeedbackRevision", null=True, blank=True, on_delete=models.PROTECT)
    action = models.CharField(max_length=16, choices=Action.choices)
    checkpoint = models.CharField(max_length=32)
    request_id = models.UUIDField(default=uuid.uuid4)
    request_digest = models.CharField(max_length=64)
    evidence = models.CharField(max_length=64, blank=True)
    body = models.CharField(max_length=1000, blank=True)
    review_on = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["teacher", "request_id"], name="award_activity_request_once")]
        indexes = [models.Index(fields=["teacher", "enrollment", "created_at"], name="award_activity_learner_time")]


    def clean(self):
        if not self.teacher_id or not self.enrollment_id:
            return
        if (self.teacher.institution_id != self.enrollment.membership.institution_id
                or self.teacher.institution_id != self.enrollment.course_offering.academic_term.institution_id):
            raise ValidationError("Support activity must be scoped to one institution.")
        if self.intervention_id and (
            self.intervention.teacher_id != self.teacher_id or self.intervention.enrollment_id != self.enrollment_id
        ):
            raise ValidationError("Support activity must reference the teacher's exact support record.")
        if self.parent_id and (self.parent.action != self.Action.FOLLOW_UP or
                (self.parent.teacher_id, self.parent.enrollment_id, self.parent.intervention_id) !=
                (self.teacher_id, self.enrollment_id, self.intervention_id)):
            raise ValidationError("A follow-up resolution must reference its original plan.")
        if self.grade_id and self.grade.result.participation.enrollment_id != self.enrollment_id:
            raise ValidationError("Feedback must reference a grade for the exact enrolled learner.")
        if self.feedback_revision_id and (not self.grade_id or
                self.feedback_revision.author_id != self.teacher_id or
                self.feedback_revision.feedback.participation_id != self.grade.result.participation_id):
            raise ValidationError("Feedback attribution and assessment must match the support activity.")
