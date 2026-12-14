"""Explicit student releases. Evidence revision metadata does not grant visibility."""
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from .evidence_review_models import EvidenceHistory


class AcademicPublicationGrant(models.Model):
    membership = models.ForeignKey("api.InstitutionMembership", on_delete=models.PROTECT)
    offering = models.ForeignKey("api.CourseOffering", on_delete=models.PROTECT)
    decision_reference = models.CharField(max_length=128)
    starts_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("membership", "offering"), name="pub_grant_membership_offering"),
            models.CheckConstraint(condition=models.Q(expires_at__gt=models.F("starts_at")),
                                   name="pub_grant_nonempty_interval"),
        ]

    def clean(self):
        if self.membership_id and self.offering_id and (
            self.membership.institution_id != self.offering.academic_term.institution_id
            or self.membership.institutional_role != "teacher"
        ):
            raise ValidationError("Publication authority requires a teacher in this offering's institution.")
        if not self.decision_reference.strip():
            raise ValidationError("An explicit publication-authority decision reference is required.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


def lineage_constraint(name):
    return models.CheckConstraint(
        condition=models.Q(sequence=1, previous__isnull=True) |
                  models.Q(sequence__gt=1, previous__isnull=False), name=name,
    )


class PublicationEvent(EvidenceHistory):
    class Action(models.TextChoices):
        RELEASE = "release", "Release"
        WITHDRAW = "withdraw", "Withdraw"

    publisher = models.ForeignKey("api.InstitutionMembership", on_delete=models.PROTECT)
    grant = models.ForeignKey(AcademicPublicationGrant, on_delete=models.PROTECT)
    authority_reference = models.CharField(max_length=128)
    action = models.CharField(max_length=8, choices=Action.choices)
    sequence = models.PositiveIntegerField()
    request_id = models.UUIDField(unique=True)
    reason = models.CharField(max_length=500)

    class Meta:
        abstract = True

    def validate_transition(self, *, stream, owner_field, enrollment):
        if (self.grant.membership_id != self.publisher_id or self.grant.offering_id != enrollment.course_offering_id
                or self.publisher.institution_id != enrollment.membership.institution_id):
            raise ValidationError("Publication authority crosses academic scope.")
        if self.previous_id and (
            getattr(self.previous, owner_field) != stream or self.previous.sequence + 1 != self.sequence
        ):
            raise ValidationError("Publication must follow its own immediate predecessor.")
        if self.action == self.Action.WITHDRAW and (
            not self.previous_id or self.previous.action != self.Action.RELEASE
            or self.previous.revision_id != self.revision_id
        ):
            raise ValidationError("Withdrawal must identify the effective released revision.")


class GradePublicationEvent(PublicationEvent):
    publisher = models.ForeignKey("api.InstitutionMembership", on_delete=models.PROTECT, null=True, blank=True)
    grant = models.ForeignKey(AcademicPublicationGrant, on_delete=models.PROTECT, null=True, blank=True)
    source_policy = models.ForeignKey("api.ManagedMoodleAutomationPolicy", on_delete=models.PROTECT, null=True, blank=True)
    result = models.ForeignKey("api.AssessmentResult", on_delete=models.PROTECT)
    revision = models.ForeignKey("api.AssessmentResultRevision", on_delete=models.PROTECT)
    previous = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("result", "sequence"), name="grade_pub_result_sequence"),
            lineage_constraint("grade_pub_lineage"),
            models.CheckConstraint(condition=(
                models.Q(source_policy__isnull=True, publisher__isnull=False, grant__isnull=False)
                | models.Q(source_policy__isnull=False, publisher__isnull=True, grant__isnull=True)
            ), name="grade_pub_exact_authority"),
            models.CheckConstraint(condition=models.Q(action__in=("release", "withdraw")),
                                   name="grade_pub_action_valid"),
        ]

    def clean(self):
        if self.source_policy_id and self.result_id and self.revision_id:
            policy = self.source_policy
            enrollment = self.result.participation.enrollment
            if (self.result_id != self.revision.result_id or policy.mode != "automatic"
                    or policy.connection.institution_id != enrollment.membership.institution_id
                    or policy.course.target_id != enrollment.course_offering_id
                    or self.revision.origin != "imported"):
                raise ValidationError("Source publication policy crosses academic scope.")
            if self.previous_id and (
                not self.previous.source_policy_id or self.previous.result_id != self.result_id
                or self.previous.sequence + 1 != self.sequence
            ):
                raise ValidationError("Source publication requires its own ledger lineage.")
            if self.action == self.Action.WITHDRAW and (
                not self.previous_id or self.previous.action != self.Action.RELEASE
                or self.previous.revision_id != self.revision_id
            ):
                raise ValidationError("Withdrawal requires the active source-managed revision.")
        if self.result_id and self.revision_id and self.grant_id and self.publisher_id:
            if self.revision.result_id != self.result_id:
                raise ValidationError("The released revision belongs to a different result.")
            self.validate_transition(stream=self.result_id, owner_field="result_id",
                                     enrollment=self.result.participation.enrollment)


class IntegratedGradePublicationLink(EvidenceHistory):
    event = models.OneToOneField(GradePublicationEvent, on_delete=models.PROTECT)
    application_item = models.ForeignKey("api.IntegratedCanonicalApplicationItem", on_delete=models.PROTECT)
    request_digest = models.CharField(max_length=64, unique=True)


class StudentFeedback(models.Model):
    enrollment = models.ForeignKey("api.Enrollment", on_delete=models.PROTECT)
    participation = models.ForeignKey("api.AssessmentParticipation", null=True, blank=True, on_delete=models.PROTECT)
    current_revision = models.OneToOneField("api.StudentFeedbackRevision", null=True, blank=True,
                                            related_name="+", on_delete=models.PROTECT)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Feedback identity is immutable. Use the revision service.")
        self.full_clean()
        return super().save(*args, **kwargs)

    def clean(self):
        if self.participation_id and self.participation.enrollment_id != self.enrollment_id:
            raise ValidationError("Assessment feedback must belong to the same enrollment.")


class StudentFeedbackRevision(EvidenceHistory):
    feedback = models.ForeignKey(StudentFeedback, on_delete=models.PROTECT)
    previous = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT)
    author = models.ForeignKey("api.InstitutionMembership", on_delete=models.PROTECT)
    author_label = models.CharField(max_length=200)
    sequence = models.PositiveIntegerField()
    body = models.CharField(max_length=2000)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("feedback", "sequence"), name="feedback_revision_sequence"),
            lineage_constraint("feedback_revision_lineage"),
        ]

    def clean(self):
        if self.feedback_id and self.author_id and (
            self.author.institutional_role != "teacher"
            or self.feedback.enrollment.membership.institution_id != self.author.institution_id
        ):
            raise ValidationError("Feedback author crosses academic scope.")
        if self.previous_id and (
            self.previous.feedback_id != self.feedback_id or self.previous.sequence + 1 != self.sequence
        ):
            raise ValidationError("Feedback must follow its own immediate predecessor.")
        if not self.body.strip():
            raise ValidationError("Feedback body is required.")


class FeedbackPublicationEvent(PublicationEvent):
    feedback = models.ForeignKey(StudentFeedback, on_delete=models.PROTECT)
    revision = models.ForeignKey(StudentFeedbackRevision, on_delete=models.PROTECT)
    previous = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("feedback", "sequence"), name="feedback_pub_sequence"),
            lineage_constraint("feedback_pub_lineage"),
            models.CheckConstraint(condition=models.Q(action__in=("release", "withdraw")),
                                   name="feedback_pub_action_valid"),
        ]

    def clean(self):
        if self.feedback_id and self.revision_id and self.grant_id and self.publisher_id:
            if self.revision.feedback_id != self.feedback_id:
                raise ValidationError("The released revision belongs to a different feedback thread.")
            self.validate_transition(stream=self.feedback_id, owner_field="feedback_id",
                                     enrollment=self.feedback.enrollment)
