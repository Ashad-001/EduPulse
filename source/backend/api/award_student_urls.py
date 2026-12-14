"""Award-only self-service student routes."""
from django.urls import path
from rest_framework.response import Response
from rest_framework.views import APIView

from .browser_sessions import private
from .services.award_student_workspace import student_workspace


class AwardStudentWorkspace(APIView):
    def get(self, request, institution_id, offering_id=None):
        return private(Response(student_workspace(request.user, institution_id, offering_id)))


class AwardStudentExplanation(APIView):
    def post(self, request, institution_id, offering_id):
        return private(Response(student_workspace(request.user, institution_id, offering_id, narrative=True)))


root = "api/institutions/<int:institution_id>/award-student/"
urlpatterns = [
    path(root, AwardStudentWorkspace.as_view()),
    path(root + "offerings/<int:offering_id>/", AwardStudentWorkspace.as_view()),
    path(root + "offerings/<int:offering_id>/explanation/", AwardStudentExplanation.as_view()),
]
