"""Guarded runtime for the persistent EP-010B rehearsal only."""
from django.core.exceptions import ImproperlyConfigured

from .award_runtime_settings import *  # noqa: F401,F403

# Django reads the database configuration only after this module has loaded.
# This profile always replaces the entire settings dictionary.
DATABASES = {"default": {
    "ENGINE": "django.db.backends.mysql",
    "HOST": "edupulse-award-rehearsal-db-1",
    "PORT": 3306,
    "NAME": "edupulse_award_rehearsal",
    "USER": "edupulse_rehearsal",
    "PASSWORD": secret("mysql-award"),
    "OPTIONS": {"charset": "utf8mb4", "isolation_level": "read committed"},
}}
BROWSER_REFRESH_COOKIE_NAME = "edupulse_rehearsal_refresh"
CSRF_COOKIE_NAME = "edupulse_rehearsal_csrf"
SESSION_COOKIE_NAME = "edupulse_rehearsal_session"
CSRF_TRUSTED_ORIGINS = ["http://127.0.0.1:5264"]
MIDDLEWARE = ["api.award_rehearsal_settings.RehearsalWriteGuard", *MIDDLEWARE]


def verify_database():
    from django.db import connection

    config = connection.settings_dict
    if (connection.vendor, config["NAME"], config["HOST"], config["PORT"], config["USER"]) != (
        "mysql", "edupulse_award_rehearsal", "edupulse-award-rehearsal-db-1", 3306, "edupulse_rehearsal",
    ):
        raise ImproperlyConfigured("Unexpected Award rehearsal database configuration.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT DATABASE(), @@hostname, VERSION(), @@default_storage_engine, CURRENT_USER()")
        identity = cursor.fetchone()
    if identity != ("edupulse_award_rehearsal", AWARD_MYSQL_HOSTNAME, "8.0.44", "InnoDB",
                    "edupulse_rehearsal@%"):
        raise ImproperlyConfigured("Unexpected Award rehearsal database identity.")
    if not AWARD_SYNC_ENABLED:
        raise ImproperlyConfigured("The rehearsal must explicitly enable Award synchronization.")


class RehearsalWriteGuard:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            verify_database()
        return self.get_response(request)

AWARD_SCHEDULE_ENABLED = os.environ.get("EDUPULSE_AWARD_SCHEDULE") == "1"
