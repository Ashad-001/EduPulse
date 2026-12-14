"""Award-specific student delivery, linked to the existing intervention history."""
import uuid

from django.db import models

from .evidence_review_models import EvidenceHistory


class AwardSupportMessage(EvidenceHistory):
    public_id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    intervention = models.OneToOneField("api.AcademicIntervention", on_delete=models.PROTECT)
    checkpoint = models.CharField(max_length=32)
    fact_set = models.CharField(max_length=64)
    body = models.CharField(max_length=1000)

    class Meta:
        ordering = ["-created_at", "-id"]


class AwardSupportRead(EvidenceHistory):
    message = models.OneToOneField(AwardSupportMessage, on_delete=models.PROTECT, related_name="read_receipt")
