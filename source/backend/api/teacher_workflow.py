"""Exact-scope teacher mutation endpoints for opt-in support environments."""
from django.core.exceptions import PermissionDenied, ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import exceptions, serializers
from rest_framework.response import Response

from .institutional_access import visible_enrollments
from .intervention_models import AcademicIntervention, AcademicInterventionEvent
from .services import academic_attention, course_performance, moodle_source_review, teacher_support
from .teacher_intelligence import TeacherRead, attested_packets, teacher_scope


class Conflict(exceptions.APIException):
    status_code = 409
    default_detail = "The evidence or workflow changed. Refresh and review the current record."


class ConfirmedCommand(serializers.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, dict) or set(data) - set(self.fields) or data.get("confirmed") is not True:
            raise serializers.ValidationError({"confirmed": "Explicit confirmation and the exact command fields are required."})
        return super().to_internal_value(data)


class DecisionCommand(ConfirmedCommand):
    confirmed = serializers.BooleanField()
    decision = serializers.ChoiceField(choices=sorted(moodle_source_review.DECISIONS))
    digest = serializers.RegexField(r"\A[0-9a-f]{64}\Z")
    family = serializers.RegexField(r"\A[0-9a-f]{64}\Z")
    expected_head = serializers.IntegerField(min_value=1, allow_null=True)


class SignalSelector(serializers.Serializer):
    category = serializers.ChoiceField(choices=academic_attention.RULES)
    topic = serializers.CharField(max_length=200, allow_null=True)
    digest = serializers.RegexField(r"\A[0-9a-f]{64}\Z")


class StartSupport(ConfirmedCommand):
    confirmed = serializers.BooleanField()
    request_id = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=AcademicIntervention.Kind.choices)
    concern = serializers.CharField(max_length=500)
    evidence_note = serializers.CharField(max_length=500)
    action_plan = serializers.CharField(max_length=1000)
    follow_up_on = serializers.DateField()
    signal_selector = SignalSelector(required=False, allow_null=True)


class UpdateSupport(ConfirmedCommand):
    confirmed = serializers.BooleanField()
    request_id = serializers.UUIDField()
    expected_sequence = serializers.IntegerField(min_value=1)
    status = serializers.ChoiceField(choices=AcademicInterventionEvent.Status.choices)
    follow_up_on = serializers.DateField(allow_null=True)
    note = serializers.CharField(max_length=1000, allow_blank=True)
    outcome = serializers.CharField(max_length=1000, allow_blank=True)


def command(serializer, request):
    parsed = serializer(data=request.data)
    parsed.is_valid(raise_exception=True)
    return {key: value for key, value in parsed.validated_data.items() if key != "confirmed"}


def _scope(request, institution_id, offering_id, enrollment_id):
    moodle_source_review._isolated_target()
    institution, member = teacher_scope(request.user, institution_id)
    roster = visible_enrollments(institution, member).filter(course_offering_id=offering_id)
    enrollment = get_object_or_404(
        roster.select_related("course_offering__academic_term", "membership"), pk=enrollment_id
    )
    return institution, member, roster, enrollment


def require_workflow():
    if not teacher_support.enabled():
        raise exceptions.PermissionDenied("This showcase is read-only for review and support workflows.")


class TeacherEvidenceDecision(TeacherRead):
    @transaction.atomic
    def post(self, request, institution_id, offering_id, enrollment_id, packet_id):
        institution, _, _, enrollment = _scope(request, institution_id, offering_id, enrollment_id)
        moodle_source_review.review._reviewer_grant(request.user, institution, offering_id)
        require_workflow()
        get_object_or_404(attested_packets(institution, enrollment), pk=packet_id)
        values = command(DecisionCommand, request)
        try:
            decision_id, created = moodle_source_review.confirm_decision(
                actor=request.user, institution_id=institution_id, offering_id=offering_id, packet_id=packet_id,
                expected_digest=values["digest"], expected_family=values["family"],
                expected_head=values["expected_head"], decision=values["decision"],
            )
        except (moodle_source_review.DecisionConflict, DjangoValidationError):
            raise Conflict() from None
        except PermissionDenied:
            raise exceptions.PermissionDenied() from None
        return Response({"id": decision_id, "decision": values["decision"], "replayed": not created},
                        status=201 if created else 200)


def _resolve_signal(institution, roster, enrollment, selector):
    if selector is None:
        return None
    scope = {"institution_id": institution.pk, "offering_id": enrollment.course_offering_id,
             "enrollment_ids": frozenset(roster.values_list("pk", flat=True))}
    course = course_performance.load_verified_course(**scope)
    snapshots = academic_attention.load_canonical_snapshots(**scope) if course is not None else {}
    report = academic_attention.evaluate_student(
        course, snapshots.get(enrollment.pk), enrollment_id=enrollment.pk, evaluated_at=timezone.now(), **scope
    )
    for signal in report["signals"]:
        snapshot = teacher_support.signal_snapshot(signal)
        if all(snapshot[key] == selector[key] for key in ("category", "topic", "digest")):
            return {**snapshot, "evaluated_at": signal["evaluated_at"]}
    raise teacher_support.WorkflowConflict


class TeacherSupport(TeacherRead):
    scope = staticmethod(_scope)
    resolve_signal = staticmethod(_resolve_signal)
    capture_baseline = None

    @transaction.atomic
    def get(self, request, institution_id, offering_id, enrollment_id):
        _, member, _, enrollment = self.scope(request, institution_id, offering_id, enrollment_id)
        if not teacher_support.enabled():
            return Response({"available": False, "results": []})
        plans = teacher_support.plans_for(member, (enrollment,)).order_by("-pk")
        selected = request.query_params.get("plan")
        if selected is not None:
            if not selected.isascii() or not selected.isdecimal() or len(selected) > 18:
                raise exceptions.ValidationError("Invalid support plan filter.")
            plan = get_object_or_404(plans, pk=int(selected))
            plans = plans.filter(pk=plan.pk)
        page = self.paginate_queryset(plans)
        response = self.get_paginated_response([teacher_support.timeline(plan) for plan in page])
        response.data["available"] = True
        return response

    @transaction.atomic
    def post(self, request, institution_id, offering_id, enrollment_id):
        institution, member, roster, enrollment = self.scope(request, institution_id, offering_id, enrollment_id)
        require_workflow()
        values = command(StartSupport, request)
        try:
            plan, created = teacher_support.create(
                teacher=member, enrollment=enrollment, actor=request.user, values=values,
                signal=lambda selector: self.resolve_signal(institution, roster, enrollment, selector),
                baseline=self.capture_baseline,
            )
        except teacher_support.WorkflowConflict:
            raise Conflict() from None
        except DjangoValidationError as error:
            raise exceptions.ValidationError(error.messages) from None
        return Response(teacher_support.timeline(plan), status=201 if created else 200)


class TeacherSupportEvent(TeacherRead):
    scope = staticmethod(_scope)
    capture_comparison = None

    @transaction.atomic
    def post(self, request, institution_id, offering_id, enrollment_id, intervention_id):
        _, member, _, enrollment = self.scope(request, institution_id, offering_id, enrollment_id)
        require_workflow()
        plan = get_object_or_404(teacher_support.plans_for(member, (enrollment,)).select_for_update(), pk=intervention_id)
        values = command(UpdateSupport, request)
        try:
            _, created = teacher_support.append(plan=plan, actor=request.user, values=values,
                                                comparison=self.capture_comparison)
        except teacher_support.WorkflowConflict:
            raise Conflict() from None
        except DjangoValidationError as error:
            raise exceptions.ValidationError(error.messages) from None
        return Response(teacher_support.timeline(plan), status=201 if created else 200)
