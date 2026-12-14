from django.db import models

from .evidence_review_models import EvidenceHistory


class SimulatedSisConnection(models.Model):
    institution = models.OneToOneField("api.Institution", on_delete=models.PROTECT)
    enabled = models.BooleanField(default=False)


class SimulatedSisReceipt(EvidenceHistory):
    connection = models.ForeignKey(SimulatedSisConnection, on_delete=models.PROTECT)
    membership = models.ForeignKey("api.InstitutionMembership", on_delete=models.PROTECT)
    actor = models.ForeignKey("api.User", on_delete=models.PROTECT)
    predecessor = models.OneToOneField("self", blank=True, null=True, on_delete=models.PROTECT)
    source_revision = models.PositiveIntegerField()
    digest = models.CharField(max_length=64)
    captured_at = models.DateTimeField()
    payload = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("membership", "source_revision"), name="sis_member_source_revision"),
        ]
