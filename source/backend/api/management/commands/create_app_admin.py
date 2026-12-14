"""Deliberate application-admin provisioning with hidden credential entry."""
import getpass
import sys
import warnings

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction


class Command(BaseCommand):
    help = "Create a new application administrator interactively; never promotes existing users."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--email", default="")

    def handle(self, *args, **options):
        if not sys.stdin.isatty():
            raise CommandError("An interactive terminal is required for hidden password entry.")
        User = get_user_model()
        candidate = User(username=options["username"], email=options["email"], role=User.Role.ADMIN)
        try:
            candidate.full_clean(exclude=["password"])
            with warnings.catch_warnings():
                # Refuse getpass's echoing fallback when hidden entry is unavailable.
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("Password: ")
                confirmation = getpass.getpass("Password (again): ")
            if not password.strip() or password != confirmation:
                raise CommandError("Passwords must be nonempty and match; no account was created.")
            validate_password(password, candidate)
            with transaction.atomic():
                User.objects.create_superuser(
                    username=candidate.username, email=candidate.email,
                    password=password, role=User.Role.ADMIN,
                )
        except ValidationError:
            raise CommandError("Account details or password failed validation; no account was created.") from None
        except IntegrityError:
            raise CommandError("Account could not be created; no existing account was changed.") from None
        except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
            raise CommandError("Secure password entry unavailable or cancelled; no account was created.") from None
        self.stdout.write(self.style.SUCCESS("Application administrator created."))
