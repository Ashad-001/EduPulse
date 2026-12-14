"""Run the isolated showcase API on its fixed loopback port."""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from ...demo_environment import DEMO_PORT, demo_lock, require_demo_target


class Command(BaseCommand):
    help = "Serve the demo API on 127.0.0.1:8014 until stopped."
    requires_system_checks = []

    def handle(self, *args, **options):
        try:
            directory, _, _ = require_demo_target(settings)
            with demo_lock(directory):
                require_demo_target(settings)
                call_command("runserver", f"127.0.0.1:{DEMO_PORT}", use_reloader=False)
        except ImproperlyConfigured as error:
            raise CommandError(str(error)) from None
