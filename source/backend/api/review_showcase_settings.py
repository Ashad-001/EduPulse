"""Opt-in settings for the loopback-only 72C teacher showcase."""
import os
from datetime import timedelta

from django.core.exceptions import ImproperlyConfigured


def required(name):
    value = os.environ.get(name, "")
    if len(value) < 32:
        raise ImproperlyConfigured("Missing private review-showcase configuration.")
    return value


TARGET = ("127.0.0.1", "3392", "edupulse_72c3_test")
if os.environ.get("EDUPULSE_REVIEW_SHOWCASE") != "1" or tuple(
    os.environ.get(f"EDUPULSE_REVIEW_{field}", "") for field in ("HOST", "PORT", "SCHEMA")
) != TARGET:
    raise ImproperlyConfigured("The review showcase requires the exact disposable database.")

SECRET_KEY = required("EDUPULSE_REVIEW_SIGNING_KEY")
JWT_KEY = required("EDUPULSE_REVIEW_JWT_KEY")
DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1"]
DATABASES = {"default": {
    "ENGINE": "django.db.backends.mysql", "HOST": TARGET[0], "PORT": TARGET[1], "NAME": TARGET[2],
    "USER": "edupulse_72c3_http", "PASSWORD": required("EDUPULSE_REVIEW_DB_PASSWORD"),
}}
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "rest_framework", "api"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "api.review_showcase_urls"
AUTH_USER_MODEL = "api.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}
SIMPLE_JWT = {
    "SIGNING_KEY": JWT_KEY, "ACCESS_TOKEN_LIFETIME": timedelta(minutes=5),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
}
BROWSER_REFRESH_COOKIE_NAME = "edupulse_72c3_review_refresh"
CSRF_COOKIE_NAME = "edupulse_72c3_review_csrf"
SESSION_COOKIE_NAME = "edupulse_72c3_review_session"
# The sidecar uses local HTTP exclusively. Do not reuse these settings for deployment.
BROWSER_REFRESH_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_TRUSTED_ORIGINS = ["http://127.0.0.1:5228"]
# The existing restricted principal and actual source packets remain read-only.
TEACHER_WORKFLOW_ENABLED = False
TEACHER_NOTIFICATIONS_ENABLED = False
