"""Allowlisted representations and explicit inputs; writes go through services."""
from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import (AcademicTerm, CourseOffering, Enrollment, Institution,
                     InstitutionMembership, TeacherAssignment)


class InstitutionSerializer(serializers.ModelSerializer):
    def to_representation(self, institution):
        from .services.onboarding import enabled

        data = super().to_representation(institution)
        if enabled(institution):
            data["onboarding"] = True
        return data

    class Meta:
        model = Institution
        fields = ["id", "code", "name", "status"]
        read_only_fields = fields


class MyInstitutionSerializer(serializers.Serializer):
    """A membership's institution and the caller's own role; no account data."""
    id = serializers.IntegerField(source="institution_id", read_only=True)
    code = serializers.CharField(source="institution.code", read_only=True)
    name = serializers.CharField(source="institution.name", read_only=True)
    membership_id = serializers.IntegerField(source="pk", read_only=True)
    institutional_role = serializers.CharField(read_only=True)


class AcademicOwnershipSerializer(serializers.Serializer):
    resource = serializers.CharField(read_only=True)
    ownership = serializers.CharField(read_only=True)
    local_creation_allowed = serializers.BooleanField(read_only=True)


class TermSerializer(serializers.ModelSerializer):
    class Meta:
        model = AcademicTerm
        fields = ["id", "code", "name", "start_date", "end_date", "status", "created_at", "updated_at"]
        read_only_fields = fields


class OfferingSerializer(serializers.ModelSerializer):
    class Meta:
        model = CourseOffering
        fields = ["id", "academic_term", "course_code", "title", "section", "status", "created_at", "updated_at"]
        read_only_fields = fields


class MembershipSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)

    class Meta:
        model = InstitutionMembership
        fields = ["id", "user", "username", "institutional_role", "status", "student_identifier", "created_at", "deactivated_at"]
        read_only_fields = fields


class AssignmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = TeacherAssignment
        fields = ["id", "course_offering", "membership", "status", "assigned_at", "revoked_at"]
        read_only_fields = fields


class EnrollmentSerializer(serializers.ModelSerializer):
    student_identifier = serializers.CharField(source="membership.student_identifier", read_only=True, allow_null=True)

    class Meta:
        model = Enrollment
        fields = ["id", "course_offering", "membership", "student_identifier", "status", "enrolled_at", "withdrawn_at"]
        read_only_fields = fields


class StrictInput(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = set(data) - set(self.fields)
            if unknown:
                raise serializers.ValidationError({key: "Unsupported field." for key in unknown})
        return super().to_internal_value(data)


class TermInput(StrictInput):
    code = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=200)
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    status = serializers.ChoiceField(choices=AcademicTerm.Status.choices, default=AcademicTerm.Status.PLANNED)


class OfferingInput(StrictInput):
    academic_term = serializers.IntegerField(min_value=1)
    course_code = serializers.CharField(max_length=32)
    title = serializers.CharField(max_length=200)
    section = serializers.CharField(max_length=32)
    status = serializers.ChoiceField(choices=CourseOffering.Status.choices, default=CourseOffering.Status.PLANNED)


class MembershipInput(StrictInput):
    user = serializers.IntegerField(min_value=1)
    institutional_role = serializers.ChoiceField(choices=[InstitutionMembership.Role.TEACHER, InstitutionMembership.Role.STUDENT])
    student_identifier = serializers.CharField(max_length=64, required=False, allow_null=True, allow_blank=True)


class AccountLookupInput(StrictInput):
    username = serializers.CharField(
        max_length=get_user_model()._meta.get_field("username").max_length,
        validators=get_user_model()._meta.get_field("username").validators,
        trim_whitespace=True,
    )


class AccountLookupSerializer(serializers.Serializer):
    user_id = serializers.IntegerField(source="pk", read_only=True)
    username = serializers.CharField(read_only=True)


class ParticipationInput(StrictInput):
    course_offering = serializers.IntegerField(min_value=1)
    membership = serializers.IntegerField(min_value=1)
