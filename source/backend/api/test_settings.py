"""Isolated authorization tests; never imports the inherited settings or .env.

Run from backend: python -B -m django test api.tests_authorization --settings=api.test_settings
"""
from unittest.mock import patch

from django.apps import apps
from django.db import connections
from django.test.runner import DiscoverRunner

from .apps import ApiConfig


class AuthorizationTestConfig(ApiConfig):
    def ready(self):
        # Do not register post_migrate bootstrap account creation / ML training.
        pass


class MemoryOnlyRunner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self.ml_guards = [
            patch("joblib.load", side_effect=AssertionError("Model loading forbidden in authorization tests")),
            patch("api.services.ml.GradePredictor.train", side_effect=AssertionError("Training forbidden in authorization tests")),
        ]
        for guard in self.ml_guards:
            guard.start()

    def setup_databases(self, **kwargs):
        connection = connections["default"]
        if connection.settings_dict["ENGINE"] != "django.db.backends.sqlite3" or connection.settings_dict["NAME"] != ":memory:":
            raise RuntimeError("Authorization tests require SQLite :memory:")
        # Create only ephemeral tables directly: no migration commands or signals.
        with connection.schema_editor() as editor:
            for model in apps.get_models():
                editor.create_model(model)
        return None

    def teardown_databases(self, old_config, **kwargs):
        connections.close_all()

    def teardown_test_environment(self, **kwargs):
        for guard in reversed(self.ml_guards):
            guard.stop()
        super().teardown_test_environment(**kwargs)


import secrets
SECRET_KEY = secrets.token_hex(32)
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "api.test_settings.AuthorizationTestConfig",
]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
AUTH_USER_MODEL = "api.User"
ROOT_URLCONF = "api.urls"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
MIDDLEWARE = []
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
}
TEST_RUNNER = "api.test_settings.MemoryOnlyRunner"
