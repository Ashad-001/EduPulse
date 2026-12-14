"""Authenticated routes mounted only by Award settings."""
from django.urls import path
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .services.award_narrative import explain
from .services.award_support import inbox, open_message, send
from .services.award_teacher import teacher_workspace


class AwardExplanation(APIView):
    def post(self, request, institution_id, offering_id, learner_code):
        return Response(explain(teacher_workspace(
            request.user, institution_id, offering_id, learner_code=learner_code,
            preview=request.query_params.get("checkpoint"),
        )))


class SupportInput(serializers.Serializer):
    checkpoint = serializers.CharField(max_length=32)
    request_id = serializers.UUIDField()
    fact_set = serializers.RegexField("^[0-9a-f]{64}$", required=False)
    body = serializers.CharField(max_length=1000)
    confirmed = serializers.BooleanField()

    def validate_confirmed(self, value):
        if not value:
            raise serializers.ValidationError("Confirm the message before sending.")
        return value


class AwardSend(APIView):
    def post(self, request, institution_id, offering_id, learner_code):
        data = SupportInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = {key: value for key, value in data.validated_data.items() if key != "confirmed"}
        message, created = send(request.user, institution_id, offering_id, learner_code, **values)
        return Response({"id": message.public_id, "sent_at": message.created_at, "state": "delivered"},
                        status=201 if created else 200)


class AwardInbox(APIView):
    def get(self, request, institution_id):
        offering = request.query_params.get("offering")
        if offering is not None:
            offering = serializers.IntegerField(min_value=1, max_value=2**63-1).run_validation(offering)
        return Response(inbox(request.user, institution_id, offering))


class AwardOpen(APIView):
    def post(self, request, institution_id, message_id):
        return Response(open_message(request.user, institution_id, message_id))


teacher = "api/institutions/<int:institution_id>/offerings/<int:offering_id>/award-teacher/students/<str:learner_code>/"
student = "api/institutions/<int:institution_id>/award-messages/"
urlpatterns = [
    path(teacher + "explanation/", AwardExplanation.as_view()),
    path(teacher + "support/", AwardSend.as_view()),
    path(student, AwardInbox.as_view()),
    path(student + "<uuid:message_id>/open/", AwardOpen.as_view()),
]
