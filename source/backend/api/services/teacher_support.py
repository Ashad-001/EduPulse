"""Scoped support records. The caller must hold the shared institution lock."""
import json
from datetime import date
from hashlib import sha256

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import Prefetch
from django.utils import timezone

from ..intervention_models import AcademicIntervention as Plan, AcademicInterventionEvent as Event
from .integrations import _audit

TRANSITIONS = {
    "planned": ("planned", "active", "closed"),
    "active": ("active", "completed", "closed", "further_support"),
    "further_support": ("further_support", "active", "completed", "closed"),
    "completed": ("closed", "further_support"),
    "closed": (),
}


class WorkflowConflict(Exception):
    """The submitted command does not match the current immutable history."""


def enabled():
    return getattr(settings, "TEACHER_WORKFLOW_ENABLED", False) is True


def signal_snapshot(signal):
    # Bind the exact evidence and policy. The evaluated checkpoint is recorded
    # separately because it advances on every read.
    versioned = {key: signal[key] for key in (
        "institution_id", "offering_id", "enrollment_id", "category", "topic", "rule_id",
        "policy_hash", "policy_id", "policy_version", "evidence", "limitations", "why", "action",
    )}
    payload = json.dumps(versioned, sort_keys=True, default=str)
    return {**json.loads(payload), "digest": sha256(payload.encode()).hexdigest()}


def plans_for(teacher, enrollments):
    return Plan.objects.filter(teacher=teacher, enrollment__in=enrollments)


def status_as_of(event: Event, today: date):
    if event.status in ("planned", "active", "further_support") and event.follow_up_on and event.follow_up_on <= today:
        return "follow_up_due"
    return event.status


def _event(plan, actor, request, sequence):
    event = Event.objects.create(intervention=plan, actor=actor, sequence=sequence, **request)
    action = "support.intervention_created" if sequence == 1 else "support.intervention_updated"
    # This is the existing append-only audit stream. Include only opaque IDs.
    _audit(actor, plan.teacher.institution, event, action, "academic_intervention_event")
    return event


def create(*, teacher, enrollment, actor, values, signal, baseline=None):
    request_id = values["request_id"]
    plan_values = {key: values[key] for key in ("kind", "concern", "evidence_note", "action_plan")}
    first = {"request_id": request_id, "status": "planned", "follow_up_on": values["follow_up_on"], "note": "", "outcome": ""}
    prior = Plan.objects.select_for_update().filter(teacher=teacher, request_id=request_id).first()
    if prior:
        initial = prior.events.get(sequence=1)
        same_fields = all(getattr(prior, key) == value for key, value in plan_values.items())
        old_selector = {key: prior.signal[key] for key in ("category", "topic", "digest")} if prior.signal else None
        if (prior.enrollment_id == enrollment.pk and same_fields and old_selector == values.get("signal_selector")
                and initial.follow_up_on == first["follow_up_on"]):
            return prior, False
        raise WorkflowConflict
    if first["follow_up_on"] and first["follow_up_on"] < timezone.localdate():
        raise ValidationError("The follow-up date must be today or later.")
    snapshot = signal(values.get("signal_selector"))
    plan = Plan.objects.create(teacher=teacher, enrollment=enrollment, request_id=request_id, signal=snapshot,
                               comparison_baseline=baseline(enrollment) if baseline is not None and snapshot is None else [],
                               **plan_values)
    _event(plan, actor, first, 1)
    return plan, True


def append(*, plan, actor, values, comparison=None):
    prior = plan.events.filter(request_id=values["request_id"]).first()
    expected = values["expected_sequence"]
    values = {key: value for key, value in values.items() if key != "expected_sequence"}
    if prior:
        if prior.sequence == expected + 1 and all(getattr(prior, key) == value for key, value in values.items()):
            return prior, False
        raise WorkflowConflict
    current = plan.events.order_by("-sequence").first()
    if current is None or current.sequence != expected or values["status"] not in TRANSITIONS[current.status]:
        raise WorkflowConflict
    if values["status"] in ("completed", "closed") and not values["outcome"]:
        raise ValidationError("An outcome is required to complete or close a support plan.")
    follow_up_on = values["follow_up_on"]
    if follow_up_on and follow_up_on != current.follow_up_on and follow_up_on < timezone.localdate():
        raise ValidationError("The follow-up date must be today or later.")
    if (values["status"] == current.status and follow_up_on == current.follow_up_on
            and not values["note"] and not values["outcome"]):
        raise ValidationError("Record a note, outcome, date or status change.")
    if comparison is not None:
        values["comparison"] = json.loads(json.dumps(comparison(plan), default=str))
    return _event(plan, actor, values, current.sequence + 1), True


def timeline(plan):
    rows = list(plan.events.select_related("actor").order_by("sequence"))
    last = rows[-1]
    return {
        "id": plan.pk, "kind": plan.kind, "action_plan": plan.action_plan, "concern": plan.concern,
        "evidence_note": plan.evidence_note, "signal": plan.signal, "created_at": plan.created_at,
        "enrollment_id": plan.enrollment_id,
        "responsible_teacher": rows[0].actor.get_full_name() or rows[0].actor.username,
        "state": status_as_of(last, timezone.localdate()), "next_statuses": TRANSITIONS[last.status],
        "events": [{"sequence": row.sequence, "status": row.status, "occurred_at": row.created_at,
                    "teacher": row.actor.get_full_name() or row.actor.username,
                    "follow_up_on": row.follow_up_on, "note": row.note, "outcome": row.outcome,
                    **({"comparison": row.comparison} if row.comparison is not None else {})} for row in rows],
    }


def summary(teacher, enrollments):
    if not enabled():
        return None
    today = timezone.localdate()
    plans = plans_for(teacher, enrollments).prefetch_related(
        Prefetch("events", queryset=Event.objects.order_by("-sequence"), to_attr="latest_first"))
    result = {"active": 0, "follow_up_due": 0, "completed": 0}
    for plan in plans:
        event = plan.latest_first[0]
        result["active"] += event.status in ("active", "further_support")
        result["follow_up_due"] += status_as_of(event, today) == "follow_up_due"
        result["completed"] += event.status == "completed" or any(row.status == "completed" for row in plan.latest_first)
    return result
