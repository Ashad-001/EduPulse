"""Explicit one-account bootstrap for the isolated Award Final demonstration."""
import getpass
from io import StringIO
import sys
import warnings

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.hashers import check_password
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from api import models as m

USERNAME = "award-final-platform-operator"
INSTITUTION = "AWARD-EP003"
DATABASE = "edupulse_award_final"


def _verify_target():
    if settings.SETTINGS_MODULE != "api.award_final_settings":
        raise CommandError("Use the guarded Award Final settings.")
    from api.award_final_settings import verify_database

    verify_database()


class Command(BaseCommand):
    help = "Provision the single fictional Award Final platform operator after explicit confirmation."

    def add_arguments(self, parser):
        lifecycle = parser.add_mutually_exclusive_group()
        lifecycle.add_argument("--deactivate", action="store_true")
        lifecycle.add_argument("--reactivate", action="store_true")

    def handle(self, *args, **options):
        _verify_target()
        if not sys.stdin.isatty():
            raise CommandError("An interactive terminal is required for hidden password entry.")
        if not m.Institution.objects.filter(pk=1, code=INSTITUTION, status="active").exists():
            raise CommandError("The approved fictional institution is unavailable.")
        if options["reactivate"]:
            self.reactivate()
            return
        if options["deactivate"]:
            self.deactivate()
            return
        if m.User.objects.filter(username=USERNAME).exists():
            raise CommandError("This account already exists. No account will be changed.")
        self.stdout.write(f"Database {DATABASE}; institution {INSTITUTION} (1); new account {USERNAME}.")
        self.stdout.write("This account is an application-wide platform administrator within Award Final.")
        try:
            if input(f"Type PROVISION {INSTITUTION} {DATABASE}: ").strip() != f"PROVISION {INSTITUTION} {DATABASE}":
                raise CommandError("Provisioning cancelled.")
        except (EOFError, KeyboardInterrupt):
            raise CommandError("Provisioning cancelled.") from None

        with transaction.atomic():
            call_command("create_app_admin", username=USERNAME, stdout=StringIO())
            actor = m.User.objects.get(username=USERNAME)
            institution = m.Institution.objects.filter(pk=1, code=INSTITUTION, status="active").first()
            if institution is None or not actor.is_admin():
                raise CommandError("Provisioning failed its final scope check; no account was created.")
            m.AuditEvent.objects.create(institution=institution, actor=actor,
                action="award.platform_operator.provisioned", object_type="user", object_id=str(actor.pk))
        self.stdout.write(self.style.SUCCESS("Award Final platform operator provisioned and audited."))

    def deactivate(self):
        self.stdout.write(f"Database {DATABASE}; institution {INSTITUTION} (1); deactivate {USERNAME}.")
        phrase = f"DEACTIVATE {INSTITUTION} {DATABASE}"
        try:
            if input(f"Type {phrase}: ").strip() != phrase:
                raise CommandError("Deactivation cancelled.")
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("Platform operator password: ")
            actor = authenticate(username=USERNAME, password=password)
            del password
        except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
            raise CommandError("Secure input unavailable or cancelled.") from None
        if actor is None or not actor.is_admin():
            raise CommandError("The approved operator could not authenticate.")
        with transaction.atomic():
            institution = m.Institution.objects.select_for_update().get(pk=1, code=INSTITUTION, status="active")
            current = m.User.objects.select_for_update().get(pk=actor.pk, username=USERNAME)
            if not current.is_admin() or not current.is_active or current.password != actor.password:
                raise CommandError("The operator account changed.")
            if m.BrowserRefreshSession.objects.filter(user=current, revoked_at__isnull=True).exists():
                raise CommandError("Sign out the operator's browser sessions before deactivation.")
            current.is_active = False
            current.save(update_fields=["is_active"])
            m.AuditEvent.objects.create(institution=institution, actor=current,
                action="award.platform_operator.deactivated", object_type="user", object_id=str(current.pk))
        self.stdout.write(self.style.SUCCESS("Award Final operator deactivated. Audit attribution retained."))

    def reactivate(self):
        phrase = f"REACTIVATE {INSTITUTION} {DATABASE}"
        self.stdout.write(f"Database {DATABASE}; institution {INSTITUTION} (1); reactivate {USERNAME}.")
        try:
            if input(f"Type {phrase}: ").strip() != phrase:
                raise CommandError("Reactivation cancelled.")
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("Retained platform operator password: ")
        except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
            raise CommandError("Secure input unavailable or cancelled.") from None
        with transaction.atomic():
            scope = m.Institution.objects.select_for_update().get(pk=1, code=INSTITUTION, status="active")
            current = m.User.objects.select_for_update().filter(username=USERNAME, is_active=False,
                role=m.User.Role.ADMIN, is_staff=True, is_superuser=True).first()
            if current is None or not check_password(password, current.password):
                raise CommandError("The exact inactive operator could not be verified.")
            del password
            last = m.AuditEvent.objects.filter(institution=scope, actor=current, action__in=(
                "award.platform_operator.provisioned", "award.platform_operator.deactivated",
                "award.platform_operator.reactivated")).order_by("-pk").first()
            if (last is None or last.action != "award.platform_operator.deactivated"
                    or m.InstitutionMembership.objects.filter(user=current).exists()
                    or m.BrowserRefreshSession.objects.filter(user=current, revoked_at__isnull=True).exists()):
                raise CommandError("The operator lifecycle state changed.")
            current.is_active = True
            current.save(update_fields=["is_active"])
            m.AuditEvent.objects.create(institution=scope, actor=current,
                action="award.platform_operator.reactivated", object_type="user", object_id=str(current.pk))
        self.stdout.write(self.style.SUCCESS("Award Final operator reactivated and audited."))
