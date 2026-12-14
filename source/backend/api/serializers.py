from __future__ import annotations

import io
import json
import math
from pathlib import Path

import pandas as pd
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.files.base import ContentFile
from django.core.exceptions import ValidationError as UploadValidationError
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from .services.private_files import open_report_csv
from .models import DatasetUpload, GradeReport, Prediction, StudentProfile
from .services.ml import FEATURE_COLUMNS, TARGET_COLUMN, batch_predict_dataframe, predict_grade
from .services.upload_validation import validate_csv, validate_photo

User = get_user_model()


class ProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = StudentProfile
        fields = ["department", "subjects", "bio"]


class UserSerializer(serializers.ModelSerializer):
    profile = ProfileSerializer(required=False)
    photo = serializers.FileField(write_only=True, required=False, allow_null=True)

    def validate_photo(self, upload):
        if upload is None:
            return None
        try:
            return validate_photo(upload)
        except UploadValidationError as exc:
            raise serializers.ValidationError(exc.messages) from None

    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name", "role", "photo", "profile"]
        read_only_fields = ["id", "role"]

    def update(self, instance, validated_data):  # type: ignore[override]
        profile_data = validated_data.pop("profile", None)
        if isinstance(profile_data, str):
            if profile_data:
                try:
                    profile_data = json.loads(profile_data)
                except json.JSONDecodeError as exc:  # pragma: no cover
                    raise serializers.ValidationError({"profile": "Invalid profile payload."}) from exc
            else:
                profile_data = {}
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if profile_data is not None:
            profile, _ = StudentProfile.objects.get_or_create(user=instance)
            for attr, value in profile_data.items():
                setattr(profile, attr, value)
            profile.save()
        return instance


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=8)
    role = serializers.ChoiceField(choices=[(User.Role.STUDENT, "Student")], default=User.Role.STUDENT)

    class Meta:
        model = User
        fields = ["username", "email", "password", "first_name", "last_name", "role"]

    def create(self, validated_data):  # type: ignore[override]
        password = validated_data.pop("password")
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        StudentProfile.objects.get_or_create(user=user)
        return user


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(write_only=True)

    def validate(self, attrs):  # type: ignore[override]
        username = attrs.get("username")
        password = attrs.get("password")
        user = authenticate(username=username, password=password)
        if not user:
            raise serializers.ValidationError("Invalid credentials provided.")
        attrs["user"] = user
        return attrs


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)

    def validate_new_password(self, value: str) -> str:
        validate_password(value)
        return value

    def validate(self, attrs):  # type: ignore[override]
        user = self.context["request"].user
        if not user.check_password(attrs["current_password"]):
            raise serializers.ValidationError({"current_password": _("Current password is incorrect.")})
        return attrs

    def save(self, **kwargs):  # type: ignore[override]
        user = self.context["request"].user
        user.set_password(self.validated_data["new_password"])
        user.save()
        return user


class FiniteScoreField(serializers.FloatField):
    def to_internal_value(self, data):
        if isinstance(data, bool):
            raise serializers.ValidationError("Scores must be numeric, not booleans.")
        value = super().to_internal_value(data)
        if not math.isfinite(value):
            raise serializers.ValidationError("Scores must be finite numbers.")
        return value


class PredictionSerializer(serializers.ModelSerializer):
    created_by_username = serializers.CharField(source="created_by.username", read_only=True)
    confidence = serializers.SerializerMethodField()

    def get_confidence(self, obj):
        # Legacy score-derived values are not reliability estimates.
        return None

    def get_fields(self):
        fields = super().get_fields()
        for name in FEATURE_COLUMNS:
            fields[name] = FiniteScoreField(min_value=0, max_value=100)
        fields["final_exam_score"] = FiniteScoreField(min_value=0, max_value=100, required=False, allow_null=True)
        return fields

    def update(self, instance, validated_data):
        if any(name in validated_data for name in FEATURE_COLUMNS):
            payload = {name: validated_data.get(name, getattr(instance, name)) for name in FEATURE_COLUMNS}
            validated_data.update(predict_grade(payload))
        return super().update(instance, validated_data)

    class Meta:
        model = Prediction
        fields = [
            "id",
            "created_by",
            "created_by_username",
            "attendance",
            "quiz_score",
            "assignment_score",
            "midterm_score",
            "final_exam_score",
            "predicted_grade",
            "predicted_score",
            "confidence",
            "actual_grade",
            "notes",
            "created_at",
        ]
        read_only_fields = ["created_by", "predicted_grade", "predicted_score", "confidence", "created_at"]


class DatasetUploadSerializer(serializers.ModelSerializer):
    dataset = serializers.FileField(write_only=True)
    message = serializers.SerializerMethodField()
    uploaded_by_username = serializers.CharField(source="uploaded_by.username", read_only=True)

    def validate_dataset(self, upload):
        try:
            return validate_csv(upload, required=[*FEATURE_COLUMNS, TARGET_COLUMN], training=True)
        except UploadValidationError as exc:
            raise serializers.ValidationError(exc.messages) from None

    def get_message(self, instance):
        if instance.status == DatasetUpload.Status.FAILED:
            return "Model preparation failed."
        return instance.message

    class Meta:
        model = DatasetUpload
        fields = ["id", "uploaded_by", "uploaded_by_username", "dataset", "status", "message", "created_at"]
        read_only_fields = ["uploaded_by", "status", "message", "created_at"]


class GradeReportSerializer(serializers.ModelSerializer):
    has_csv = serializers.SerializerMethodField()

    def get_has_csv(self, instance):
        return bool(instance.csv_file)

    owner_username = serializers.CharField(source="owner.username", read_only=True)
    data_file = serializers.FileField(write_only=True, required=True)
    results = serializers.ListField(child=serializers.DictField(), read_only=True)
    total_rows = serializers.IntegerField(read_only=True)

    class Meta:
        model = GradeReport
        fields = [
            "id",
            "owner",
            "owner_username",
            "name",
            "has_csv",
            "generated_at",
            "data_file",
            "results",
            "total_rows",
        ]
        read_only_fields = ["owner", "has_csv", "generated_at", "results", "total_rows"]

    def validate_data_file(self, uploaded_file):
        try:
            return validate_csv(uploaded_file, required=FEATURE_COLUMNS)
        except UploadValidationError as exc:
            raise serializers.ValidationError(exc.messages) from None

    def create(self, validated_data):  # type: ignore[override]
        uploaded_file = validated_data.pop("data_file")
        provided_name = validated_data.pop("name", None)

        try:
            dataframe = pd.read_csv(uploaded_file)
        except Exception as exc:  # pragma: no cover - delegated to validation path
            raise serializers.ValidationError({"data_file": "Could not read CSV file."}) from exc

        if dataframe.empty:
            raise serializers.ValidationError({"data_file": "The uploaded file does not contain any rows."})

        try:
            report_df = batch_predict_dataframe(dataframe)
        except ValueError as exc:
            raise serializers.ValidationError({"data_file": str(exc)}) from exc

        buffer = io.StringIO()
        report_df.to_csv(buffer, index=False)
        csv_bytes = buffer.getvalue().encode("utf-8")

        default_name = Path(getattr(uploaded_file, "name", "grade-report.csv")).stem or "Grade Report"
        name = provided_name or default_name
        timestamp = timezone.now().strftime("%Y%m%d%H%M%S")
        filename = f"{slugify(name) or 'grade-report'}-{timestamp}.csv"

        report = GradeReport(owner=self.context["request"].user, name=name)
        report.csv_file.save(filename, ContentFile(csv_bytes), save=False)
        report.save()

        self.context["generated_results"] = report_df.to_dict(orient="records")
        self.context["total_rows"] = len(report_df)
        return report

    def to_representation(self, instance):  # type: ignore[override]
        representation = super().to_representation(instance)
        results = self.context.get("generated_results")
        total = self.context.get("total_rows")
        if results is not None:
            # When created we stored results in the serializer context
            representation["results"] = results
            representation["total_rows"] = total if total is not None else len(results)
        else:
            # For retrieval (GET) try to load the CSV we saved and return its rows
            try:
                if instance.csv_file:
                    with open_report_csv(instance.csv_file) as stream:
                        df = pd.read_csv(stream)

                    df = df.drop(columns=["confidence", "confidence_score"], errors="ignore")
                    records = df.to_dict(orient="records")
                    representation["results"] = records
                    representation["total_rows"] = len(records)
                else:
                    representation.setdefault("results", [])
                    representation.setdefault("total_rows", 0)
            except Exception:
                # If anything fails while reading/parsing the CSV, return empty results
                representation.setdefault("results", [])
                representation.setdefault("total_rows", 0)
        return representation


class GpaCourseSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    credits = serializers.FloatField(min_value=0.5)
    grade = serializers.CharField()


class GpaRequestSerializer(serializers.Serializer):
    courses = GpaCourseSerializer(many=True)

    def validate_courses(self, value):  # type: ignore[override]
        if not value:
            raise serializers.ValidationError("At least one course is required.")
        return value


class GpaResponseSerializer(serializers.Serializer):
    gpa = serializers.FloatField()
    total_credits = serializers.FloatField()
    expanded = serializers.ListField(child=serializers.DictField())
