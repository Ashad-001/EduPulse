"""Deliberate operator import for an explicitly reviewed fictional schedule payload."""
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.management.base import BaseCommand, CommandError

from api.award_semester import digest
from api.services.award_schedule_import import import_schedule, load_schedule


class Command(BaseCommand):
    help = "Import a reviewed versioned Award schedule through the canonical source adapter."

    def add_arguments(self, parser):
        parser.add_argument("--semester", type=int, required=True)
        parser.add_argument("--fixture", required=True)
        parser.add_argument("--sha256", required=True)

    def handle(self, *, semester, fixture, sha256, **options):
        try:
            payload = load_schedule(fixture)
            if digest(payload) != sha256:
                raise CommandError("Schedule payload differs from the reviewed digest.")
            receipt = import_schedule(semester, payload)
        except (ObjectDoesNotExist, OSError, ValueError, ValidationError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Schedule receipt {receipt.pk}, version {receipt.version}, SHA-256 {receipt.digest}")