"""Local masked operator workflow for the exact Award Final authority operations."""
import getpass
import sys
import warnings
from uuid import UUID

from django.contrib.auth import authenticate
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from api.services import award_final_authority as authority
from .award_final_operator import _verify_target


def _actor(username, label):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass(label + " password: ")
    actor = authenticate(username=username, password=password)
    del password
    if actor is None:
        raise CommandError("Authentication failed. Nothing was committed.")
    return actor


class Command(BaseCommand):
    help = "Configure the approved PAPER015/A batch or, with separate approval, open its four publication scopes."

    def add_arguments(self, parser):
        parser.add_argument("operation", choices=["paper", "publication"])
        parser.add_argument("--request-id", type=UUID, required=True)
        parser.add_argument("--paper-offering-id", type=int)

    def handle(self, *args, **options):
        _verify_target()
        if not sys.stdin.isatty():
            raise CommandError("An interactive terminal is required for hidden password entry.")
        request_id = options["request_id"]
        paper_id = options["paper_offering_id"]
        paper = options["operation"] == "paper"
        if paper == (paper_id is not None) or paper_id is not None and paper_id < 1:
            raise CommandError("Supply the exact paper offering ID for publication only.")
        if paper:
            phrase = "CONFIGURE PAPER015/A AWARD-EP003"
            self.stdout.write(f"Exact paper configuration, institution 1, database edupulse_award_final. Request {request_id}.")
        else:
            phrase = f"OPEN PUBLICATION AWARD-EP003 {paper_id} 20 MINUTES"
            self.stdout.write(f"Opening ordinary offering publication authority for 20 minutes. Request {request_id}.")
            self.stdout.write(f"Membership/offering pairs 2/1, 3/2, 4/3 and 2/{paper_id}.")
        try:
            if input(f"Type {phrase}: ").strip() != phrase:
                raise CommandError("Operation cancelled. Nothing was committed.")
            operator = _actor(authority.OPERATOR, "Platform operator")
            if paper:
                administrator = _actor("award-sem-admin", "Institution administrator")
                teacher = _actor("award-sem-teacher-1", "Leena")
                pin = authority.configure_paper(operator=operator, administrator=administrator,
                                               teacher=teacher, request_id=request_id)
                self.stdout.write(f"Approved paper configuration recorded, roster {pin.pk}.")
            else:
                ids = authority.open_publication_grants(operator=operator, paper_offering_id=paper_id,
                                                        request_id=request_id)
                self.stdout.write(f"Approved publication authority recorded, grants {ids}.")
        except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
            raise CommandError("Secure input unavailable or cancelled. Nothing was committed.") from None
        except (PermissionDenied, ValidationError) as exc:
            raise CommandError(str(exc)) from None
