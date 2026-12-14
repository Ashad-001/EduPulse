from django.apps import AppConfig


class ApiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "api"
    verbose_name = "Student Grade Predictor API"

    def ready(self) -> None:
        from . import signals  # noqa: F401
