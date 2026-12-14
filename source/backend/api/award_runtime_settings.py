"""Isolated loopback award runtime. No inherited application database."""

import os
import re
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


def secret(name):
    value = (Path("/run/award-private") / name).read_text(encoding="ascii")
    if not re.fullmatch("[0-9a-f]{64}", value):
        raise ImproperlyConfigured("Invalid award runtime secret.")
    return value


AWARD_MYSQL_HOSTNAME = os.environ.get("AWARD_MYSQL_HOSTNAME", "")
if not re.fullmatch("[0-9a-f]{12}", AWARD_MYSQL_HOSTNAME):
    raise ImproperlyConfigured("Pin the verified award database container hostname.")

SECRET_KEY = secret("django-signing")
DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1"]
AUTH_USER_MODEL = "api.User"
INSTALLED_APPS = [
    "django.contrib.auth", "django.contrib.contenttypes", "rest_framework",
    "api.test_settings.AuthorizationTestConfig",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware", "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware", "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "api.award_runtime_urls"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
DATABASES = {"default": {
    "ENGINE": "django.db.backends.mysql", "HOST": "edupulse-award-sim-db-1", "PORT": 3306,
    "NAME": "edupulse_award_sim", "USER": "edupulse_award", "PASSWORD": secret("mysql-award"),
    "OPTIONS": {"charset": "utf8mb4", "isolation_level": "read committed"},
}}
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}
SIMPLE_JWT = {
    "SIGNING_KEY": secret("jwt-signing"), "ACCESS_TOKEN_LIFETIME": timedelta(minutes=5),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
}
BROWSER_REFRESH_COOKIE_NAME = "edupulse_award_refresh"
CSRF_COOKIE_NAME = "edupulse_award_csrf"
SESSION_COOKIE_NAME = "edupulse_award_session"
BROWSER_REFRESH_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
CSRF_COOKIE_HTTPONLY = True
CSRF_TRUSTED_ORIGINS = ["http://127.0.0.1:5254"]
INTEGRATED_BROWSER_SESSION_LOCKS = True


def verify_database():
    from django.db import connection
    if (connection.vendor != "mysql" or connection.settings_dict["NAME"] != "edupulse_award_sim"
            or connection.settings_dict["HOST"] != "edupulse-award-sim-db-1"
            or connection.settings_dict["USER"] != "edupulse_award"):
        raise ImproperlyConfigured("Unexpected award database configuration.")
    with connection.cursor() as cursor:
        cursor.execute("SELECT DATABASE(), @@hostname, VERSION(), @@default_storage_engine, CURRENT_USER()")
        schema, host, version, engine, account = cursor.fetchone()
    if (schema != "edupulse_award_sim" or host != AWARD_MYSQL_HOSTNAME or version != "8.0.44"
            or engine != "InnoDB" or account != "edupulse_award@%"):
        raise ImproperlyConfigured("Unexpected award database identity.")

STUDENT_PUBLICATION_ENABLED = True
AWARD_CHECKPOINT = "midterm"
AWARD_SYNC_ENABLED = os.environ.get("EDUPULSE_AWARD_SYNC") == "1"

AWARD_OLLAMA_HOST = "host.docker.internal"
AWARD_NARRATIVE_MODEL = os.environ.get("AWARD_NARRATIVE_MODEL", "qwen3:4b")
AWARD_NARRATIVE_MODEL_REVISION = os.environ.get(
    "AWARD_NARRATIVE_MODEL_REVISION",
    "359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7" if AWARD_NARRATIVE_MODEL == "qwen3:4b" else "",
)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"award_narrative": {"class": "logging.StreamHandler"}},
    "loggers": {"api.services.award_narrative": {
        "handlers": ["award_narrative"], "level": "INFO", "propagate": False,
    }},
}

AWARD_ADMIN_V2_ENABLED = os.environ.get('EDUPULSE_AWARD_ADMIN_V2') == '1'
INSTITUTION_ONBOARDING_ENABLED = os.environ.get("EDUPULSE_INSTITUTION_ONBOARDING") == "1"
V3_TEACHER_ENABLED = os.environ.get("EDUPULSE_V3_TEACHER") == "1"
V3_STUDENT_ENABLED = os.environ.get("EDUPULSE_V3_STUDENT") == "1"
V3_ASSISTANT_ENABLED = os.environ.get("EDUPULSE_V3_ASSISTANT") == "1"
TEACHER_WORKFLOW_ENABLED = V3_TEACHER_ENABLED and os.environ.get("EDUPULSE_V3_TEACHER_SUPPORT") == "1"
V3_TEACHER_LOCAL_AI = V3_TEACHER_ENABLED and os.environ.get("EDUPULSE_V3_TEACHER_LOCAL_AI") == "1"
AWARD_PAPER_ENABLED = os.environ.get("EDUPULSE_AWARD_PAPER") == "1"
AWARD_MANAGEMENT_ENABLED = os.environ.get("EDUPULSE_AWARD_MANAGEMENT") == "1"

AWARD_SCHEDULE_ENABLED = os.environ.get("EDUPULSE_AWARD_SCHEDULE") == "1"
# Managed integration is opt-in. Operator-managed origins and the encryption
# key are separate from Moodle credentials and the existing Award signer.
MOODLE_MANAGED_ENABLED = os.environ.get("EDUPULSE_MANAGED_MOODLE") == "1"
MOODLE_MANAGED_IMPORT_ENABLED = os.environ.get("EDUPULSE_MANAGED_MOODLE_IMPORT") == "1"
MOODLE_MANAGED_EVIDENCE_ENABLED = os.environ.get("EDUPULSE_MANAGED_MOODLE_EVIDENCE") == "1"
MOODLE_MANAGED_APPROVED_URLS = tuple(
    item.strip() for item in os.environ.get("EDUPULSE_MOODLE_APPROVED_URLS", "").split(",") if item.strip()
)
MOODLE_MANAGED_ENCRYPTION_KEY = (
    Path(os.environ["EDUPULSE_MOODLE_ENCRYPTION_KEY_FILE"]).read_text(encoding="ascii").strip()
    if MOODLE_MANAGED_ENABLED else ""
)
