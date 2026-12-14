from __future__ import annotations

import logging
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Avg, Count
from django.http import StreamingHttpResponse
from django.utils import timezone
from rest_framework import generics, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from .models import DatasetUpload, GradeReport, Prediction, StudentProfile
from .permissions import IsAdmin, IsOwnerOrAdmin
from .serializers import (
    ChangePasswordSerializer,
    DatasetUploadSerializer,
    GradeReportSerializer,
    GpaRequestSerializer,
    PredictionSerializer,
    RegisterSerializer,
    UserSerializer,
)
from .services.exporting import predictions_to_csv, predictions_to_pdf
from .services import research
from .services.private_files import open_report_csv
from .services.spreadsheet import SafeReportCsv
from .services.ml import FEATURE_COLUMNS, predict_grade, train_from_file
from .utils import GRADE_POINTS, calculate_gpa

logger = logging.getLogger(__name__)
User = get_user_model()


class ResearchBenchmarkView(generics.GenericAPIView):
    permission_classes = [permissions.IsAuthenticated]
    http_method_names = ["get", "head", "options"]

    def get(self, request, *args, **kwargs):
        try:
            data = research.load_benchmark()
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
            return Response({"detail": "Research benchmark unavailable. The aggregate report or provenance is missing or invalid."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        response = Response(data)
        response["Cache-Control"] = "private, no-store"
        return response


class RegisterView(generics.CreateAPIView):
    queryset = User.objects.all()
    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]


class ProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = UserSerializer

    def get_object(self):  # type: ignore[override]
        user = self.request.user
        StudentProfile.objects.get_or_create(user=user)
        return user


class ChangePasswordView(generics.GenericAPIView):
    serializer_class = ChangePasswordSerializer

    def post(self, request, *args, **kwargs):  # type: ignore[override]
        serializer = self.get_serializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response({"detail": "Password updated successfully."}, status=status.HTTP_200_OK)


class PredictionViewSet(viewsets.ModelViewSet):
    serializer_class = PredictionSerializer
    permission_classes = [IsOwnerOrAdmin]
    filterset_fields = ["predicted_grade"]
    search_fields = ["created_by__username", "created_by__first_name", "created_by__last_name"]
    ordering_fields = ["created_at", "predicted_score"]
    ordering = ["-created_at"]

    def get_queryset(self):  # type: ignore[override]
        user = self.request.user
        if getattr(user, "is_admin", lambda: False)():
            return Prediction.objects.all()
        return Prediction.objects.filter(created_by=user)

    def create(self, request, *args, **kwargs):  # type: ignore[override]
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = {key: serializer.validated_data[key] for key in FEATURE_COLUMNS}
        result = predict_grade(payload)
        prediction = serializer.save(
            created_by=request.user,
            predicted_grade=result["predicted_grade"],
            predicted_score=result["predicted_score"],
            confidence=result["confidence"],
        )
        response_serializer = self.get_serializer(prediction)
        headers = self.get_success_headers(response_serializer.data)
        return Response(response_serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    @action(detail=False, methods=["get"], url_path="metrics", permission_classes=[permissions.IsAuthenticated])
    def metrics(self, request):
        avg_score = self.get_queryset().aggregate(avg=Avg("predicted_score"))
        grade_distribution = self.get_queryset().values("predicted_grade").annotate(total=Count("id"))
        return Response({
            "average_score": round(avg_score["avg"], 2) if avg_score["avg"] else 0,
            "grade_distribution": list(grade_distribution),
        })

    @action(detail=False, methods=["get"], url_path="export/csv")
    def export_csv(self, request):
        queryset = self.filter_queryset(self.get_queryset())
        return predictions_to_csv(queryset)

    @action(detail=False, methods=["get"], url_path="export/pdf")
    def export_pdf(self, request):
        queryset = self.filter_queryset(self.get_queryset())
        student_name = request.user.get_full_name() or request.user.username
        logo_path = Path(settings.MEDIA_ROOT) / "branding" / "logo.png"  # type: ignore[name-defined]
        return predictions_to_pdf(queryset, student_name, logo_path if logo_path.exists() else None)


class DatasetUploadViewSet(viewsets.ModelViewSet):
    serializer_class = DatasetUploadSerializer
    permission_classes = [IsAdmin]
    parser_classes = [MultiPartParser]

    def get_queryset(self):  # type: ignore[override]
        return DatasetUpload.objects.all().order_by("-created_at")

    def perform_create(self, serializer):  # type: ignore[override]
        instance = serializer.save(uploaded_by=self.request.user)
        try:
            metrics = train_from_file(Path(instance.dataset.path))
            instance.status = DatasetUpload.Status.SUCCESS
            instance.message = f"Model trained successfully. Metrics: {metrics}"  # type: ignore[assignment]
        except Exception:  # pragma: no cover
            logger.error("Model preparation failed for dataset_id=%s", instance.pk)
            instance.status = DatasetUpload.Status.FAILED
            instance.message = "Model preparation failed."
        instance.save()
        if instance.status == DatasetUpload.Status.FAILED:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({"dataset": "Model preparation failed; the uploaded dataset was not activated."})


class GradeReportViewSet(viewsets.ModelViewSet):
    serializer_class = GradeReportSerializer
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    def get_queryset(self):  # type: ignore[override]
        user = self.request.user
        if not user.is_active:
            return GradeReport.objects.none()
        return GradeReport.objects.filter(owner=user).order_by("-generated_at")

    @action(detail=True, methods=["get"])
    def download(self, request, pk=None):
        report = self.get_object()
        try:
            stream = open_report_csv(report.csv_file)
        except FileNotFoundError:
            logger.info(
                "report_download scope=account actor_id=%s report_id=%s outcome=unavailable",
                request.user.pk, report.pk,
            )
            raise NotFound("Report file unavailable.") from None
        logger.info(
            "report_download scope=account actor_id=%s report_id=%s outcome=authorized",
            request.user.pk, report.pk,
        )
        response = StreamingHttpResponse(SafeReportCsv(stream), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="grade-report.csv"'
        return response

    def create(self, request, *args, **kwargs):  # type: ignore[override]
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        report = serializer.save()
        response_data = self.get_serializer(report).data
        response_data["results"] = serializer.context.get("generated_results", [])
        response_data["total_rows"] = serializer.context.get(
            "total_rows",
            len(response_data.get("results", [])),
        )
        headers = self.get_success_headers(response_data)
        return Response(response_data, status=status.HTTP_201_CREATED, headers=headers)


class GpaCalculatorView(generics.GenericAPIView):
    serializer_class = GpaRequestSerializer

    def post(self, request, *args, **kwargs):  # type: ignore[override]
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        courses = serializer.validated_data["courses"]
        try:
            normalized = [(course["grade"], course["credits"]) for course in courses]
            gpa, credits = calculate_gpa(normalized)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        expanded = []
        for course in courses:
            grade = course["grade"].upper()
            expanded.append({
                "name": course["name"],
                "grade": grade,
                "grade_points": GRADE_POINTS.get(grade, 0.0),
                "credits": course["credits"],
            })
        return Response({"gpa": gpa, "total_credits": credits, "expanded": expanded})


class DashboardStatsView(generics.GenericAPIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, *args, **kwargs):  # type: ignore[override]
        predictions = Prediction.objects.all()
        if not request.user.is_admin():
            predictions = predictions.filter(created_by=request.user)
        total_predictions = predictions.count()
        recent_predictions = predictions.order_by("-created_at")[:5]
        grade_distribution = predictions.values("predicted_grade").annotate(total=Count("id"))
        stats = {
            "total_predictions": total_predictions,
            "recent_predictions": PredictionSerializer(recent_predictions, many=True).data,
            "grade_distribution": list(grade_distribution),
            "timestamp": timezone.now(),
        }
        return Response(stats)
