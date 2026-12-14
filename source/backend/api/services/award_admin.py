"""Institution-scoped fictional academic setup and account provisioning."""

import csv
import hashlib
import io
import re
from collections import Counter

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction

from .. import models as m
from . import academics, institutions

CSV_COLUMNS = ["institutional_identifier", "first_name", "last_name", "role"]
CONFIRMATION_SALT = "award-admin-people-import-v1"


@transaction.atomic
def create_department(*, actor, institution, code, name):
    actor, institution = academics._authorize(actor, institution)
    department = m.AcademicDepartment.objects.create(institution=institution, code=code, name=name)
    academics._audit(actor, institution, department, "academic_department.created", "academic_department", None, {})
    return department


@transaction.atomic
def create_offering(*, actor, institution, term_id, department_id, **fields):
    actor, institution = academics._authorize(actor, institution)
    term = m.AcademicTerm.objects.filter(institution=institution, pk=term_id).first()
    department = m.AcademicDepartment.objects.filter(institution=institution, pk=department_id).first()
    if term is None or department is None:
        raise ValidationError("Select an academic term and department in this institution.")
    department = academics._scope_reference(institution, m.AcademicDepartment, department, "Department")
    offering = academics.create_course_offering(actor=actor, institution=institution, academic_term=term, **fields)
    m.CourseOfferingDepartment.objects.create(offering=offering, department=department)
    return offering


def _encoded(contents):
    try:
        return contents.encode("utf-8")
    except UnicodeEncodeError:
        raise ValidationError("Save the CSV as UTF-8 and try again.")


def _rows(institution, contents):
    if len(_encoded(contents)) > 65536:
        raise ValidationError("Choose a CSV file no larger than 64 KiB.")
    parsed = []
    try:
        reader = csv.reader(io.StringIO(contents.removeprefix("\ufeff"), newline=""), strict=True)
        if next(reader, None) != CSV_COLUMNS:
            raise ValidationError("Use the provided CSV template with its four column headings.")
        while True:
            line = reader.line_num + 1
            raw = next(reader, None)
            if raw is None:
                break
            if len(parsed) >= 100:
                raise ValidationError("Import at most 100 people at a time.")
            if len(raw) != len(CSV_COLUMNS):
                parsed.append({"row": line, "errors": ["Enter exactly four fields."], "identifier": ""})
                continue
            identifier, first, last, role = [part.strip() for part in raw]
            identifier, role = identifier.upper(), role.lower()
            errors = []
            if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,63}", identifier):
                errors.append("Enter an institutional identifier using letters, numbers, underscores or hyphens.")
            if any(not name or len(name) > 150 or any(ord(char) < 32 for char in name) for name in (first, last)):
                errors.append("Enter both names using 1 to 150 characters without line breaks.")
            if role not in ("teacher", "student"):
                errors.append("Role must be teacher or student.")
            parsed.append({"row": line, "identifier": identifier, "first": first, "last": last, "role": role, "errors": errors})
    except csv.Error:
        raise ValidationError("The CSV contains invalid quoting. Check row formatting and try again.")
    if not parsed:
        raise ValidationError("Add at least one teacher or student.")
    duplicates = Counter(row["identifier"] for row in parsed if row["identifier"])
    identifiers = {row["identifier"] for row in parsed if not row["errors"]}
    usernames = {key: "award-import-" + hashlib.sha256(f"{institution.pk}:{institution.code}:{key}".encode()).hexdigest() for key in identifiers}
    members = {member.student_identifier: member for member in m.InstitutionMembership.objects.filter(
        institution=institution, student_identifier__in=identifiers,
    ).select_related("user")}
    claimed = set(m.User.objects.filter(username__in=usernames.values()).values_list("username", flat=True))
    for row in parsed:
        key = row["identifier"]
        if duplicates[key] > 1:
            row["errors"].append("This institutional identifier appears more than once in the file.")
        if row["errors"]:
            continue
        member = members.get(key)
        row["username"] = usernames[key]
        row["existing"] = bool(member and (
            member.user.username, member.institutional_role, member.user.first_name, member.user.last_name
        ) == (row["username"], row["role"], row["first"], row["last"]))
        if not row["existing"] and (member or row["username"] in claimed):
            row["errors"].append("This identifier conflicts with an existing account. No account was linked or changed.")
    return parsed


def _intent(actor, institution, contents):
    return {"actor": actor.pk, "institution": institution.pk, "sha256": hashlib.sha256(_encoded(contents)).hexdigest()}


def preview_import(*, actor, institution, contents):
    rows = _rows(institution, contents)
    invalid = sum(bool(row["errors"]) for row in rows)
    return {
        "rows": [{key: value for key, value in row.items() if key != "username"} for row in rows],
        "valid": len(rows) - invalid,
        "invalid": invalid,
        "confirmation": None if invalid else signing.dumps(_intent(actor, institution, contents), salt=CONFIRMATION_SALT),
    }


@transaction.atomic
def confirm_import(*, actor, institution, contents, confirmation):
    from .onboarding import register_person

    actor, institution = academics._authorize(actor, institution)
    try:
        intent = signing.loads(confirmation, salt=CONFIRMATION_SALT, max_age=900)
    except signing.BadSignature:
        raise ValidationError("The confirmation is invalid or expired. Validate the CSV again.")
    if intent != _intent(actor, institution, contents):
        raise ValidationError("The CSV or account has changed. Validate the CSV again.")
    rows = _rows(institution, contents)
    if any(row["errors"] for row in rows):
        raise ValidationError("The directory changed after validation. Validate the CSV again.")
    created = 0
    for row in rows:
        if row["existing"]:
            continue
        user = m.User.objects.create_user(
            username=row["username"], password=None, first_name=row["first"], last_name=row["last"], role=row["role"],
        )
        register_person(actor=actor, institution=institution, user=user, role=row["role"], identifier=row["identifier"])
        created += 1
    return {"created": created, "already_present": len(rows) - created}
