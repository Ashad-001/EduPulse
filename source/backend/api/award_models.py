"""Timing and provenance receipt for the isolated synthetic import."""
from django.db import models

from .evidence_review_models import EvidenceHistory


class AwardSliceReceipt(EvidenceHistory):
    source = models.OneToOneField("api.IntegrationSource", on_delete=models.PROTECT)
    offering = models.OneToOneField("api.CourseOffering", on_delete=models.PROTECT)
    digest = models.CharField(max_length=64)
    contract = models.CharField(max_length=64)
    seed = models.PositiveBigIntegerField()
    checkpoints = models.JSONField()
    observations = models.JSONField()



class AwardSemesterReceipt(EvidenceHistory):
    source = models.OneToOneField("api.IntegrationSource", on_delete=models.PROTECT)
    digest = models.CharField(max_length=64)
    checkpoints = models.JSONField()
    observations = models.JSONField()
    enrollment_dates = models.JSONField()
    history = models.JSONField()
    standings = models.JSONField()
    grading_policy = models.JSONField()


class AwardSyncReceipt(EvidenceHistory):
    semester = models.ForeignKey(AwardSemesterReceipt, on_delete=models.PROTECT)
    actor = models.ForeignKey("api.User", on_delete=models.PROTECT)
    previous = models.CharField(max_length=32)
    target = models.CharField(max_length=32)
    academic_cutoff = models.DateTimeField()
    observations = models.PositiveIntegerField()
    released = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("semester", "previous"), name="award_sync_single_successor"),
            models.UniqueConstraint(fields=("semester", "target"), name="award_sync_single_target"),
        ]


class AwardGradeUpdate(models.Model):
    sync = models.ForeignKey(AwardSyncReceipt, on_delete=models.PROTECT)
    event = models.OneToOneField("api.GradePublicationEvent", on_delete=models.PROTECT)
    read_at = models.DateTimeField(null=True, blank=True)