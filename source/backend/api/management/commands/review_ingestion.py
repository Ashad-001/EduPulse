"""Institution-authorized review and application; no platform-role bypass."""
import getpass
import json
import sys
import warnings
from django.contrib.auth import authenticate, get_user_model
from django.core.management.base import BaseCommand, CommandError
from api.models import Institution
from api.services import ingestion


class Command(BaseCommand):
    help = "Inspect/review/apply one staged metadata item as its institution administrator."
    def add_arguments(self, parser):
        parser.add_argument("--institution-id", required=True, type=int)
        parser.add_argument("--item-id", required=True, type=int)
        parser.add_argument("--action", required=True, choices=["inspect", "approve", "reject", "apply"])

    def handle(self, *args, **options):
        if not sys.stdin.isatty(): raise CommandError("Interactive hidden credential entry is required.")
        try:
            username = input("Institution reviewer username: ").strip()
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("Reviewer password: ")
            User = get_user_model(); actor = authenticate(**{User.USERNAME_FIELD:username, "password":password}); del password
            if actor is None: raise CommandError("Authentication failed.")
            institution = Institution.objects.get(pk=options["institution_id"], status="active")
            values = dict(actor=actor, institution=institution, item_id=options["item_id"])
            preview = ingestion.review_preview(**values)  # Authorize before revealing proposed/current values.
            self.stdout.write(json.dumps(preview, ensure_ascii=True, sort_keys=True))
            if options["action"] == "inspect": return
            self.stdout.write("Approval and application are separate. Only the still-authorized approving reviewer may apply.")
            if input("Confirm action by typing 'yes': ").strip().lower() != "yes":
                self.stdout.write("Cancelled; no review or application committed."); return
            if options["action"] == "apply": ingestion.apply_item(**values)
            else: ingestion.review_item(**values, decision=options["action"], preview_key=preview["preview_key"])
        except CommandError: raise
        except (Exception, KeyboardInterrupt):
            raise CommandError("Review/application denied, conflicted or outcome uncertain. Reconcile current scope, preview and persisted outcome before retrying. Internal details withheld.") from None
        self.stdout.write("Requested review/application committed.")
