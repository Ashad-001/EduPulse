"""Versioned attestations for explicitly approved integration relationships."""
from django.core.exceptions import ValidationError
from django.db import models

from .evidence_review_models import EvidenceHistory


class MappingBatchAuthorization(EvidenceHistory):
    institution = models.ForeignKey('api.Institution', on_delete=models.PROTECT)
    batch = models.CharField(max_length=64)
    version = models.PositiveIntegerField()
    operator = models.CharField(max_length=128)
    nonce_digest = models.CharField(max_length=64, unique=True)
    claims_digest = models.CharField(max_length=64)
    expires_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['institution', 'batch', 'version'], name='mapping_auth_scope_version')]


class MappingBatchAttestation(EvidenceHistory):
    authorization = models.OneToOneField(MappingBatchAuthorization, on_delete=models.PROTECT)
    source = models.ForeignKey('api.IntegrationSource', on_delete=models.PROTECT)
    batch = models.CharField(max_length=64)
    version = models.PositiveIntegerField()
    reconciliation_digest = models.CharField(max_length=64)
    relationships = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['source', 'batch', 'version'], name='mapping_batch_source_version')]

    def clean(self):
        if self.authorization_id and self.source_id:
            authorization = self.authorization
            if (self.source.institution_id, self.batch, self.version) != (
                    authorization.institution_id, authorization.batch, authorization.version):
                raise ValidationError('Mapping attestation scope does not match its authorization.')


class CourseRelationship(EvidenceHistory):
    attestation = models.ForeignKey(MappingBatchAttestation, on_delete=models.PROTECT)
    source = models.ForeignKey('api.IntegrationSource', on_delete=models.PROTECT)
    course_binding = models.ForeignKey('api.ExternalOfferingIdentity', on_delete=models.PROTECT)
    member_binding = models.ForeignKey('api.ExternalMembershipIdentity', on_delete=models.PROTECT)
    external_id = models.PositiveBigIntegerField()

    class Meta:
        abstract = True
        constraints = [
            models.UniqueConstraint(fields=['source', 'external_id'], name='%(class)s_source_external'),
            models.UniqueConstraint(fields=['source', 'target'], name='%(class)s_source_target'),
            models.CheckConstraint(condition=models.Q(external_id__gt=0), name='%(class)s_positive_id'),
        ]

    def clean(self):
        if not all((self.attestation_id, self.source_id, self.course_binding_id, self.member_binding_id, self.target_id)):
            return
        course = self.course_binding
        member = self.member_binding
        target = self.target
        if (self.attestation.source_id != self.source_id or
                course.record.source_id != self.source_id or member.record.source_id != self.source_id or
                target.course_offering_id != course.target_id or target.membership_id != member.target_id or
                target.status != 'active' or target.membership.status != 'active' or not target.membership.user.is_active or
                target.membership.institutional_role != self.REQUIRED_ROLE or
                target.membership.institution_id != self.source.institution_id or
                target.course_offering.academic_term.institution_id != self.source.institution_id):
            raise ValidationError('Mapping must bind an active exact member, course and relationship in the source institution.')


class ExternalEnrollmentIdentity(CourseRelationship):
    REQUIRED_ROLE = 'student'
    target = models.ForeignKey('api.Enrollment', on_delete=models.PROTECT)


class ExternalTeacherRoleIdentity(CourseRelationship):
    REQUIRED_ROLE = 'teacher'
    target = models.ForeignKey('api.TeacherAssignment', on_delete=models.PROTECT)
