from django.conf import settings
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from . import models as m
from .institutional_access import require_admin, scoped_assignments, scoped_enrollments, visible_offerings
from .institutional_serializers import OfferingInput, StrictInput, TermInput, TermSerializer
from .institutional_views import ScopedRequest
from .services import academics, award_admin, award_sync
from .services.award_semester_import import INSTITUTION, _semester_guard, cohort_student_code


ACTIVITY_NAMES = {
    "academic_term.created": "Academic term created",
    "academic_department.created": "Department created",
    "course_offering.created": "Course offering created",
    "membership.created": "Member added",
    "teacher_assignment.created": "Teacher assigned",
    "enrollment.created": "Student enrolled",
}


class DepartmentInput(StrictInput):
    code = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=200)


class AdminOfferingInput(OfferingInput):
    department = serializers.IntegerField(min_value=1)


class PreviewInput(StrictInput):
    csv = serializers.CharField(max_length=65536, trim_whitespace=False)


class ConfirmationInput(PreviewInput):
    confirmation = serializers.CharField(max_length=1024)


def department_data(department):
    return {"id": department.pk, "code": department.code, "name": department.name}


def offering_data(offering, institution):
    link = getattr(offering, "department_link", None)
    department = link.department if link and link.department.institution_id == institution.pk else None
    return {
        "id": offering.pk, "title": offering.title, "code": offering.course_code,
        "section": offering.section, "status": offering.status,
        "term": offering.academic_term.name, "department": department.name if department else None,
        "start_date": offering.academic_term.start_date, "end_date": offering.academic_term.end_date,
    }


def scope_queries(institution):
    return (
        m.InstitutionMembership.objects.filter(institution=institution),
        m.CourseOffering.objects.filter(academic_term__institution=institution),
        scoped_assignments(institution),
        scoped_enrollments(institution),
    )


def active_participation(queryset, role):
    return queryset.filter(status="active", membership__status="active", membership__user__is_active=True,
                           membership__institutional_role=role)


def directory(institution):
    members, _, assignments, enrollments = scope_queries(institution)
    courses = {}
    for query, role in ((assignments, "teacher"), (enrollments, "student")):
        for member_id, title in active_participation(query, role).order_by("course_offering__title").values_list("membership_id", "course_offering__title"):
            courses.setdefault(member_id, []).append(title)
    source_ids = m.ExternalMembershipIdentity.objects.filter(
        target__institution=institution, target__institutional_role="student",
        record__source__institution=institution, record__source__namespace=award_sync.SOURCE,
    ).values_list("target_id", "record__external_id")
    cohort_ids = {member_id: code for member_id, source_id in source_ids if (code := cohort_student_code(source_id))}
    return [{
        "id": member.pk, "name": member.user.get_full_name() or member.user.username,
        "identifier": member.student_identifier or cohort_ids.get(member.pk),
        "cohort_identifier": bool(not member.student_identifier and member.pk in cohort_ids),
        "role": member.institutional_role, "active": member.status == "active" and member.user.is_active,
        "sign_in_ready": member.user.is_active and member.user.has_usable_password(),
        "courses": courses.get(member.pk, []),
    } for member in members.select_related("user").order_by("user__first_name", "user__last_name", "pk")]


def overview(institution):
    members, offerings, _, enrollments = scope_queries(institution)
    active = members.filter(status="active", user__is_active=True)
    receipt = m.AwardSemesterReceipt.objects.filter(
        source__institution=institution, source__namespace=award_sync.SOURCE, digest=award_sync.DIGEST,
    ).select_related("source").first()
    checkpoint = award_sync.current_checkpoint(receipt) if receipt else None
    cutoff = receipt.checkpoints.get(checkpoint) if receipt else None
    active_term = None
    if cutoff:
        date = cutoff[:10]
        active_term = m.AcademicTerm.objects.filter(
            institution=institution, start_date__lte=date, end_date__gte=date, status="open",
            external_identities__record__source=receipt.source,
        ).order_by("pk").first()
    ownership = dict(institution.academic_ownership.values_list("resource", "ownership"))
    return {
        "name": institution.name, "synthetic": True, "term": active_term.name if active_term else None,
        "checkpoint": checkpoint, "academic_cutoff": cutoff,
        "students": active.filter(institutional_role="student").count(),
        "teachers": active.filter(institutional_role="teacher").count(),
        "offerings": offerings.count(), "enrollments": active_participation(enrollments, "student").count(),
        "departments": m.AcademicDepartment.objects.filter(institution=institution).count(),
        "ownership": {resource: ownership.get(resource, "unconfigured") for resource in ("academic_terms", "course_offerings")},
        "integrations": {
            "synthetic": receipt.source.display_name if receipt and receipt.source.status == "active" else None,
            "sync_enabled": bool(receipt and receipt.source.status == "active" and award_sync.enabled()),
            "moodle": list(institution.integration_sources.filter(category="lms", namespace__icontains="moodle").values("display_name", "status")),
            "sis": list(institution.integration_sources.filter(category="sis").values("display_name", "status")),
            "ai_model": getattr(settings, "AWARD_NARRATIVE_MODEL", "") if getattr(settings, "AWARD_NARRATIVE_MODEL_REVISION", "") else "",
        },
        "activity": [{
            "label": ACTIVITY_NAMES[event.action], "time": event.timestamp,
            "actor": event.actor.get_full_name() or event.actor.username,
        } for event in institution.audit_events.filter(action__in=ACTIVITY_NAMES, actor__isnull=False)
            .select_related("actor").order_by("-timestamp", "-pk")[:8]],
    }


class AwardAdminRequest(ScopedRequest, APIView):
    def initial(self, request, *args, **kwargs):
        if not getattr(settings, "AWARD_ADMIN_V2_ENABLED", False):
            raise Http404
        super().initial(request, *args, **kwargs)
        _semester_guard()
        if self.institution.code != INSTITUTION:
            raise Http404
        require_admin(self.membership)


class AdminOverview(AwardAdminRequest):
    def get(self, request, institution_id):
        return Response(overview(self.institution))


class AdminStructure(AwardAdminRequest):
    def get(self, request, institution_id):
        _, offerings, _, _ = scope_queries(self.institution)
        return Response({
            "terms": TermSerializer(self.institution.academic_terms.order_by("-start_date", "code"), many=True).data,
            "departments": [department_data(department) for department in m.AcademicDepartment.objects.filter(
                institution=self.institution).order_by("name", "code")],
            "offerings": [offering_data(offering, self.institution) for offering in offerings.select_related(
                "academic_term", "department_link__department").order_by("title", "section", "-academic_term__start_date", "pk")],
        })


class AdminCreate(AwardAdminRequest):
    action = None

    def post(self, request, institution_id):
        serializer_class = {"terms": TermInput, "departments": DepartmentInput, "offerings": AdminOfferingInput}[self.action]
        serializer = serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = dict(serializer.validated_data)
        scope = {"actor": request.user, "institution": self.institution}
        if self.action == "terms":
            record = academics.create_academic_term(**scope, **fields)
            data = TermSerializer(record).data
        elif self.action == "departments":
            data = department_data(award_admin.create_department(**scope, **fields))
        else:
            record = award_admin.create_offering(**scope, term_id=fields.pop("academic_term"),
                                                 department_id=fields.pop("department"), **fields)
            data = offering_data(record, self.institution)
        return Response(data, status=201)


class AdminPeople(AwardAdminRequest):
    def get(self, request, institution_id):
        return Response({"people": directory(self.institution)})


class AdminOffering(AwardAdminRequest):
    def get(self, request, institution_id, offering_id):
        _, offerings, assignments, enrollments = scope_queries(self.institution)
        offering = get_object_or_404(offerings.select_related("academic_term", "department_link__department"), pk=offering_id)
        return Response({
            "offering": offering_data(offering, self.institution),
            "people": directory(self.institution),
            "teachers": list(active_participation(assignments.filter(course_offering=offering), "teacher").values_list("membership_id", flat=True)),
            "students": list(active_participation(enrollments.filter(course_offering=offering), "student").values_list("membership_id", flat=True)),
        })


class AdminImport(AwardAdminRequest):
    confirm = False

    def post(self, request, institution_id):
        serializer = (ConfirmationInput if self.confirm else PreviewInput)(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        scope = {"actor": request.user, "institution": self.institution, "contents": data["csv"]}
        return Response(award_admin.confirm_import(**scope, confirmation=data["confirmation"])
                        if self.confirm else award_admin.preview_import(**scope))


class OfferingWorkspaceMode(ScopedRequest, APIView):
    def get(self, request, institution_id, offering_id):
        if not getattr(settings, "AWARD_ADMIN_V2_ENABLED", False) or self.institution.code != INSTITUTION:
            raise Http404
        _semester_guard()
        offering = get_object_or_404(visible_offerings(self.institution, self.membership), pk=offering_id)
        local = m.CourseOfferingDepartment.objects.filter(offering=offering, department__institution=self.institution).exists()
        if local:
            from .award_contract import instant
            from .services import award_local_paper, award_sync

            if award_local_paper.enabled():
                semester = get_object_or_404(m.AwardSemesterReceipt, source__institution=self.institution,
                                            source__namespace=award_sync.SOURCE)
                cutoff = instant(semester.checkpoints[award_sync.current_checkpoint(semester)])
                eligible = award_local_paper.projected_enrollments(self.institution, offering.pk, cutoff)
                if eligible and (self.membership.institutional_role == "teacher"
                                 or m.Enrollment.objects.filter(pk__in=eligible.keys(), membership=self.membership).exists()):
                    return Response({"mode": "semester"})
        return Response({"mode": "local" if local else "semester"})


root = "api/institutions/<int:institution_id>/award-admin/"
urlpatterns = [
    path("api/institutions/<int:institution_id>/offerings/<int:offering_id>/award-workspace-mode/", OfferingWorkspaceMode.as_view()),
    path(root, AdminOverview.as_view()),
    path(root + "structure/", AdminStructure.as_view()),
    path(root + "terms/", AdminCreate.as_view(action="terms")),
    path(root + "departments/", AdminCreate.as_view(action="departments")),
    path(root + "offerings/", AdminCreate.as_view(action="offerings")),
    path(root + "offerings/<int:offering_id>/", AdminOffering.as_view()),
    path(root + "people/", AdminPeople.as_view()),
    path(root + "import/preview/", AdminImport.as_view()),
    path(root + "import/confirm/", AdminImport.as_view(confirm=True)),
]
