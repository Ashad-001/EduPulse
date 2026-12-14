"""Bounded reader for the explicitly fictional EP-026 SIS demonstrator."""
import json
import re
from http.client import HTTPConnection, HTTPException
from hashlib import sha256

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone

from .. import models as m
from . import award_goal_math as maths

SALT = "edupulse.fictional-sis.preview.v1"
CAPABILITIES = ("Institutional identifiers", "Terms", "Current registrations", "Completed courses",
                "Credits", "Official grades", "Semester GPA", "Cumulative GPA",
                "GPA credits and quality points", "Versioned grading and repeat policy")


class Conflict(ValueError):
    pass


def available(institution):
    return getattr(settings, "EP026_SIMULATED_SIS", {}).get("institution") == institution.pk


def ridge_source():
    from django.db import connection
    return (getattr(settings, "EP026_SIMULATED_SIS", {}).get("fixture") == "ridge"
            and connection.vendor == "mysql"
            and tuple(connection.settings_dict[key] for key in ("NAME", "HOST", "PORT", "USER"))
            == ("edupulse_ep029_review", "127.0.0.1", "3362", "ep029_app"))


def supported_identifier(identifier):
    return isinstance(identifier, str) and bool(re.fullmatch(
        r"RIDGE-STU-(?:[1-9]|[12][0-9]|30)" if ridge_source() else r"EP025A-STU-[1-8]", identifier))


def fetch(identifier):
    if not supported_identifier(identifier):
        return None
    client = HTTPConnection("127.0.0.1", 18160 if ridge_source() else 8267, timeout=3)
    try:
        client.request("GET", "/fictional/v1/students/" + identifier)
        response = client.getresponse()
        if response.status != 200:
            return None
        body = response.read(16385)
        if len(body) > 16384:
            return None
        return validate(json.loads(body), identifier)
    except (OSError, HTTPException, ValueError, TypeError, KeyError, ArithmeticError):
        return None
    finally:
        client.close()


def validate(record, identifier):
    if (record["fictional"] is not True or record["student_identifier"] != identifier
            or not isinstance(record["policy_version"], str)
            or not re.fullmatch(r"ep026-fictional-v[1-9][0-9]{0,2}", record["policy_version"])
            or record["repeat_policy"] != "latest_attempt"
            or type(record["source_revision"]) is not int or not 0 < record["source_revision"] < 2147483647):
        raise ValueError("Unrecognized SIS scope")
    terms = record["terms"]
    if not isinstance(terms, list) or not 0 < len(terms) <= 20 or not all(
        type(term["id"]) is int and term["id"] > 0
        and isinstance(term["label"], str) and 0 < len(term["label"]) <= 100 for term in terms
    ):
        raise ValueError("Invalid SIS terms")
    term_ids = {term["id"] for term in terms}
    if len(term_ids) != len(terms):
        raise ValueError("Duplicate SIS terms")
    points = record["points"]
    rows = record["completed_courses"]
    if (not isinstance(points, dict) or set(points) != set(maths.BOUNDARIES)
            or not all(0 <= maths.decimal(value) <= 4 for value in points.values())):
        raise ValueError("Invalid SIS grading policy")
    if not isinstance(rows, list) or len(rows) > 50 or not all(
        isinstance(row["course"], str) and re.fullmatch(r"[A-Z0-9_-]{1,32}", row["course"])
        and ("title" not in row or isinstance(row["title"], str) and 0 < len(row["title"]) <= 160)
        and type(row["term"]) is int and row["term"] > 0
        and row["term"] in term_ids
        and type(row["credits"]) is int and 0 < row["credits"] <= 30 and row["letter"] in points for row in rows
    ) or len({(row["course"], row["term"]) for row in rows}) != len(rows):
        raise ValueError("Invalid or duplicate completed courses")
    for field in ("semester_gpa", "cumulative_gpa"):
        if record.get(field) is not None and not 0 <= maths.decimal(record[field]) <= 4:
            raise ValueError("Invalid source GPA")
    registrations = record["registrations"]
    if not isinstance(registrations, list) or len(registrations) > 8 or not all(
        type(row["term"]) is int and row["term"] in term_ids
        and all(isinstance(row[key], str) and re.fullmatch(r"[A-Z0-9_-]{1,32}", row[key])
                for key in ("term_code", "course", "section"))
        and type(row["credits"]) is int and 0 <= row["credits"] <= 30 for row in registrations
    ):
        raise ValueError("Invalid SIS registrations")
    series = record.get("semester_gpas", [])
    if not isinstance(series, list) or len(series) > len(terms):
        raise ValueError("Invalid semester GPA series")
    for row in series:
        if row["term"] not in term_ids or not 0 <= maths.decimal(row["gpa"]) <= 4:
            raise ValueError("Invalid semester GPA series")
    if len({row["term"] for row in series}) != len(series):
        raise ValueError("Duplicate semester GPA")
    credits, quality = record.get("gpa_credits"), record.get("quality_points")
    if (credits is None) != (quality is None) or credits is not None and (
        type(credits) is not int or not 0 <= credits <= 1500 or not 0 <= maths.decimal(quality) <= 4 * credits
    ):
        raise ValueError("Invalid official GPA totals")
    return {
        **{key: record[key] for key in ("fictional", "student_identifier", "policy_version",
                                      "repeat_policy", "source_revision", "points")},
        "terms": [{key: row[key] for key in ("id", "label")} for row in terms],
        "completed_courses": [{key: row[key] for key in ("course", "title", "term", "letter", "credits") if key in row}
                              for row in rows],
        "registrations": [{key: row[key] for key in ("term", "term_code", "course", "section", "credits")}
                          for row in registrations],
        "semester_gpas": [{key: row[key] for key in ("term", "gpa")} for row in series],
        **{key: record.get(key) for key in ("semester_gpa", "cumulative_gpa", "gpa_credits", "quality_points")},
    }


def admin(institution, actor):
    if not available(institution) or not actor.is_active or not m.InstitutionMembership.objects.filter(
        institution=institution, user=actor, status="active", institutional_role="institution_admin"
    ).exists():
        raise PermissionError("Active administrator access is required.")


def configure(institution, actor, enabled):
    admin(institution, actor)
    with transaction.atomic():
        m.Institution.objects.select_for_update().get(pk=institution.pk)
        admin(institution, actor)
        connection, _ = m.SimulatedSisConnection.objects.get_or_create(institution=institution)
        if connection.enabled != enabled:
            connection.enabled = enabled
            connection.save(update_fields=["enabled"])
            m.AuditEvent.objects.create(institution=institution, actor=actor,
                action="sis.connection.configured", object_type="sis_connection", object_id=str(connection.pk))
        return connection


def learner(institution, member_id, *, lock=False):
    members = m.InstitutionMembership.objects.filter(institution=institution, pk=member_id,
        institutional_role="student", status="active")
    if lock:
        members = members.select_for_update()
    member = members.first()
    if not member or not supported_identifier(member.student_identifier):
        raise Conflict("An exact active institutional student identifier is required.")
    return member


def registration_mapping(member, record, *, lock=False):
    enrollments = m.Enrollment.objects.filter(membership=member, status="active",
        course_offering__academic_term__institution_id=member.institution_id).select_related(
            "course_offering__academic_term").order_by("pk")
    if lock:
        enrollments = enrollments.select_for_update(of=("self", "course_offering", "course_offering__academic_term"))
    options = {(e.course_offering.academic_term.code, e.course_offering.course_code, e.course_offering.section): e
               for e in enrollments}
    seen = set()
    mapped = []
    for row in record["registrations"]:
        target = options.get((row["term_code"], row["course"], row["section"]))
        if target is None or target.pk in seen:
            raise Conflict("A registration is unmapped, duplicated or outside the learner's enrollment.")
        seen.add(target.pk)
        mapped.append({**row, "offering_id": target.course_offering_id, "enrollment_id": target.pk})
    return mapped


def capture(member):
    record = fetch(member.student_identifier)
    if not record:
        raise Conflict("The source returned unavailable, mismatched or unsupported evidence.")
    mapped = registration_mapping(member, record)
    content = {**record, "registrations": mapped}
    digest = sha256(json.dumps(content, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return content, digest


def preview(institution, actor, member_id):
    admin(institution, actor)
    connection = m.SimulatedSisConnection.objects.filter(institution=institution, enabled=True).first()
    if not connection:
        raise Conflict("Configure the fictional source first.")
    member = learner(institution, member_id)
    head = m.SimulatedSisReceipt.objects.filter(connection=connection, membership=member).last()
    content, digest = capture(member)
    pins = {"institution": institution.pk, "actor": actor.pk, "member": member.pk,
            "head": head.pk if head else None, "digest": digest, "revision": content["source_revision"]}
    return {"ticket": signing.dumps(pins, salt=SALT), "digest": digest,
            "identifier": member.student_identifier, "registrations": content["registrations"],
            "completed_courses": content["completed_courses"], "terms": content["terms"],
            "reported_gpa": {key: content.get(key) for key in (
                "semester_gpa", "cumulative_gpa", "gpa_credits", "quality_points")},
            "completed_count": len(content["completed_courses"]), "source_revision": content["source_revision"],
            "state": "unchanged" if head and head.digest == digest else "correction" if head else "new"}


def confirm(institution, actor, ticket):
    admin(institution, actor)
    try:
        pins = signing.loads(ticket, salt=SALT, max_age=600)
    except signing.BadSignature:
        raise Conflict("The preview is invalid or expired.") from None
    if pins["institution"] != institution.pk or pins["actor"] != actor.pk:
        raise PermissionError("The preview belongs to a different reviewer or institution.")
    member = learner(institution, pins["member"])
    connection = m.SimulatedSisConnection.objects.filter(institution=institution, enabled=True).first()
    if not connection:
        raise Conflict("The connection is no longer enabled.")
    exact = m.SimulatedSisReceipt.objects.filter(connection=connection, membership=member,
        source_revision=pins["revision"], digest=pins["digest"]).first()
    if exact:
        return exact
    content, digest = capture(member)
    if digest != pins["digest"]:
        raise Conflict("The evidence changed. Review a fresh preview.")
    captured_at = timezone.now()
    with transaction.atomic():
        locked = m.SimulatedSisConnection.objects.select_for_update().get(pk=connection.pk)
        admin(institution, actor)
        if not locked.enabled:
            raise Conflict("The connection is no longer enabled.")
        member = learner(institution, pins["member"], lock=True)
        if content["student_identifier"] != member.student_identifier or registration_mapping(
            member, content, lock=True
        ) != content["registrations"]:
            raise Conflict("The learner or registration mapping changed.")
        history = m.SimulatedSisReceipt.objects.filter(connection=locked, membership=member)
        exact = history.filter(source_revision=pins["revision"], digest=digest).first()
        if exact:
            return exact
        head = history.last()
        if (head.pk if head else None) != pins["head"] or head and head.source_revision >= pins["revision"]:
            raise Conflict("The receipt head changed or the source revision conflicts. Reconciliation is required.")
        policy = m.SimulatedSisReceipt.objects.filter(
            connection=locked, payload__policy_version=content["policy_version"]).first()
        if policy and policy.payload["points"] != content["points"]:
            raise Conflict("The grading policy changed without a new version.")
        receipt = m.SimulatedSisReceipt.objects.create(connection=locked, membership=member,
            actor=actor, predecessor=head, source_revision=pins["revision"], digest=digest,
            captured_at=captured_at, payload=content)
        m.AuditEvent.objects.create(institution=institution, actor=actor, action="sis.snapshot.confirmed",
            object_type="sis_receipt", object_id=str(receipt.pk), metadata={"membership_id": member.pk})
        return receipt


def student_record(institution, member):
    if not available(institution) or member.institution_id != institution.pk or member.status != "active" or (
        member.institutional_role != "student"
    ):
        return None
    receipt = m.SimulatedSisReceipt.objects.filter(connection__institution=institution, membership=member).last()
    if receipt and receipt.payload["student_identifier"] == member.student_identifier:
        return {**receipt.payload, "receipt_id": receipt.pk, "receipt_digest": receipt.digest}
    return None
