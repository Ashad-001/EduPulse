from django.http import Http404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import JSONParser
from rest_framework.response import Response
from rest_framework.views import APIView

from . import models as m
from .institutional_serializers import StrictInput
from .institutional_views import ScopedRequest
from .services import simulated_sis as service


class Command(StrictInput):
    action = serializers.ChoiceField(choices=("configure", "test", "preview", "confirm"))
    enabled = serializers.BooleanField(required=False)
    membership = serializers.IntegerField(min_value=1, required=False)
    ticket = serializers.CharField(max_length=2000, required=False)

    def validate(self, values):
        expected = {"configure": "enabled", "test": "membership", "preview": "membership", "confirm": "ticket"}
        if set(values) != {"action", expected[values["action"]]}:
            raise serializers.ValidationError("Supply the exact fields required for the action.")
        return values


def receipt_summary(receipt):
    return {"id": receipt.pk, "membership": receipt.membership_id, "source_revision": receipt.source_revision,
            "digest": receipt.digest, "captured_at": receipt.captured_at, "confirmed_at": receipt.created_at,
            "predecessor": receipt.predecessor_id}


class SimulatedSis(ScopedRequest, APIView):
    parser_classes = [JSONParser]
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not service.available(self.institution):
            raise Http404
        self.authorize(request)

    def authorize(self, request):
        try:
            service.admin(self.institution, request.user)
        except PermissionError as exc:
            raise PermissionDenied(str(exc)) from None

    def get(self, request, institution_id):
        enabled = m.SimulatedSisConnection.objects.filter(institution=self.institution, enabled=True).exists()
        learners = m.InstitutionMembership.objects.filter(institution=self.institution, status="active",
            institutional_role="student", student_identifier__startswith=(
                "RIDGE-STU-" if service.ridge_source() else "EP025A-STU-")).order_by("student_identifier")
        receipts = [receipt_summary(row) for row in m.SimulatedSisReceipt.objects.filter(
            connection__institution=self.institution).order_by("-pk")[:30]]
        return Response({"provider": "Fictional simulated SIS", "enabled": enabled, "capabilities": service.CAPABILITIES,
                         "learners": list(learners.values("id", "student_identifier")),
                         "history": receipts, "last_success": receipts[0]["confirmed_at"] if receipts else None})

    def post(self, request, institution_id):
        command = Command(data=request.data)
        command.is_valid(raise_exception=True)
        values = command.validated_data
        action = values["action"]
        try:
            if action == "configure":
                connection = service.configure(self.institution, request.user, values["enabled"])
                return Response({"enabled": connection.enabled})
            if action == "test":
                if not m.SimulatedSisConnection.objects.filter(institution=self.institution, enabled=True).exists():
                    raise service.Conflict("Configure the fictional source first.")
                member = service.learner(self.institution, values["membership"])
                if not service.fetch(member.student_identifier):
                    raise service.Conflict("Source connection or identity validation failed.")
                return Response({"status": "verified", "identifier": member.student_identifier})
            if action == "preview":
                return Response(service.preview(self.institution, request.user, values["membership"]))
            return Response(receipt_summary(service.confirm(self.institution, request.user, values["ticket"])))
        except PermissionError as exc:
            raise PermissionDenied(str(exc)) from None
        except service.Conflict as exc:
            return Response({"detail": str(exc)}, status=409)
