"""Dispatch due Moodle courses, once per schedule slot."""
from django.core.exceptions import PermissionDenied
from django.core.management.base import BaseCommand
from django.db.models import OuterRef, Subquery

from api.models import ManagedMoodleAutomationPolicy
from api.services import managed_moodle_automation as automation, managed_moodle_publication as publication
from api.services.managed_moodle import ConnectionConflict


class Command(BaseCommand):
    help = "Dispatch one pass of the institutional Moodle automation scheduler."

    def handle(self, **options):
        if not publication.enabled():
            self.stdout.write("Moodle automatic publication is disabled.")
            return
        latest = ManagedMoodleAutomationPolicy.objects.filter(
            connection_id=OuterRef("connection_id"), course_id=OuterRef("course_id")).order_by("-version")
        policies = ManagedMoodleAutomationPolicy.objects.filter(
            pk=Subquery(latest.values("pk")[:1]), mode="automatic").select_related(
            "actor", "connection__institution", "course__record")
        for policy in policies.iterator():
            try:
                run = automation.execute(policy)
                if run:
                    self.stdout.write(f"Moodle policy {policy.pk} run {run.pk}: {run.status}.")
            except (ConnectionConflict, PermissionDenied):
                self.stderr.write(f"Moodle policy {policy.pk} is no longer authorized.")
