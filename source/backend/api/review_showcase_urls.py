"""Only the existing login and course reads, plus review-only packet inspection."""
from django.urls import include, path
from django.db import transaction
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from rest_framework import exceptions, generics
from rest_framework.response import Response

from .browser_sessions import BrowserLoginView, BrowserLogoutView, BrowserRefreshView, csrf_token, private
from .institutional_access import visible_enrollments
from .institutional_views import AssignmentViewSet, EnrollmentViewSet, InstitutionalPagination, InstitutionOverview, MyInstitutionsView, OfferingViewSet, TermViewSet
from .services import moodle_source_review as review
from .services import academic_attention, course_performance, student_intelligence
from .services import teacher_support
from .teacher_workflow import TeacherEvidenceDecision, TeacherSupport, TeacherSupportEvent
from .teacher_notifications import TeacherInbox, TeacherInboxRead
from .views import ProfileView
from .student_workspace import StudentWorkspace
from .teacher_intelligence import (
    TeacherAcademicPerformance, TeacherCommandCenter, TeacherCourseIntelligence, TeacherRoster,
    attested_packets, packet_summary, teacher_scope,
)


class TeacherStudentIntelligence(generics.GenericAPIView):
    def finalize_response(self, request, response, *args, **kwargs):
        return private(super().finalize_response(request, response, *args, **kwargs))

    @transaction.atomic
    def get(self, request, institution_id, offering_id, enrollment_id):
        review._isolated_target()
        institution, membership = teacher_scope(request.user, institution_id)
        roster = visible_enrollments(institution, membership).filter(course_offering_id=offering_id)
        enrollment = get_object_or_404(roster.select_related("membership__user", "course_offering__academic_term"),
                                       pk=enrollment_id)
        ids = frozenset(roster.values_list("pk", flat=True))
        scope = {"institution_id": institution.pk, "offering_id": offering_id, "enrollment_ids": ids}
        try:
            course = course_performance.load_verified_course(**scope)
            academic = student_intelligence.project_student(course, enrollment_id=enrollment_id, **scope)
        except ValueError:
            raise exceptions.APIException("Verified academic data could not be reconciled to this enrollment.") from None
        identity = student_identity(enrollment)
        identity["student"]["membership_id"] = enrollment.membership_id
        snapshot = academic_attention.load_canonical_snapshots(**scope).get(enrollment_id) if course is not None else None
        attention = academic_attention.evaluate_student(course, snapshot, enrollment_id=enrollment_id,
                                                        evaluated_at=timezone.now(), **scope)
        if teacher_support.enabled():
            for signal in attention["signals"]:
                signal["digest"] = teacher_support.signal_snapshot(signal)["digest"]
        return Response({**identity, "institution": {"name": institution.name, "code": institution.code},
                         "academic": academic, "attention": attention, "support_available": teacher_support.enabled()})


def student_identity(enrollment):
    user = enrollment.membership.user
    offering = enrollment.course_offering
    return {
        "student": {"display_name": user.get_full_name() or user.username,
                    "identifier": enrollment.membership.student_identifier},
        "enrollment": {"id": enrollment.pk, "status": enrollment.status, "enrolled_at": enrollment.enrolled_at},
        "offering": {"id": offering.pk, "code": offering.course_code, "title": offering.title,
                     "section": offering.section, "term": offering.academic_term.code},
    }


class TeacherEvidence(generics.GenericAPIView):
    pagination_class = InstitutionalPagination
    route = "source-evidence"

    def finalize_response(self, request, response, *args, **kwargs):
        return private(super().finalize_response(request, response, *args, **kwargs))

    @transaction.atomic
    def get(self, request, institution_id, offering_id, enrollment_id, packet_id=None):
        review._isolated_target()
        institution, membership = teacher_scope(request.user, institution_id)
        enrollment = get_object_or_404(visible_enrollments(institution, membership).select_related(
            "membership__user", "course_offering__academic_term",
        ), pk=enrollment_id, course_offering_id=offering_id)
        review.review._reviewer_grant(request.user, institution, offering_id)
        if self.route == "academic-profile":
            return Response({
                **student_identity(enrollment),
                # This isolated HTTP principal does not have canonical evidence access.
                "canonical": {"availability": "not_available_in_showcase"},
            })
        packets = attested_packets(institution, enrollment)

        def inspect(pk):
            try:
                return review.inspect_packet(actor=request.user, institution_id=institution_id,
                                             offering_id=offering_id, packet_id=pk)
            except ValidationError:
                raise exceptions.NotFound("Source evidence scope changed.") from None

        if packet_id is None:
            page = self.paginate_queryset(packets.values_list("pk", flat=True))
            observations = (inspect(pk) for pk in page)
            return self.get_paginated_response([{**packet_summary(item), "observed_at": item["observed_at"],
                                                 "decisions": item["decisions"]} for item in observations])
        packet = get_object_or_404(packets, pk=packet_id)
        view = inspect(packet.pk)
        provenance = view["provenance"]
        return Response({
            **packet_summary(view),
            **{key: view[key] for key in (
                "grade_item_id", "grade_row_id", "offering_id", "context_id", "run", "observed_at",
                "published_at", "historical_interval", "provider_revision", "approval_ready", "canonical_applied", "decisions",
                "requires_reconciliation", "blocking_reasons",
            )},
            "review": {"digest": view["content_digest"], "family": view["family_version"],
                       "head": view["decisions"][-1]["id"] if view["decisions"] else None,
                       "available": teacher_support.enabled()},
            "institution": {"id": institution.pk, "code": institution.code, "name": institution.name},
            "identity_assurance": view["identity"]["assurance"],
            "lifecycle": {"sequence": provenance["sequence"], "head": provenance["head"],
                          "references": next(row for row in provenance["receipts"] if row["module"] == view["module_id"])},
        })

STUDENT = "offerings/<int:offering_id>/enrollments/<int:enrollment_id>/"


def read_routes(prefix, view):
    return [
        path(prefix + "/", view.as_view({"get": "list"})),
        path(prefix + "/<int:pk>/", view.as_view({"get": "retrieve"})),
    ]


urlpatterns = [path("api/", include([
    path("auth/csrf/", csrf_token),
    path("auth/login/", BrowserLoginView.as_view()),
    path("auth/token/refresh/", BrowserRefreshView.as_view()),
    path("auth/logout/", BrowserLogoutView.as_view()),
    path("auth/profile/", ProfileView.as_view(http_method_names=["get", "head", "options"])),
    path("me/institutions/", MyInstitutionsView.as_view()),
    path("institutions/<int:institution_id>/", include([
        path("", InstitutionOverview.as_view()),
        path("student-workspace/", StudentWorkspace.as_view()),
        path("student-workspace/offerings/<int:offering_id>/", StudentWorkspace.as_view()),
        path("teacher-command-center/", TeacherCommandCenter.as_view()),
        path("teacher-notifications/", TeacherInbox.as_view()),
        path("teacher-notifications/<int:notification_id>/read/", TeacherInboxRead.as_view()),
        path("offerings/<int:offering_id>/intelligence/", TeacherCourseIntelligence.as_view()),
        path("offerings/<int:offering_id>/academic-performance/", TeacherAcademicPerformance.as_view()),
        path("offerings/<int:offering_id>/teacher-roster/", TeacherRoster.as_view()),
        path(STUDENT + "academic-profile/", TeacherEvidence.as_view(route="academic-profile")),
        path(STUDENT + "student-intelligence/", TeacherStudentIntelligence.as_view()),
        path(STUDENT + "source-evidence/", TeacherEvidence.as_view()),
        path(STUDENT + "source-evidence/<int:packet_id>/", TeacherEvidence.as_view()),
        path(STUDENT + "source-evidence/<int:packet_id>/decisions/", TeacherEvidenceDecision.as_view()),
        path(STUDENT + "interventions/", TeacherSupport.as_view()),
        path(STUDENT + "interventions/<int:intervention_id>/events/", TeacherSupportEvent.as_view()),
        *read_routes("terms", TermViewSet),
        *read_routes("offerings", OfferingViewSet),
        *read_routes("teacher-assignments", AssignmentViewSet),
        *read_routes("enrollments", EnrollmentViewSet),
    ])),
]))]
