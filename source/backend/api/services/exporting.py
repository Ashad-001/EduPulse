from __future__ import annotations

import csv
import io
from datetime import datetime
from pathlib import Path
from typing import Iterable

from django.conf import settings
from django.core.files.base import ContentFile
from django.http import FileResponse, HttpResponse
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen import canvas

from ..models import Prediction
from .spreadsheet import spreadsheet_cell


def predictions_to_csv(predictions: Iterable[Prediction], filename: str | None = None) -> HttpResponse:
    filename = filename or f"predictions_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    buffer = io.StringIO()
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
    writer.writerow(
        [
            "Student",
            "Attendance",
            "Quiz",
            "Assignment",
            "Midterm",
            "Final",
            "Predicted Grade",
            "Predicted Score",
            "Actual Grade",
            "Created At",
        ]
    )
    for prediction in predictions:
        writer.writerow(
            [
                spreadsheet_cell(prediction.created_by.get_full_name() or prediction.created_by.username),
                prediction.attendance,
                prediction.quiz_score,
                prediction.assignment_score,
                prediction.midterm_score,
                prediction.final_exam_score,
                spreadsheet_cell(prediction.predicted_grade),
                prediction.predicted_score,
                spreadsheet_cell(prediction.actual_grade),
                prediction.created_at.isoformat(),
            ]
        )
    response = HttpResponse(buffer.getvalue(), content_type="text/csv")
    response["Content-Disposition"] = f"attachment; filename={filename}"
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def predictions_to_pdf(predictions: Iterable[Prediction], student_name: str, logo_path: Path | None = None) -> FileResponse:
    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    styles = getSampleStyleSheet()

    p.setFont("Helvetica-Bold", 18)
    p.drawString(50, height - 50, "Student Grade Predictor Report")

    p.setFont("Helvetica", 10)
    p.drawString(50, height - 70, f"Student: {student_name}")
    p.drawString(50, height - 85, f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}")

    if logo_path and logo_path.exists():
        p.drawImage(str(logo_path), width - 150, height - 120, width=80, height=80, preserveAspectRatio=True)

    y = height - 130
    p.setFont("Helvetica-Bold", 12)
    headers = ["Date", "Attendance", "Quiz", "Assignments", "Midterm", "Final", "Grade"]
    x_positions = [50, 110, 170, 230, 320, 390, 450]
    for header, x in zip(headers, x_positions):
        p.drawString(x, y, header)

    p.setFont("Helvetica", 10)
    y -= 15
    for prediction in predictions:
        if y < 80:
            p.showPage()
            y = height - 80
        entries = [
            prediction.created_at.strftime("%Y-%m-%d"),
            f"{prediction.attendance:.1f}",
            f"{prediction.quiz_score:.1f}",
            f"{prediction.assignment_score:.1f}",
            f"{prediction.midterm_score:.1f}",
            f"{prediction.final_exam_score:.1f}" if prediction.final_exam_score is not None else "—",
            prediction.predicted_grade,
        ]
        for entry, x in zip(entries, x_positions):
            p.drawString(x, y, entry)
        y -= 15

    p.showPage()
    p.save()

    buffer.seek(0)
    response = FileResponse(
        buffer, as_attachment=True, filename="prediction-report.pdf", content_type="application/pdf"
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
