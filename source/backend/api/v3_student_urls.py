"""Current student-only academic intelligence for V3."""
from http.client import HTTPException
from urllib.error import URLError

from django.conf import settings
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone
from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.views import APIView

from .browser_sessions import private
from .models import AwardPrivateGoal
from .services import award_goal_planner, award_narrative, v3_student
from .services.v3_mixed_intelligence import RULES
from .teacher_workflow import Conflict


academic_patterns = frozenset(kind for kind, (polarity, _) in RULES.items() if polarity != "descriptive")


def snapshot(request, institution_id, offering_id=None):
    institution, member = v3_student.scope(request.user, institution_id)
    courses = v3_student.enrolments(institution, member)
    now = timezone.now()
    if offering_id is not None:
        enrollment = get_object_or_404(courses, course_offering_id=offering_id)
        return v3_student.course_data(institution, enrollment, now)
    items = [v3_student.course_data(institution, enrollment, now) for enrollment in courses]
    data = v3_student.planning_context(institution, member)
    goals = [{"id": row.pk, "target": row.target}
             for row in AwardPrivateGoal.objects.filter(owner=member).order_by("-updated_at")[:5]]
    for item in goals:
        try:
            plan = award_goal_planner.calculate(data, item["target"])
        except (Http404, ValueError):
            plan = {"state": "unavailable"}
        item["state"] = plan["state"]
    return {"student": request.user.get_short_name(), "courses": items, "history": data["history"], "goals": goals,
            "current_terms": list({item["term"]["id"]: item["term"] for item in data["courses"]}.values())}


class Workspace(APIView):
    @transaction.atomic
    def get(self, request, institution_id, offering_id=None):
        return private(Response(snapshot(request, institution_id, offering_id)))


class Guidance(APIView):
    def post(self, request, institution_id, offering_id=None):
        if request.data:
            raise exceptions.ValidationError("Guidance uses your released academic evidence.")
        with transaction.atomic():
            data = snapshot(request, institution_id, offering_id)
        items = data["courses"] if offering_id is None else [data]
        facts = {}

        def add(kind, claim, action, **values):
            facts["f" + str(len(facts) + 1)] = {"kind": kind, "student_safe": True, "claim": claim,
                                                 "action": action, "values": values}

        for item in items[:6]:
            title = item["course"]["title"]
            for note in item["observations"]:
                add(note["kind"], f"{title}: {note['claim']}", note["next_step"])
            for row in item["results"][:3]:
                add("released_mark", f"{row['title']}: {row['score'].normalize():f}/{row['maximum'].normalize():f}.",
                    "Use feedback on this work to identify one useful practice task.",
                    score=str(row["score"]), maximum=str(row["maximum"]))
            if not item["trend_evaluated"]:
                add("coverage", f"{title}: there is too little comparable evidence to describe a trend.",
                    "Review individual released marks and wait for comparable results.")
        facts = dict(list(facts.items())[:12])
        material = [key for key, fact in facts.items() if fact["kind"] in academic_patterns][:1]
        model = getattr(settings, "AWARD_NARRATIVE_MODEL", "")
        order = list(facts)[:3]
        source = "fallback"
        if model and facts:
            try:
                result = award_narrative.validate_plan(award_narrative.local_plan(facts, model), facts)
                order = list(dict.fromkeys([*material, *result["student"]]))[:3]
                source = "local_model"
            except (OSError, HTTPException, URLError, ValueError, TypeError, KeyError):
                pass
        with transaction.atomic():
            if award_narrative.digest(snapshot(request, institution_id, offering_id)) != award_narrative.digest(data):
                raise Conflict()
        return private(Response({"source": source, "steps": [{"evidence": facts[key]["claim"], "action": facts[key]["action"]}
                                                             for key in order]}))


root = "api/institutions/<int:institution_id>/student-academics/"
course = root + "courses/<int:offering_id>/"
urlpatterns = [
    path(root, Workspace.as_view()), path(course, Workspace.as_view()),
    path(root + "guide/", Guidance.as_view()), path(course + "guide/", Guidance.as_view()),
]
