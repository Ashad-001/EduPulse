"""Read local Moodle observations without touching the academic database."""
import json

from django.core.management.base import BaseCommand, CommandError

from api.services.moodle import MoodleReader, MoodleUnavailable


class Command(BaseCommand):
    help = "Preview the optional local Moodle sandbox; no academic database reads or writes."
    requires_system_checks = []
    requires_migrations_checks = False

    def handle(self, *args, **options):
        try:
            preview = MoodleReader().preview()
        except MoodleUnavailable as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write("Moodle read-only preview. Source IDs below are Moodle IDs.")
        self.stdout.write("No EduPulse source or identity mapping selected. No identity matches inferred.")
        self.stdout.write("Courses could map only through existing ExternalOfferingIdentity records.")
        self.stdout.write("Users could map only through existing ExternalMembershipIdentity records.")
        self.stdout.write("Enrollment relationships require their own authorized reconciliation.")
        self.stdout.write(json.dumps(preview, ensure_ascii=True, indent=2))
