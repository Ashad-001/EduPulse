"""Read-only, feature-gated academic dialogue with short-lived context."""
import re

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.urls import path
from rest_framework import exceptions, serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .browser_sessions import private
from .institutional_access import resolve_scope, visible_enrollments
from .services import assistant_intents as intents, award_narrative, v3_assistant as assistant, v3_student
from .teacher_workflow import Conflict

SALT = "v3-academic-assistant-context-v1"


class Context(serializers.Serializer):
    offering = serializers.IntegerField(required=False, min_value=1, max_value=2**63 - 1)
    learner = serializers.IntegerField(required=False, min_value=1, max_value=2**63 - 1)


class Turn(serializers.Serializer):
    question = serializers.CharField(max_length=480)
    context = Context(required=False)
    continuation = serializers.CharField(max_length=2048, required=False)

    def validate(self, attrs):
        if "context" in attrs and "continuation" in attrs:
            raise serializers.ValidationError("Start a fresh conversation to switch context.")
        if set(self.initial_data) - self.fields.keys():
            raise serializers.ValidationError("Unexpected assistant fields.")
        return attrs


def access(request, institution_id):
    if not getattr(settings, "V3_ASSISTANT_ENABLED", False):
        raise exceptions.NotFound()
    _, membership = resolve_scope(request.user, institution_id)
    role = membership.institutional_role
    institution, member, courses = assistant.scope(request, institution_id, role)
    return role, institution, member, courses.order_by("title", "pk")


def clarify(text, choices=()):
    return assistant.Answer(status="clarify", intro=text, choices=list(choices))


def resolve_turn(request, institution_id, body, prior):
    role, institution, member, courses = access(request, institution_id)
    question = intents.normalize(body["question"])
    root = f"/institutions/{institution_id}"
    state = prior or body.get("context", {})
    offering = get_object_or_404(courses, pk=state["offering"]) if state.get("offering") else None
    learner = None
    roster = visible_enrollments(institution, member) if role == "teacher" else None
    if state.get("learner"):
        if role != "teacher" or offering is None:
            raise exceptions.NotFound()
        learner = get_object_or_404(roster.select_related("membership__user"), pk=state["learner"], course_offering=offering)
    rule_filter = intents.concern_filter(question) if role == "teacher" and not intents.BLOCKED.search(question) else None
    intent = "attention" if rule_filter else intents.classify(question, role, state.get("intent"))
    if role == "teacher" and intent == "support":
        rule_filter = "improved" if "improvement" in question else "due" if "follow" in question else "received"
    scoped_courses = list(courses[:50])
    matches = assistant.match_courses(scoped_courses, question)
    goal_kind, goal_value = intents.requested_target(question) if intent == "goal" else (None, None)
    pending_goal = {"pending_target": goal_value + "%"} if goal_kind == "course" and goal_value else {}
    if len(matches) > 1 and not (role == "student" and intent == "what_if" and intents.COURSE_GRADE.search(question)):
        return clarify("Which course should I use?", [row.title for row in matches[:6]]), {
            **state, "offering": None, "learner": None, "intent": intent or "overview", "pending": True, **pending_goal}
    if not intent and not intents.BLOCKED.search(question):
        named_learner = role == "teacher" and assistant.match_learners(
            (roster.filter(course_offering=offering) if offering else roster).order_by("pk"), question) if state.get("pending") else []
        if matches or named_learner:
            intent = state.get("intent") if state.get("pending") else "overview"
    qualifier = intents.COURSE_QUALIFIER.search(question)
    if not matches and qualifier and qualifier[0].startswith(("switch to", "in ", "for ")) and goal_kind == "course":
        return clarify("Which authorized course do you mean?", [row.title for row in scoped_courses[:6]]), {
            **state, "offering": None, "learner": None, "intent": "goal", "pending": True,
            **pending_goal}
    if not intent:
        return assistant.Answer(status="unsupported", intro=(
            "I can help with authorized grades, academic patterns and support options. Try a suggested academic question."
            if role == "teacher" else
            "I can help with your released marks, goals, verified deadlines and teacher guidance. Try a suggested academic question."
        )), state
    if matches:
        if offering and matches[0].pk != offering.pk:
            learner = None
        offering = matches[0]
    if role == "teacher" and intent in ("attention", "overview"):
        search = roster.filter(course_offering=offering) if offering else roster
        named = assistant.match_learners(search.order_by("pk"), question)
        if named or (intent == "overview" and learner and not state.get("suggested_focus")):
            intent = "learner"
            rule_filter = None
    if role == "teacher" and intent in ("attention", "overview"):
        learner = None
    if role == "teacher" and intent == "positive" and state.get("suggested_focus") and not intents.FOLLOW_UP.search(question):
        learner = None
    if role == "teacher" and intent in ("learner", "draft", "change", "positive", "evidence"):
        search = roster.filter(course_offering=offering) if offering else roster
        learners = assistant.match_learners(search.order_by("pk"), question)
        if len(learners) > 1:
            return clarify("More than one authorized enrolment matches. Which course or exact learner identifier should I use?",
                           sorted({row.course_offering.title for row in learners})[:6]), {
                               **state, "intent": intent, "pending": True}
        if learners:
            learner = learners[0]
            offering = get_object_or_404(courses, pk=learner.course_offering_id)
        if intent != "positive" and learner is None:
            choices = [row.membership.user.get_full_name() for row in search.select_related("membership__user").order_by("pk")[:6]]
            return clarify("Which learner should I inspect? Choose a learner or open the assistant from their report.",
                           list(dict.fromkeys(name for name in choices if name))), {
                               "offering": offering.pk if offering else None, "intent": intent, "pending": True}
    if role == "student" and offering is None and len(scoped_courses) == 1:
        offering = scoped_courses[0]
    next_state = {"offering": offering.pk if offering else None, "learner": learner.pk if learner else None,
                  "intent": intent}
    if role == "teacher":
        answer = assistant.teacher_answer(request, institution, member, offering, learner, intent, root, rule_filter=rule_filter,
            assignments_only=rule_filter == "confirmed_missing" and bool(re.search(r"\bmissing assignments?\b", question)))
        if answer.focus:
            next_state["offering"], next_state["learner"] = answer.focus
            next_state["suggested_focus"] = True
    else:
        previous = state.get("target")
        if state.get("pending_target") and intents.requested_target(question) == (None, None):
            question += " " + state["pending_target"]
        answer, target = assistant.student_answer(institution, member, offering,
            v3_student.enrolments(institution, member), intent, question, previous, root, state.get("marks"))
        if target:
            next_state["target"] = target
        if answer.mark_overrides:
            next_state["marks"] = answer.mark_overrides
        elif intent == "what_if" and answer.status == "clarify" and target == previous and state.get("marks"):
            next_state["marks"] = state["marks"]
        if answer.status == "clarify":
            next_state["pending"] = True
            kind, value = intents.requested_target(question)
            if not offering and kind == "course" and value:
                answer.choices = [row.title for row in scoped_courses[:6]]
                next_state["pending_target"] = value + "%"
    return answer, next_state


class ConversationError(exceptions.APIException):
    status_code = 400

    def __init__(self, message, code):
        super().__init__({"detail": message, "code": code})


class AcademicAssistant(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, institution_id):
        role, _, _, courses = access(request, institution_id)
        return private(Response({"role": role, "courses": list(courses.values("id", "title")[:50])}))

    def post(self, request, institution_id):
        form = Turn(data=request.data)
        form.is_valid(raise_exception=True)
        body = form.validated_data
        role, _, member, _ = access(request, institution_id)
        binding = [request.user.pk, institution_id, member.pk, role]
        prior = {}
        if "continuation" in body:
            try:
                token = signing.loads(body["continuation"], salt=SALT, max_age=900)
                if token["binding"] != binding:
                    raise signing.BadSignature()
                prior = token["state"]
            except signing.SignatureExpired as exc:
                raise ConversationError("This conversation expired after 15 minutes. Start a new conversation to use current evidence.",
                                        "context_expired") from exc
            except signing.BadSignature as exc:
                raise ConversationError("This conversation belongs to another workspace or could not be verified.",
                                        "context_invalid") from exc
        with transaction.atomic():
            answer, state = resolve_turn(request, institution_id, body, prior)
            fingerprint = award_narrative.digest([vars(answer), state])
        output = assistant.render(answer, role, state.get("intent"))
        if answer.facts:
            with transaction.atomic():
                current, current_state = resolve_turn(request, institution_id, body, prior)
                if award_narrative.digest([vars(current), current_state]) != fingerprint:
                    raise Conflict()
        output["continuation"] = signing.dumps({"binding": binding, "state": state}, salt=SALT)
        output["context"] = {key: state[key] for key in ("offering", "learner") if state.get(key)}
        return private(Response(output))


urlpatterns = [
    path("api/institutions/<int:institution_id>/academic-assistant/", AcademicAssistant.as_view()),
]
