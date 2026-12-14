"""Platform credential operations only; never academic approval."""
import getpass
import sys
import warnings
from django.contrib.auth import authenticate, get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils.dateparse import parse_datetime
from api.models import Institution, IntegrationSource, ServicePrincipal
from api.services import ingestion


class Command(BaseCommand):
    help = "Provision, rotate or revoke a source/resource-scoped service credential interactively."
    def add_arguments(self, parser):
        parser.add_argument("operation", choices=["provision", "rotate", "revoke"])
        parser.add_argument("--institution-id", type=int, required=True)
        parser.add_argument("--source-id", type=int)
        parser.add_argument("--resource", choices=["academic_terms", "course_offerings"])
        parser.add_argument("--principal-id", type=int)
        parser.add_argument("--expires-at")

    def handle(self, *args, **options):
        operation = options["operation"]
        if not sys.stdin.isatty() or (operation in ("provision", "rotate") and not sys.stdout.isatty()):
            raise CommandError("An interactive terminal is required; credentials cannot be piped or logged.")
        try:
            username = input("Platform administrator username: ").strip()
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("Platform administrator password: ")
            User = get_user_model(); actor = authenticate(**{User.USERNAME_FIELD:username, "password":password}); del password
            if actor is None or not actor.is_admin(): raise CommandError("A genuine platform administrator is required.")
            institution = Institution.objects.get(pk=options["institution_id"], status="active")
            if operation == "provision":
                if not options["source_id"] or not options["resource"] or options["principal_id"]: raise CommandError("Provision requires source-id and resource only.")
                source = IntegrationSource.objects.get(pk=options["source_id"], institution=institution)
                expires_at = parse_datetime(options["expires_at"]) if options["expires_at"] else None
                if options["expires_at"] and expires_at is None: raise CommandError("Invalid expiry.")
                values = dict(source=source, resource=options["resource"], expires_at=expires_at)
            else:
                if not options["principal_id"] or options["source_id"] or options["resource"] or options["expires_at"]: raise CommandError("Rotate/revoke requires principal-id only.")
                values = dict(principal=ServicePrincipal.objects.get(pk=options["principal_id"], source__institution=institution))
            self.stdout.write(f"Operation: {operation}; institution ID: {institution.pk}; source ID: {source.pk if operation == 'provision' else values['principal'].source_id}; principal ID: {options['principal_id']}; resource: {options['resource'] if operation == 'provision' else values['principal'].resource}")
            if input("Confirm by typing 'yes': ").strip().lower() != "yes":
                self.stdout.write("Cancelled; no credential changed."); return
            result = getattr(ingestion, operation + "_principal")(actor=actor, institution=institution, **values)
            if operation != "revoke":
                principal, token = result
                self.stdout.write(f"Principal ID: {principal.pk}. Store this credential securely; it is shown once:")
                self.stdout.write(token); del token
            else: self.stdout.write("Principal revoked.")
        except CommandError: raise
        except (Exception, KeyboardInterrupt):
            raise CommandError("Credential operation failed or was cancelled; details withheld. Reconcile principal state before retrying an uncertain operation.") from None
