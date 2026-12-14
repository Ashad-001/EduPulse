"""Self-scoped Award timetable and academic reminders."""
from django.urls import path
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .browser_sessions import private
from .services import award_schedule


class Schedule(APIView):
    def get(self, request, institution_id):
        if set(request.query_params) - {"week"} or len(request.query_params.getlist("week")) > 1:
            raise ValidationError("Only a single timetable week may be selected.")
        return private(Response(award_schedule.workspace(request.user, institution_id, request.query_params.get("week"))))


class Preferences(APIView):
    def get(self, request, institution_id):
        return private(Response(award_schedule.preferences(request.user, institution_id)))

    def put(self, request, institution_id):
        data = request.data
        if not isinstance(data, dict) or set(data) != set(award_schedule.DEFAULTS) or any(type(v) is not bool for v in data.values()):
            raise serializers.ValidationError("Submit exactly three boolean reminder preferences.")
        return private(Response(award_schedule.set_preferences(request.user, institution_id, data)))


class Evaluate(APIView):
    def post(self, request, institution_id):
        if request.data or not isinstance(request.data, dict):
            raise ValidationError("Reminder evaluation uses only the active academic checkpoint.")
        return private(Response(award_schedule.evaluate_reminders(request.user, institution_id)))


class MarkRead(APIView):
    def post(self, request, institution_id, item_id):
        if request.data or not isinstance(request.data, dict):
            raise ValidationError("Provide only the reminder identifier in the URL.")
        award_schedule.mark_read(request.user, institution_id, item_id)
        return private(Response(status=204))


root = "api/institutions/<int:institution_id>/award-schedule/"
urlpatterns = [
    path(root, Schedule.as_view()),
    path(root + "preferences/", Preferences.as_view()),
    path(root + "evaluate/", Evaluate.as_view()),
    path(root + "reminders/<int:item_id>/read/", MarkRead.as_view()),
]
