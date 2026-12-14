"""Gate all operator commands to the single isolated final Award database."""
import os
import sys

os.environ["DJANGO_SETTINGS_MODULE"] = "api.award_final_settings"

import django

django.setup()

from api.award_final_settings import verify_database
from django.core.management import execute_from_command_line

verify_database()
if any(arg.startswith("--settings") for arg in sys.argv[1:]) or sys.argv[1:2] in (["test"], ["flush"]):
    raise SystemExit("Unsupported final Award runtime command.")
execute_from_command_line(sys.argv)
