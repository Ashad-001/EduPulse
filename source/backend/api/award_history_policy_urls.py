"""Explicit institution-admin configuration of optional Award history sharing."""
from django.conf import settings
from django.db import transaction
from django.http import Http404
from django.urls import path
from rest_framework import serializers
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import APIView

from . import models as m
from .browser_sessions import private
from .institutional_serializers import StrictInput
from .services.award_support import _scope


ACTION = "award.history.policy_changed"


class PolicyConflict(APIException):
    status_code = 409
    default_detail = "The history policy or request has changed. Reload before confirming."


class PolicyInput(StrictInput):
    expected = serializers.BooleanField()
    enabled = serializers.BooleanField()
    request_id = serializers.UUIDField()

    def to_internal_value(self, data):
        if not isinstance(data, dict) or any(type(data.get(key)) is not bool for key in ("expected", "enabled")):
            raise serializers.ValidationError("Submit explicit boolean policy values.")
        return super().to_internal_value(data)


def _admin(user, institution_id):
    if not getattr(settings, "AWARD_HISTORY_POLICY_CONFIG_ENABLED", False):
        raise Http404
    return _scope(user, institution_id, "institution_admin")[0]


def _enabled(institution):
    return bool(m.AwardHistorySharingPolicy.objects.filter(institution=institution, enabled=True).exists())


class PolicyView(APIView):
    def get(self, request, institution_id):
        return private(Response({"enabled": _enabled(_admin(request.user, institution_id))}))

    @transaction.atomic
    def put(self, request, institution_id):
        institution = _admin(request.user, institution_id)
        m.Institution.objects.select_for_update().get(pk=institution.pk)
        institution = _admin(request.user, institution_id)
        serializer = PolicyInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        previous = values["expected"]
        desired = values["enabled"]
        metadata = {"previous_enabled": previous, "enabled": desired}
        current = _enabled(institution)
        event = m.AuditEvent.objects.filter(institution=institution, action=ACTION,
                                          request_id=values["request_id"]).first()
        if event is not None:
            if event.actor_id != request.user.pk or event.metadata != metadata or current != desired:
                raise PolicyConflict
        elif current != previous:
            raise PolicyConflict
        elif current != desired:
            policy, _ = m.AwardHistorySharingPolicy.objects.update_or_create(
                institution=institution, defaults={"enabled": desired})
            m.AuditEvent.objects.create(institution=institution, actor=request.user, action=ACTION,
                object_type="awardhistorysharingpolicy", object_id=str(policy.pk),
                request_id=values["request_id"], metadata=metadata)
        return private(Response({"enabled": desired}))


urlpatterns = [path("api/institutions/<int:institution_id>/award-history-policy/", PolicyView.as_view())]
