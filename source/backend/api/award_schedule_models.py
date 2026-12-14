"""Canonical fictional schedule versions and student-owned reminder delivery state."""
from django.db import models

from .evidence_review_models import EvidenceHistory


class AwardScheduleReceipt(EvidenceHistory):
    semester = models.ForeignKey("api.AwardSemesterReceipt", on_delete=models.PROTECT)
    term = models.ForeignKey("api.AcademicTerm", on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    digest = models.CharField(max_length=64)
    timezone = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("semester", "version"), name="award_schedule_version_once")]


class AwardClassSession(EvidenceHistory):
    receipt = models.ForeignKey(AwardScheduleReceipt, on_delete=models.PROTECT, related_name="sessions")
    offering = models.ForeignKey("api.CourseOffering", on_delete=models.PROTECT)
    source_ref = models.CharField(max_length=80)
    weekday = models.PositiveSmallIntegerField()
    starts = models.TimeField()
    ends = models.TimeField()
    effective_from = models.DateField()
    effective_to = models.DateField()
    room = models.CharField(max_length=120, blank=True)
    kind = models.CharField(max_length=32, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("receipt", "source_ref"), name="award_class_source_once"),
            models.CheckConstraint(check=models.Q(weekday__lte=6), name="award_class_valid_weekday"),
            models.CheckConstraint(check=models.Q(starts__lt=models.F("ends")), name="award_class_valid_hours"),
            models.CheckConstraint(check=models.Q(effective_from__lte=models.F("effective_to")), name="award_class_valid_dates"),
        ]


class AwardClassException(EvidenceHistory):
    class Status(models.TextChoices):
        CANCELLED = "cancelled", "Cancelled"
        RESCHEDULED = "rescheduled", "Rescheduled"

    session = models.ForeignKey(AwardClassSession, on_delete=models.PROTECT, related_name="exceptions")
    nominal_date = models.DateField()
    status = models.CharField(max_length=16, choices=Status.choices)
    replacement_date = models.DateField(null=True, blank=True)
    starts = models.TimeField(null=True, blank=True)
    ends = models.TimeField(null=True, blank=True)
    room = models.CharField(max_length=120, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("session", "nominal_date"), name="award_class_exception_once"),
            models.CheckConstraint(
                check=models.Q(status="cancelled", replacement_date__isnull=True, starts__isnull=True, ends__isnull=True)
                | models.Q(status="rescheduled", replacement_date__isnull=False, starts__isnull=False,
                           ends__isnull=False, starts__lt=models.F("ends")),
                name="award_class_exception_values",
            ),
        ]


class AwardReminderPreference(models.Model):
    learner = models.OneToOneField("api.InstitutionMembership", on_delete=models.PROTECT)
    assessment = models.BooleanField(default=True)
    examination = models.BooleanField(default=True)
    upcoming_class = models.BooleanField(default=True)


class AwardAcademicReminder(models.Model):
    learner = models.ForeignKey("api.InstitutionMembership", on_delete=models.PROTECT)
    fingerprint = models.CharField(max_length=64)
    checkpoint = models.CharField(max_length=32)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("learner", "fingerprint"), name="award_reminder_event_once")]
