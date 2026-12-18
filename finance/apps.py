from django.apps import AppConfig


class FinanceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "finance"
    verbose_name = "Financeiro e agenda"

    def ready(self):
        from . import schema  # noqa: F401  (registra a autenticação no Swagger)
