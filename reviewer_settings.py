"""Independent loopback-only thesis reviewer settings for ephemeral data."""
from datetime import timedelta
import secrets
from api.award_test_settings import *  # Reuse the official isolated fixture configuration.

SECRET_KEY = secrets.token_hex(32)
ALLOWED_HOSTS = ["127.0.0.1"]
DEBUG = False
ROOT_URLCONF = "api.award_runtime_urls"
INSTALLED_APPS = [*INSTALLED_APPS, "rest_framework"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.PBKDF2PasswordHasher"]
SIMPLE_JWT = {
    "SIGNING_KEY": secrets.token_hex(32),
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=5),
    "REFRESH_TOKEN_LIFETIME": timedelta(hours=2),
}
SESSION_COOKIE_NAME = "edupulse_reviewer_session"
BROWSER_REFRESH_COOKIE_NAME = "edupulse_reviewer_refresh"
BROWSER_REFRESH_COOKIE_SECURE = False
CSRF_COOKIE_NAME = "edupulse_reviewer_csrf"
CSRF_COOKIE_SECURE = False
CSRF_COOKIE_HTTPONLY = True
CSRF_TRUSTED_ORIGINS = ["http://127.0.0.1:15274"]

AWARD_CHECKPOINT = "midterm"
AWARD_ADMIN_V2_ENABLED = True
AWARD_SCHEDULE_ENABLED = True
AWARD_SYNC_ENABLED = False
AWARD_PAPER_ENABLED = False
AWARD_LOCAL_PAPER_ENABLED = False
AWARD_MANAGEMENT_ENABLED = False
AWARD_HISTORY_POLICY_CONFIG_ENABLED = False
STUDENT_PUBLICATION_ENABLED = True
INTEGRATED_BROWSER_SESSION_LOCKS = False

