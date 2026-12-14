from django.db import models
import uuid

from .evidence_review_models import EvidenceHistory


class ManagedMoodleConnection(models.Model):
    institution = models.OneToOneField("api.Institution", on_delete=models.PROTECT)
    url = models.CharField(max_length=400)
    credential = models.TextField(blank=True, editable=False)
    version = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=16)
    last_successful_test = models.DateTimeField(null=True, blank=True)
    source = models.OneToOneField("api.IntegrationSource", on_delete=models.PROTECT, null=True)
    mapping_version = models.PositiveIntegerField(default=0)
    installation_id = models.UUIDField(null=True, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(status="disconnected", credential="") | (
                    models.Q(status__in=["configured", "authenticated", "authorized", "test_failed"])
                    & ~models.Q(credential="")
                )),
                name="managed_moodle_credential_state",
            ),
        ]


class ManagedMoodleSyncPreview(EvidenceHistory):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.ForeignKey(ManagedMoodleConnection, on_delete=models.PROTECT)
    source = models.ForeignKey("api.IntegrationSource", on_delete=models.PROTECT)
    actor = models.ForeignKey("api.User", on_delete=models.PROTECT)
    course_id = models.CharField(max_length=20)
    connection_version = models.PositiveIntegerField()
    mapping_version = models.PositiveIntegerField()
    digest = models.CharField(max_length=64)
    observed_at = models.DateTimeField()
    evidence = models.JSONField()
    capture = models.JSONField(default=dict, blank=True)
    plan = models.JSONField()

    class Meta:
        indexes = [
            models.Index(fields=["connection", "-created_at"], name="managed_preview_history"),
        ]


class ManagedMoodleSyncCommit(EvidenceHistory):
    preview = models.OneToOneField(ManagedMoodleSyncPreview, on_delete=models.PROTECT, related_name="confirmation")
    confirmed_observed_at = models.DateTimeField()
    summary = models.JSONField()
    capture = models.JSONField(default=dict, blank=True)


class ManagedMoodleImportedRevision(EvidenceHistory):
    commit = models.ForeignKey(ManagedMoodleSyncCommit, on_delete=models.PROTECT)
    revision = models.OneToOneField("api.AssessmentResultRevision", on_delete=models.PROTECT)
    grade_key = models.CharField(max_length=64)
    observation_digest = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["commit", "grade_key"], name="managed_commit_grade_key"),
        ]


class ManagedMoodleEvidencePolicy(EvidenceHistory):
    course = models.ForeignKey("api.ExternalOfferingIdentity", on_delete=models.PROTECT)
    actor = models.ForeignKey("api.User", on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    classifications = models.JSONField()
    digest = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["course", "version"], name="managed_evidence_policy_version"),
        ]


class ManagedMoodleAutomationPolicy(EvidenceHistory):
    class Mode(models.TextChoices):
        MANUAL = "manual", "Manual review"
        AUTOMATIC = "automatic", "Source governed"
        DISABLED = "disabled", "Disabled automation"

    connection = models.ForeignKey(ManagedMoodleConnection, on_delete=models.PROTECT)
    course = models.ForeignKey("api.ExternalOfferingIdentity", on_delete=models.PROTECT)
    actor = models.ForeignKey("api.User", on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    mode = models.CharField(max_length=12, choices=Mode.choices)
    installation_id = models.UUIDField()
    connection_version = models.PositiveIntegerField()
    mapping_version = models.PositiveIntegerField()
    capability_version = models.PositiveSmallIntegerField(default=3)
    interval_minutes = models.PositiveSmallIntegerField(default=15)
    maximum_proof_age_minutes = models.PositiveSmallIntegerField(default=5)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["connection", "course", "version"], name="moodle_auto_course_version"),
            models.CheckConstraint(condition=models.Q(mode__in=["manual", "automatic", "disabled"]),
                                   name="moodle_auto_valid_mode"),
        ]


class ManagedMoodleAutomationRun(models.Model):
    policy = models.ForeignKey(ManagedMoodleAutomationPolicy, on_delete=models.PROTECT)
    slot = models.CharField(max_length=48)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True)
    attempts = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=12)
    failure = models.CharField(max_length=48, blank=True)
    sync_commit = models.ForeignKey(ManagedMoodleSyncCommit, on_delete=models.PROTECT, null=True)
    outcomes = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["policy", "slot"], name="moodle_auto_run_slot")]


class ManagedMoodlePublicationProof(EvidenceHistory):
    event = models.ForeignKey("api.GradePublicationEvent", on_delete=models.PROTECT)
    policy = models.ForeignKey(ManagedMoodleAutomationPolicy, on_delete=models.PROTECT)
    sync_commit = models.ForeignKey(ManagedMoodleSyncCommit, on_delete=models.PROTECT)
    digest = models.CharField(max_length=64)
    observed_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    evidence = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "digest"], name="moodle_pub_event_digest"),
        ]
        indexes = [models.Index(fields=["event", "expires_at"], name="moodle_pub_expiration")]


class ManagedMoodleEvidenceObservation(EvidenceHistory):
    commit = models.ForeignKey(ManagedMoodleSyncCommit, on_delete=models.PROTECT)
    policy = models.ForeignKey(ManagedMoodleEvidencePolicy, on_delete=models.PROTECT)
    enrollment = models.ForeignKey("api.Enrollment", on_delete=models.PROTECT)
    definition_revision = models.ForeignKey("api.AssessmentDefinitionRevision", on_delete=models.PROTECT)
    previous = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True, related_name="successor")
    key = models.CharField(max_length=64)
    digest = models.CharField(max_length=64)
    response_digest = models.CharField(max_length=64)
    observed_at = models.DateTimeField()
    facts = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["commit", "key"], name="managed_evidence_commit_key"),
        ]
        indexes = [models.Index(fields=["key", "-id"], name="managed_evidence_head")]
