"""Private Award planner persistence. No institutional or teacher projection."""
import uuid

from django.db import models


class AwardPrivateGoal(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey("api.InstitutionMembership", on_delete=models.PROTECT)
    target = models.JSONField()
    guide = models.JSONField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at", "id")
