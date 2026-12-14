"""Supplemental thesis reviewer launcher, outside the frozen application tree."""
import argparse
from datetime import timedelta
from getpass import getpass
import os
from pathlib import Path
import secrets
import sys
from wsgiref.simple_server import make_server

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "source"
HOST = "127.0.0.1"
API_PORT = 18074
WEB_PORT = 15274
SETTINGS = "reviewer_settings"
os.environ["DJANGO_SETTINGS_MODULE"] = SETTINGS
sys.path.insert(0, str(SOURCE / "backend"))

import django
from django.conf import settings

ACCOUNTS = {
    "administrator": ("award-sem-admin", "award-admin"),
    "teacher": ("award-sem-teacher-1", "award-teacher"),
    "student": ("award-sem-student-21", "award-student"),
}

def configure():
    django.setup()
    from django.db import connection
    if (
        settings.SETTINGS_MODULE != SETTINGS
        or set(settings.DATABASES) != {"default"}
        or connection.vendor != "sqlite"
        or connection.settings_dict["NAME"] != ":memory:"
    ):
        raise RuntimeError("The reviewer launcher accepts only an in-memory SQLite connection.")
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA database_list")
        if [(name, path) for _, name, path in cursor.fetchall() if name != "temp"] != [("main", "")]:
            raise RuntimeError("The reviewer connection is not ephemeral.")

def seed(passwords):
    from api.models import AcademicPublicationGrant, User
    from api.services.award_semester_import import import_semester, load_semester
    from api.test_settings import MemoryOnlyRunner
    from django.utils import timezone
    from django.db import transaction

    MemoryOnlyRunner(verbosity=0).setup_databases()
    with transaction.atomic():
        result = import_semester(load_semester(SOURCE / "award-fixtures" / "semester.json"))
        if len(result.observations) != 660 or result.source.institution.code != "AWARD-EP003":
            raise RuntimeError("Unexpected fixture scope.")
        # Publications already seeded by the importer remain readable. Close transient fixture grants
        # and configure only three newly generated local fixture credentials.
        grants = AcademicPublicationGrant.objects.filter(offering__academic_term__institution=result.source.institution)
        grants.update(
            starts_at=timezone.now() - timedelta(days=2),
            expires_at=timezone.now() - timedelta(days=1),
        )
        for role, (username, _) in ACCOUNTS.items():
            user = User.objects.get(username=username)
            user.set_password(passwords[role])
            user.save(update_fields=["password"])
    return result.source.institution_id

def require_status(response, expected, label):
    if response.status_code != expected:
        raise RuntimeError(f"{label}: expected {expected}, got {response.status_code}")

def check(institution_id, passwords):
    from api.models import BrowserRefreshSession
    from django.test import Client
    root = f"/api/institutions/{institution_id}/"
    for role, (username, endpoint) in ACCOUNTS.items():
        c = Client(enforce_csrf_checks=True, HTTP_HOST=HOST)
        require_status(c.get(root + endpoint + "/"), 401, f"{role} anonymous")
        require_status(c.get("/api/auth/csrf/"), 200, "CSRF bootstrap")
        csrf = c.cookies[settings.CSRF_COOKIE_NAME].value
        response = c.post("/api/auth/login/", {"username":username, "password":passwords[role]},
                          content_type="application/json", HTTP_X_CSRFTOKEN=csrf)
        require_status(response, 200, f"{role} login")
        access = response.json()["access"]
        header = {"HTTP_AUTHORIZATION": "Bearer " + access}
        require_status(c.get("/api/auth/profile/", **header), 200, f"{role} profile")
        require_status(c.get(root + endpoint + "/", **header), 200, f"{role} workspace")
        csrf = c.cookies[settings.CSRF_COOKIE_NAME].value
        require_status(c.post("/api/auth/token/refresh/", "{}", content_type="application/json",
                              HTTP_X_CSRFTOKEN=csrf), 200, f"{role} refresh")
        require_status(c.post("/api/auth/logout/", "{}", content_type="application/json",
                              HTTP_X_CSRFTOKEN=csrf), 204, f"{role} logout")
        if BrowserRefreshSession.objects.filter(user__username=username, revoked_at__isnull=True).exists():
            raise RuntimeError(f"{role} logout left an active refresh session")
        print(f"{role}: anonymous denial, login, profile, workspace, refresh and logout passed")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="Exercise all three roles without starting a listener.")
    options = parser.parse_args()
    configure()
    if options.check:
        passwords = {r: secrets.token_urlsafe(24) for r in ACCOUNTS}
    else:
        passwords = {}
        for role, (username, _) in ACCOUNTS.items():
            p = getpass(f"Choose a new local password for {username}: ")
            if len(p) < 12 or p != getpass(f"Confirm {role} password: "):
                raise SystemExit("Password mismatch or fewer than 12 characters.")
            passwords[role] = p
    institution_id = seed(passwords)
    if options.check:
        check(institution_id, passwords)
        return
    del passwords
    from django.core.wsgi import get_wsgi_application
    with make_server(HOST, API_PORT, get_wsgi_application()) as server:
        print(f"API ready on {HOST}:{API_PORT}. Open the reviewer UI on http://{HOST}:{WEB_PORT}/login")
        print("Ctrl+C terminates this process and discards the temporary database.")
        server.serve_forever()

if __name__ == "__main__":
    main()

