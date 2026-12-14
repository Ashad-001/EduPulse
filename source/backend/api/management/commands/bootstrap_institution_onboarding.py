"""Interactive platform-operator entry point for a new institution."""
import getpass
import sys
import warnings

from django.contrib.auth import authenticate
from django.core.management.base import BaseCommand, CommandError

from api.services.onboarding import bootstrap


class Command(BaseCommand):
    help = "Create one V3 institution and its initial institutional administrator."

    def handle(self, *args, **options):
        if not sys.stdin.isatty():
            raise CommandError("An interactive terminal with masked entry is required.")
        try:
            operator = input("Platform operator username: ").strip()
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                actor = authenticate(username=operator, password=getpass.getpass("Platform operator password: "))
            if actor is None or not actor.is_admin():
                raise CommandError("Platform operator authentication failed.")
            name = input("Institution name: ").strip()
            code = input("Institution code: ").strip().upper()
            username = input("New institutional administrator username: ").strip()
            if not all((name, code, username)) or input(f"Create {code!r} with administrator {username!r}? Type yes: ") != "yes":
                raise CommandError("Bootstrap cancelled.")
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("New administrator password: ")
                repeated = getpass.getpass("Confirm new password: ")
            if len(password) < 12 or password != repeated:
                raise CommandError("Use at least 12 characters and enter the same password twice.")
            institution = bootstrap(actor=actor, name=name, code=code, username=username, password=password)
        except CommandError:
            raise
        except Exception:
            raise CommandError("Bootstrap stopped. Verify account eligibility, institution details and configuration.") from None
        self.stdout.write(self.style.SUCCESS(f"Created institution {institution.code!r}. The administrator can sign in."))
