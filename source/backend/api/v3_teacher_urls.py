"""Assigned-teacher reads and human-confirmed support for onboarded institutions."""
from http.client import HTTPException
from urllib.error import URLError

from django.conf import settings
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Prefetch, Q, Value
from django.db.models.functions import Concat
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone
from rest_framework import exceptions, serializers
from rest_framework.response import Response

from . import models as m
from .institutional_access import resolve_scope, visible_enrollments, visible_offerings
from .services import academic_publication, award_followup, award_narrative, onboarding, teacher_academics as academic
from .services import teacher_support
from .services import v3_mixed_intelligence as mixed
from .services.integrations import share_row
from .teacher_intelligence import TeacherRead
from .teacher_workflow import ConfirmedCommand, Conflict, TeacherSupport, TeacherSupportEvent, command


def teacher(request, institution_id):
    if not getattr(settings, "V3_TEACHER_ENABLED", False):
        raise exceptions.NotFound()
    institution, membership = resolve_scope(request.user, institution_id)
    if membership.institutional_role != "teacher" or not onboarding.enabled(institution):
        raise exceptions.NotFound()
    return institution, membership


def course(request, institution_id, offering_id):
    institution, membership = teacher(request, institution_id)
    offering = get_object_or_404(visible_offerings(institution, membership).select_related("academic_term"), pk=offering_id)
    roster = visible_enrollments(institution, membership).filter(course_offering=offering).select_related(
        "membership__user", "course_offering__academic_term")
    return institution, membership, offering, roster


def support_scope(request, institution_id, offering_id, enrollment_id):
    institution, membership, _, roster = course(request, institution_id, offering_id)
    if request.method == "POST":
        # Match the institutional access writer and guard exact retries under the same lock.
        if not share_row(m.Institution, institution.pk) or not share_row(m.User, request.user.pk):
            raise exceptions.NotFound()
        m.InstitutionMembership.objects.select_for_update().filter(pk=membership.pk).first()
        institution, membership, _, roster = course(request, institution_id, offering_id)
    return institution, membership, roster, get_object_or_404(roster, pk=enrollment_id)


class V3Support(TeacherSupport):
    scope = staticmethod(support_scope)

    @staticmethod
    def capture_baseline(enrollment):
        offering = enrollment.course_offering
        rows, _, _ = academic.evidence(offering.academic_term.institution, offering,
                                       m.Enrollment.objects.filter(pk=enrollment.pk), timezone.now())
        return award_followup.manual_baseline(rows)

    @staticmethod
    def resolve_signal(institution, roster, enrollment, selector):
        if selector is None:
            return None
        now = timezone.now()
        rows, _, _ = academic.evidence(institution, enrollment.course_offering, roster.filter(pk=enrollment.pk), now)
        for signal in support_signals(institution, enrollment, rows):
            if all(signal[field] == selector[field] for field in ("category", "topic", "digest")):
                return {**signal, "evaluated_at": now.isoformat()}
        raise teacher_support.WorkflowConflict


def support_signals(institution, enrollment, rows):
    return [teacher_support.signal_snapshot(snapshot) for advisory in academic.signals(rows)
            if (snapshot := academic.support_signal(institution, enrollment, rows, advisory))]


class V3SupportEvent(TeacherSupportEvent):
    scope = staticmethod(support_scope)

    @staticmethod
    def capture_comparison(plan):
        enrollment = plan.enrollment
        offering = enrollment.course_offering
        rows, _, _ = academic.evidence(plan.teacher.institution, offering,
                                       m.Enrollment.objects.filter(pk=enrollment.pk), timezone.now())
        return current_comparison(plan, rows)


def support_queue(member, roster):
    if not teacher_support.enabled():
        return None, []
    plans = teacher_support.plans_for(member, roster).select_related(
        "enrollment__membership__user", "enrollment__course_offering").prefetch_related(
        Prefetch("events", queryset=m.AcademicInterventionEvent.objects.order_by("-sequence"), to_attr="history"))
    today = timezone.localdate()
    queue = []
    totals = {"active": 0, "follow_up_due": 0}
    for plan in plans:
        event = plan.history[0]
        state = teacher_support.status_as_of(event, today)
        totals["active"] += event.status in ("active", "further_support")
        totals["follow_up_due"] += state == "follow_up_due"
        if event.status in ("planned", "active", "further_support"):
            queue.append({"id": plan.pk, "learner": academic.learner_identity(plan.enrollment),
                          "offering": plan.enrollment.course_offering_id, "course": plan.enrollment.course_offering.title,
                          "state": state, "follow_up_on": event.follow_up_on})
    return totals, sorted(queue, key=lambda row: (row["follow_up_on"] is None, row["follow_up_on"], row["id"]))


def dashboard_snapshot(request, institution_id):
    institution, membership = teacher(request, institution_id)
    roster = visible_enrollments(institution, membership)
    offerings = visible_offerings(institution, membership).select_related("academic_term").order_by("title", "pk")
    courses, attention = academic.dashboard(institution, offerings, roster, timezone.now())
    support, follow_ups = support_queue(membership, roster)
    briefing = academic.briefing(courses, support, follow_ups)
    return roster, courses, attention, support, follow_ups, briefing


def course_snapshot(request, institution_id, offering_id):
    institution, membership, offering, roster = course(request, institution_id, offering_id)
    now = timezone.now()
    metadata = academic.managed_metadata(institution, offering)
    rows, analytics, sync = academic.evidence(institution, offering, roster, now, metadata=metadata)
    grouped = academic.by_learner(rows)
    outcomes = academic.offering_outcomes(institution, offering, roster, rows, now, metadata=metadata)
    support, queue = support_queue(membership, roster)
    queue_by_learner = {}
    for plan in queue:
        queue_by_learner.setdefault(plan["learner"]["id"], plan)
    evaluated, signals, learners = 0, [], {}
    for enrollment in roster:
        results = grouped.get(enrollment.pk, [])
        window = academic.comparable_window(results)
        outcome = outcomes[enrollment.pk]
        advisories = outcome["signals"]
        identity = academic.learner_identity(enrollment)
        plan = queue_by_learner.get(enrollment.pk)
        evaluated += academic.evaluated(outcome)
        learners[enrollment.pk] = {**identity, "results": len(results), "has_trend": window is not None,
                                   "evaluated": academic.evaluated(outcome),
                                   "polarities": sorted({item["polarity"] for item in advisories}),
                                   "signals": [item["kind"] for item in advisories], "support": plan}
        for signal in advisories:
            signals.append({**signal, "learner": identity, "support": plan})
    signals.sort(key=academic.signal_order)
    card = {"id": offering_id, "enrolments": len(learners), "not_evaluated": len(learners) - evaluated,
            "attention": sum(academic.has_polarity(outcome, "concern") for outcome in outcomes.values()),
            "verified_results": len(rows),
            "positive": sum(academic.has_polarity(outcome, "positive") for outcome in outcomes.values()),
            "rule_coverage": academic.rule_coverage(outcomes.values()), "average": analytics["course_average"],
            "last_sync": sync, "evidence_version": award_narrative.digest([rows, outcomes])}
    briefing = academic.briefing([card], support, queue)
    return institution, offering, roster, metadata, rows, analytics, sync, grouped, learners, signals, briefing, queue


def attention_page(params, signals):
    kind = params.get("attention_kind", "concerns")
    query = params.get("attention_q", "").strip().casefold()
    polarities = {"concerns": "concern", "positive": "positive", "descriptive": "descriptive"}
    if kind not in polarities or len(query) > 100:
        raise exceptions.ValidationError("Choose an available attention filter.")
    outcomes = [row for row in signals if row["polarity"] == polarities[kind]
                and (not query or query in row["learner"]["name"].casefold()
                     or query in (row["learner"]["identifier"] or "").casefold())]
    page = Paginator(outcomes, 6).get_page(params.get("attention_page"))
    return {"results": list(page.object_list), "count": page.paginator.count,
            "page": page.number, "pages": page.paginator.num_pages}


class Dashboard(TeacherRead):
    @transaction.atomic
    def get(self, request, institution_id):
        roster, courses, attention, support, follow_ups, briefing = dashboard_snapshot(request, institution_id)
        attention = [signal for signal in attention if signal["polarity"] == "concern"]
        return Response({"courses": courses, "enrolments": roster.count(),
                         "learners": roster.values("membership_id").distinct().count(),
                         "attention": attention[:8], "attention_count": len(attention),
                         "support": support, "follow_ups": follow_ups[:8],
                         "briefing": briefing,
                         "teacher": request.user.first_name or request.user.get_full_name() or "Teacher"})


class Course(TeacherRead):
    @transaction.atomic
    def get(self, request, institution_id, offering_id):
        institution, offering, roster, metadata, rows, analytics, sync, grouped, projected, signals, briefing, queue = course_snapshot(
            request, institution_id, offering_id)
        query = request.query_params.get("q", "").strip()
        if len(query) > 100:
            raise exceptions.ValidationError("Search must be 100 characters or fewer.")
        signal_filter = request.query_params.get("signal", "")
        order = request.query_params.get("sort", "name")
        if signal_filter not in ("", "attention", "positive", "clear", "unavailable") or order not in ("name", "standing", "evidence"):
            raise exceptions.ValidationError("Choose an available roster filter and sort.")
        matches = roster
        if query:
            matches = roster.alias(full_name=Concat("membership__user__first_name", Value(" "), "membership__user__last_name")).filter(
                Q(full_name__icontains=query) | Q(membership__student_identifier__icontains=query))
        config = academic.local_context(institution, offering) if metadata is None else metadata
        policy = academic.weight_policy(institution, offering, config=config)
        candidates = [{**projected[pk], "standing": academic.weighted_standing(policy, grouped.get(pk, []))}
                      for pk in (matches.values_list("pk", flat=True) if query else projected)]
        def matches_signal(row):
            return (not signal_filter or signal_filter == "attention" and "concern" in row["polarities"]
                    or signal_filter == "positive" and "positive" in row["polarities"]
                    or signal_filter == "clear" and row["evaluated"] and not set(row["polarities"]) & {"concern", "positive"}
                    or signal_filter == "unavailable" and not row["evaluated"])

        def sort_key(row):
            name = (row["name"].casefold(), row["id"])
            if order == "standing":
                standing = row["standing"]
                return (standing is None, -(standing["performance"] if standing else 0), *name)
            return (-row["results"], *name) if order == "evidence" else name

        learners = self.paginate_queryset(sorted(filter(matches_signal, candidates), key=sort_key))
        return Response({"course": academic.course_identity(offering), "roster_size": roster.count(),
            "roster": self.get_paginated_response(learners).data, "analytics": analytics, "verified_results": len(rows),
            "attention": attention_page(request.query_params, signals), "briefing": briefing,
            "trend_evaluated": briefing["rule_coverage"]["decline"]["eligible"], "last_sync": sync,
            "sources": sorted({row["source"] for row in rows}), "support": briefing["support"], "follow_ups": queue[:8]})


def current_comparison(plan, rows):
    boundary = plan.events.filter(status="active").order_by("sequence").values_list("created_at", flat=True).first()
    return award_followup.compare_v3(plan, rows, boundary)


def comparison(membership, enrollment, rows):
    plan = teacher_support.plans_for(membership, [enrollment]).order_by("-created_at", "-pk").first()
    if not plan:
        return None
    current = current_comparison(plan, rows)
    activity_refs = {str(row["id"]): row.get("activity_reference") for row in rows}
    history = []
    for event in plan.events.filter(comparison__isnull=False).order_by("-sequence")[:20]:
        stored = event.comparison
        points = stored["before"] + stored["after"]
        stale = any(activity_refs.get(row["revision_id"]) != row.get("source_reference") for row in points)
        history.append({**stored, "sequence": event.sequence, "recorded_at": event.created_at, "stale": stale})
    return {**current, "history": history}


def can_message(member, offering, now):
    return offering.status == "open" and offering.academic_term.status == "open" and m.AcademicPublicationGrant.objects.filter(
        membership=member, offering=offering, starts_at__lte=now, expires_at__gt=now, revoked_at__isnull=True).exists()


def fact_number(value):
    # Whole marks remain JSON integers. Fractional marks retain their exact
    # canonical decimal text because the model only selects fact identifiers.
    return int(value) if value == value.to_integral_value() else format(value.normalize(), "f")


def select_narrative(facts, required, *, use_model=True):
    selected = [*required, *[key for key in facts if key not in required]][:3]
    model = getattr(settings, "AWARD_NARRATIVE_MODEL", None)
    if (use_model and getattr(settings, "V3_TEACHER_LOCAL_AI", False) and model and facts
            and getattr(settings, "AWARD_NARRATIVE_MODEL_REVISION", None)):
        try:
            plan = award_narrative.validate_plan(award_narrative.local_plan(facts, model, required), facts, required)
            return "local_model", award_narrative.LEADS[plan["lead"]], plan["teacher"], award_narrative.DRAFTS[plan["draft"]]
        except (OSError, URLError, HTTPException, ValueError, TypeError, KeyError):
            pass
    return "deterministic", award_narrative.LEADS["summary"], selected, award_narrative.DRAFTS["check_in"]


def briefing_facts(briefing):
    facts = {}

    def add(kind, claim, **values):
        facts[kind] = {"kind": kind, "student_safe": False, "values": values, "claim": claim}

    attention, evaluated = briefing["attention"], briefing["evaluated"]
    total = briefing["enrolments"]
    add("coverage", f"{evaluated} of {total} enrolments were eligible for at least one advisory rule.",
        evaluated=evaluated, total=total, verified_results=briefing["verified_results"])
    if attention or any(counts["eligible"] for kind, counts in briefing["rule_coverage"].items() if mixed.RULES[kind][0] == "concern"):
        claim = (f"{attention} distinct enrolments have at least one supported academic concern."
                 if attention and set(briefing["patterns"]) != {"decline"} else
                 f"Declining performance was detected in {attention} distinct enrolments." if attention else
                 "No concern was detected by the rules with enough evidence.")
        add("attention", claim, count=attention, enrolments=total)
    if briefing["positive"]:
        positive = briefing["positive"]
        counts = {kind: count for kind, count in briefing["patterns"].items() if mixed.RULES[kind][0] == "positive"}
        add("positive", f"Positive patterns were detected in {positive} evaluated enrolments.",
            count=positive, patterns=counts)
    performance = briefing["performance"]
    if len(performance) == 1:
        average = performance[0]["average"]
        percent = average["percent"]
        add("performance", f"The eligible assessments have a {percent}% unweighted mean across {average['assessments']} assessments.",
            percent=str(percent), assessments=average["assessments"])
    elif performance:
        add("performance", f"{len(performance)} offerings have sufficient marks for their own course mean.", offerings=len(performance))
    if briefing["support"]:
        support = briefing["support"]
        add("support", f"{support['active']} support plans are active and {support['follow_up_due']} follow-ups are due.", **support)
    return facts


class BriefingExplain(TeacherRead):
    def post(self, request, institution_id, offering_id=None):
        if request.data:
            raise exceptions.ValidationError("Briefings use the authorized academic scope.")

        def snapshot():
            if offering_id is None:
                return dashboard_snapshot(request, institution_id)[-1]
            return course_snapshot(request, institution_id, offering_id)[-2]

        with transaction.atomic():
            briefing = snapshot()
        facts = briefing_facts(briefing)
        required = ["attention", "coverage"] if "attention" in facts else ["coverage"]
        source, lead, selected, _ = select_narrative(facts, required, use_model=bool(briefing["verified_results"]))
        with transaction.atomic():
            if snapshot()["version"] != briefing["version"]:
                raise Conflict()
        return Response({"version": briefing["version"], "source": source, "lead": lead,
                         "claims": [facts[key]["claim"] for key in selected],
                         "action": ("Open the concerns and review the linked evidence before deciding on support."
                                    if briefing["attention"] else "Review evidence coverage before deciding whether more information is needed."),
                         "limitation": "Rules have different evidence requirements. Open Evidence coverage by rule for each denominator."})


class Learner(TeacherRead):
    @transaction.atomic
    def get(self, request, institution_id, offering_id, enrollment_id):
        institution, member, offering, roster = course(request, institution_id, offering_id)
        enrollment = get_object_or_404(roster, pk=enrollment_id)
        now = timezone.now()
        metadata = academic.managed_metadata(institution, offering)
        all_rows, _, _ = academic.evidence(institution, offering, roster, now, metadata=metadata)
        rows = academic.by_learner(all_rows).get(enrollment_id, [])
        outcome = academic.offering_outcomes(institution, offering, roster, all_rows, now, metadata=metadata)[enrollment_id]
        config = academic.local_context(institution, offering) if metadata is None else metadata
        policy = academic.weight_policy(institution, offering, config=config)
        return Response({"course": academic.course_identity(offering), "learner": academic.learner_identity(enrollment),
            "rows": [{key: val for key, val in row.items() if key != "questions"} for row in rows],
            "signals": outcome["signals"], "rule_outcomes": outcome["outcomes"], "evaluated": academic.evaluated(outcome),
            "submissions": outcome["submissions"], "category_performance": mixed.category_performance(rows),
            "trend_evaluated": academic.comparable_window(rows) is not None,
            "trend": academic.comparable_window(rows) or [], "comparable_series": academic.assessment_series(rows),
            "standing": academic.weighted_standing(policy, rows),
            "what_if": academic.what_if(institution, offering, enrollment, policy, rows, now, metadata=metadata),
            "support_enabled": teacher_support.enabled(),
            "follow_up": comparison(member, enrollment, rows) if teacher_support.enabled() else None,
            "support_signals": support_signals(institution, enrollment, rows) if teacher_support.enabled() else [],
            "messages": academic_publication.released_feedback(enrollment, now),
            "can_message": can_message(member, offering, now)})


class Explain(TeacherRead):
    def post(self, request, institution_id, offering_id, enrollment_id):
        if request.data:
            raise exceptions.ValidationError("Explanations use the verified learner record.")
        def snapshot():
            institution, _, offering, roster = course(request, institution_id, offering_id)
            get_object_or_404(roster, pk=enrollment_id)
            now = timezone.now()
            metadata = academic.managed_metadata(institution, offering)
            cohort, _, _ = academic.evidence(institution, offering, roster, now, metadata=metadata)
            return (academic.by_learner(cohort).get(enrollment_id, []),
                    academic.offering_outcomes(institution, offering, roster, cohort, now, metadata=metadata)[enrollment_id])

        with transaction.atomic():
            rows, outcome = snapshot()
        facts = {f"grade_{index}": {"kind": "released_result", "student_safe": True,
                 "values": {"score": fact_number(row["score"]), "maximum": fact_number(row["maximum"])},
                 "claim": f"{row['title']}: {row['score'].normalize():f}/{row['maximum'].normalize():f}"}
                 for index, row in enumerate(rows[:8], 1)}
        window = academic.comparable_window(rows) or []
        advisories = outcome["signals"]
        primary = next((row for row in advisories if row["polarity"] == "concern"), advisories[0] if advisories else None)
        required = []
        if primary or window:
            marks = [fact_number(row["percent"]) for row in window]
            kind = primary["kind"] if primary else "evaluated_trend"
            claim = primary["reason"] if primary else "The comparable results did not meet an attention or strength threshold."
            facts["verified_trend"] = {"kind": kind, "student_safe": False,
                "values": {"sample": len(primary["assessments"])} if primary else {"ordered_percentages": marks}, "claim": claim}
            required = ["verified_trend"]
        output, lead, selected, draft = select_narrative(facts, required)
        # Recheck assignment after potentially slow inference.
        with transaction.atomic():
            if snapshot() != (rows, outcome):
                raise Conflict()
        return Response({"source": output, "lead": lead, "claims": [facts[key]["claim"] for key in selected], "draft": draft,
            "interpretation": facts["verified_trend"]["claim"] if required else "There is insufficient comparable evidence to establish a trend.",
            "support_evidence": primary["assessments"] if primary else academic.assessment_points(window),
            "action": primary["action"] if primary else "Discuss the available work with the learner and agree on a next step.",
            "limitation": ("These observations cannot establish a cause." if required else
                           "The available marks do not establish a trend, submission pattern or topic-level weakness.")})


class MessageInput(ConfirmedCommand):
    confirmed = serializers.BooleanField()
    request_id = serializers.UUIDField()
    body = serializers.CharField(max_length=1000)


class Message(TeacherRead):
    @transaction.atomic
    def post(self, request, institution_id, offering_id, enrollment_id):
        course(request, institution_id, offering_id)
        values = command(MessageInput, request)
        args = dict(actor=request.user, institution_id=institution_id, offering_id=offering_id, enrollment_id=enrollment_id)
        enrollment, member, _ = academic_publication._scope(**args)
        m.InstitutionMembership.objects.select_for_update().filter(pk=member.pk).first()
        previous = m.FeedbackPublicationEvent.objects.filter(publisher=member, request_id=values["request_id"]).first()
        if previous:
            if previous.feedback.enrollment_id != enrollment.pk or previous.revision.body != values["body"]:
                raise Conflict()
            return Response({"id": previous.pk}, status=200)
        revision = academic_publication.record_feedback(**args, body=values["body"])
        event = academic_publication.publish_feedback(**args, revision_id=revision.pk, action="release",
            request_id=values["request_id"], expected_event_id=None, reason="Teacher-confirmed support message")
        return Response({"id": event.pk}, status=201)


root = "api/institutions/<int:institution_id>/teacher-academics/"
offering = root + "courses/<int:offering_id>/"
learner = offering + "learners/<int:enrollment_id>/"
urlpatterns = [
    path(root, Dashboard.as_view()),
    path(root + "explain/", BriefingExplain.as_view()),
    path(offering, Course.as_view()),
    path(offering + "explain/", BriefingExplain.as_view()),
    path(learner, Learner.as_view()),
    path(learner + "explain/", Explain.as_view()),
    path(learner + "messages/", Message.as_view()),
    path(learner + "support/", V3Support.as_view()),
    path(learner + "support/<int:intervention_id>/events/", V3SupportEvent.as_view()),
]
