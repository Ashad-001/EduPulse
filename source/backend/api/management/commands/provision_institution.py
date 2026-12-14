"""Deliberate, authenticated institution setup; never a startup operation."""
import getpass
import sys
import warnings

from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from api.services.institutions import provision_institution


class Command(BaseCommand):
    help = "Interactively provision an institution and appoint an existing active user as its initial administrator."

    def handle(self, *args, **options):
        if not sys.stdin.isatty():
            raise CommandError("An interactive terminal is required for hidden password entry.")
        try:
            name = input("Institution name: ").strip()
            code = input("Institution code: ").strip().upper()
            target_username = input("Existing initial institution administrator username: ").strip()
            operator_username = input("Platform administrator username: ").strip()
            if not all((name, code, target_username, operator_username)):
                raise CommandError("All requested details are required; no institution was created.")
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("Platform administrator password: ")
            User = get_user_model()
            actor = authenticate(**{User.USERNAME_FIELD: operator_username, "password": password})
            del password
            if actor is None or not actor.is_active or not actor.is_admin():
                raise CommandError("Authentication failed or operator is not a platform administrator; no institution was created.")
            try:
                target = User.objects.get(**{User.USERNAME_FIELD: target_username, "is_active": True})
            except User.DoesNotExist:
                raise CommandError("The initial administrator must be an existing active user; no account or institution was created.") from None

            # repr escapes terminal control characters; no credentials are shown.
            self.stdout.write(f"Institution name: {name!r}\nInstitution code: {code!r}\nInitial institution administrator: {target.get_username()!r}")
            self.stdout.write("This grants an institutional membership only; global account privileges stay unchanged.")
            if input("Confirm provisioning by typing 'yes': ").strip().lower() != "yes":
                self.stdout.write("Provisioning cancelled; no institution was created.")
                return
            try:
                institution = provision_institution(actor=actor, name=name, code=code, first_administrator=target)
            except PermissionDenied:
                raise CommandError("Platform administrator authorization is no longer valid; provisioning was rolled back.") from None
            except ValidationError as error:
                if hasattr(error, "message_dict") and "code" in error.message_dict:
                    message = "Institution code is invalid or already exists; provisioning was rolled back."
                else:
                    message = "Institution details or the initial administrator failed validation; provisioning was rolled back."
                raise CommandError(message) from None
            except Exception:
                # The service owns the atomic transaction. Never echo SQL,
                # connection details or arbitrary backend exception contents.
                raise CommandError("Provisioning failed and was rolled back; database and service details are withheld.") from None
        except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
            raise CommandError("Secure input unavailable or cancelled; no institution was created.") from None
        except DatabaseError:
            raise CommandError("Authentication or user lookup failed; database details are withheld and no institution was created.") from None
        self.stdout.write(self.style.SUCCESS(f"Institution {institution.code!r} provisioned with its initial administrator membership."))
