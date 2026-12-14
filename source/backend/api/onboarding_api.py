"""V3 onboarding endpoints. Activation accepts a one-time private link."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import Http404
from django.urls import path
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from .institutional_access import require_admin
from .institutional_serializers import StrictInput
from .institutional_views import ScopedRequest
from .services import onboarding
from .services.managed_moodle import ConnectionConflict


class SettingsInput(StrictInput):
    name = serializers.CharField(max_length=200)


class PersonInput(StrictInput):
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150)
    role = serializers.ChoiceField(choices=("teacher", "student"))
    identifier = serializers.RegexField(r"\A[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")


class PublicationInput(StrictInput):
    membership_id = serializers.IntegerField(min_value=1)
    offering_id = serializers.IntegerField(min_value=1)
    decision = serializers.CharField(max_length=128)
    days = serializers.IntegerField(min_value=1, max_value=180)


class AuthorityInput(StrictInput):
    expected_source_id = serializers.IntegerField(min_value=1)


class AccountActivationInput(StrictInput):
    membership_id = serializers.IntegerField(min_value=1)
    token = serializers.RegexField(r"\A[a-z0-9]+-[a-f0-9]{32}\Z", max_length=80)
    password = serializers.CharField(trim_whitespace=False, min_length=12, max_length=256, write_only=True)


class OnboardingView(ScopedRequest, APIView):
    operation = None

    def initial(self, request, *args, **kwargs):
        if not getattr(settings, "INSTITUTION_ONBOARDING_ENABLED", False) or settings.DEBUG:
            raise Http404
        super().initial(request, *args, **kwargs)
        require_admin(self.membership)
        if not onboarding.enabled(self.institution):
            raise Http404

    def handle_exception(self, error):
        if isinstance(error, ConnectionConflict):
            return Response({"detail": str(error)}, status=409)
        return super().handle_exception(error)

    def post(self, request, institution_id, membership_id=None, grant_id=None):
        actions = {
            "settings": (SettingsInput, onboarding.update_settings),
            "person": (PersonInput, onboarding.create_person),
            "publication": (PublicationInput, onboarding.publication_grant),
            "moodle-ownership": (AuthorityInput, onboarding.authorize_moodle_results),
            "issue": (StrictInput, onboarding.issue_activation),
            "deactivate": (StrictInput, onboarding.deactivate),
            "revoke": (StrictInput, onboarding.revoke_publication),
        }
        serializer_type, action = actions[self.operation]
        serializer = serializer_type(data=request.data)
        serializer.is_valid(raise_exception=True)
        args = dict(serializer.validated_data)
        if membership_id is not None:
            args["membership_id"] = membership_id
        if grant_id is not None:
            args["grant_id"] = grant_id
        outcome = action(actor=request.user, institution=self.institution, **args)
        if self.operation == "issue":
            return Response(
                {"activation": f"/activate#{membership_id}.{outcome}", "expires_in": 3600},
                headers={"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"},
            )
        return Response({"id": outcome.pk})


class ActivationThrottle(AnonRateThrottle):
    rate = "12/min"


class AccountActivationView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ActivationThrottle]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response

    def post(self, request):
        if not getattr(settings, "INSTITUTION_ONBOARDING_ENABLED", False) or settings.DEBUG:
            raise Http404
        serializer = AccountActivationInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            username = onboarding.activate(**serializer.validated_data)
        except ValidationError as error:
            return Response({"detail": " ".join(error.messages)}, status=400)
        return Response({"username": username})


root = "api/institutions/<int:institution_id>/award-admin/"
urlpatterns = [
    path(root + "settings/", OnboardingView.as_view(operation="settings")),
    path(root + "people/provision/", OnboardingView.as_view(operation="person")),
    path(root + "people/<int:membership_id>/activation/", OnboardingView.as_view(operation="issue")),
    path(root + "people/<int:membership_id>/deactivate/", OnboardingView.as_view(operation="deactivate")),
    path(root + "access/publication/", OnboardingView.as_view(operation="publication")),
    path(root + "access/publication/<int:grant_id>/revoke/", OnboardingView.as_view(operation="revoke")),
    path(root + "moodle-ownership/", OnboardingView.as_view(operation="moodle-ownership")),
    path("api/auth/institution-activation/", AccountActivationView.as_view()),
]
