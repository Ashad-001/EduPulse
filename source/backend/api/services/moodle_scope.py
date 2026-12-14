"""Current-state tenant authorization for the optional fictional Moodle source."""
import os

from django.conf import settings
from rest_framework.exceptions import NotFound

from api.institutional_access import require_admin, resolve_scope
from api.demo_environment import require_demo_target
from api.management.commands.seed_demo import CODE, NAME
from api.models import CourseOffering, ExternalOfferingIdentity, ExternalSourceRecord, IntegrationSource, external_identity_key
from .moodle import MoodleReader, MoodleUnavailable

NAMESPACE = "moodle-local-sandbox"


def approved_scope(user, institution_id, *, enabled_variable="MOODLE_PREVIEW_ENABLED", source_id=None):
    if settings.SETTINGS_MODULE == "api.demo_settings":
        require_demo_target(settings)
    institution, membership = resolve_scope(user, institution_id)
    require_admin(membership)
    if (settings.SETTINGS_MODULE not in {"api.demo_settings", "api.test_settings"}
            or os.environ.get(enabled_variable) != "true"
            or institution.code != CODE or institution.name != NAME):
        raise NotFound("Integration preview unavailable.")
    configured = os.environ.get("MOODLE_PREVIEW_SOURCE_ID", "") if source_id is None else str(source_id)
    if not configured.isascii() or not configured.isdecimal() or int(configured) <= 0:
        raise NotFound("Integration preview unavailable.")
    source = IntegrationSource.objects.filter(
        pk=int(configured), institution=institution, namespace=NAMESPACE, category="lms", status="active"
    ).first()
    if source is None:
        raise NotFound("Integration preview unavailable.")
    records = list(ExternalSourceRecord.objects.filter(source=source, entity_type="course_offering")
                   .order_by("pk"))
    if not records or len(records) > 100:
        raise NotFound("Integration preview unavailable.")
    bindings = list(ExternalOfferingIdentity.objects.filter(record__in=records)
                    .select_related("record", "target__academic_term").order_by("record_id"))
    if len(bindings) != len(records):
        raise NotFound("Integration preview unavailable.")
    seen_ids, seen_targets, snapshot = set(), set(), []
    for binding in bindings:
        external_id = binding.record.external_id
        if (binding.record.source_context != "" or not external_id.isascii()
                or not external_id.isdecimal() or str(int(external_id)) != external_id or int(external_id) <= 0
                or external_id in seen_ids or binding.target_id in seen_targets
                or binding.record.identity_key != external_identity_key("", external_id)
                or binding.target.academic_term.institution_id != institution.pk
                or binding.target.status not in {"planned", "open"}
                or binding.target.academic_term.status not in {"planned", "open"}):
            raise NotFound("Integration preview unavailable.")
        seen_ids.add(external_id)
        seen_targets.add(binding.target_id)
        snapshot.append((external_id, binding.pk, binding.target_id, binding.updated_at,
                         binding.target.updated_at, binding.target.academic_term.updated_at))
    return source.pk, source.updated_at, snapshot


def institution_moodle_preview(*, user, institution_id):
    before = approved_scope(user, institution_id)
    reader = MoodleReader()
    if reader.base_url != "http://127.0.0.1:8096":
        raise MoodleUnavailable("Configured sandbox identity is unavailable.")
    result = reader.scoped_preview([row[0] for row in before[2]], require_sandbox=True)
    if approved_scope(user, institution_id) != before:
        raise NotFound("Integration preview unavailable.")
    if (result["source"]["site_name"] != "EduPulse Fictional Learning Institute"
            or not (result["source"]["release"] or "").startswith("4.5.8")):
        raise MoodleUnavailable("Configured sandbox identity is unavailable.")
    targets = {str(row[0]): row[2] for row in before[2]}
    for course in result["courses"]:
        offering = CourseOffering.objects.select_related("academic_term").get(pk=targets[course["source_id"]])
        course["bound_offering"] = {
            "id": offering.pk, "title": offering.title, "course_code": offering.course_code,
            "section": offering.section, "term_code": offering.academic_term.code,
            "term_name": offering.academic_term.name,
        }
    if approved_scope(user, institution_id) != before:
        raise NotFound("Integration preview unavailable.")
    result["course_scope_status"] = "approved"
    result["academic_import_status"] = "not_enabled"
    result["institution"] = {"id": institution_id, "code": CODE, "name": NAME}
    return result
