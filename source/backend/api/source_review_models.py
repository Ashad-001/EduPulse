"""Review-only source evidence. These models have no canonical application link."""
from django.db import models

from .evidence_review_models import EvidenceHistory


class MoodleSourceReviewReceipt(EvidenceHistory):
    course_binding = models.ForeignKey("api.ExternalOfferingIdentity", on_delete=models.PROTECT)
    received_by = models.ForeignKey("api.User", on_delete=models.PROTECT)
    run = models.CharField(max_length=40)
    receipt_digest = models.CharField(max_length=64, unique=True)
    envelope = models.JSONField()
    attestation = models.JSONField()
    provenance = models.JSONField()
    observed_at = models.DateTimeField()
    retrieved_at = models.DateTimeField()


class MoodleSourceReviewPacket(EvidenceHistory):
    receipt = models.ForeignKey(MoodleSourceReviewReceipt, on_delete=models.PROTECT)
    identity_key = models.CharField(max_length=64)
    content_digest = models.CharField(max_length=64)
    module_id = models.PositiveBigIntegerField()
    facts = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["identity_key", "content_digest"], name="unique_moodle_review_packet_version"),
        ]


class MoodleSourceReviewDecision(EvidenceHistory):
    packet = models.ForeignKey(MoodleSourceReviewPacket, on_delete=models.PROTECT)
    reviewer = models.ForeignKey("api.User", on_delete=models.PROTECT)
    authority = models.ForeignKey("api.EvidenceReviewAuthority", on_delete=models.PROTECT)
    decision = models.CharField(max_length=9, choices=[("reject", "Reject"), ("reconcile", "Request reconciliation")])

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(decision__in=("reject", "reconcile")),
                                   name="moodle_packet_review_only_decision"),
        ]
