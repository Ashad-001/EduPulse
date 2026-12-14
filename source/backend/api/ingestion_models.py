"""Control plane models, registered by api.models; no startup operations."""
import uuid
from django.core.exceptions import ValidationError
from django.db import models
from .ingestion_contract import normalized_fields


class ImmutableQuerySet(models.QuerySet):
    def update(self, **kwargs): raise ValidationError("History is append-only.")
    def delete(self): raise ValidationError("History is append-only.")
    def bulk_update(self, *args, **kwargs): raise ValidationError("History is append-only.")
    def bulk_create(self, *args, **kwargs): raise ValidationError("Create validated history individually.")


class ImmutableHistory(models.Model):
    objects = ImmutableQuerySet.as_manager()
    class Meta:
        abstract = True
    def save(self, *args, **kwargs):
        if not self._state.adding: raise ValidationError("History is append-only.")
        self.full_clean()
        return super().save(*args, **kwargs)
    def delete(self, *args, **kwargs): raise ValidationError("History is append-only.")


class ServicePrincipal(models.Model):
    source = models.ForeignKey("api.IntegrationSource", on_delete=models.PROTECT, related_name="service_principals")
    resource = models.CharField(max_length=32, choices=[("academic_terms", "Academic terms"), ("course_offerings", "Course offerings")])
    credential_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    credential_hash = models.CharField(max_length=256, editable=False)
    status = models.CharField(max_length=8, default="active", choices=[("active", "Active"), ("revoked", "Revoked")])
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(check=models.Q(resource__in=["academic_terms", "course_offerings"]), name="principal_valid_resource"),
            models.CheckConstraint(check=models.Q(status="active", revoked_at__isnull=True) | models.Q(status="revoked", revoked_at__isnull=False), name="principal_lifecycle"),
            models.CheckConstraint(check=~models.Q(credential_hash=""), name="principal_verifier_required"),
        ]

    def clean(self):
        if not self.credential_hash.startswith("pbkdf2_sha256$"): raise ValidationError("A protected service verifier is required.")
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).values("source_id", "resource", "status").first()
            if previous and (previous["source_id"] != self.source_id or previous["resource"] != self.resource or (previous["status"] == "revoked" and self.status != "revoked")):
                raise ValidationError("Principal scope is immutable and revocation is terminal.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class IngestionRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey("api.IntegrationSource", on_delete=models.PROTECT)
    principal = models.ForeignKey(ServicePrincipal, on_delete=models.PROTECT)
    idempotency_key = models.CharField(max_length=128)
    idempotency_digest = models.CharField(max_length=64)
    status = models.CharField(max_length=16, default="received")
    received_count = models.PositiveIntegerField(default=0)
    validated_count = models.PositiveIntegerField(default=0)
    rejected_count = models.PositiveIntegerField(default=0)
    reviewed_count = models.PositiveIntegerField(default=0)
    failure_code = models.CharField(max_length=32, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    sealed_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["source", "idempotency_digest"], name="ingestion_run_idempotency"),
            models.CheckConstraint(check=models.Q(status__in=["received", "validating", "awaiting_review", "completed", "partially_failed", "failed", "cancelled"]), name="ingestion_run_status"),
        ]


class IngestionItem(models.Model):
    run = models.ForeignKey(IngestionRun, on_delete=models.PROTECT, related_name="items")
    source = models.ForeignKey("api.IntegrationSource", on_delete=models.PROTECT)
    entity_type = models.CharField(max_length=16)
    source_context = models.CharField(max_length=255, blank=True)
    external_id = models.CharField(max_length=255)
    identity_key = models.CharField(max_length=64)
    source_revision = models.CharField(max_length=128, blank=True)
    revision_key = models.CharField(max_length=64)
    content_hash = models.CharField(max_length=64)
    fields = models.JSONField()
    source_updated_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    record = models.ForeignKey("api.ExternalSourceRecord", null=True, blank=True, on_delete=models.PROTECT, related_name="ingestion_items")
    status = models.CharField(max_length=16, default="received")
    reason = models.CharField(max_length=32, blank=True)
    validated_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["source", "entity_type", "identity_key", "revision_key", "content_hash"], name="ingestion_observation_identity"),
            models.CheckConstraint(check=models.Q(entity_type__in=["academic_term", "course_offering"]), name="ingestion_item_entity"),
            models.CheckConstraint(check=models.Q(status__in=["received", "validated", "awaiting_review", "approved", "rejected", "applied", "conflict", "failed"]), name="ingestion_item_status"),
        ]

    def clean(self):
        normalized_fields(self.entity_type, self.fields)
        if self.source_id != self.run.source_id: raise ValidationError("Item/run source mismatch.")
        if self.pk:
            names = ["run_id", "source_id", "entity_type", "source_context", "external_id", "identity_key", "source_revision", "revision_key", "content_hash", "fields", "source_updated_at"]
            previous = type(self).objects.filter(pk=self.pk).values(*names).first()
            if previous and any(previous[name] != getattr(self,name) for name in names): raise ValidationError("Received observations cannot be rewritten.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class IngestionReview(ImmutableHistory):
    item = models.ForeignKey(IngestionItem, on_delete=models.PROTECT, related_name="reviews")
    reviewer = models.ForeignKey("api.User", on_delete=models.PROTECT)
    decision = models.CharField(max_length=8)
    snapshot = models.JSONField(default=dict)
    preview_key = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(check=models.Q(decision__in=["approve", "reject"]), name="ingestion_review_decision")]


class ProvenanceRevision(ImmutableHistory):
    provenance = models.ForeignKey("api.AcademicRecordProvenance", on_delete=models.PROTECT, related_name="revisions")
    previous = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="successor")
    item = models.OneToOneField(IngestionItem, null=True, blank=True, on_delete=models.PROTECT)
    review = models.OneToOneField(IngestionReview, null=True, blank=True, on_delete=models.PROTECT)
    source_record = models.ForeignKey("api.ExternalSourceRecord", null=True, blank=True, on_delete=models.PROTECT, related_name="ingestion_revisions")
    revision_key = models.CharField(max_length=64, blank=True)
    content_hash = models.CharField(max_length=64)
    source_revision = models.CharField(max_length=128, blank=True)
    origin = models.CharField(max_length=8)
    before_values = models.JSONField(default=dict, blank=True)
    after_values = models.JSONField()
    source_updated_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["source_record", "revision_key"], name="ingestion_applied_revision"),
            models.CheckConstraint(check=(models.Q(item__isnull=True, review__isnull=True, source_record__isnull=True, previous__isnull=True, origin__in=["unknown", "local", "imported"]) | models.Q(item__isnull=False, review__isnull=False, source_record__isnull=False, previous__isnull=False, origin="imported")), name="ingestion_revision_lineage"),
        ]
