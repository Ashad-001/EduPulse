"""Institution-scoped reads and explicit service-backed writes only."""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as ModelValidationError
from django.db import IntegrityError
from django.shortcuts import get_object_or_404
from rest_framework import generics, mixins, permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from .institutional_access import (require_admin, resolve_scope, visible_assignments,
                                   visible_enrollments, visible_offerings)
from .institutional_serializers import (AccountLookupInput, AccountLookupSerializer, AssignmentSerializer, EnrollmentSerializer,
    InstitutionSerializer, MyInstitutionSerializer, MembershipInput, MembershipSerializer, OfferingInput,
    OfferingSerializer, ParticipationInput, StrictInput, TermInput, TermSerializer)
from .models import AcademicTerm, InstitutionMembership
from .services import academics, institutions
from .services.ownership import OwnershipConflict


class InstitutionalPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class MyInstitutionsView(generics.ListAPIView):
    """Discovery takes no identity/scope parameters; only pagination applies."""
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = MyInstitutionSerializer
    pagination_class = InstitutionalPagination
    filter_backends = []
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        user = self.request.user
        if not get_user_model().objects.filter(pk=user.pk, is_active=True).exists():
            raise PermissionDenied("An active authenticated account is required.")
        return InstitutionMembership.objects.filter(
            user_id=user.pk, user__is_active=True,
            status=InstitutionMembership.Status.ACTIVE, institution__status="active",
        ).select_related("institution").order_by("institution__name", "institution_id")

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response


class ScopedRequest:
    permission_classes = [permissions.IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.institution, self.membership = resolve_scope(request.user, kwargs["institution_id"])

    def handle_exception(self, exc):
        if isinstance(exc, OwnershipConflict):
            return Response({"code": exc.code, "detail": exc.message, "resource": exc.resource, "ownership": exc.ownership}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, ModelValidationError):
            exc = ValidationError(exc.message_dict if hasattr(exc, "message_dict") else {"non_field_errors": exc.messages})
        if isinstance(exc, IntegrityError):
            # Service atomic blocks have already rolled back. Never return SQL.
            return Response({"detail": "The request conflicts with an existing record."}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response


class InstitutionOverview(ScopedRequest, generics.GenericAPIView):
    serializer_class = InstitutionSerializer

    def get(self, request, *args, **kwargs):
        return Response(self.get_serializer(self.institution).data)


class MoodlePreviewView(ScopedRequest, generics.GenericAPIView):
    http_method_names = ["get", "options"]

    def get(self, request, *args, **kwargs):
        require_admin(self.membership)
        if request.query_params:
            raise ValidationError("This preview accepts no query parameters.")
        from .services.moodle import MoodleUnavailable
        from .services.moodle_scope import institution_moodle_preview
        try:
            result = institution_moodle_preview(user=request.user, institution_id=self.institution.pk)
        except MoodleUnavailable:
            return Response({"detail": "Moodle preview is unavailable."}, status=503)
        return Response(result)


class MoodleMetadataView(ScopedRequest, generics.GenericAPIView):
    http_method_names = ["get", "options"]

    def get(self, request, *args, **kwargs):
        require_admin(self.membership)
        if request.query_params or request.data:
            raise ValidationError("This metadata endpoint accepts no parameters.")
        from .services.moodle import MoodleUnavailable
        from .services.moodle_metadata_scope import institution_moodle_metadata
        try:
            result = institution_moodle_metadata(user=request.user, institution_id=self.institution.pk)
        except MoodleUnavailable:
            return Response({"detail": "Moodle metadata is unavailable."}, status=503)
        return Response(result)


class AcademicOwnershipView(ScopedRequest, generics.GenericAPIView):
    http_method_names = ["get", "head", "options"]

    def get(self, request, *args, **kwargs):
        from .models import AcademicResourceOwnership
        from .institutional_serializers import AcademicOwnershipSerializer
        policies = dict(AcademicResourceOwnership.objects.filter(institution=self.institution).values_list("resource", "ownership"))
        admin = self.membership.institutional_role == InstitutionMembership.Role.ADMIN
        resources = [{"resource": resource, "ownership": policies.get(resource, "unconfigured"),
                      "local_creation_allowed": admin and policies.get(resource, "unconfigured") == "local"}
                     # Preserve the existing two-resource client contract. Assessment
                     # writes also need capabilities and are not an operational UI.
                     for resource in (AcademicResourceOwnership.Resource.TERMS,AcademicResourceOwnership.Resource.OFFERINGS)]
        return Response({"resources": AcademicOwnershipSerializer(resources, many=True).data})


class AcademicViewSet(ScopedRequest, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    pagination_class = InstitutionalPagination
    # Explicit scoped filters below; inherited global filter backends must not
    # introduce unscoped search/order behavior on these resources.
    filter_backends = []
    input_serializer_class = None
    admin_only = False

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if self.admin_only or self.action in ("create", "revoke", "withdraw", "deactivate"):
            require_admin(self.membership)

    def input(self, serializer_class=None):
        serializer = (serializer_class or self.input_serializer_class)(data=self.request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data

    def service_kwargs(self):
        return {"actor": self.request.user, "institution": self.institution}

    def created(self, record):
        return Response(self.get_serializer(record).data, status=status.HTTP_201_CREATED)

    def filter_id(self, queryset, parameter):
        if parameter in self.request.query_params:
            try:
                value = serializers.IntegerField(min_value=1).run_validation(self.request.query_params[parameter])
            except ValidationError as exc:
                raise ValidationError({parameter: exc.detail})
            queryset = queryset.filter(**{parameter + "_id": value})
        return queryset.order_by("pk")

    def offering_reference(self, pk):
        return get_object_or_404(visible_offerings(self.institution, self.membership), pk=pk)

    def membership_reference(self, pk):
        return get_object_or_404(InstitutionMembership, institution=self.institution, pk=pk)


class TermViewSet(AcademicViewSet):
    serializer_class = TermSerializer
    input_serializer_class = TermInput

    def get_queryset(self):
        terms = AcademicTerm.objects.filter(institution=self.institution)
        if self.membership.institutional_role != InstitutionMembership.Role.ADMIN:
            terms = terms.filter(pk__in=visible_offerings(self.institution, self.membership).values("academic_term_id"))
        return terms.order_by("pk")

    def create(self, request, *args, **kwargs):
        return self.created(academics.create_academic_term(**self.service_kwargs(), **self.input()))


class OfferingViewSet(AcademicViewSet):
    serializer_class = OfferingSerializer
    input_serializer_class = OfferingInput

    def get_queryset(self):
        return self.filter_id(visible_offerings(self.institution, self.membership), "academic_term")

    def create(self, request, *args, **kwargs):
        data = self.input()
        data["academic_term"] = get_object_or_404(AcademicTerm, institution=self.institution, pk=data["academic_term"])
        return self.created(academics.create_course_offering(**self.service_kwargs(), **data))


class MembershipViewSet(AcademicViewSet):
    serializer_class = MembershipSerializer
    input_serializer_class = MembershipInput
    admin_only = True

    def get_queryset(self):
        return InstitutionMembership.objects.filter(institution=self.institution).select_related("user").order_by("pk")

    @action(detail=False, methods=["get"])
    def lookup(self, request, *args, **kwargs):
        # initial() already checks the current account, institution and admin
        # membership. No client identity filters or directory search are allowed.
        if len(request.query_params.getlist("username")) != 1:
            raise ValidationError({"username": "Provide exactly one username."})
        serializer = AccountLookupInput(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        username = serializer.validated_data["username"]
        candidate = get_user_model().objects.filter(username=username, is_active=True).exclude(
            institution_memberships__institution=self.institution,
        ).only("id", "username").first()
        # Database collations can treat case/accent variants as equal. Require
        # the actual stored username, consistently across SQLite and MySQL.
        if candidate is None or candidate.username != username:
            raise NotFound("Eligible account not found.")
        return Response(AccountLookupSerializer(candidate).data)

    def create(self, request, *args, **kwargs):
        data = self.input()
        # No account directory: accept a known existing ID; never expose profiles.
        user = get_user_model().objects.filter(pk=data["user"], is_active=True).first()
        if user is None:
            raise ValidationError({"user": "An existing active user is required."})
        data["user"] = user
        return self.created(institutions.add_membership(**self.service_kwargs(), **data))

    @action(detail=True, methods=["post"])
    def deactivate(self, request, *args, **kwargs):
        membership = self.get_object()
        self.input(StrictInput)
        record = institutions.deactivate_membership(**self.service_kwargs(), membership=membership)
        return Response(self.get_serializer(record).data)


class AssignmentViewSet(AcademicViewSet):
    serializer_class = AssignmentSerializer
    input_serializer_class = ParticipationInput

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if self.membership.institutional_role == InstitutionMembership.Role.STUDENT:
            raise PermissionDenied("Teacher assignment information is restricted.")

    def get_queryset(self):
        return self.filter_id(visible_assignments(self.institution, self.membership), "course_offering")

    def create(self, request, *args, **kwargs):
        data = self.input()
        data["course_offering"] = self.offering_reference(data["course_offering"])
        data["membership"] = self.membership_reference(data["membership"])
        return self.created(academics.assign_teacher(**self.service_kwargs(), **data))

    @action(detail=True, methods=["post"])
    def revoke(self, request, *args, **kwargs):
        assignment = self.get_object()
        self.input(StrictInput)
        record = academics.revoke_teacher_assignment(**self.service_kwargs(), assignment=assignment)
        return Response(self.get_serializer(record).data)


class EnrollmentViewSet(AcademicViewSet):
    serializer_class = EnrollmentSerializer
    input_serializer_class = ParticipationInput

    def get_queryset(self):
        return self.filter_id(visible_enrollments(self.institution, self.membership).select_related("membership"), "course_offering")

    def create(self, request, *args, **kwargs):
        data = self.input()
        data["course_offering"] = self.offering_reference(data["course_offering"])
        data["membership"] = self.membership_reference(data["membership"])
        return self.created(academics.enroll_student(**self.service_kwargs(), **data))

    @action(detail=True, methods=["post"])
    def withdraw(self, request, *args, **kwargs):
        enrollment = self.get_object()
        self.input(StrictInput)
        record = academics.withdraw_student(**self.service_kwargs(), enrollment=enrollment)
        return Response(self.get_serializer(record).data)
