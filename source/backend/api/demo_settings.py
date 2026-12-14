"""Local demo settings. No runtime settings or environment file imports."""
from datetime import timedelta

from django.core.exceptions import ImproperlyConfigured

from .demo_environment import demo_paths, verify_database

DEMO_DIRECTORY, DEMO_DATABASE, key = demo_paths()
verify_database(DEMO_DATABASE)
if not key.is_file():
    raise ImproperlyConfigured("Prepare the local demo signing key first.")
SECRET_KEY = key.read_text(encoding="ascii")
if len(SECRET_KEY) < 48:
    raise ImproperlyConfigured("The local demo signing key is invalid.")

DEBUG = False
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": DEMO_DATABASE}}
INSTALLED_APPS = [
    "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions",
    "rest_framework", "django_filters", "api",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "api.demo_urls"
AUTH_USER_MODEL = "api.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
MEDIA_ROOT = DEMO_DIRECTORY / "media"
MEDIA_URL = "/media/"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}
SIMPLE_JWT = {"ACCESS_TOKEN_LIFETIME": timedelta(minutes=5), "REFRESH_TOKEN_LIFETIME": timedelta(days=7)}
BROWSER_REFRESH_COOKIE_SECURE = True
BROWSER_REFRESH_COOKIE_NAME = "edupulse_demo_refresh"
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_NAME = "edupulse_demo_csrf"
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_NAME = "edupulse_demo_session"
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_TRUSTED_ORIGINS = []
CORS_ALLOWED_ORIGINS = []
CORS_ALLOW_ALL_ORIGINS = False
