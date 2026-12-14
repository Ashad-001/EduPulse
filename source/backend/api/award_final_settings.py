"""Guarded configuration for the dedicated EP-015 presentation database."""
from .award_runtime_settings import *  # noqa: F401,F403

DATABASES = {"default": {
    "ENGINE": "django.db.backends.mysql", "HOST": "edupulse-award-final-db-1", "PORT": 3306,
    "NAME": "edupulse_award_final", "USER": "edupulse_final", "PASSWORD": secret("mysql-award"),
    "OPTIONS": {"charset": "utf8mb4", "isolation_level": "read committed"},
}}
BROWSER_REFRESH_COOKIE_NAME = "edupulse_final_refresh"
CSRF_COOKIE_NAME = "edupulse_final_csrf"
SESSION_COOKIE_NAME = "edupulse_final_session"
CSRF_TRUSTED_ORIGINS = ["http://127.0.0.1:5274"]
AWARD_HISTORY_POLICY_CONFIG_ENABLED = os.environ.get("EDUPULSE_AWARD_HISTORY_POLICY") == "1"
AWARD_LOCAL_PAPER_ENABLED = os.environ.get("EDUPULSE_AWARD_LOCAL_PAPER") == "1"
MIDDLEWARE = ["api.award_final_settings.FinalWriteGuard", *MIDDLEWARE]


def verify_database():
    from django.db import connection

    config = connection.settings_dict
    if (connection.vendor, config["NAME"], config["HOST"], config["PORT"], config["USER"]) != (
        "mysql", "edupulse_award_final", "edupulse-award-final-db-1", 3306, "edupulse_final",
    ):
        raise ImproperlyConfigured("Unexpected final Award database configuration.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT DATABASE(), @@hostname, VERSION(), @@default_storage_engine, CURRENT_USER()")
        if cursor.fetchone() != ("edupulse_award_final", AWARD_MYSQL_HOSTNAME, "8.0.44", "InnoDB", "edupulse_final@%"):
            raise ImproperlyConfigured("Unexpected final Award database identity.")
    if not all((AWARD_SYNC_ENABLED, AWARD_ADMIN_V2_ENABLED, AWARD_PAPER_ENABLED,
                AWARD_MANAGEMENT_ENABLED, AWARD_SCHEDULE_ENABLED, AWARD_HISTORY_POLICY_CONFIG_ENABLED)):
        raise ImproperlyConfigured("The final Award application requires the reviewed feature flags.")


class FinalWriteGuard:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            verify_database()
        return self.get_response(request)
