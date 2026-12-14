"""Award-only self-service routes for private planning."""
from decimal import Decimal

from django.core import signing
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .browser_sessions import private
from .models import AwardPrivateGoal, InstitutionMembership
from .services.award_goal_math import BOUNDARIES
from .services.award_goal_planner import calculate, context, guide
from .teacher_workflow import Conflict

GUIDE_SALT = "award-private-study-guide-v1"


class Target(serializers.Serializer):
    kind = serializers.ChoiceField(choices=("course", "semester", "cumulative"))
    unit = serializers.ChoiceField(choices=("percent", "letter", "gpa"))
    value = serializers.CharField(max_length=12)
    offering = serializers.IntegerField(min_value=1, required=False)
    label = serializers.CharField(max_length=70, allow_blank=True, required=False, default="")

    def validate(self, attrs):
        kind, unit, value = attrs["kind"], attrs["unit"], attrs["value"]
        if kind == "course":
            if "offering" not in attrs or unit not in ("percent", "letter"):
                raise serializers.ValidationError("Select an enrolled course and a percentage or letter.")
        elif "offering" in attrs or unit != "gpa":
            raise serializers.ValidationError("GPA targets use the enrolled semester.")
        if unit == "letter":
            if value not in BOUNDARIES:
                raise serializers.ValidationError("Choose a configured grade letter.")
        else:
            number = serializers.DecimalField(max_digits=5 if unit == "percent" else 3, decimal_places=2,
                                              min_value=Decimal(0), max_value=Decimal(100 if unit == "percent" else 4))
            attrs["value"] = str(number.run_validation(value))
        return attrs


class Scenario(serializers.Serializer):
    target = Target()
    marks = serializers.DictField(child=serializers.JSONField(), required=False)
    focus = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")


def _calculation(data, target, marks=None):
    if marks is not None:
        if target["kind"] == "course" and len(marks) > 30:
            raise serializers.ValidationError("Adjust at most 30 marks for the selected course.")
        if target["kind"] != "course" and (not data.get("v3") or len(marks) > 4
                or any(not isinstance(letter, str) or letter not in BOUNDARIES for letter in marks.values())):
            raise serializers.ValidationError("Choose configured grade letters for at most four verified courses.")
    try:
        return calculate(data, target, marks)
    except ValueError as exc:
        raise serializers.ValidationError(str(exc)) from exc


def _goal_summary(row, data):
    try:
        current = _calculation(data, row.target)
    except Http404:
        current = {"state": "unavailable", "reason": "This offering is no longer in your active enrollment."}
    stale = False
    if row.guide:
        try:
            refreshed = _calculation(data, row.target, row.guide.get("marks"))
            stale = row.guide["fact_set"] != refreshed["fact_set"]
        except (Http404, serializers.ValidationError):
            stale = True
    return {"id": row.id, "target": row.target, "plan": current,
            "saved_guide": row.guide if not stale else None, "guide_stale": stale}


class Workspace(APIView):
    def get(self, request, institution_id):
        member, data = context(request.user, institution_id)
        goals = AwardPrivateGoal.objects.filter(owner=member)[:20]
        courses = [{"id": c["id"], "title": c["title"], "code": c["code"],
                    "credits": c["credits"], "subject": c["subject"]} for c in data["courses"]]
        return private(Response({**data, "courses": courses, "goals": [_goal_summary(row, data) for row in goals]}))

    @transaction.atomic
    def post(self, request, institution_id):
        member, data = context(request.user, institution_id)
        target = Target(data=request.data)
        target.is_valid(raise_exception=True)
        InstitutionMembership.objects.select_for_update().get(pk=member.pk)
        if AwardPrivateGoal.objects.filter(owner=member).count() >= 20:
            raise serializers.ValidationError("Remove a saved goal before adding another.")
        _calculation(data, target.validated_data)
        goal = AwardPrivateGoal.objects.create(owner=member, target=target.validated_data)
        return private(Response(_goal_summary(goal, data), status=status.HTTP_201_CREATED))


class Calculation(APIView):
    def post(self, request, institution_id):
        _, data = context(request.user, institution_id)
        payload = Scenario(data=request.data)
        payload.is_valid(raise_exception=True)
        body = payload.validated_data
        return private(Response(_calculation(data, body["target"], body.get("marks"))))


class Guide(APIView):
    def post(self, request, institution_id):
        owner, data = context(request.user, institution_id)
        payload = Scenario(data=request.data)
        payload.is_valid(raise_exception=True)
        body = payload.validated_data
        plan = _calculation(data, body["target"], body.get("marks"))
        result = guide(data, body["target"], plan, body["focus"])
        if result["source"] != "support":
            if data.get("v3"):
                _, latest = context(request.user, institution_id)
                if plan["fact_set"] != _calculation(latest, body["target"], body.get("marks"))["fact_set"]:
                    raise Conflict()
            result = {**result, "save_token": signing.dumps(
                {"owner": owner.pk, "plan": {**result, "marks": body.get("marks")}}, salt=GUIDE_SALT, compress=True)}
        return private(Response(result))


class SavedGoal(APIView):
    @transaction.atomic
    def patch(self, request, institution_id, goal_id):
        member, data = context(request.user, institution_id)
        goal = get_object_or_404(AwardPrivateGoal.objects.select_for_update(), pk=goal_id, owner=member)
        target = Target(data=request.data)
        target.is_valid(raise_exception=True)
        _calculation(data, target.validated_data)
        goal.target = target.validated_data
        goal.save(update_fields=("target", "updated_at"))
        return private(Response(_goal_summary(goal, data)))

    @transaction.atomic
    def delete(self, request, institution_id, goal_id):
        member, _ = context(request.user, institution_id)
        goal = get_object_or_404(AwardPrivateGoal.objects.select_for_update(), pk=goal_id, owner=member)
        goal.delete()
        return private(Response(status=status.HTTP_204_NO_CONTENT))


class SavedGuide(APIView):
    @transaction.atomic
    def put(self, request, institution_id, goal_id):
        member, data = context(request.user, institution_id)
        goal = get_object_or_404(AwardPrivateGoal.objects.select_for_update(), pk=goal_id, owner=member)
        token = serializers.CharField(max_length=16000).run_validation(request.data.get("token"))
        try:
            payload = signing.loads(token, salt=GUIDE_SALT, max_age=900)
        except signing.BadSignature as exc:
            raise serializers.ValidationError("Generate a new guide before saving.") from exc
        plan = payload["plan"]
        if payload["owner"] != member.pk or plan["fact_set"] != _calculation(data, goal.target, plan.get("marks"))["fact_set"]:
            raise serializers.ValidationError("Save the current target and regenerate its guide before attaching it.")
        goal.guide = plan
        goal.save(update_fields=("guide", "updated_at"))
        return private(Response(_goal_summary(goal, data)))


root = "api/institutions/<int:institution_id>/award-goals/"
urlpatterns = [
    path(root, Workspace.as_view()),
    path(root + "calculate/", Calculation.as_view()),
    path(root + "guide/", Guide.as_view()),
    path(root + "<uuid:goal_id>/", SavedGoal.as_view()),
    path(root + "<uuid:goal_id>/guide/", SavedGuide.as_view()),
]
