"""Import and independently inspect the award semester from guarded Django startup."""

import json
import sys
from pathlib import Path

from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from api import models as m
from api.services.award_semester_import import checkpoint, import_semester, load_semester

FIXTURES = Path("/app/award-fixtures")
OPERATOR_ACCOUNTS = {"award-sem-teacher-1", "award-sem-student-21", "award-sem-admin"}


def run(command):
    if command == "import":
        receipt = import_semester(load_semester(FIXTURES / "semester.json"))
        print(f"Imported award receipt {receipt.pk} with digest {receipt.digest}.")
    elif command == "verify":
        receipt = import_semester(load_semester(FIXTURES))
        institution = receipt.source.institution
        assert m.AwardSemesterReceipt.objects.count() == 1
        assert m.AssessmentDefinition.objects.filter(institution=institution).count() == 30
        assert m.Enrollment.objects.filter(membership__institution=institution).count() == 66
        assert m.AssessmentAttempt.objects.filter(institution=institution).count() == 660
        grades = m.AssessmentResultRevision.objects.filter(result__institution=institution)
        assert grades.count() == 640 and grades.filter(raw_score=0).count() == 4
        assert sum(row["state"] == "missing" for row in receipt.observations) == 8
        offering = m.CourseOffering.objects.get(course_code="CALC202", academic_term__institution=institution)
        teacher = m.User.objects.get(username="award-sem-teacher-1")
        student = m.User.objects.get(username="award-sem-student-21")
        from django.http import Http404
        other = m.CourseOffering.objects.get(course_code="PROG101", academic_term__institution=institution)
        try:
            checkpoint(teacher, institution.pk, other.pk, "midterm")
        except Http404:
            pass
        else:
            raise AssertionError("Cross-offering scope failure.")
        for name, cutoff in receipt.checkpoints.items():
            rows = checkpoint(teacher, institution.pk, offering.pk, name)
            own = checkpoint(student, institution.pk, offering.pk, name)
            revision_ids = {row["revision_id"] for row in rows}
            assert all(row["observed_at"] <= cutoff for row in rows)
            assert own and all(row["state"] == "released" and row["revision_id"] in revision_ids for row in own)
            print(f"{name} at {cutoff}: {len(rows)} teacher observations, {len(own)} student releases")
        private_student = m.User.objects.get(username="award-sem-student-23")
        withheld = checkpoint(private_student, institution.pk, offering.pk, "midterm")
        assert all(row["assessment"] != "Calculus II Quiz 2" for row in withheld)
        teacher_rows = checkpoint(teacher, institution.pk, offering.pk, "midterm")
        assert any(row["assessment"] == "Calculus II Quiz 2" and row["state"] == "withheld"
                   for row in teacher_rows)
        assert not any(row["assessment"].endswith("Final 1") for row in teacher_rows)
        assert m.GradePublicationEvent.objects.filter(action="release").count() == sum(
            row["release_event"] is not None for row in receipt.observations)
        print(f"Publication events: {m.GradePublicationEvent.objects.count()}")
        print(f"Receipt {receipt.pk}: CSV replay, 660 attempts, 640 numeric revisions, four numeric zeroes, eight confirmed missing observations.")
    elif command == "accounts":
        passwords = json.load(sys.stdin)
        if set(passwords) != OPERATOR_ACCOUNTS:
            raise ValueError("Expected the exact award demo account allowlist.")
        with transaction.atomic():
            for name, password in passwords.items():
                member = m.InstitutionMembership.objects.select_for_update().get(
                    institution__code="AWARD-EP003", user__username=name,
                )
                user = member.user
                if user.is_staff or user.is_superuser or not user.is_active:
                    raise ValueError("Unexpected fictional account permissions.")
                if user.has_usable_password():
                    if not user.check_password(password):
                        raise ValueError("Existing award credential differs.")
                    continue
                validate_password(password, user)
                user.set_password(password)
                user.save(update_fields=["password"])
        print("Verified three scoped fictional award credentials.")
    else:
        raise ValueError("Unsupported award operation.")
