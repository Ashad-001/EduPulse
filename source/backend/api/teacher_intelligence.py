"""Read-only, tenant-scoped command-center projections for the isolated showcase."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import exceptions, generics
from rest_framework.response import Response

from .assessment_metadata import CATEGORIES
from .browser_sessions import private
from .institutional_access import resolve_scope, visible_enrollments, visible_offerings
from .institutional_views import InstitutionalPagination
from .services import moodle_source_review as review
from .services import academic_attention, course_performance, teacher_support

RUN_ENROLLMENT, RUN_MEMBERSHIP = 1, 3
DISPLAY_METADATA = {
    (1, 2, 1, 1): "Interpret a Trend 23",
    (1, 2, 2, 2): "Interpret a Trend 24",
    (1, 2, 3, 3): "Interpret a Trend 25",
}


def packet_summary(view):
    summary = {key: view[key] for key in (
        "packet_id", "activity_id", "module_id", "attempt_id", "score", "maximum_score", "release_state",
        "source_id", "course_id",
    )}
    title_key = tuple(view[key] for key in ("source_id", "course_id", "activity_id", "module_id"))
    summary["title"] = DISPLAY_METADATA.get(title_key, f"Quiz {view['activity_id']}")
    summary["category"] = "quiz"  # The versioned source packet currently accepts quiz results only.
    summary["finished_at"] = view["attempt"]["finished_at"]
    summary["review_status"] = view["decisions"][-1]["decision"] if view["decisions"] else "unapproved"
    summary["last_decision"] = view["decisions"][-1] if view["decisions"] else None
    return summary


def attested_packets(scope, enrollment):
    subject = enrollment.membership
    return review.MoodleSourceReviewPacket.objects.filter(
        receipt__run=review.RUN, receipt__course_binding__target_id=enrollment.course_offering_id,
        receipt__course_binding__record__source__institution=scope,
        receipt__attestation__run=review.RUN, receipt__attestation__assurance="operator_attested",
        receipt__attestation__enrollment_id=enrollment.pk, receipt__attestation__membership_id=subject.pk,
        receipt__attestation__edupulse_username=subject.user.username,
        receipt__attestation__moodle_user_id=5, receipt__attestation__moodle_username="evidence.fixture.a",
    ).order_by("module_id", "pk")


def teacher_scope(actor, institution_id):
    scope = review.lock_evidence_scope(institution_id)
    if not scope:
        raise exceptions.NotFound()
    institution, membership = resolve_scope(actor, institution_id)
    if membership.institutional_role != "teacher":
        raise exceptions.NotFound()
    return scope, membership


def offering_fields(offering):
    return {"id": offering.pk, "code": offering.course_code, "title": offering.title,
            "section": offering.section, "term": offering.academic_term.code, "status": offering.status}


def offering_attention(institution, offering, roster, evaluated_at, *, include_names=False):
    if include_names:
        enrollments = list(roster.select_related("membership__user"))
        ids = frozenset(row.pk for row in enrollments)
    else:
        ids = frozenset(roster.values_list("pk", flat=True))
    scope = {"institution_id": institution.pk, "offering_id": offering.pk, "enrollment_ids": ids}
    course = course_performance.load_verified_course(**scope)
    snapshots = academic_attention.load_canonical_snapshots(**scope) if course is not None else {}
    report = academic_attention.course_attention(course, snapshots, evaluated_at=evaluated_at, **scope)
    if include_names and report["signals"]:
        names = {row.pk: row.membership.user.get_full_name() or row.membership.user.username for row in enrollments}
        for signal in report["signals"]:
            signal["student_name"] = names[signal["enrollment_id"]]
            if teacher_support.enabled():
                signal["digest"] = teacher_support.signal_snapshot(signal)["digest"]
    return report


def source_evidence(actor, scope, offering, roster):
    try:
        review.review._reviewer_grant(actor, scope, offering.pk)
    except PermissionDenied:
        return {"availability": "restricted", "pending": None, "rows": []}
    enrollment = roster.select_related("membership__user").filter(
        pk=RUN_ENROLLMENT, membership_id=RUN_MEMBERSHIP,
    ).first()
    rows = []
    if enrollment:
        for pk in attested_packets(scope, enrollment).values_list("pk", flat=True):
            try:
                packet = review.inspect_packet(actor=actor, institution_id=scope.pk,
                                               offering_id=offering.pk, packet_id=pk)
            except ValidationError:
                return {"availability": "unavailable", "pending": None, "rows": []}
            rows.append({
                **packet_summary(packet), "enrollment_id": enrollment.pk,
                "observed_at": packet["observed_at"],
                "coverage": "unknown" if packet["historical_interval"] is None else "recorded",
            })
    return {"availability": "available", "pending": sum(row["review_status"] == "unapproved" for row in rows),
            "rows": rows}


class TeacherRead(generics.GenericAPIView):
    pagination_class = InstitutionalPagination

    def finalize_response(self, request, response, *args, **kwargs):
        return private(super().finalize_response(request, response, *args, **kwargs))


class TeacherCommandCenter(TeacherRead):
    @transaction.atomic
    def get(self, request, institution_id):
        review._isolated_target()
        scope, membership = teacher_scope(request.user, institution_id)
        offerings = visible_offerings(scope, membership).select_related("academic_term").order_by("course_code", "section", "pk")
        courses, recent = [], []
        evaluated_at = timezone.now()
        for offering in offerings:
            roster = visible_enrollments(scope, membership).filter(course_offering=offering)
            evidence = source_evidence(request.user, scope, offering, roster)
            attention = offering_attention(scope, offering, roster, evaluated_at)
            courses.append({**offering_fields(offering), "active_students": roster.count(),
                            "pending_reviews": evidence["pending"], "evidence_availability": evidence["availability"],
                            "attention": {key: value for key, value in attention.items() if key != "signals"}})
            recent.extend({**row, "offering": offering_fields(offering)} for row in evidence["rows"])
        recent.sort(key=lambda row: (row["observed_at"], row["packet_id"]), reverse=True)
        decisions = [row for row in recent if row["last_decision"]]
        decisions.sort(key=lambda row: (row["last_decision"]["created_at"], row["last_decision"]["id"]), reverse=True)
        counts = {key: sum(course["attention"][key] for course in courses)
                  for key in ("evaluated", "not_evaluated", "students_with_signals")}
        status = ("evaluated_with_signal" if counts["students_with_signals"] else
                  "evaluated_with_no_signal" if counts["evaluated"] and not counts["not_evaluated"] else "not_evaluated")
        return Response({"courses": courses, "recent_evidence": recent[:8],
                         "upcoming": "unavailable",
                         "interventions": teacher_support.summary(membership, visible_enrollments(scope, membership)),
                         "recent_review_decisions": decisions[:8],
                         "attention": {"status": status, **counts}})


class TeacherCourseIntelligence(TeacherRead):
    @transaction.atomic
    def get(self, request, institution_id, offering_id):
        review._isolated_target()
        scope, membership = teacher_scope(request.user, institution_id)
        offering = get_object_or_404(visible_offerings(scope, membership).select_related("academic_term"), pk=offering_id)
        roster = visible_enrollments(scope, membership).filter(course_offering=offering)
        evidence = source_evidence(request.user, scope, offering, roster)
        return Response({
            "offering": offering_fields(offering), "active_students": roster.count(), "source_evidence": evidence,
            "assessments": {"availability": "unavailable", "categories": sorted(CATEGORIES), "definitions": []},
            "canonical": {"availability": "unavailable", "class_performance": None, "student_comparison": None},
            "attention": offering_attention(scope, offering, roster, timezone.now(), include_names=True),
            "support_available": teacher_support.enabled(),
        })


class TeacherAcademicPerformance(TeacherRead):
    @transaction.atomic
    def get(self, request, institution_id, offering_id):
        review._isolated_target()
        scope, membership = teacher_scope(request.user, institution_id)
        offering = get_object_or_404(visible_offerings(scope, membership), pk=offering_id)
        roster = list(visible_enrollments(scope, membership).filter(course_offering=offering)
                      .select_related("membership__user").order_by("pk"))
        scope_args = {"institution_id": scope.pk, "offering_id": offering.pk,
                      "enrollment_ids": frozenset(row.pk for row in roster)}
        try:
            data = course_performance.project_course(course_performance.load_verified_course(**scope_args), **scope_args)
        except ValueError:
            raise exceptions.APIException("Verified academic data could not be reconciled to this offering.") from None
        comparisons = data.pop("student_comparison")
        assessment = request.query_params.get("assessment") or next(iter(comparisons), None)
        search = request.query_params.get("q", "").strip().casefold()
        sort = request.query_params.get("sort", "name")
        if len(search) > 100 or sort not in ("name", "highest", "lowest") or (assessment and assessment not in comparisons):
            raise exceptions.ValidationError("Invalid academic performance filter.")
        students = []
        if assessment:
            for enrollment in roster:
                user = enrollment.membership.user
                name = user.get_full_name() or user.username
                identifier = enrollment.membership.student_identifier
                if search and search not in name.casefold() and search not in (identifier or "").casefold():
                    continue
                students.append({"enrollment_id": enrollment.pk, "display_name": name, "identifier": identifier,
                                 **comparisons[assessment][enrollment.pk]})
        def order(row):
            if sort == "name":
                return row["display_name"].casefold(), row["enrollment_id"]
            value = row["percent"]
            return (value is None, (-(value or 0) if sort == "highest" else value or 0), row["enrollment_id"])
        page = self.paginate_queryset(sorted(students, key=order))
        data["comparison"] = {"assessment_id": assessment, **self.get_paginated_response(page).data}
        return Response(data)


class TeacherRoster(TeacherRead):
    ordering = {"name": ("membership__user__first_name", "membership__user__last_name", "membership__user__username", "pk"),
                "recent": ("-enrolled_at", "pk"), "identifier": ("membership__student_identifier", "pk")}

    @transaction.atomic
    def get(self, request, institution_id, offering_id):
        review._isolated_target()
        scope, membership = teacher_scope(request.user, institution_id)
        offering = get_object_or_404(visible_offerings(scope, membership), pk=offering_id)
        roster = visible_enrollments(scope, membership).filter(course_offering=offering).select_related("membership__user")
        search = request.query_params.get("q", "").strip()
        sort = request.query_params.get("sort", "name")
        identifier = request.query_params.get("identifier", "all")
        if len(search) > 100 or sort not in self.ordering or identifier not in ("all", "recorded", "unavailable"):
            raise exceptions.ValidationError("Invalid roster filter.")
        if search:
            roster = roster.filter(
                Q(membership__user__username__icontains=search) | Q(membership__user__first_name__icontains=search) |
                Q(membership__user__last_name__icontains=search) | Q(membership__student_identifier__icontains=search))
        recorded = Q(membership__student_identifier__isnull=False) & ~Q(membership__student_identifier="")
        if identifier == "recorded":
            roster = roster.filter(recorded)
        elif identifier == "unavailable":
            roster = roster.exclude(recorded)
        rows = []
        for row in self.paginate_queryset(roster.order_by(*self.ordering[sort])):
            user = row.membership.user
            rows.append({"id": row.pk, "display_name": user.get_full_name() or user.username,
                         "student_identifier": row.membership.student_identifier, "status": row.status,
                         "enrolled_at": row.enrolled_at})
        return self.get_paginated_response(rows)
