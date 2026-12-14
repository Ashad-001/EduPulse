"""Run a Django command only after independently connecting to the exact award DB."""

import os
import sys

os.environ["DJANGO_SETTINGS_MODULE"] = "api.award_runtime_settings"

import django

django.setup()

from api.award_runtime_settings import verify_database
from django.core.management import execute_from_command_line

verify_database()
if "--settings" in " ".join(sys.argv) or sys.argv[1:2] in (["test"], ["flush"]):
    raise SystemExit("Unsupported award runtime command.")
execute_from_command_line(sys.argv)
