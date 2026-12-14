"""Authenticated, deliberate operator action. Never invoked at startup."""
import getpass
import sys
import warnings

from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from api.models import AcademicResourceOwnership, Institution
from api.services.ownership import configure_ownership


class Command(BaseCommand):
    help = "Explicitly configure one institution's academic resource ownership."

    def add_arguments(self, parser):
        parser.add_argument("--institution-id", required=True, type=int)
        parser.add_argument("--resource", required=True, choices=AcademicResourceOwnership.Resource.values)
        parser.add_argument("--ownership", required=True, choices=AcademicResourceOwnership.Ownership.values)

    def handle(self, *args, **options):
        if not sys.stdin.isatty():
            raise CommandError("An interactive terminal is required for hidden password entry.")
        try:
            username = input("Platform administrator username: ").strip()
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("Platform administrator password: ")
            User = get_user_model()
            actor = authenticate(**{User.USERNAME_FIELD: username, "password": password})
            del password
            if actor is None or not actor.is_admin():
                raise CommandError("Authentication failed or operator is not a platform administrator; ownership was not changed.")
            institution = Institution.objects.filter(pk=options["institution_id"], status=Institution.Status.ACTIVE).first()
            if institution is None:
                raise CommandError("Select an existing active institution; ownership was not changed.")
            resource, ownership = options["resource"], options["ownership"]
            self.stdout.write(f"Institution: {institution.code!r} ({institution.pk})\nResource: {resource!r}\nRequested ownership: {ownership!r}")
            self.stdout.write("Local selects ownership only; assessment definitions additionally require explicit scoped academic capabilities. Assessment attempts/results remain non-operational under every ownership state. No capability, ingestion, publication or synchronization is granted. Existing records stay unchanged.")
            if input("Confirm ownership configuration by typing 'yes': ").strip().lower() != "yes":
                self.stdout.write("Ownership configuration cancelled.")
                return
            configure_ownership(actor=actor, institution=institution, resource=resource, ownership=ownership)
        except CommandError:
            raise
        except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
            raise CommandError("Secure input unavailable or cancelled; ownership was not changed.") from None
        except (PermissionDenied, ValidationError):
            raise CommandError("Ownership configuration failed authorization or validation; no change was committed.") from None
        except Exception:
            raise CommandError("Ownership configuration failed; no change was committed. Internal details are withheld.") from None
        self.stdout.write(self.style.SUCCESS("Academic resource ownership configured."))
