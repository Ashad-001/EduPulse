"""Opt-in runtime for the separate fictional student showcase."""
import os
from datetime import timedelta

from django.core.exceptions import ImproperlyConfigured

TARGET = ("127.0.0.1", "3392", "edupulse_73_student_demo")
MIGRATOR = "edupulse_73_student_migrate"
RUNTIME = "edupulse_73_student_http"
BACKEND_PORT = 8033
FRONTEND_PORT = 5233


def secret(name):
    value = os.environ.get(f"EDUPULSE_STUDENT_DEMO_{name}", "")
    if len(value) < 32:
        raise ImproperlyConfigured("Missing private student showcase configuration.")
    return value


if os.environ.get("EDUPULSE_STUDENT_DEMO") != "1" or tuple(
    os.environ.get(f"EDUPULSE_STUDENT_DEMO_{name}") for name in ("HOST", "PORT", "SCHEMA")
) != TARGET:
    raise ImproperlyConfigured("The student showcase requires its exact disposable database.")

principal = os.environ.get("EDUPULSE_STUDENT_DEMO_PRINCIPAL")
if principal not in (MIGRATOR, RUNTIME):
    raise ImproperlyConfigured("Unexpected student showcase database principal.")

STUDENT_SHOWCASE = True
STUDENT_PUBLICATION_ENABLED = os.environ.get("EDUPULSE_STUDENT_PUBLICATION_ENABLED") == "1"
SECRET_KEY = secret("SIGNING_KEY")
DEBUG = False
ALLOWED_HOSTS = [TARGET[0]]
DATABASES = {"default": {
    "ENGINE": "django.db.backends.mysql", "HOST": TARGET[0], "PORT": TARGET[1],
    "NAME": TARGET[2], "USER": principal, "PASSWORD": secret("DB_PASSWORD"),
    "OPTIONS": {"charset": "utf8mb4"},
}}
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "rest_framework", "api"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "api.student_demo_urls"
AUTH_USER_MODEL = "api.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}
SIMPLE_JWT = {
    "SIGNING_KEY": secret("JWT_KEY"), "ACCESS_TOKEN_LIFETIME": timedelta(minutes=5),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
}
BROWSER_REFRESH_COOKIE_NAME = "edupulse_73_student_refresh"
CSRF_COOKIE_NAME = "edupulse_73_student_csrf"
SESSION_COOKIE_NAME = "edupulse_73_student_session"
BROWSER_REFRESH_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_TRUSTED_ORIGINS = [f"http://127.0.0.1:{FRONTEND_PORT}"]
