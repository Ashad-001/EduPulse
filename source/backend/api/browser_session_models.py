"""Server-side refresh families; never stores a usable bearer credential."""
import uuid
from django.conf import settings
from django.db import models


class BrowserRefreshSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    current_jti_hash = models.CharField(max_length=64)
    auth_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)
