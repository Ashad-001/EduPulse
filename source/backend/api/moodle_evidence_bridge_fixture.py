"""Synthetic bridge fixtures shared by the isolated SQLite and InnoDB checks."""
from datetime import date, datetime, timedelta, timezone as utc
from unittest.mock import patch

from django.contrib.auth import get_user_model

from .assessment_models import AssessmentDefinition, AssessmentDefinitionRevision
from .models import (
    AcademicResourceOwnership, AcademicResourceSourceBinding, AcademicTerm, CourseOffering, Enrollment,
    EvidenceReviewAuthority, ExternalMembershipIdentity, ExternalOfferingIdentity, ExternalSourceRecord,
    Institution, InstitutionMembership, IntegrationSource,
)
from .offline_assessment import moodle_staging as s
from .services import evidence_review, moodle_evidence_bridge as bridge
from . import tests_moodle_staging as sample


class BridgeFixture:
    def prepare(self):
        bridge._isolated_target()
        users = get_user_model()
        self.operator = users.objects.create_superuser(username="bridge-operator", password=None, role="admin")
        self.reviewer = users.objects.create_user(username="bridge-reviewer")
        self.institution = Institution.objects.create(code=s.SCOPE[0], name="Fictional")
        self.source = IntegrationSource.objects.create(pk=1, institution=self.institution, category="lms",
            namespace="moodle-local-sandbox", display_name="Fictional")
        term = AcademicTerm.objects.create(institution=self.institution, code="FICTION", name="Fictional",
            start_date=date(2026, 11, 1), end_date=date(2026, 12, 15))
        self.offering = CourseOffering.objects.create(pk=1, academic_term=term, course_code="FICTION", title="Fictional", section="A")
        self.course = ExternalOfferingIdentity.objects.create(record=self.reference("course_offering", 2), target=self.offering)
        for resource in ("course_offerings", "assessment_definitions", "assessment_attempts", "assessment_results"):
            ownership = AcademicResourceOwnership.objects.create(institution=self.institution, resource=resource, ownership="external")
            AcademicResourceSourceBinding.objects.create(ownership=ownership, source=self.source)
        self.student_maps = {}
        for student, (member_id, enrollment_id) in s.STUDENTS.items():
            member = InstitutionMembership.objects.create(pk=member_id, institution=self.institution,
                user=users.objects.create_user(username=f"fictional-{student}"), institutional_role="student")
            self.student_maps[student] = ExternalMembershipIdentity.objects.create(
                record=self.reference("membership", student), target=member)
            Enrollment.objects.create(pk=enrollment_id, course_offering=self.offering, membership=member)
        self.fixture = sample.MoodleStagingTests()
        self.fixture.setUp()
        self.pins = {}
        for module, (kind, activity) in s.ACTIVITIES.items():
            definition = AssessmentDefinition.objects.create(institution=self.institution, course_offering=self.offering)
            revision = AssessmentDefinitionRevision.objects.create(definition=definition, sequence=1, author=self.operator,
                title="Fictional assessment", category="quiz" if kind == "quiz" else "assignment", score_kind="numeric",
                maximum_score=100, publication="published", availability="available", due_precision="instant",
                due_at=self.dt(s.ASSIGN_START + 28800), due_timezone="UTC")
            AssessmentDefinition.objects.filter(pk=definition.pk).update(current_revision=revision)
            self.pins[module] = evidence_review.bind_definition(actor=self.operator, institution=self.institution,
                course_binding_id=self.course.pk, course_id=2, activity_type=kind, activity_id=activity,
                module_id=module, definition_id=definition.pk, revision_id=revision.pk)
        reviewer_member = InstitutionMembership.objects.create(institution=self.institution, user=self.reviewer,
            institutional_role="teacher")
        self.now = self.dt(s.END)
        EvidenceReviewAuthority.objects.create(membership=reviewer_member, offering=self.offering,
            decision_reference="fictional-review-grant", expires_at=self.now + timedelta(hours=1))

    def dt(self, value):
        return datetime.fromtimestamp(value, utc.utc)

    def reference(self, kind, number):
        return ExternalSourceRecord.objects.create(source=self.source, entity_type=kind, external_id=str(number))

    def stage(self, attest=True, metadata=None):
        def authority(module, student, row_digest):
            event = (metadata or {}).get((module, student), {})
            return bridge.Attestation(row_digest, self.fixture.authority[module, student],
                                      grade_item_id=100 + module, **event)

        with patch("django.utils.timezone.now", return_value=self.now):
            return bridge.stage_snapshot(self.fixture.snapshot, attest=authority if attest else None)
