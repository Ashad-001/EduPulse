"""Explicit demo-only source provisioning; dry-run by default."""
import json

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from api.demo_environment import demo_lock, require_demo_target
from api.management.commands.seed_demo import CODE, NAME
from api.models import CourseOffering, ExternalOfferingIdentity, ExternalSourceRecord, Institution, IntegrationSource
from api.services import integrations
from api.services.moodle_scope import NAMESPACE


class Command(BaseCommand):
    help = "Plan or explicitly apply Moodle source/course bindings in the marked local demo."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--institution-code", required=True)
        parser.add_argument("--binding", action="append", required=True,
                            help="Explicit MoodleID=TermCode/CourseCode/Section approval")
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        try:
            directory, _, _ = require_demo_target(settings)
            if options["institution_code"] != CODE:
                raise CommandError("Only the designated fictional demo institution is permitted.")
            with demo_lock(directory), transaction.atomic():
                institution = Institution.objects.select_for_update().get(code=CODE, name=NAME, status="active")
                operator = get_user_model().objects.get(username="demo.operator", is_active=True)
                if not operator.is_admin() or operator.has_usable_password():
                    raise CommandError("The established demo setup actor is unavailable.")
                source = IntegrationSource.objects.filter(institution=institution, namespace=NAMESPACE).first()
                if source and (source.category != "lms" or source.status != "active"):
                    raise CommandError("Existing source configuration conflicts.")
                pairs, ids, targets = [], set(), set()
                for raw in options["binding"]:
                    external_id, sep, target = raw.partition("=")
                    pieces = target.split("/")
                    if (not sep or not external_id.isascii() or not external_id.isdecimal()
                            or int(external_id) <= 0 or str(int(external_id)) != external_id or len(pieces) != 3):
                        raise CommandError("Use a canonical positive Moodle ID and exact term/course/section.")
                    offering = CourseOffering.objects.get(
                        academic_term__institution=institution, academic_term__code=pieces[0],
                        course_code=pieces[1], section=pieces[2],
                        status__in=["planned", "open"], academic_term__status__in=["planned", "open"])
                    if external_id in ids or offering.pk in targets:
                        raise CommandError("Duplicate or conflicting course approval.")
                    ids.add(external_id)
                    targets.add(offering.pk)
                    pairs.append((external_id, offering))
                existing = list(ExternalSourceRecord.objects.filter(source=source, entity_type="course_offering")) if source else []
                requested = {external_id: offering.pk for external_id, offering in pairs}
                for record in existing:
                    mapping = ExternalOfferingIdentity.objects.filter(record=record).first()
                    if (record.source_context or record.external_id not in requested
                            or mapping is None or mapping.target_id != requested[record.external_id]):
                        raise CommandError("Existing course scope conflicts; no reassignment is permitted.")
                changes = {"institution_code": CODE, "institution_name": NAME, "namespace": NAMESPACE,
                           "source_action": "preserve" if source else "register",
                           "bindings": [{"moodle_course_id": key, "edupulse_offering_id": value.pk}
                                        for key, value in pairs], "apply": options["apply"]}
                self.stdout.write(json.dumps(changes, indent=2))
                if not options["apply"]:
                    self.stdout.write("Dry-run only. No records changed.")
                    return
                if source is None:
                    source = integrations.register_source(actor=operator, institution=institution,
                        namespace=NAMESPACE, display_name="Fictional local Moodle sandbox", category="lms")
                existing_ids = {record.external_id for record in existing}
                for external_id, offering in pairs:
                    if external_id not in existing_ids:
                        record = integrations.register_external_record(
                            actor=operator, institution=institution, source=source,
                            entity_type="course_offering", external_id=external_id, source_context="")
                        integrations.map_external_record(actor=operator, institution=institution,
                                                         record=record, target=offering)
                self.stdout.write(f"Source configured. Set server MOODLE_PREVIEW_SOURCE_ID={source.pk}.")
        except CommandError:
            raise
        except Exception:
            raise CommandError("Demo source setup refused; no changes committed.") from None
