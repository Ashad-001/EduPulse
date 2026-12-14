from __future__ import annotations

from django.urls import include, path
from rest_framework.routers import DefaultRouter
from .browser_sessions import BrowserLoginView, BrowserRefreshView, BrowserLogoutView, csrf_token

from .institutional_views import MyInstitutionsView
from .integrated_review_api import IntegratedEvidence, IntegratedEvidenceDecision
from .integrated_grade_publication_api import ImportedResults, ImportedPublication

from .views import (
    ChangePasswordView,
    DashboardStatsView,
    DatasetUploadViewSet,
    GradeReportViewSet,
    GpaCalculatorView,
    PredictionViewSet,
    ProfileView,
    RegisterView,
    ResearchBenchmarkView,
)

router = DefaultRouter()
router.register(r"predictions", PredictionViewSet, basename="prediction")
router.register(r"datasets", DatasetUploadViewSet, basename="dataset")
router.register(r"grade-reports", GradeReportViewSet, basename="grade-report")

urlpatterns = [
    path("teacher/offerings/<int:offering_id>/imported-results/", ImportedResults.as_view()),
    path("teacher/offerings/<int:offering_id>/imported-results/<uuid:result_id>/publications/", ImportedPublication.as_view()),
    path("teacher/offerings/<int:offering_id>/integrated-evidence/", IntegratedEvidence.as_view()),
    path("teacher/offerings/<int:offering_id>/integrated-evidence/<int:observation_id>/", IntegratedEvidence.as_view()),
    path("teacher/offerings/<int:offering_id>/integrated-evidence/<int:observation_id>/decisions/", IntegratedEvidenceDecision.as_view()),
    path("ingestion/", include("api.ingestion_api")),
    path("me/institutions/", MyInstitutionsView.as_view(), name="my-institutions"),
    path("institutions/<int:institution_id>/", include("api.institutional_urls")),
    path("research/benchmarks/uci-math-g1/", ResearchBenchmarkView.as_view(), name="research-uci-math"),
    path("", include(router.urls)),
    path("auth/register/", RegisterView.as_view(), name="auth-register"),
    path("auth/csrf/", csrf_token, name="auth-csrf"),
    path("auth/login/", BrowserLoginView.as_view(), name="token-obtain-pair"),
    path("auth/token/refresh/", BrowserRefreshView.as_view(), name="token-refresh"),
    path("auth/logout/", BrowserLogoutView.as_view(), name="auth-logout"),
    path("auth/profile/", ProfileView.as_view(), name="auth-profile"),
    path("auth/change-password/", ChangePasswordView.as_view(), name="auth-change-password"),
    path("gpa/calculate/", GpaCalculatorView.as_view(), name="gpa-calculate"),
    path("dashboard/stats/", DashboardStatsView.as_view(), name="dashboard-stats"),
]
