"""Append-only in-app delivery and read history."""
from django.db import models

from .evidence_review_models import EvidenceHistory


class TeacherNotification(EvidenceHistory):
    class Kind(models.TextChoices):
        EVIDENCE = "evidence", "Evidence awaiting review"
        ATTENTION = "attention", "Validated academic signal"
        REJECTED = "rejected", "Evidence rejected"
        RECONCILE = "reconcile", "Reconciliation requested"
        CREATED = "support_created", "Support plan created"
        UPDATED = "support_updated", "Support plan updated"
        COMPLETED = "support_completed", "Support plan completed"
        DUE = "follow_up_due", "Follow-up due"

    recipient = models.ForeignKey("api.InstitutionMembership", on_delete=models.PROTECT)
    enrollment = models.ForeignKey("api.Enrollment", on_delete=models.PROTECT)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    event_key = models.CharField(max_length=64)
    target_id = models.PositiveBigIntegerField(null=True, blank=True)
    occurred_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("recipient", "event_key"), name="teacher_notification_event_once"),
        ]
        indexes = [models.Index(fields=("recipient", "-occurred_at", "-id"), name="teacher_notification_timeline")]


class TeacherNotificationRead(EvidenceHistory):
    notification = models.OneToOneField(TeacherNotification, on_delete=models.PROTECT, related_name="read_receipt")
