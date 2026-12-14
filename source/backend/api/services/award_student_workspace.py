"""Read-only student projection for the active Award semester."""
from collections import Counter

from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .. import models as m
from ..award_contract import instant
from ..institutional_access import resolve_scope, visible_enrollments
from ..student_workspace import course_summary, student_feedback
from .award_intelligence import evaluate, _pct
from .award_narrative import explain
from .award_semester_import import checkpoint

ACTIONS = {
    "improvement": ("strength", "Keep using the practice routine that is working."),
    "recovery": ("strength", "Review what you did on the most recent quiz and keep practising."),
    "consistent_strength": ("strength", "Try a more challenging practice problem on the same material."),
    "skill_strength": ("strength", "Keep this skill fresh with a short mixed practice set."),
    "skill_gap": ("improvement", "Rework a tagged practice question and ask your teacher to review your approach."),
    "decline": ("improvement", "Review the comparable quizzes and take a specific question to your teacher."),
    "missing": ("improvement", "Check the assignment instructions and ask your teacher about your options."),
    "repeated_lateness": ("improvement", "Choose a start date for the next assignment and leave time before the deadline."),
}


def _course(user, institution, enrollment, name, cutoff, feedback=(), *, planning=False):
    offering = enrollment.course_offering
    observed = {
        row["definition_id"]: row
        for row in checkpoint(user, institution.pk, offering.pk, name, student_detail=True)
    }
    definitions = m.AssessmentDefinitionRevision.objects.filter(
        definition__institution=institution, definition__course_offering=offering,
        sequence=1, availability="available", publication="published",
    ).order_by("due_at", "title", "pk")
    feedback_by_id = {item["id"]: item for item in feedback}
    linked = {}
    if feedback_by_id:
        associations = m.StudentFeedback.objects.filter(
            pk__in=feedback_by_id, enrollment=enrollment, participation__enrollment=enrollment,
        ).values_list("pk", "participation__definition_id")
        for feedback_id, definition_id in associations:
            linked.setdefault(definition_id, []).append(feedback_by_id[feedback_id])
    history, evidence, behavior = [], [], Counter()
    for definition in definitions:
        fact = observed.get(str(definition.definition_id))
        due = definition.due_at
        future = due is not None and due > cutoff
        submission = fact["submission"] if fact else "unknown"
        released = bool(fact and fact["state"] == "released" and fact["coverage"] == "confirmed"
                        and fact["score"] is not None and fact["maximum"] > 0
                        and 0 <= fact["score"] <= fact["maximum"])
        if future:
            state = "not_yet_due"
        elif released:
            state = "released"
        elif not fact or fact["coverage"] != "confirmed":
            state = "unknown"
        elif submission in ("missing", "excused"):
            state = submission
        elif fact["state"] in ("unreleased", "withheld", "released"):
            state = "unreleased"
        elif submission in ("submitted", "late"):
            state = "submitted_ungraded"
        else:
            state = "unknown"
        score = fact["score"] if released and not future else None
        row = {
            "title": definition.title, "category": definition.category, "due": due,
            "weight": definition.weight if definition.weight_unit == "percentage" else None,
            "state": state, "submission": submission, "score": score,
            "maximum": definition.maximum_score if score is not None else None,
            "percent": float(_pct(score, definition.maximum_score)) if score is not None else None,
            "submitted": fact["submitted_at"] if fact else None,
            "academic_release": fact["academic_release"] if score is not None else None,
            "publication": "released" if score is not None else None,
            "coverage": fact["coverage"] if fact else "unknown",
            "feedback": linked.get(definition.definition_id, []),
            **({"paper_totals_only": True} if released and fact.get("paper_totals_only") else {}),
        }
        if planning:
            row["planning_maximum"] = (definition.maximum_score if future and definition.weight_unit == "percentage"
                                       and definition.weight_scope == "course" and definition.score_kind == "numeric" else None)
            if definition.weight_scope != "course":
                row["weight"] = None
        history.append(row)
        if not future and due is not None and definition.weight_unit == "percentage":
            safe_fact = fact
            if fact and not released and fact["state"] == "released":
                safe_fact = {**fact, "state": "unreleased", "score": None, "questions": []}
            evidence.append((definition, submission, safe_fact))
        if not future and fact and fact["coverage"] == "confirmed":
            if submission in ("submitted", "late") and fact["submitted_at"]:
                behavior["late" if submission == "late" else "on_time"] += 1
            elif submission == "missing" and fact["canonical_submission"] == "not_submitted":
                behavior["missing"] += 1
    intelligence = evaluate(evidence, {}, cutoff)
    insights = []
    for signal in intelligence["signals"]:
        if signal["type"] in ACTIONS:
            kind, next_step = ACTIONS[signal["type"]]
            insights.append({"kind": kind, "claim": signal["reason"], "next_step": next_step,
                             "assessments": [{"title": row["assessment"], "date": row["due"]}
                                             for row in signal["observations"]],
                             "limitation": signal["limitations"]})
    standing = intelligence["standing"]
    teacher_names = m.TeacherAssignment.objects.filter(
        course_offering=offering, status="active", membership__institution=institution,
        membership__status="active", membership__institutional_role="teacher",
        membership__user__is_active=True,
    ).select_related("membership__user").order_by("pk")
    course = course_summary(enrollment)
    course.pop("enrolled_at")
    course.update(
        teachers=[assignment.membership.user.get_full_name() for assignment in teacher_names
                  if assignment.membership.user.get_full_name()],
        standing=standing["performance"], graded_weight=standing["graded_weight"],
        assessments=history, insights=insights,
        trend_evaluable=intelligence["trend_evaluable"],
    )
    confirmed = sum(behavior.values())
    narrative = {"checkpoint": name, "as_of": cutoff, "report": {
        "learner": {"intelligence": intelligence}, "timeline": history,
        "behavior": {**behavior, "confirmed": confirmed}, "projection": None, "projection_blocked": False,
    }}
    return course, narrative


def student_workspace(user, institution_id, offering_id=None, *, narrative=False, planning=False):
    institution, member = resolve_scope(user, institution_id)
    if institution.code != "AWARD-EP003" or member.institutional_role != m.InstitutionMembership.Role.STUDENT:
        raise Http404
    from .award_sync import SOURCE, current_checkpoint
    receipt = get_object_or_404(m.AwardSemesterReceipt, source__institution=institution, source__namespace=SOURCE)
    name = current_checkpoint(receipt)
    cutoff = instant(receipt.checkpoints[name])
    enrollments = visible_enrollments(institution, member).select_related("course_offering__academic_term")
    enrollment_map = dict(m.ExternalOfferingIdentity.objects.filter(
        record__source=receipt.source, target_id__in=enrollments.values("course_offering_id"),
    ).values_list("target_id", "record__external_id"))
    learner = m.ExternalMembershipIdentity.objects.filter(
        record__source=receipt.source, target=member,
    ).values_list("record__external_id", flat=True).first()
    from . import award_local_paper

    if not learner and (planning or not award_local_paper.enabled()):
        raise Http404
    suffix = learner.removeprefix("award-sem-student-") if learner else None
    enrolled = []
    for enrollment in enrollments.order_by("course_offering__title"):
        starts = receipt.enrollment_dates.get(f"{enrollment_map.get(enrollment.course_offering_id)}-student-{suffix}")
        if starts and instant(starts) <= cutoff:
            enrolled.append(enrollment)
        elif enrollment.course_offering_id not in enrollment_map and not planning:
            local = award_local_paper.projected_enrollments(institution, enrollment.course_offering_id, cutoff)
            if local is not None and enrollment.pk in local:
                enrolled.append(enrollment)
    if offering_id is not None:
        enrollment = next((row for row in enrolled if row.course_offering_id == offering_id), None)
        if enrollment is None:
            raise Http404
        feedback = student_feedback(enrollment, timezone.now()) if not narrative else {}
        course, payload = _course(user, institution, enrollment, name, cutoff, feedback.get("items", []))
        if narrative:
            summary = explain(payload, prioritize=False)
            return {key: summary[key] for key in ("source", "student_summary", "limitations")}
        return {"award": True, "checkpoint": name, "as_of": cutoff, "course": course,
                "feedback": feedback}
    return {"award": True, "checkpoint": name, "as_of": cutoff,
            "student": user.get_full_name() or user.get_username(),
            "courses": [_course(user, institution, enrollment, name, cutoff, planning=planning)[0] for enrollment in enrolled]}
