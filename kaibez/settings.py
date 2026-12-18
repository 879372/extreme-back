import os
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-change-in-production")
DEBUG = os.environ.get("DJANGO_DEBUG", "False").lower() == "true"
ALLOWED_HOSTS = [host.strip() for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,.up.railway.app,healthcheck.railway.app").split(",") if host.strip()]

INSTALLED_APPS = ["django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles", "corsheaders", "rest_framework", "rest_framework.authtoken", "drf_spectacular", "clients", "finance"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "whitenoise.middleware.WhiteNoiseMiddleware", "corsheaders.middleware.CorsMiddleware", "django.contrib.sessions.middleware.SessionMiddleware", "django.middleware.common.CommonMiddleware", "django.middleware.csrf.CsrfViewMiddleware", "django.contrib.auth.middleware.AuthenticationMiddleware", "django.contrib.messages.middleware.MessageMiddleware", "django.middleware.clickjacking.XFrameOptionsMiddleware"]
ROOT_URLCONF = "kaibez.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [], "APP_DIRS": True, "OPTIONS": {"context_processors": ["django.template.context_processors.request", "django.contrib.auth.context_processors.auth", "django.contrib.messages.context_processors.messages"]}}]
WSGI_APPLICATION = "kaibez.wsgi.application"

DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=600,
        conn_health_checks=True,
        # Desligue só quando o banco estiver na mesma rede privada da API.
        ssl_require=not DEBUG and bool(os.environ.get("DATABASE_URL")) and os.environ.get("DATABASE_SSL", "True").lower() == "true",
    )
}

AUTH_PASSWORD_VALIDATORS = []
LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Fortaleza"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {"staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

CORS_ALLOWED_ORIGINS = [origin.strip() for origin in os.environ.get("FRONTEND_URLS", "http://localhost:3000,http://localhost:5173").split(",") if origin.strip()]
CSRF_TRUSTED_ORIGINS = [origin for origin in CORS_ALLOWED_ORIGINS if origin.startswith("https://")]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 3600 if not DEBUG else 0
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["finance.auth.ApiKeyAuthentication", "rest_framework.authentication.TokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["finance.auth.PanelOrSafeApiKey"],
    "DEFAULT_THROTTLE_RATES": {"messages": "20/min"},
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

API_URL = os.environ.get("API_URL", "https://kaibez.srv7117599.stayx.cloud")
SPECTACULAR_SETTINGS = {
    "TITLE": "API da Kaibez",
    "VERSION": "1.0.0",
    "DESCRIPTION": (
        "Financeiro, agenda, clientes, cobranças e WhatsApp do José Kaio.\n\n"
        "**Como usar**\n"
        "- Envie o token em todas as chamadas: `Authorization: Bearer kbz_...`.\n"
        "- Datas em AAAA-MM-DD, valores em reais com ponto decimal (`149.90`), fuso de Fortaleza (UTC-3).\n"
        "- Ao cadastrar lançamentos e compromissos, envie um `external_id` único. Se a chamada for repetida, nada é duplicado.\n"
        "- O token consulta, cadastra e edita. Exclusões são feitas só no painel.\n\n"
        "**Onde cadastrar cada coisa**\n"
        "- Gasto já feito: `POST /api/entries/` com `kind=despesa` e `status=pago`.\n"
        "- Conta a pagar: `POST /api/entries/` com `kind=despesa` e `status=pendente`.\n"
        "- Dinheiro que entrou: `POST /api/entries/` com `kind=receita` e `status=pago`.\n"
        "- Mensalidade de cliente: `/api/charges/`. Ela já conta como receita, não repita em `/api/entries/`.\n"
        "- Reunião ou compromisso: `POST /api/appointments/`.\n"
        "- Mensagem de WhatsApp: `POST /api/messages/`. Para saber o que lembrar, consulte `GET /api/reminders/`."
    ),
    "SERVERS": [{"url": API_URL, "description": "Produção"}],
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
    "AUTHENTICATION_WHITELIST": ["finance.auth.ApiKeyAuthentication"],
    "COMPONENT_SPLIT_REQUEST": True,
    "PREPROCESSING_HOOKS": ["finance.schema.only_integration_endpoints"],
    "ENUM_NAME_OVERRIDES": {
        "ClientStatusEnum": "clients.models.Client.Status",
        "ChargeStatusEnum": "clients.models.Charge.Status",
        "MessageStatusEnum": "finance.models.Message.Status",
        "EntryStatusEnum": "finance.models.Entry.Status",
    },
}
