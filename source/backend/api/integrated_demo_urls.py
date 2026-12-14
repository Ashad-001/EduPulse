"""Loopback integrated review routes with read-only account bootstrap."""
from django.urls import include, path

from .student_demo_urls import StudentShowcaseProfile

urlpatterns = [
    path("api/auth/profile/", StudentShowcaseProfile.as_view()),
    path("api/", include("api.urls")),
]
