"""Boot or provision only the guarded Award rehearsal runtime."""
import os
import sys

os.environ["DJANGO_SETTINGS_MODULE"] = "api.award_rehearsal_settings"

import django

django.setup()

from api.award_rehearsal_settings import verify_database
from django.core.management import execute_from_command_line

verify_database()
if any(argument.startswith("--settings") for argument in sys.argv):
    raise SystemExit("Settings overrides are disabled for the rehearsal launcher.")
if sys.argv[1:] == ["bootstrap"]:
    from award_rehearsal_operations import bootstrap

    bootstrap()
elif sys.argv[1:2] in (["runserver"], ["migrate"], ["check"], ["showmigrations"], ["shell"]):
    execute_from_command_line(sys.argv)
else:
    raise SystemExit("Unsupported rehearsal operation.")
