"""Explicit institution prefix supplied by api.urls; no global list endpoint."""
from django.urls import path
from rest_framework.routers import SimpleRouter
from .student_workspace import StudentWorkspace
from .simulated_sis_api import SimulatedSis

from .institutional_views import (AssignmentViewSet, EnrollmentViewSet, MoodlePreviewView, MoodleMetadataView,
    InstitutionOverview, AcademicOwnershipView, MembershipViewSet, OfferingViewSet, TermViewSet)

router = SimpleRouter()
router.register("terms", TermViewSet, basename="institution-term")
router.register("offerings", OfferingViewSet, basename="institution-offering")
router.register("memberships", MembershipViewSet, basename="institution-membership")
router.register("teacher-assignments", AssignmentViewSet, basename="institution-assignment")
router.register("enrollments", EnrollmentViewSet, basename="institution-enrollment")

urlpatterns = [path("", InstitutionOverview.as_view(), name="institution-overview"),
    path("integrations/simulated-sis/", SimulatedSis.as_view(), name="institution-simulated-sis"),
    path("student-workspace/", StudentWorkspace.as_view(), name="student-workspace"),
    path("student-workspace/offerings/<int:offering_id>/", StudentWorkspace.as_view(), name="student-course"),
    path("integrations/moodle/preview/", MoodlePreviewView.as_view(), name="institution-moodle-preview"),
    path("integrations/moodle/metadata/", MoodleMetadataView.as_view(), name="institution-moodle-metadata"),
    path("ownership/", AcademicOwnershipView.as_view(), name="institution-ownership"), *router.urls]
