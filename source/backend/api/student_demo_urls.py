"""Narrow URL surface for the synthetic student runtime."""
from django.urls import include, path
from rest_framework import generics, permissions

from .browser_sessions import BrowserLoginView, BrowserLogoutView, BrowserRefreshView, csrf_token
from .institutional_views import InstitutionOverview, MyInstitutionsView, OfferingViewSet, TermViewSet
from .serializers import UserSerializer
from .student_workspace import StudentWorkspace


class StudentShowcaseProfile(generics.RetrieveAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = UserSerializer

    def get_object(self):
        # Account bootstrap also works when the optional profile row is absent.
        return self.request.user


urlpatterns = [path("api/", include([
    path("auth/csrf/", csrf_token),
    path("auth/login/", BrowserLoginView.as_view()),
    path("auth/token/refresh/", BrowserRefreshView.as_view()),
    path("auth/logout/", BrowserLogoutView.as_view()),
    path("auth/profile/", StudentShowcaseProfile.as_view()),
    path("me/institutions/", MyInstitutionsView.as_view()),
    path("institutions/<int:institution_id>/", include([
        path("", InstitutionOverview.as_view()),
        path("student-workspace/", StudentWorkspace.as_view()),
        path("student-workspace/offerings/<int:offering_id>/", StudentWorkspace.as_view()),
        path("offerings/", OfferingViewSet.as_view({"get": "list"})),
        path("offerings/<int:pk>/", OfferingViewSet.as_view({"get": "retrieve"})),
        path("terms/", TermViewSet.as_view({"get": "list"})),
        path("terms/<int:pk>/", TermViewSet.as_view({"get": "retrieve"})),
    ])),
]))]
