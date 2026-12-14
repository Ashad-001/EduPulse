from __future__ import annotations

import hashlib
import json
import re
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone
from django.utils.dateparse import parse_datetime


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        TEACHER = "teacher", "Teacher"
        STUDENT = "student", "Student"

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.STUDENT)
    photo = models.ImageField(upload_to="avatars/", blank=True, null=True)

    def is_admin(self) -> bool:
        # A self-assigned legacy role must not confer administrative access.
        return self.is_active and self.role == self.Role.ADMIN and self.is_staff and self.is_superuser


class StudentProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    department = models.CharField(max_length=120, blank=True)
    subjects = models.CharField(
        max_length=256,
        blank=True,
        help_text="Comma-separated list of subjects the teacher handles",
    )
    bio = models.TextField(blank=True)

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.user.get_full_name() or self.user.username} Profile"


class DatasetUpload(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCESS = "success", "Success"
        FAILED = "failed", "Failed"

    uploaded_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name="dataset_uploads")
    dataset = models.FileField(upload_to="datasets/")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:  # pragma: no cover
        return f"DatasetUpload({self.pk}, {self.status})"


class Prediction(models.Model):
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name="predictions")
    attendance = models.FloatField(validators=[MinValueValidator(0.0), MaxValueValidator(100.0)])
    quiz_score = models.FloatField(validators=[MinValueValidator(0.0), MaxValueValidator(100.0)])
    assignment_score = models.FloatField(validators=[MinValueValidator(0.0), MaxValueValidator(100.0)])
    midterm_score = models.FloatField(validators=[MinValueValidator(0.0), MaxValueValidator(100.0)])
    final_exam_score = models.FloatField(null=True, blank=True, validators=[MinValueValidator(0.0), MaxValueValidator(100.0)])
    predicted_grade = models.CharField(max_length=2)
    predicted_score = models.FloatField(help_text="Predicted numeric score out of 100")
    confidence = models.FloatField(null=True, blank=True, default=None)
    actual_grade = models.CharField(max_length=2, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:  # pragma: no cover
        return f"Prediction({self.predicted_grade})"


class GradeReport(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="grade_reports")
    name = models.CharField(max_length=120)
    csv_file = models.FileField(upload_to="reports/", blank=True, null=True)
    generated_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:  # pragma: no cover
        return self.name


class Institution(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ARCHIVED = "archived", "Archived"

    name = models.CharField(max_length=200)
    code = models.CharField(max_length=32, unique=True, validators=[RegexValidator(r"\A[A-Z0-9][A-Z0-9_-]*\Z", "Use an ASCII institution code with letters, numbers, hyphens or underscores.")])
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(
            check=(models.Q(status="active", archived_at__isnull=True) | models.Q(status="archived", archived_at__isnull=False)),
            name="institution_status_timestamp",
        )]

    def clean_fields(self, exclude=None):
        # Normalize before field and unique validation, including full_clean().
        if isinstance(self.code, str):
            self.code = self.code.strip().upper()
        if self.status == self.Status.ARCHIVED:
            self.archived_at = self.archived_at or timezone.now()
        elif self.status == self.Status.ACTIVE:
            self.archived_at = None
        super().clean_fields(exclude=exclude)

    def save(self, *args, **kwargs):
        self.full_clean()
        if kwargs.get("update_fields"):
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"code", "archived_at", "updated_at"}
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.code


class InstitutionMembership(models.Model):
    class Role(models.TextChoices):
        ADMIN = "institution_admin", "Institution administrator"
        TEACHER = "teacher", "Teacher"
        STUDENT = "student", "Student"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        DEACTIVATED = "deactivated", "Deactivated"

    institution = models.ForeignKey(Institution, on_delete=models.PROTECT, related_name="memberships")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="institution_memberships")
    institutional_role = models.CharField(max_length=24, choices=Role.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    student_identifier = models.CharField(max_length=64, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["institution", "user"], name="membership_institution_user"),
            models.UniqueConstraint(fields=["institution", "student_identifier"], name="membership_student_identifier"),
            models.CheckConstraint(check=models.Q(institutional_role__in=["institution_admin", "teacher", "student"]), name="membership_valid_role"),
            models.CheckConstraint(check=models.Q(student_identifier__isnull=True) | ~models.Q(student_identifier=""), name="membership_identifier_not_empty"),
            models.CheckConstraint(check=(models.Q(status="active", deactivated_at__isnull=True) | models.Q(status="deactivated", deactivated_at__isnull=False)), name="membership_status_timestamp"),
        ]
        indexes = [models.Index(fields=["institution", "status", "institutional_role"], name="membership_scope_role")]

    def clean_fields(self, exclude=None):
        # A case-insensitive local identifier policy, consistent across databases.
        if isinstance(self.student_identifier, str):
            self.student_identifier = self.student_identifier.strip().upper() or None
        if self.status == self.Status.DEACTIVATED:
            self.deactivated_at = self.deactivated_at or timezone.now()
        elif self.status == self.Status.ACTIVE:
            self.deactivated_at = None
        super().clean_fields(exclude=exclude)

    def save(self, *args, **kwargs):
        previous = type(self).objects.filter(pk=self.pk).values("institution_id", "user_id").first() if self.pk else None
        if previous and any(previous[key] != getattr(self, key) for key in previous) and AssessmentParticipation.objects.filter(enrollment__membership_id=self.pk).exists():
            raise ValidationError("Membership identity referenced by assessment evidence cannot be reassigned.")
        self.full_clean()
        if kwargs.get("update_fields"):
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"student_identifier", "deactivated_at"}
        return super().save(*args, **kwargs)


class AcademicResourceOwnership(models.Model):
    class Resource(models.TextChoices):
        TERMS = "academic_terms", "Academic terms"
        OFFERINGS = "course_offerings", "Course offerings"
        ASSESSMENTS = "assessment_definitions", "Assessment definitions"
        ATTEMPTS = "assessment_attempts", "Assessment attempts"
        RESULTS = "assessment_results", "Assessment results"

    class Ownership(models.TextChoices):
        UNCONFIGURED = "unconfigured", "Unconfigured"
        LOCAL = "local", "Local"
        EXTERNAL = "external", "External"

    institution = models.ForeignKey(Institution, on_delete=models.PROTECT, related_name="academic_ownership")
    resource = models.CharField(max_length=32, choices=Resource.choices)
    ownership = models.CharField(max_length=16, choices=Ownership.choices, default=Ownership.UNCONFIGURED)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["institution", "resource"], name="ownership_institution_resource"),
            models.CheckConstraint(check=models.Q(resource__in=["academic_terms", "course_offerings", "assessment_definitions", "assessment_attempts", "assessment_results"]), name="ownership_valid_resource"),
            models.CheckConstraint(check=models.Q(ownership__in=["unconfigured", "local", "external"]), name="ownership_valid_state"),
        ]

    def clean(self):
        if self.pk and self.ownership != "external" and AcademicResourceSourceBinding.objects.filter(ownership_id=self.pk).exists():
            raise ValidationError("Explicitly unbind the authoritative source before changing ownership.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class AuditEventQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Audit events are append-only.")

    def delete(self):
        raise ValidationError("Audit events are append-only.")

    def bulk_update(self, *args, **kwargs):
        raise ValidationError("Audit events are append-only.")

    def bulk_create(self, *args, **kwargs):
        raise ValidationError("Create validated audit events individually.")


class AuditEvent(models.Model):
    institution = models.ForeignKey(Institution, on_delete=models.PROTECT, related_name="audit_events", null=True, blank=True)
    actor = models.ForeignKey(User, on_delete=models.PROTECT, related_name="institutional_audit_events", null=True, blank=True)
    service_principal = models.ForeignKey("api.ServicePrincipal", on_delete=models.PROTECT, null=True, blank=True, related_name="audit_events")
    action = models.CharField(max_length=64, validators=[RegexValidator(r"\A[a-z][a-z0-9_.]*\Z")])
    object_type = models.CharField(max_length=32, validators=[RegexValidator(r"\A[a-z][a-z0-9_]*\Z")])
    object_id = models.CharField(max_length=64, validators=[RegexValidator(r"\A[A-Za-z0-9_-]+\Z")])
    timestamp = models.DateTimeField(auto_now_add=True)
    request_id = models.UUIDField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    objects = AuditEventQuerySet.as_manager()

    class Meta:
        indexes = [models.Index(fields=["institution", "timestamp"], name="audit_institution_time")]
        constraints = [models.CheckConstraint(check=models.Q(actor__isnull=False, service_principal__isnull=True) | models.Q(actor__isnull=True, service_principal__isnull=False), name="audit_exactly_one_actor")]

    def clean(self):
        # No free-form payloads: expand this allowlist only for reviewed actions.
        id_keys = {"academic_term_id", "course_offering_id", "membership_id", "source_id", "previous_source_id", "source_record_id", "target_id", "previous_target_id", "principal_id", "ingestion_item_id", "review_id", "revision_id", "assessment_revision_id"}
        history_keys = {"previous_enabled", "enabled"} if self.action == "award.history.policy_changed" else set()
        if history_keys and (not isinstance(self.metadata, dict) or set(self.metadata) != history_keys
                             or any(type(self.metadata[key]) is not bool for key in history_keys)):
            raise ValidationError({"metadata": "History policy audit requires two explicit boolean values."})
        publication_keys = set()
        if self.action == "award.publication_authority.issued":
            date_keys = {"starts_at", "expires_at", "previous_starts_at", "previous_expires_at", "previous_revoked_at"}
            publication_keys = date_keys | {"previous_decision_reference"}
            if not isinstance(self.metadata, dict) or set(self.metadata) != publication_keys | {"membership_id", "course_offering_id"}:
                raise ValidationError({"metadata": "Publication authority audit requires its exact approved fields."})
            try:
                dates = {key: parse_datetime(self.metadata[key]) if self.metadata[key] is not None else None for key in date_keys}
            except (ValueError, TypeError):
                raise ValidationError({"metadata": "Publication authority audit requires valid timestamp values."}) from None
            if (not dates["starts_at"] or not dates["expires_at"]
                    or any(value is not None and timezone.is_naive(value) for value in dates.values())
                    or dates["expires_at"] <= dates["starts_at"]
                    or any(self.metadata[key] is not None and value is None for key, value in dates.items())):
                raise ValidationError({"metadata": "Publication authority audit requires a timezone-aware interval."})
            reference = self.metadata["previous_decision_reference"]
            if reference is not None and (not isinstance(reference, str) or not 0 < len(reference) <= 128):
                raise ValidationError({"metadata": "Invalid previous publication decision reference."})
        proposal_keys = set()
        if self.action == "moodle.structure.accepted":
            proposal_keys = {"moodle_course_id", "moodle_identity", "typed_reference", "proposal_digest",
                             "mapping_version", "observation_time"}
            if not isinstance(self.metadata, dict) or set(self.metadata) != proposal_keys | {"source_id"}:
                raise ValidationError({"metadata": "Structure audit requires the exact proposal reference."})
            values = self.metadata
            strings = {"moodle_course_id": r"[1-9][0-9]{0,18}",
                       "moodle_identity": r"(?:(?:quiz|assign):)?[1-9][0-9]{0,18}",
                       "proposal_digest": r"[a-f0-9]{64}"}
            if (any(not isinstance(values[key], str) or not re.fullmatch(pattern, values[key])
                    for key, pattern in strings.items())
                    or any(type(values[key]) is not int or values[key] <= 0
                           for key in ("typed_reference", "mapping_version"))):
                raise ValidationError({"metadata": "Invalid Moodle structure proposal reference."})
            try:
                observed = parse_datetime(values["observation_time"])
            except (TypeError, ValueError):
                observed = None
            if not observed or timezone.is_naive(observed):
                raise ValidationError({"metadata": "Structure observations require an aware retrieval time."})
        if not isinstance(self.metadata, dict) or set(self.metadata) - (history_keys | publication_keys | proposal_keys | {"institutional_role", "resource", "ownership", "previous_ownership"} | id_keys):
            raise ValidationError({"metadata": "Unsupported audit metadata; never include credentials or record contents."})
        if self.service_principal_id and self.service_principal.source.institution_id != self.institution_id:
            raise ValidationError("Service audit actor must belong to the event institution.")
        if "institutional_role" in self.metadata and self.metadata["institutional_role"] not in InstitutionMembership.Role.values:
            raise ValidationError({"metadata": "Invalid institutional role metadata."})
        if "resource" in self.metadata and self.metadata["resource"] not in AcademicResourceOwnership.Resource.values:
            raise ValidationError({"metadata": "Invalid academic ownership resource."})
        for key in ("ownership", "previous_ownership"):
            if key in self.metadata and self.metadata[key] not in AcademicResourceOwnership.Ownership.values:
                raise ValidationError({"metadata": "Invalid academic ownership state."})
        for key in id_keys & self.metadata.keys():
            if type(self.metadata[key]) is not int or self.metadata[key] <= 0:
                raise ValidationError({"metadata": "Audit references must be positive integer IDs."})

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Audit events are append-only.")
        self.full_clean()
        kwargs["force_insert"] = True
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Audit events are append-only.")


class AcademicStatus(models.TextChoices):
    PLANNED = "planned", "Planned"
    OPEN = "open", "Open"
    CLOSED = "closed", "Closed"
    ARCHIVED = "archived", "Archived"


class AcademicTerm(models.Model):
    Status = AcademicStatus
    institution = models.ForeignKey(Institution, on_delete=models.PROTECT, related_name="academic_terms")
    code = models.CharField(max_length=32, validators=[RegexValidator(r"\A[A-Z0-9][A-Z0-9_-]*\Z")])
    name = models.CharField(max_length=200)
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=16, choices=AcademicStatus.choices, default=AcademicStatus.PLANNED)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["institution", "code"], name="term_institution_code"),
            models.CheckConstraint(check=models.Q(end_date__gte=models.F("start_date")), name="term_date_order"),
            models.CheckConstraint(check=models.Q(status__in=AcademicStatus.values), name="term_valid_status"),
        ]
        indexes = [models.Index(fields=["institution", "status"], name="term_institution_status")]

    def clean_fields(self, exclude=None):
        if isinstance(self.code, str):
            self.code = self.code.strip().upper()
        super().clean_fields(exclude=exclude)

    def save(self, *args, **kwargs):
        previous = type(self).objects.filter(pk=self.pk).values("institution_id").first() if self.pk else None
        if previous and previous["institution_id"] != self.institution_id and AssessmentParticipation.objects.filter(definition__course_offering__academic_term_id=self.pk).exists():
            raise ValidationError("A term containing assessment evidence cannot change institution.")
        self.full_clean()
        if kwargs.get("update_fields"):
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"code", "updated_at"}
        return super().save(*args, **kwargs)


class CourseOffering(models.Model):
    Status = AcademicStatus
    academic_term = models.ForeignKey(AcademicTerm, on_delete=models.PROTECT, related_name="course_offerings")
    course_code = models.CharField(max_length=32, validators=[RegexValidator(r"\A[A-Z0-9][A-Z0-9_-]*\Z")])
    title = models.CharField(max_length=200)
    section = models.CharField(max_length=32, validators=[RegexValidator(r"\A[A-Z0-9][A-Z0-9_-]*\Z")])
    status = models.CharField(max_length=16, choices=AcademicStatus.choices, default=AcademicStatus.PLANNED)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["academic_term", "course_code", "section"], name="offering_term_code_section"),
            models.CheckConstraint(check=models.Q(status__in=AcademicStatus.values), name="offering_valid_status"),
        ]
        indexes = [models.Index(fields=["academic_term", "status"], name="offering_term_status")]

    def clean_fields(self, exclude=None):
        for field in ("course_code", "section"):
            value = getattr(self, field)
            if isinstance(value, str):
                setattr(self, field, value.strip().upper())
        super().clean_fields(exclude=exclude)

    def save(self, *args, **kwargs):
        previous = type(self).objects.filter(pk=self.pk).values("academic_term_id").first() if self.pk else None
        if previous and previous["academic_term_id"] != self.academic_term_id and AssessmentParticipation.objects.filter(definition__course_offering_id=self.pk).exists():
            raise ValidationError("An offering referenced by assessment evidence cannot change term.")
        self.full_clean()
        if kwargs.get("update_fields"):
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"course_code", "section", "updated_at"}
        return super().save(*args, **kwargs)


def _validate_participation(instance, required_role):
    if not instance.course_offering_id or not instance.membership_id:
        return  # Field validation reports missing references.
    try:
        membership = InstitutionMembership.objects.select_related("user").get(pk=instance.membership_id)
        offering = CourseOffering.objects.select_related("academic_term").get(pk=instance.course_offering_id)
    except (InstitutionMembership.DoesNotExist, CourseOffering.DoesNotExist):
        raise ValidationError("Membership or course offering does not exist.")
    if membership.institution_id != offering.academic_term.institution_id:
        raise ValidationError("Membership belongs to a different institution.")
    if instance.status == "active" and (membership.institutional_role != required_role or membership.status != "active" or not membership.user.is_active):
        raise ValidationError("An active user and membership with the required institutional role are required.")


class TeacherAssignment(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"

    course_offering = models.ForeignKey(CourseOffering, on_delete=models.PROTECT, related_name="teacher_assignments")
    membership = models.ForeignKey(InstitutionMembership, on_delete=models.PROTECT, related_name="teacher_assignments")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    assigned_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["course_offering", "membership"], name="teacher_offering_membership"),
            models.CheckConstraint(check=models.Q(status="active", revoked_at__isnull=True) | models.Q(status="revoked", revoked_at__isnull=False), name="teacher_status_timestamp"),
        ]
        indexes = [models.Index(fields=["membership", "status"], name="teacher_membership_status")]

    def clean_fields(self, exclude=None):
        if self.status == self.Status.REVOKED:
            self.revoked_at = self.revoked_at or timezone.now()
        elif self.status == self.Status.ACTIVE:
            self.revoked_at = None
        super().clean_fields(exclude=exclude)

    def clean(self):
        _validate_participation(self, InstitutionMembership.Role.TEACHER)

    def save(self, *args, **kwargs):
        self.full_clean()
        if kwargs.get("update_fields"):
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"revoked_at"}
        return super().save(*args, **kwargs)


class Enrollment(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        WITHDRAWN = "withdrawn", "Withdrawn"
        COMPLETED = "completed", "Completed"

    course_offering = models.ForeignKey(CourseOffering, on_delete=models.PROTECT, related_name="enrollments")
    membership = models.ForeignKey(InstitutionMembership, on_delete=models.PROTECT, related_name="enrollments")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    enrolled_at = models.DateTimeField(auto_now_add=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["course_offering", "membership"], name="enrollment_offering_membership"),
            models.CheckConstraint(check=models.Q(status__in=["active", "completed"], withdrawn_at__isnull=True) | models.Q(status="withdrawn", withdrawn_at__isnull=False), name="enrollment_status_timestamp"),
        ]
        indexes = [models.Index(fields=["membership", "status"], name="enrollment_membership_status"), models.Index(fields=["course_offering", "status"], name="enrollment_offering_status")]

    def clean_fields(self, exclude=None):
        if self.status == self.Status.WITHDRAWN:
            self.withdrawn_at = self.withdrawn_at or timezone.now()
        elif self.status in (self.Status.ACTIVE, self.Status.COMPLETED):
            self.withdrawn_at = None
        super().clean_fields(exclude=exclude)

    def clean(self):
        _validate_participation(self, InstitutionMembership.Role.STUDENT)

    def save(self, *args, **kwargs):
        previous = type(self).objects.filter(pk=self.pk).values("membership_id", "course_offering_id").first() if self.pk else None
        if previous and any(previous[key] != getattr(self, key) for key in previous) and AssessmentParticipation.objects.filter(enrollment_id=self.pk).exists():
            raise ValidationError("Enrollment identity referenced by assessment evidence cannot be reassigned.")
        self.full_clean()
        if kwargs.get("update_fields"):
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"withdrawn_at"}
        return super().save(*args, **kwargs)


class IntegrationSource(models.Model):
    """A configured namespace, not a connector or a claim of connectivity."""
    class Category(models.TextChoices):
        SIS = "sis", "SIS"
        LMS = "lms", "LMS"
        OTHER = "other", "Other academic system"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active configuration"
        INACTIVE = "inactive", "Inactive configuration"
        RETIRED = "retired", "Retired"

    institution = models.ForeignKey(Institution, on_delete=models.PROTECT, related_name="integration_sources")
    namespace = models.CharField(max_length=64, validators=[RegexValidator(r"\A[a-z0-9][a-z0-9_-]*\Z")])
    display_name = models.CharField(max_length=200)
    category = models.CharField(max_length=8, choices=Category.choices)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["institution", "namespace"], name="source_institution_namespace"),
            models.CheckConstraint(check=models.Q(category__in=["sis", "lms", "other"]), name="source_valid_category"),
            models.CheckConstraint(check=models.Q(status__in=["active", "inactive", "retired"]), name="source_valid_status"),
        ]

    def clean(self):
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).values("institution_id", "namespace").first()
            if previous and (previous["institution_id"] != self.institution_id or previous["namespace"] != self.namespace):
                raise ValidationError("A source's institution and namespace cannot be replaced.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class AcademicResourceSourceBinding(models.Model):
    ownership = models.OneToOneField(AcademicResourceOwnership, on_delete=models.PROTECT, related_name="source_binding")
    source = models.ForeignKey(IntegrationSource, on_delete=models.PROTECT, related_name="resource_bindings")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        if self.ownership_id and self.source_id:
            policy = AcademicResourceOwnership.objects.get(pk=self.ownership_id)
            source = IntegrationSource.objects.get(pk=self.source_id)
            if policy.ownership != "external" or policy.institution_id != source.institution_id:
                raise ValidationError("An external policy and source in the same institution are required.")
            if source.status != IntegrationSource.Status.ACTIVE:
                raise ValidationError("An active source configuration is required.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


def external_identity_key(source_context, external_id):
    """Exact UTF-8 identity: independent of database collation and delimiters."""
    for value, empty_allowed in [(source_context, True), (external_id, False)]:
        if not isinstance(value, str) or len(value) > 255 or (not empty_allowed and not value.strip()) or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValidationError("External references must be bounded text without control characters.")
    try:
        encoded = json.dumps([source_context, external_id], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except UnicodeError:
        raise ValidationError("External references must be valid Unicode text.") from None
    return hashlib.sha256(encoded).hexdigest()


class ExternalSourceRecord(models.Model):
    """Opaque reference and provenance metadata; registration is not an import."""
    class EntityType(models.TextChoices):
        MEMBERSHIP = "membership", "Institution membership"
        TERM = "academic_term", "Academic term"
        OFFERING = "course_offering", "Course offering"
        ATTEMPT = "attempt", "Non-operational assessment attempt"
        RESULT = "result", "Non-operational assessment result"

    class ProvenanceStatus(models.TextChoices):
        UNRESOLVED = "unresolved", "No observed source evidence"
        UNVERIFIED = "unverified", "Observed, unverified"
        VERIFIED = "verified", "Observed, verified"

    source = models.ForeignKey(IntegrationSource, on_delete=models.PROTECT, related_name="external_records")
    entity_type = models.CharField(max_length=16, choices=EntityType.choices)
    source_context = models.CharField(max_length=255, blank=True, default="")
    external_id = models.CharField(max_length=255)
    identity_key = models.CharField(max_length=64, editable=False)
    provenance_status = models.CharField(max_length=12, choices=ProvenanceStatus.choices, default=ProvenanceStatus.UNRESOLVED)
    source_updated_at = models.DateTimeField(null=True, blank=True)
    retrieved_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    source_revision = models.CharField(max_length=128, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["source", "entity_type", "identity_key"], name="external_source_type_identity"),
            models.CheckConstraint(check=models.Q(entity_type__in=["membership", "academic_term", "course_offering", "attempt", "result"]), name="external_valid_entity"),
            models.CheckConstraint(check=(
                models.Q(provenance_status="unresolved", retrieved_at__isnull=True, processed_at__isnull=True, source_updated_at__isnull=True, source_revision="") |
                (models.Q(provenance_status__in=["unverified", "verified"], retrieved_at__isnull=False, processed_at__isnull=False) & models.Q(processed_at__gte=models.F("retrieved_at")))
            ), name="external_provenance_observation"),
        ]

    def clean_fields(self, exclude=None):
        self.identity_key = external_identity_key(self.source_context, self.external_id)
        super().clean_fields(exclude=exclude)

    def clean(self):
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).values("source_id", "entity_type", "source_context", "external_id").first()
            if previous and any(previous[key] != getattr(self, key) for key in previous):
                raise ValidationError("External reference identity is immutable; register a separate reference.")
            observed_fields = ["provenance_status", "source_updated_at", "retrieved_at", "processed_at", "source_revision"]
            observed = type(self).objects.filter(pk=self.pk).values(*observed_fields).first()
            referenced = (AcademicRecordProvenance.objects.filter(source_record_id=self.pk).exists() or self.ingestion_items.exists() or self.ingestion_revisions.exists()
                          or self.assessmentattemptrevision_observations.exists() or self.assessmentresultrevision_observations.exists())
            if observed and referenced and any(observed[key] != getattr(self, key) for key in observed_fields):
                raise ValidationError("Referenced provenance cannot be silently rewritten; a revision workflow is required.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class ExternalIdentityBase(models.Model):
    """Typed FK targets; no unrestricted content-type/object-ID relation."""
    record = models.OneToOneField(ExternalSourceRecord, on_delete=models.PROTECT, related_name="%(class)s")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

    def clean(self):
        if self.record_id and self.target_id:
            reference = ExternalSourceRecord.objects.select_related("source").get(pk=self.record_id)
            target = type(self)._meta.get_field("target").remote_field.model.objects.get(pk=self.target_id)
            institution_id = target.academic_term.institution_id if isinstance(target, CourseOffering) else target.institution_id
            if reference.entity_type != self.ENTITY_TYPE or reference.source.institution_id != institution_id:
                raise ValidationError("The external entity type and target institution must match.")
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).values("record_id", "target_id").first()
            if previous and any(previous[key] != getattr(self, key) for key in previous):
                raise ValidationError("Mapping replacement requires the explicit authorized reassignment service.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class ExternalMembershipIdentity(ExternalIdentityBase):
    ENTITY_TYPE = ExternalSourceRecord.EntityType.MEMBERSHIP
    target = models.ForeignKey(InstitutionMembership, on_delete=models.PROTECT, related_name="external_identities")


class ExternalTermIdentity(ExternalIdentityBase):
    ENTITY_TYPE = ExternalSourceRecord.EntityType.TERM
    target = models.ForeignKey(AcademicTerm, on_delete=models.PROTECT, related_name="external_identities")


class ExternalOfferingIdentity(ExternalIdentityBase):
    ENTITY_TYPE = ExternalSourceRecord.EntityType.OFFERING
    target = models.ForeignKey(CourseOffering, on_delete=models.PROTECT, related_name="external_identities")


class AcademicRecordProvenance(models.Model):
    """Explicit origin statement; absence is unknown. No automatic backfill.

    Five protected typed targets plus an exactly-one CHECK retain referential
    integrity. Future ingestion must establish observed provenance deliberately;
    operator mapping alone never inserts this record.
    """
    class Origin(models.TextChoices):
        UNKNOWN = "unknown", "Unknown"
        LOCAL = "local", "Explicit local origin"
        IMPORTED = "imported", "Observed external origin"

    institution = models.ForeignKey(Institution, on_delete=models.PROTECT, related_name="record_provenance")
    membership = models.OneToOneField(InstitutionMembership, on_delete=models.PROTECT, null=True, blank=True, related_name="provenance")
    academic_term = models.OneToOneField(AcademicTerm, on_delete=models.PROTECT, null=True, blank=True, related_name="provenance")
    course_offering = models.OneToOneField(CourseOffering, on_delete=models.PROTECT, null=True, blank=True, related_name="provenance")
    assessment_attempt = models.OneToOneField("api.AssessmentAttempt", on_delete=models.PROTECT, null=True, blank=True, related_name="provenance")
    assessment_result = models.OneToOneField("api.AssessmentResult", on_delete=models.PROTECT, null=True, blank=True, related_name="provenance")
    origin = models.CharField(max_length=8, choices=Origin.choices, default=Origin.UNKNOWN)
    source_record = models.ForeignKey(ExternalSourceRecord, on_delete=models.PROTECT, null=True, blank=True, related_name="provenance_statements")
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(check=(
                models.Q(membership__isnull=False, academic_term__isnull=True, course_offering__isnull=True, assessment_attempt__isnull=True, assessment_result__isnull=True) |
                models.Q(membership__isnull=True, academic_term__isnull=False, course_offering__isnull=True, assessment_attempt__isnull=True, assessment_result__isnull=True) |
                models.Q(membership__isnull=True, academic_term__isnull=True, course_offering__isnull=False, assessment_attempt__isnull=True, assessment_result__isnull=True) |
                models.Q(membership__isnull=True, academic_term__isnull=True, course_offering__isnull=True, assessment_attempt__isnull=False, assessment_result__isnull=True) |
                models.Q(membership__isnull=True, academic_term__isnull=True, course_offering__isnull=True, assessment_attempt__isnull=True, assessment_result__isnull=False)
            ), name="provenance_exactly_one_target"),
            models.CheckConstraint(check=(models.Q(origin="imported", source_record__isnull=False) | models.Q(origin__in=["unknown", "local"], source_record__isnull=True)), name="provenance_origin_source"),
        ]

    def clean(self):
        targets = [("membership", self.membership_id, ExternalMembershipIdentity),
                   ("academic_term", self.academic_term_id, ExternalTermIdentity),
                   ("course_offering", self.course_offering_id, ExternalOfferingIdentity),
                   ("assessment_attempt", self.assessment_attempt_id, ExternalAttemptIdentity),
                   ("assessment_result", self.assessment_result_id, ExternalResultIdentity)]
        selected = [(name, pk, model) for name, pk, model in targets if pk is not None]
        if len(selected) != 1:
            raise ValidationError("Select exactly one typed provenance target.")
        name, pk, mapping_model = selected[0]
        target = getattr(self, name)
        scope_id = target.academic_term.institution_id if name == "course_offering" else target.institution_id
        if scope_id != self.institution_id:
            raise ValidationError("Provenance target belongs to another institution.")
        if self.origin == "imported" and self.source_record_id:
            record = ExternalSourceRecord.objects.select_related("source").get(pk=self.source_record_id)
            if record.source.institution_id != self.institution_id or record.provenance_status == "unresolved" or not mapping_model.objects.filter(record=record, target_id=pk).exists():
                raise ValidationError("Imported origin requires observed provenance and its matching typed mapping.")

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Origin statements cannot be silently relabelled; revision workflow is not implemented.")
        self.full_clean()
        return super().save(*args, **kwargs)


# Models are split by domain for readability; Django registers them in this app.
from .browser_session_models import BrowserRefreshSession  # noqa: E402,F401
from .ingestion_models import ServicePrincipal, IngestionRun, IngestionItem, IngestionReview, ProvenanceRevision  # noqa: E402,F401
from .assessment_models import AssessmentDefinition, AssessmentDefinitionRevision, AcademicCapabilityGrant  # noqa: E402,F401
from .designation_models import AcademicAuthorityDesignation, DesignationEvidence, DesignationRecordEvent  # noqa: E402,F401
from .student_assessment_models import AssessmentParticipation, AssessmentAttempt, AssessmentAttemptRevision, AssessmentResult, AssessmentResultRevision, ExternalAttemptIdentity, ExternalResultIdentity  # noqa: E402,F401
from .evidence_review_models import (ExternalAssessmentDefinitionIdentity, EvidenceReviewAuthority,
    MoodleEvidenceObservation, MoodleEvidenceReview, MoodleEvidenceApplicationReservation)  # noqa: E402,F401
from .source_review_models import (MoodleSourceReviewDecision, MoodleSourceReviewPacket,
    MoodleSourceReviewReceipt)  # noqa: E402,F401
from .intervention_models import AcademicIntervention, AcademicInterventionEvent  # noqa: E402,F401
from .notification_models import TeacherNotification, TeacherNotificationRead  # noqa: E402,F401
from .publication_models import (AcademicPublicationGrant, GradePublicationEvent, IntegratedGradePublicationLink, StudentFeedback,
    StudentFeedbackRevision, FeedbackPublicationEvent)  # noqa: E402,F401
from .mapping_batch_models import (MappingBatchAuthorization, MappingBatchAttestation,
    ExternalEnrollmentIdentity, ExternalTeacherRoleIdentity)  # noqa: E402,F401
from .integrated_receipt_models import (IntegratedEvidenceIntake, IntegratedCourseReceipt,
    IntegratedResultObservation, IntegratedEvidenceReviewDecision, IntegratedInstitutionDecisionLock)  # noqa: E402,F401
from .integrated_application_models import (IntegratedAcademicOwnershipPolicy, IntegratedCanonicalApplication,
    IntegratedCanonicalApplicationItem)  # noqa: E402,F401
from .award_models import AwardGradeUpdate, AwardSemesterReceipt, AwardSliceReceipt, AwardSyncReceipt  # noqa: E402,F401
from .award_support_models import AwardSupportMessage, AwardSupportRead  # noqa: E402,F401
from .award_goal_models import AwardPrivateGoal  # noqa: E402,F401

from .award_admin_models import AcademicDepartment, CourseOfferingDepartment  # noqa: E402,F401
from .award_paper_models import AwardLocalPaperRoster, AwardPaperAssessment, AwardPaperItem, AwardPaperReceipt  # noqa: E402,F401
from .award_management_models import AwardHistorySharingPolicy, AwardSupportActivity  # noqa: E402,F401

from .award_schedule_models import (  # noqa: E402,F401
    AwardAcademicReminder, AwardClassException, AwardClassSession, AwardReminderPreference, AwardScheduleReceipt,
)
from .managed_moodle_models import (ManagedMoodleAutomationPolicy, ManagedMoodleAutomationRun, ManagedMoodleConnection, ManagedMoodleEvidenceObservation,  # noqa: E402,F401
                                   ManagedMoodleEvidencePolicy, ManagedMoodleImportedRevision, ManagedMoodlePublicationProof,
                                   ManagedMoodleSyncCommit, ManagedMoodleSyncPreview)

from .onboarding_models import InstitutionManagedAccount, InstitutionOnboarding  # noqa: E402,F401
from .sis_models import SimulatedSisConnection, SimulatedSisReceipt  # noqa: E402,F401
