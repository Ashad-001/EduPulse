"""Expose only the existing API surfaces used by the local showcase."""
from django.urls import include, path

from .demo_intelligence import IntelligencePreview
from .urls import urlpatterns as api_patterns

allowed = {
    "me/institutions/", "institutions/<int:institution_id>/",
    "auth/csrf/", "auth/register/", "auth/login/", "auth/token/refresh/",
    "auth/logout/", "auth/profile/", "auth/change-password/",
    "research/benchmarks/uci-math-g1/", "dashboard/stats/", "gpa/calculate/",
}

urlpatterns = [
    path("api/demo/institutions/<int:institution_id>/intelligence/", IntelligencePreview.as_view()),
    path("api/", include([route for route in api_patterns if str(route.pattern) in allowed])),
]
