"""Teacher-initiated support and immutable progress history."""
import uuid

from django.core.exceptions import ValidationError
from django.db import models

from .evidence_review_models import EvidenceHistory


class AcademicIntervention(EvidenceHistory):
    class Kind(models.TextChoices):
        CHECK_IN = "check_in", "Academic check-in"
        TUTORING = "tutoring", "Tutoring recommendation"
        RESOURCES = "resources", "Additional learning resources"
        SUPPORT_PLAN = "support_plan", "Academic support plan"

    enrollment = models.ForeignKey("api.Enrollment", on_delete=models.PROTECT)
    teacher = models.ForeignKey("api.InstitutionMembership", on_delete=models.PROTECT)
    request_id = models.UUIDField(default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    concern = models.CharField(max_length=500)
    evidence_note = models.CharField(max_length=500)
    action_plan = models.CharField(max_length=1000)
    signal = models.JSONField(null=True, blank=True)
    comparison_baseline = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("teacher", "request_id"), name="intervention_teacher_request_once"),
        ]
        indexes = [models.Index(fields=("teacher", "enrollment"), name="intervention_teacher_learner")]

    def clean(self):
        if (self.teacher_id and self.enrollment_id and
                (self.teacher.institution_id != self.enrollment.membership.institution_id
                 or self.teacher.institution_id != self.enrollment.course_offering.academic_term.institution_id)):
            raise ValidationError("Support plan references must belong to one institution.")


class AcademicInterventionEvent(EvidenceHistory):
    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        CLOSED = "closed", "Closed"
        FURTHER_SUPPORT = "further_support", "Further support required"

    intervention = models.ForeignKey(AcademicIntervention, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey("api.User", on_delete=models.PROTECT)
    request_id = models.UUIDField()
    sequence = models.PositiveIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices)
    follow_up_on = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=1000, blank=True)
    outcome = models.CharField(max_length=1000, blank=True)
    comparison = models.JSONField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("intervention", "request_id"), name="intervention_event_request_once"),
            models.UniqueConstraint(fields=("intervention", "sequence"), name="intervention_event_order_once"),
            models.CheckConstraint(condition=models.Q(sequence__gte=1), name="intervention_positive_sequence"),
            models.CheckConstraint(condition=~models.Q(status__in=("completed", "closed")) | ~models.Q(outcome=""),
                                   name="intervention_completion_outcome"),
        ]
