from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Q, Value
from django.db.models.functions import Concat, Right
from django.utils import timezone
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
from .services import academics, award_admin, award_sync, onboarding
from .services import managed_moodle, managed_moodle_import
from .services.award_semester_import import INSTITUTION, _semester_guard, cohort_student_code


ACTIVITY_NAMES = {
    "academic_term.created": "Academic term created",
    "academic_department.created": "Department created",
    "course_offering.created": "Course offering created",
    "membership.created": "Member added",
    "teacher_assignment.created": "Teacher assigned",
    "enrollment.created": "Student enrolled",
    "membership.deactivated": "Membership deactivated",
    "institution.settings.updated": "Institution settings updated",
    "onboarding.bootstrap.completed": "Institution bootstrapped",
    "onboarding.account.activated": "Account activated",
    "onboarding.account.deactivated": "Account deactivated",
    "onboarding.activation.issued": "Activation link issued",
    "onboarding.publication.issued": "Publication authority granted",
    "onboarding.publication.revoked": "Publication authority revoked",
    "onboarding.moodle.ownership_authorized": "Moodle result ownership authorized",
    "moodle.structure.accepted": "Moodle structure proposal approved",
    "assessment_definition.created": "Assessment created",
    "moodle.sync.confirmed": "Moodle sync confirmed",
}


class DirectoryQuery(StrictInput):
    q = serializers.CharField(max_length=120, allow_blank=True, default="")
    role = serializers.ChoiceField(choices=m.InstitutionMembership.Role.values, allow_blank=True, default="")
    status = serializers.ChoiceField(choices=("ready", "pending", "inactive"), allow_blank=True, default="")
    page = serializers.IntegerField(min_value=1, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=50, default=12)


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


def offering_sources(institution, ids):
    sources = {}
    refs = m.ExternalOfferingIdentity.objects.filter(
        target_id__in=ids, target__academic_term__institution=institution,
        record__source__institution=institution, record__entity_type="course_offering",
    ).values("target_id", "record_id", "record__source__namespace", "record__source__display_name",
             "record__source__managedmoodleconnection__institution_id", "record__source_context", "record__external_id")
    origins = {row.course_offering_id: row for row in m.AcademicRecordProvenance.objects.filter(
        institution=institution, course_offering_id__in=ids)}
    for row in refs:
        target = row["target_id"]
        origin = origins.get(target)
        if row["record__source__managedmoodleconnection__institution_id"] == institution.pk and row["record__source_context"] == "moodle:course":
            origin_matches = origin and origin.origin == "imported" and origin.source_record_id == row["record_id"]
            sources[target] = {"kind": "moodle_import" if origin_matches else "moodle_mapping",
                               "label": "Moodle", "external_id": row["record__external_id"]}
        elif target not in sources:
            sources[target] = {"kind": "synthetic" if row["record__source__namespace"] == award_sync.SOURCE else "external_mapping",
                               "label": row["record__source__display_name"], "external_id": None}
    local_ids = set(institution.audit_events.filter(action="course_offering.created", object_type="course_offering",
        object_id__in=[str(item) for item in ids]).values_list("object_id", flat=True))
    for target in ids:
        origin = origins.get(target)
        if target not in sources and (origin and origin.origin == "local" or not origin and str(target) in local_ids):
            sources[target] = {"kind": "local", "label": "Local configuration", "external_id": None}
    return sources


def offering_data(offering, institution, source=None):
    link = getattr(offering, "department_link", None)
    department = link.department if link and link.department.institution_id == institution.pk else None
    return {
        "id": offering.pk, "title": offering.title, "code": offering.course_code,
        "section": offering.section, "status": offering.status,
        "term": offering.academic_term.name, "term_id": offering.academic_term_id,
        "department": department.name if department else None, "department_id": department.pk if department else None,
        "start_date": offering.academic_term.start_date, "end_date": offering.academic_term.end_date, "source": source,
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


def member_name(user):
    return user.get_full_name() or user.username


def cohort_identity_query(institution):
    return m.ExternalMembershipIdentity.objects.filter(
        target__institution=institution, target__institutional_role="student",
        record__source__institution=institution, record__source__namespace=award_sync.SOURCE,
    )


def directory(institution, members=None):
    scoped_members, _, assignments, enrollments = scope_queries(institution)
    if members is None:
        members = scoped_members.select_related("user").order_by("user__first_name", "user__last_name", "pk")
    members = list(members)
    member_ids = [member.pk for member in members]
    assignments = assignments.filter(membership_id__in=member_ids)
    enrollments = enrollments.filter(membership_id__in=member_ids)
    courses = {}
    for query, role in ((assignments, "teacher"), (enrollments, "student")):
        for member_id, title in active_participation(query, role).order_by("course_offering__title").values_list("membership_id", "course_offering__title"):
            courses.setdefault(member_id, []).append(title)
    source_ids = cohort_identity_query(institution).filter(target_id__in=member_ids).order_by("pk").values_list(
        "target_id", "record__external_id",
    )
    cohort_ids = {member_id: code for member_id, source_id in source_ids if (code := cohort_student_code(source_id))}
    lifecycle = set(m.InstitutionManagedAccount.objects.filter(membership__in=members)
                    .values_list("membership_id", flat=True)) if onboarding.enabled(institution) else set()
    return [{
        "id": member.pk, "name": member_name(member.user),
        "identifier": member.student_identifier or cohort_ids.get(member.pk),
        "cohort_identifier": bool(not member.student_identifier and member.pk in cohort_ids),
        "role": member.institutional_role, "active": member.status == "active" and member.user.is_active,
        "sign_in_ready": member.user.is_active and member.user.has_usable_password(),
        "courses": courses.get(member.pk, []), **({"managed": True} if member.pk in lifecycle else {}),
    } for member in members]


def directory_page(institution, *, q, role, status, page, page_size):
    members = institution.memberships.select_related("user")
    active = Q(status=m.InstitutionMembership.Status.ACTIVE, user__is_active=True)
    unusable = Q(user__password__startswith="!")
    if role:
        members = members.filter(institutional_role=role)
    if status:
        members = members.filter({"ready": active & ~unusable, "pending": active & unusable, "inactive": ~active}[status])
    if q:
        cohort = cohort_identity_query(institution).filter(
            target_id=OuterRef("pk"), target__student_identifier__isnull=True,
            record__external_id__regex=r"^award-sem-student-[0-9]{2}$",
        ).annotate(public_id=Concat(Value("CEDAR-"), Right("record__external_id", 2))).filter(public_id__icontains=q)
        members = members.alias(
            full_name=Concat("user__first_name", Value(" "), "user__last_name"),
            cohort_matches=Exists(cohort),
        ).filter(Q(full_name__icontains=q)
                 | Q(user__first_name="", user__last_name="", user__username__icontains=q)
                 | Q(student_identifier__icontains=q) | Q(cohort_matches=True))
    pages = Paginator(members.order_by("user__first_name", "user__last_name", "pk"), page_size)
    result = pages.page(min(page, pages.num_pages))
    return {"people": directory(institution, result.object_list), "total": pages.count,
            "page": result.number, "page_count": pages.num_pages, "page_size": page_size}


def access_projection(institution):
    now = timezone.now()
    current_assignments = active_participation(scoped_assignments(institution), "teacher")
    grants = m.AcademicPublicationGrant.objects.filter(
        membership__institution=institution, offering__academic_term__institution=institution,
        offering__status="open", offering__academic_term__status="open",
        revoked_at__isnull=True, starts_at__lte=now, expires_at__gt=now,
    ).filter(Exists(current_assignments.filter(membership_id=OuterRef("membership_id"),
                                               course_offering_id=OuterRef("offering_id"))))
    roles = institution.memberships.filter(status="active", user__is_active=True)
    counts = dict(roles.values("institutional_role").annotate(count=Count("pk")).values_list("institutional_role", "count"))
    return {
        "roles": [{"role": value, "active_count": counts.get(value, 0)} for value in m.InstitutionMembership.Role.values],
        "publication_grants": [{
            "id": grant.pk, "teacher": member_name(grant.membership.user), "offering": grant.offering.title,
            "code": grant.offering.course_code, "section": grant.offering.section, "expires_at": grant.expires_at,
            "decision_reference": grant.decision_reference,
        } for grant in grants.select_related("membership__user", "offering").order_by("offering__title", "membership_id")],
        **({"eligible_assignments": [{"membership_id": row.membership_id, "offering_id": row.course_offering_id,
             "label": f"{member_name(row.membership.user)} · {row.course_offering.title} · {row.course_offering.section}"}
            for row in current_assignments.filter(course_offering__status="open", course_offering__academic_term__status="open")
            .select_related("membership__user", "course_offering").order_by("course_offering__title", "membership_id")]}
           if onboarding.enabled(institution) else {}),
    }


def activity_description(event, institution):
    label = ACTIVITY_NAMES[event.action]
    if not event.object_id.isascii() or not event.object_id.isdecimal() or len(event.object_id) > 18:
        return label
    object_id = int(event.object_id)
    if event.action in {"membership.created", "membership.deactivated", "onboarding.activation.issued",
                        "onboarding.account.activated", "onboarding.account.deactivated"}:
        member = institution.memberships.select_related("user").filter(pk=object_id).first()
        if member and event.action == "membership.created":
            return f"Added {member_name(member.user)} as {member.get_institutional_role_display().lower()}"
        return f"{label} · {member_name(member.user)}" if member else label
    if event.action in {"teacher_assignment.created", "enrollment.created"}:
        is_teacher = event.action == "teacher_assignment.created"
        records = scoped_assignments(institution) if is_teacher else scoped_enrollments(institution)
        relation = records.select_related("membership__user", "course_offering").filter(pk=object_id).first()
        verb = "Assigned" if is_teacher else "Enrolled"
        return f"{verb} {member_name(relation.membership.user)} in {relation.course_offering.title}" if relation else label
    if event.action in {"onboarding.publication.issued", "onboarding.publication.revoked"}:
        grant = m.AcademicPublicationGrant.objects.filter(pk=object_id, membership__institution=institution,
            offering__academic_term__institution=institution).select_related("membership__user", "offering").first()
        return f"{label} · {member_name(grant.membership.user)} · {grant.offering.title}" if grant else label
    if event.action == "moodle.sync.confirmed":
        offering_id = m.ManagedMoodleSyncCommit.objects.filter(pk=object_id, preview__connection__institution=institution
                          ).values_list("preview__plan__offering_id", flat=True).first()
        offering = m.CourseOffering.objects.filter(pk=offering_id, academic_term__institution=institution).values_list(
            "title", flat=True).first() if offering_id else None
        return f"{label} · {offering}" if offering else label
    if event.action == "moodle.structure.accepted" and event.object_type == "offering":
        title = m.CourseOffering.objects.filter(pk=object_id, academic_term__institution=institution).values_list("title", flat=True).first()
        return f"{label} · {title}" if title else label
    records_and_field = {
        "academic_term.created": (institution.academic_terms, "name"),
        "academic_department.created": (m.AcademicDepartment.objects.filter(institution=institution), "name"),
        "course_offering.created": (m.CourseOffering.objects.filter(academic_term__institution=institution), "title"),
    }.get(event.action)
    if not records_and_field:
        return label
    records, field = records_and_field
    subject = records.filter(pk=object_id).values_list(field, flat=True).first()
    return f"{label} · {subject}" if subject else label


def managed_moodle_health(institution):
    if not getattr(settings, "MOODLE_MANAGED_ENABLED", False):
        return None
    row = managed_moodle.current(institution)
    history = managed_moodle_import.enabled() and row and row.source_id
    last = managed_moodle_import.last_completed(institution, row.source_id) if history else None
    failure = institution.audit_events.filter(object_type="moodle_sync_failure",
        action__in=managed_moodle_import.SYNC_FAILURES, metadata__source_id=row.source_id
    ).order_by("-timestamp").first() if history else None
    return {"status": row.status if row else "unconfigured", "last_test_at": row.last_successful_test if row else None,
            "last_completed_at": last.created_at if last else None,
            "blocked": last.summary.get("blocked", 0) if last else None,
            "failed_at": failure.timestamp if failure and (not last or last.created_at < failure.timestamp) else None}


def overview(institution):
    members, offerings, _, enrollments = scope_queries(institution)
    active = members.filter(status="active", user__is_active=True)
    receipt = m.AwardSemesterReceipt.objects.filter(
        source__institution=institution, source__namespace=award_sync.SOURCE, digest=award_sync.DIGEST,
    ).select_related("source").first() if institution.code == INSTITUTION else None
    checkpoint = award_sync.current_checkpoint(receipt) if receipt else None
    cutoff = receipt.checkpoints.get(checkpoint) if receipt else None
    active_term = None
    if cutoff:
        date = cutoff[:10]
        active_term = m.AcademicTerm.objects.filter(
            institution=institution, start_date__lte=date, end_date__gte=date, status="open",
            external_identities__record__source=receipt.source,
        ).order_by("pk").first()
    elif onboarding.enabled(institution):
        today = timezone.localdate()
        active_term = institution.academic_terms.filter(status="open", start_date__lte=today, end_date__gte=today
                                                         ).order_by("pk").first()
    ownership = dict(institution.academic_ownership.values_list("resource", "ownership"))
    return {
        "name": institution.name, "code": institution.code,
        "synthetic": institution.code == INSTITUTION, "term": active_term.name if active_term else None,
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
            "managed_moodle": managed_moodle_health(institution) if onboarding.enabled(institution) else None,
        },
        "activity": [{
            "id": event.pk, "label": ACTIVITY_NAMES[event.action], "time": event.timestamp,
            "description": activity_description(event, institution), "actor": member_name(event.actor),
        } for event in institution.audit_events.filter(action__in=ACTIVITY_NAMES, actor__isnull=False)
            .select_related("actor").order_by("-timestamp", "-pk")[:8]],
    }


class AwardAdminRequest(ScopedRequest, APIView):
    def initial(self, request, *args, **kwargs):
        if not getattr(settings, "AWARD_ADMIN_V2_ENABLED", False):
            raise Http404
        super().initial(request, *args, **kwargs)
        if self.institution.code == INSTITUTION:
            _semester_guard()
        elif not onboarding.enabled(self.institution):
            raise Http404
        require_admin(self.membership)


class AdminOverview(AwardAdminRequest):
    def get(self, request, institution_id):
        return Response(overview(self.institution))


class AdminStructure(AwardAdminRequest):
    def get(self, request, institution_id):
        _, offerings, _, _ = scope_queries(self.institution)
        rows = list(offerings.select_related("academic_term", "department_link__department").order_by(
            "title", "section", "-academic_term__start_date", "pk"))
        sources = offering_sources(self.institution, [row.pk for row in rows])
        return Response({
            "terms": TermSerializer(self.institution.academic_terms.order_by("-start_date", "code"), many=True).data,
            "departments": [department_data(department) for department in m.AcademicDepartment.objects.filter(
                institution=self.institution).order_by("name", "code")],
            "offerings": [offering_data(row, self.institution, sources.get(row.pk)) for row in rows],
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


class AdminDirectory(AwardAdminRequest):
    def get(self, request, institution_id):
        params = DirectoryQuery(data=request.query_params)
        params.is_valid(raise_exception=True)
        return Response(directory_page(self.institution, **params.validated_data))


class AdminAccess(AwardAdminRequest):
    def get(self, request, institution_id):
        return Response(access_projection(self.institution))


class AdminOffering(AwardAdminRequest):
    def get(self, request, institution_id, offering_id):
        _, offerings, assignments, enrollments = scope_queries(self.institution)
        offering = get_object_or_404(offerings.select_related("academic_term", "department_link__department"), pk=offering_id)
        return Response({
            "offering": offering_data(offering, self.institution,
                offering_sources(self.institution, [offering.pk]).get(offering.pk)),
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
        if not getattr(settings, "AWARD_ADMIN_V2_ENABLED", False):
            raise Http404
        if onboarding.enabled(self.institution):
            get_object_or_404(visible_offerings(self.institution, self.membership), pk=offering_id)
            return Response({"mode": "managed"})
        if self.institution.code != INSTITUTION:
            raise Http404
        _semester_guard()
        offering = get_object_or_404(visible_offerings(self.institution, self.membership), pk=offering_id)
        from .services.managed_moodle_import import covers_offering

        if covers_offering(self.institution.pk, offering.pk):
            return Response({"mode": "managed"})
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
    path(root + "people/directory/", AdminDirectory.as_view()),
    path(root + "access/", AdminAccess.as_view()),
    path(root + "import/preview/", AdminImport.as_view()),
    path(root + "import/confirm/", AdminImport.as_view(confirm=True)),
]
from .onboarding_api import urlpatterns as onboarding_urls  # noqa: E402

urlpatterns += onboarding_urls
