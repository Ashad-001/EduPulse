"""Self-scoped projections of effective academic releases for onboarded institutions."""
from datetime import datetime

from django.conf import settings
from django.db.models import F
from django.http import Http404
from django.utils import timezone

from .. import models as m
from ..institutional_access import resolve_scope, visible_enrollments
from ..student_workspace import course_summary, student_feedback, v3_student_enabled, v3_student_releases
from . import academic_publication, award_goal_math, award_narrative, teacher_academics as academic
from . import simulated_sis
from .v3_mixed_intelligence import STUDENT_ACTIONS, category_performance


def scope(user, institution_id):
    institution, membership = resolve_scope(user, institution_id)
    if membership.institutional_role != "student" or not v3_student_enabled(institution_id):
        raise Http404
    return institution, membership


def enrolments(institution, membership):
    return visible_enrollments(institution, membership).select_related(
        "course_offering__academic_term").order_by("course_offering__title", "pk")


def upcoming(institution, offering, today):
    rows = m.AssessmentDefinitionRevision.objects.filter(definition__institution=institution,
          definition__course_offering=offering, successor__isnull=True,
          publication="published", availability="available").filter(
          pk=F("definition__current_revision_id"))
    result = []
    for row in rows:
        due = row.due_at if row.due_precision == "instant" else row.due_date if row.due_precision == "date_only" else None
        day = timezone.localdate(due) if row.due_precision == "instant" and due else due
        if day and day >= today and (row.due_precision != "instant" or due > timezone.now()):
            result.append({"id": row.pk, "title": row.title, "due": due, "day": day, "precision": row.due_precision})
    return sorted(result, key=lambda row: (row["day"], row["id"]))


def managed_upcoming(observations, now):
    upcoming_rows = [{
        "id": row["definition_id"], "title": row["title"], "due": row["due"],
        "day": timezone.localdate(row["due"]), "precision": "instant",
    } for row in observations if isinstance(row["due"], datetime) and row["due"].tzinfo and row["due"] > now
       and row["state"] not in ("excused", "on_time", "late")
       and row.get("native_submission_state") != "submitted"]
    return sorted(upcoming_rows, key=lambda row: (row["due"], row["id"]))


def course_data(institution, enrollment, now, *, planning=False):
    offering = enrollment.course_offering
    today = timezone.localdate(now)
    permitted = v3_student_releases(institution.pk, offering.pk, enrollment.pk, now)
    roster = m.Enrollment.objects.filter(pk=enrollment.pk)
    metadata = academic.managed_metadata(institution, offering)
    config = academic.local_context(institution, offering) if metadata is None else metadata
    rows, _, _ = academic.evidence(institution, offering, roster, now, released=permitted, metadata=metadata)
    policy = academic.weight_policy(institution, offering, config=config)
    outcome = academic.offering_outcomes(institution, offering, roster, rows, now,
                                        student=True, metadata=metadata)[enrollment.pk]
    window = academic.comparable_window(rows) or []
    future = (upcoming(institution, offering, today) if metadata is None
              else managed_upcoming(outcome["submissions"], now))
    insights = [{**row, "claim": row["reason"], "action": STUDENT_ACTIONS[row["kind"]],
                 "next_step": STUDENT_ACTIONS[row["kind"]]} for row in outcome["signals"]]
    if planning:
        recorded = {row["definition_id"]: row for row in rows}
        schedules = {row["id"]: row for row in future}
        pinned_future = config.get("future", {})
        verified_future = None if metadata is None else {
            row["definition_id"] for row in metadata.get("submissions", {}).get(enrollment.pk, ())
            if row.get("learner_visible") is True and row.get("planning_eligible") is True
        }
        started = set(m.AssessmentParticipation.objects.filter(enrollment=enrollment, institution=institution)
                      .values_list("definition_id", flat=True))
        assessments = []
        for pk, definition in (policy or {}).items():
            row, schedule = recorded.get(pk), schedules.get(pk)
            eligible = (schedule and schedule["day"] > today and pinned_future.get(pk) == schedule["day"]
                        and definition.definition_id not in started and (verified_future is None or pk in verified_future))
            assessments.append({
                "id": pk,
                "title": definition.title, "weight": definition.weight, "score": row["score"] if row else None,
                "maximum": row["maximum"] if row else definition.maximum_score,
                "planning_maximum": definition.maximum_score if eligible else None,
                "state": "released" if row else "not_yet_due" if eligible else "unresolved",
                "submission": "unknown", "due": schedule["due"] if schedule else None,
            })
        return {**course_summary(enrollment), "assessments": assessments,
                "standing": academic.weighted_standing(policy, rows),
                "insights": insights, "trend_evaluable": bool(window)}

    fields = ("id", "title", "category", "score", "maximum", "percent", "assessed_on", "released_at", "source",
              "assessment_subtype", "submission_format", "grading_scope")
    return {"course": course_summary(enrollment), "results": [{key: row[key] for key in fields} for row in rows],
            "pending_source_freshness": academic_publication.pending_source_freshness(institution.pk, offering.pk, [enrollment.pk], now),
            "standing": academic.weighted_standing(policy, rows), "trend": academic.assessment_points(window),
            "trend_evaluated": bool(window), "comparable_series": academic.assessment_series(rows),
            "evaluated": academic.evaluated(outcome), "observations": insights, "upcoming": future,
            "rule_outcomes": outcome["outcomes"], "submissions": outcome["submissions"],
            "category_performance": category_performance(rows),
            "what_if": academic.what_if(institution, offering, enrollment, policy, rows, now, metadata=metadata),
            "feedback": student_feedback(enrollment, now).get("items", [])}


def planning_context(institution, member):
    now = timezone.now()
    today = timezone.localdate(now)
    attested = getattr(settings, "V3_STUDENT_PLANNING", {}).get(institution.pk, {})
    sis = simulated_sis.student_record(institution, member)
    registrations = {row["enrollment_id"]: row for row in sis["registrations"]} if sis else {}
    courses = []
    active = enrolments(institution, member).filter(course_offering__academic_term__status="open",
        course_offering__academic_term__start_date__lte=today, course_offering__academic_term__end_date__gte=today)
    for enrollment in active:
        course = course_data(institution, enrollment, now, planning=True)
        registration = registrations.get(enrollment.pk)
        if registration and registration["offering_id"] == enrollment.course_offering_id:
            course["code"] = registration["course"]
            credits = registration["credits"]
        else:
            credits = None if sis else attested.get("credits", {}).get(course["id"])
        course["credits"] = credits if type(credits) is int and 1 <= credits <= 30 else None
        non_credit = credits == 0 if sis else course["id"] in attested.get("non_credit", ())
        course["credit_status"] = "non_credit" if non_credit else "credit"
        course["subject"] = None
        courses.append(course)
    points = sis["points"] if sis else attested.get("points", {})
    scale = {letter: str(value) for letter, value in points.items()}
    if set(scale) != set(award_goal_math.BOUNDARIES) or any(not 0 <= award_goal_math.decimal(value) <= 4 for value in scale.values()):
        scale = {}
    history = {"availability": "unavailable", "courses": [], "related": [], "gpa": None, "credits": None, "quality_points": None}
    rows = sis["completed_courses"] if sis else attested.get("history", {}).get(member.pk, [])
    if scale and rows and all(row["letter"] in scale and type(row["credits"]) is int and 1 <= row["credits"] <= 30
                              and type(row["term"]) is int and row["term"] > 0 for row in rows):
        if len({(row["course"], row["term"]) for row in rows}) == len(rows):
            records = [{**row, "points": scale[row["letter"]]} for row in rows]
            latest = award_goal_math.latest_attempts(records)
            credits, quality = award_goal_math.totals(latest.values())
            history.update(availability="available", courses=[{**row, "included": latest[row["course"]] == row} for row in records],
                           gpa=award_goal_math.shown(quality / credits), credits=credits,
                           quality_points=award_goal_math.shown(quality))
    if sis:
        totals_present = sis.get("gpa_credits") is not None
        if totals_present and history["availability"] == "available":
            history["reconciled"] = (sis["gpa_credits"] == credits
                                     and award_goal_math.decimal(sis["quality_points"]) == quality)
        history["source_reported"] = {
            "source": "Fictional simulated SIS",
            "semester_gpa": sis.get("semester_gpa"), "cumulative_gpa": sis.get("cumulative_gpa"),
            "gpa_credits": sis.get("gpa_credits"), "quality_points": sis.get("quality_points"),
            "semesters": sis.get("semester_gpas", []), "terms": sis["terms"],
            "receipt": sis["receipt_id"], "digest": sis["receipt_digest"],
        }
        history["registrations"] = [{**row, "title": course["title"]}
                                    for row in registrations.values() for course in courses
                                    if course["id"] == row["offering_id"]]
    policy = {"label": "Fictional demonstration policy" if scale else "Institutional GPA policy unavailable",
              "version": sis["policy_version"] if sis else "v3-fictional-1" if scale else "Unavailable", "points": scale,
              "boundaries": award_goal_math.BOUNDARIES if scale else {}, "rounding": "Displays two decimal places.",
              "assumptions": ["GPA is calculated from verified credits and grade points. It is separate from recorded GPA.",
                              "Hypothetical marks never change your released academic results."]}
    return {"checkpoint": "current", "as_of": today.isoformat(), "courses": courses,
            "history": history, "policy": policy, "v3": True}
