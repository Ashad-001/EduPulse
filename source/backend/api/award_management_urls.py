from django.urls import path
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .institutional_serializers import StrictInput
from .institutional_views import ScopedRequest
from .models import AwardSupportActivity
from .services import award_management


class ActivityInput(StrictInput):
    action = serializers.ChoiceField(choices=AwardSupportActivity.Action.values)
    checkpoint = serializers.CharField(max_length=32)
    request_id = serializers.UUIDField()
    evidence = serializers.RegexField(r"^[0-9a-f]{64}$", required=False)
    body = serializers.CharField(max_length=1000, required=False)
    review_on = serializers.DateField(required=False)
    support = serializers.IntegerField(min_value=1, required=False)
    target = serializers.IntegerField(min_value=1, required=False)
    grade = serializers.IntegerField(min_value=1, required=False)


class Management(ScopedRequest, APIView):
    def get(self, request, institution_id, offering_id, learner_code):
        return Response(award_management.state(request.user, institution_id, offering_id, learner_code,
                                               request.query_params.get("checkpoint")))

    def post(self, request, institution_id, offering_id, learner_code):
        serializer = ActivityInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        row = award_management.record(request.user, institution_id, offering_id, learner_code,
                                      **serializer.validated_data)
        return Response({"id": row.pk, "recorded_at": row.created_at})


class Pending(ScopedRequest, APIView):
    def get(self, request, institution_id):
        return Response({"items": award_management.pending(request.user, institution_id)})


urlpatterns = [
    path("api/institutions/<int:institution_id>/award-pending-follow-ups/", Pending.as_view()),
    path("api/institutions/<int:institution_id>/offerings/<int:offering_id>/award-teacher/students/<str:learner_code>/management/",
         Management.as_view()),
]
