"""Award-only planner composed from authorized EP-008 facts."""
from decimal import Decimal
from http.client import HTTPException
import logging
import re
from urllib.error import URLError

from django.conf import settings
from django.http import Http404
from django.shortcuts import get_object_or_404

from .. import models as m
from ..institutional_access import resolve_scope
from .award_goal_history import project_history
from .award_goal_math import BOUNDARIES, CATALOG, course_plan, decimal, gpa_plan
from .award_narrative import digest, local_plan, validate_plan
from .award_semester_import import DIGEST
from .award_student_workspace import student_workspace
from .award_sync import SOURCE

logger = logging.getLogger("api.services.award_narrative.study_guide")
PROMPT_VERSION = "award-study-guide-v1"
URGENT = re.compile(r"\b(suicid\w*|kill myself|end my life|hurt myself|harm myself|self.harm|immediate danger|unsafe right now)\b", re.I)
DISTRESS = re.compile(r"\b(distress\w*|panic\w*|depress\w*|overwhelmed|hopeless|anxious|anxiety|struggling to cope|can.t cope|cannot cope|serious difficulty)\b", re.I)


def context(user, institution_id):
    institution, membership = resolve_scope(user, institution_id)
    from ..student_workspace import v3_student_enabled
    if membership.institutional_role == "student" and v3_student_enabled(institution_id):
        from .v3_student import planning_context
        return membership, planning_context(institution, membership)
    if institution.code != "AWARD-EP003" or membership.institutional_role != "student":
        raise Http404
    receipt = get_object_or_404(
        m.AwardSemesterReceipt, source__institution=institution, source__namespace=SOURCE, digest=DIGEST,
    )
    learner = m.ExternalMembershipIdentity.objects.filter(
        record__source=receipt.source, target=membership, record__entity_type="membership",
    ).values_list("record__external_id", flat=True).first()
    if not learner:
        raise Http404
    report = student_workspace(user, institution_id, planning=True)
    courses = report["courses"]
    mappings = dict(m.ExternalOfferingIdentity.objects.filter(
        record__source=receipt.source, target_id__in=[c["id"] for c in courses], record__entity_type="course_offering",
    ).values_list("target_id", "record__external_id"))
    for course in courses:
        catalog = CATALOG.get(mappings.get(course["id"]))
        course["credits"] = catalog[2] if catalog and catalog[0] == course["code"] else None
        course["subject"] = catalog[1] if catalog and catalog[0] == course["code"] else None
    history = project_history(receipt, learner)
    policy = {
        **receipt.grading_policy,
        "percentage_version": "award-fictional-percent-v1", "boundaries": BOUNDARIES,
        "mark_increment": 1, "rounding": "Compare unrounded values. Display rounds half-up to two decimal places.",
        "assumptions": [
            "The percentage cutoffs are fictional demonstration settings.",
            "Future eligible assessments use whole marks and released grades keep their documented weights.",
            "The scenario excludes missing, excused, withheld, submitted-ungraded and unknown weight. These weights are never assigned new marks by the planner.",
            "GPA uses discrete letters weighted by credits. An exact course identity match replaces its earlier attempt for cumulative GPA.",
            "Past courses in the same catalog subject provide context. Prerequisite relationships are unavailable.",
        ],
    }
    return membership, {"checkpoint": report["checkpoint"], "as_of": report["as_of"], "courses": courses,
                        "history": history, "policy": policy}


def calculate(data, target, adjustments=None):
    kind, value = target["kind"], target["value"]
    number = decimal(BOUNDARIES[value] if target["unit"] == "letter" else value)
    if kind == "course":
        courses = [course for course in data["courses"] if course["id"] == target["offering"]]
        if not courses:
            raise Http404
        plan = ({"state": "unavailable", "reason": "A verified letter-grade policy is unavailable."}
                if target["unit"] == "letter" and not data["policy"]["boundaries"]
                else course_plan(courses[0], number, adjustments))
        if data.get("v3"):
            plan["standing"] = (courses[0].get("standing") or {}).get("performance")
    else:
        courses = [course for course in data["courses"] if course.get("credit_status") != "non_credit"]
        history = data["history"]
        if not data["policy"]["points"]:
            plan = {"state": "unavailable", "reason": "A verified GPA policy is unavailable."}
        elif kind == "cumulative" and history["availability"] == "unavailable":
            plan = {"state": "unavailable", "reason": "Verified completed history is unavailable."}
        elif kind == "cumulative" and history.get("reconciled") is False:
            plan = {"state": "unavailable", "reason": "SIS GPA totals and course history need reconciliation."}
        else:
            plan = gpa_plan(courses, data["policy"]["points"], number,
                            history=history["courses"] if kind == "cumulative" else None,
                            assumptions=adjustments)
        if kind == "cumulative" and data.get("v3"):
            official = (history.get("source_reported") or {}).get("cumulative_gpa")
            plan["official_target_status"] = ("unavailable" if official is None else
                "met_in_reported_record" if decimal(official) >= number else "below_in_reported_record")
    return {**plan, "kind": kind, "fact_set": digest([data["checkpoint"], data["as_of"], courses,
                                                       data["policy"], data["history"], {key: value for key, value in target.items() if key != "label"}, adjustments])}


def _statement(value):
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    return f"{value:g}" if isinstance(value, (int, float)) else str(value)


def guide(data, target, plan, focus):
    if URGENT.search(focus):
        return {"source": "support", "steps": [], "notice": (
            "Your safety comes first. If you may hurt yourself or are in immediate danger, contact local "
            "emergency services now and reach out to someone you trust who can stay with you. "
            "Your academic advisor or institutional counseling service can also help you get support.")}
    if DISTRESS.search(focus):
        return {"source": "support", "steps": [], "notice": (
            "This sounds difficult. Consider reaching out to your academic advisor or institutional "
            "counseling service for support. You can also ask your teacher to help you choose one manageable next step.")}
    facts = {}

    def add(kind, claim, action, values=None):
        facts[f"f{len(facts) + 1}"] = {"kind": kind, "claim": claim, "action": action, "values": values,
                                     "student_safe": True}

    if plan["state"] == "unavailable":
        add("limitation", plan["reason"], "Ask your teacher which information is available to guide your target.")
    elif plan["maximum"] is not None:
        suffix = "%" if target["kind"] == "course" else " GPA"
        add("goal", f"Target {_statement(plan['target'])}{suffix}. Scenario maximum {_statement(plan['maximum'])}{suffix}.",
            "Consider adjusting the target or ask your teacher which unresolved work can still count."
            if plan["state"] in ("unreachable", "conditional_unreachable")
            else "Use the illustrated scenario as a starting point and update it as marks are released.",
            {key: plan[key] for key in ("target", "maximum", "state")})
        required = plan.get("required") if target["kind"] == "course" else plan.get("required_semester")
        if required is not None:
            label = "Required average on eligible work" if target["kind"] == "course" else "Required semester GPA"
            add("required", f"{label}: {_statement(required)}{suffix}.",
                "Review the assessment or course-grade scenario that supports this figure.", {"value": required})
        if plan.get("scenario"):
            letters = ", ".join(f"{item['course']} {item['letter']}" for item in plan["scenario"])
            add("grade_combination", f"One feasible combination: {letters}.",
                "Review each course scenario and choose which assignments and exams to prioritise.")
    selected = [c for c in data["courses"] if target["kind"] != "course" or c["id"] == target["offering"]]
    for course in selected:
        title = course["title"]
        for row in course["assessments"]:
            if row["state"] == "released" and row["score"] == 0:
                add("released_zero", f"{row['title']} earned 0/{_statement(row['maximum'].normalize() if isinstance(row['maximum'], Decimal) else row['maximum'])}.",
                    "Review the marked work and take one question you can identify to your teacher.", {"mark": 0})
            elif row["state"] == "missing":
                add("confirmed_missing", f"{row['title']} has a confirmed missing submission.",
                    "Ask your teacher which options still apply to that assessment.")
        for evidence in course["insights"]:
            add(evidence["kind"], f"{title}: {evidence['claim']}", evidence["next_step"])
        upcoming = [row for row in course["assessments"] if row["state"] == "not_yet_due" and row["weight"] is not None]
        if upcoming:
            row = min(upcoming, key=lambda item: (-item["weight"], item["due"].isoformat()))
            due = row["due"].date() if hasattr(row["due"], "date") else row["due"]
            add("upcoming_weight", f"{row['title']} carries {_statement(row['weight'])}% and is due {due.isoformat()}.",
                "Work backwards from this deadline and reserve time for practice and feedback.", {"weight": float(row["weight"])})
        if not course["trend_evaluable"]:
            add("limitation", f"{title} has insufficient comparable evidence to evaluate a sustained trend.",
                "Use individual released results to choose what to review.")
    for related in data["history"]["related"]:
        if related["subject"] in {c["subject"] for c in selected}:
            add("related_history", f"{related['count']} completed {related['subject']} courses average {related['average']:.2f} grade points.",
                "Pick a related foundation to refresh. Ask your teacher which topics connect to the current work.")
    if re.search(r"\b(deadline|schedule|time|plan)\b", focus, re.I):
        facts = dict(sorted(facts.items(), key=lambda item: item[1]["kind"] != "upcoming_weight"))
    elif re.search(r"\b(practic\w*|review|quiz|feedback)\b", focus, re.I):
        facts = dict(sorted(facts.items(), key=lambda item: item[1]["kind"] not in ("released_zero", "improvement")))
    keys = list(facts)
    source, result = "fallback", "unavailable"
    selected_keys = keys[:3]
    model = getattr(settings, "AWARD_NARRATIVE_MODEL", "")
    revision = getattr(settings, "AWARD_NARRATIVE_MODEL_REVISION", "")
    if model and facts:
        try:
            selection = validate_plan(local_plan(facts, model), facts)
            selected_keys = selection["student"]
            source, result = "local_model", "validated"
        except (OSError, HTTPException, URLError):
            result = "provider_error"
        except (ValueError, KeyError, TypeError):
            result = "invalid"
    # Always retain the material facts. The model chooses ordering from this
    # allowlist. Exact numbers and actions are rendered from bound fact pairs.
    ordered = selected_keys + [key for key in keys if key not in selected_keys]
    fact_set = digest([PROMPT_VERSION, data["checkpoint"], plan["fact_set"], facts])
    logger.info("award study guide prompt=%s model=%s revision=%s fact_set=%s validation=%s",
                PROMPT_VERSION, model, revision, fact_set, result)
    return {
        "source": source, "steps": [{"evidence": facts[key]["claim"], "action": facts[key]["action"]}
                                   for key in ordered], "fact_set": plan["fact_set"],
        "provenance": {"prompt": PROMPT_VERSION, "model": model if source == "local_model" else None,
                       "revision": revision if source == "local_model" else None,
                       "facts": fact_set, "validation": result},
    }
