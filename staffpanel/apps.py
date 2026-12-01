from django.apps import AppConfig


class StaffpanelConfig(AppConfig):
    """Staff-facing monitoring, kept apart from the public marketplace apps."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "staffpanel"
