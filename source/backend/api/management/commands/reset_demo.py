"""Explicitly delete the dedicated demo database and its signing key."""
import sys

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.management.base import BaseCommand, CommandError
from django.db import connections

from ...demo_environment import demo_lock, require_demo_target


class Command(BaseCommand):
    help = "Reset only the isolated SQLite demo. Requires typing RESET EDUPULSE DEMO."
    requires_system_checks = []

    def handle(self, *args, **options):
        try:
            directory, database, key = require_demo_target(settings)
            if not sys.stdin.isatty():
                raise CommandError("Reset requires an interactive terminal.")
            with demo_lock(directory):
                require_demo_target(settings)
                if input("Delete the demo database and signing key? Type RESET EDUPULSE DEMO: ") != "RESET EDUPULSE DEMO":
                    raise CommandError("Reset cancelled.")
                connections.close_all()
                if any(database.with_name(database.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
                    raise CommandError("SQLite recovery files exist. Close all demo database users and retry after recovery.")
                key.unlink()
                database.unlink()
        except ImproperlyConfigured as error:
            raise CommandError(str(error)) from None
        except (OSError, EOFError, KeyboardInterrupt):
            raise CommandError("Demo reset could not finish. Verify the demo files and stop other demo operations.") from None
        self.stdout.write("Demo reset complete. Prepare storage, migrate and seed again.")
