"""Base Django settings for GiftManager project.

This module contains settings common to all environments.
Environment-specific settings should override these in their respective modules.

For more information on this file, see
https://docs.djangoproject.com/en/5.1/topics/settings/

For the full list of settings and their values, see
https://docs.djangoproject.com/en/5.1/ref/settings/
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.utils.translation import gettext_lazy
from dotenv import load_dotenv

from gift_manager.message_levels import parse_message_level

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent.parent

load_dotenv()


def get_env_variable(var_name: str, default: str | None = None, *, required: bool = False) -> str:
    """Get an environment variable or raise an exception if required and not set.

    Args:
        var_name: The name of the environment variable.
        default: Default value if not set (ignored if required=True).
        required: If True, raises ImproperlyConfigured when variable is not set.

    Returns:
        The value of the environment variable.

    Raises:
        ImproperlyConfigured: If required=True and variable is not set.
    """
    value = os.environ.get(var_name, default)
    if required and (value is None or not str(value).strip()):
        msg = f"The {var_name} environment variable is required but not set."
        raise ImproperlyConfigured(msg)
    return value


def get_bool_env(var_name: str, *, default: bool = False) -> bool:
    """Get a boolean environment variable.

    Args:
        var_name: The name of the environment variable.
        default: Default value if not set.

    Returns:
        True if the value is 'true', '1', or 'yes' (case-insensitive).
    """
    value = os.environ.get(var_name, str(default)).lower()
    return value in ("true", "1", "yes")


# Application definition
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    "gift_manager",
    "modeltranslation",
    "allauth",
    "allauth.account",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "gift_manager.middleware.ContentSecurityPolicyMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

ROOT_URLCONF = "GiftManager.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "gift_manager" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "gift_manager.context_processors.display_messages",
            ],
        },
    },
]

WSGI_APPLICATION = "GiftManager.wsgi.app"

# Lowest level of the flash messages shown as toasts over pages: debug, info, success, warning or
# error. Messages below it are dropped without being shown.
MESSAGES_DISPLAY_LEVEL = parse_message_level(get_env_variable("MESSAGES_DISPLAY_LEVEL", "info"))


# Database
# https://docs.djangoproject.com/en/5.1/ref/settings/#databases
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": get_env_variable("DB_NAME", "gift_manager"),
        "USER": get_env_variable("DB_USER", ""),
        "PASSWORD": get_env_variable("DB_PASSWORD", ""),
        "HOST": get_env_variable("DB_HOST", "localhost"),
        "PORT": get_env_variable("DB_PORT", "5432"),
        "CONN_MAX_AGE": 60,  # Persistent connections
        "OPTIONS": {
            "connect_timeout": 10,
        },
    }
}


# Password validation
# https://docs.djangoproject.com/en/5.1/ref/settings/#auth-password-validators
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {
            "min_length": 10,
        },
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

# Allauth configuration
ACCOUNT_ADAPTER = "gift_manager.adapters.EncryptedEmailAccountAdapter"
ACCOUNT_SIGNUP_FIELDS = ["email*", "email2*", "username*", "password1*", "password2*"]
ACCOUNT_CHANGE_EMAIL = True
ACCOUNT_EMAIL_CONFIRMATION_EXPIRE_DAYS = 1
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_SESSION_REMEMBER = None  # None = ask user via "Remember Me" checkbox
ACCOUNT_RATE_LIMITS = {
    # Limit login attempts
    "login_failed": "5/5m",
}

# Invitation settings
INVITATION_EXPIRY_DAYS = 7
INVITATION_SEND_LIMIT = 10
INVITATION_SEND_WINDOW_SECONDS = 3600
# Secret Santa: emails one organizer may send per window, and the wait between two
# "Send again" for the same participant
SECRET_SANTA_EMAIL_LIMIT = 300
SECRET_SANTA_EMAIL_WINDOW_SECONDS = 86400
SECRET_SANTA_RESEND_COOLDOWN_SECONDS = 300

# Email encryption key for privacy
# Generate with:
# python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
# IMPORTANT: Keep this key secure and never commit it to version control in production!
EMAIL_ENCRYPTION_KEY = get_env_variable(
    "EMAIL_ENCRYPTION_KEY",
    # MUST be given in production
)


# Selecting every contact of a contact import (up to 1,000) posts one field per contact, over
# Django's default limit of 1,000 fields per request.
DATA_UPLOAD_MAX_NUMBER_FIELDS = 2000

# Internationalization
# https://docs.djangoproject.com/en/5.1/topics/i18n/
LANGUAGES = [
    ("en", gettext_lazy("English")),
    ("fr", gettext_lazy("French")),
]

LANGUAGE_CODE = "en"

LOCALE_PATHS = [
    BASE_DIR / "locale",
]

TIME_ZONE = "Europe/Paris"

USE_I18N = True
USE_L10N = True
USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.1/howto/static-files/
STATIC_URL = "/staticfiles/"
STATICFILES_DIRS = [
    BASE_DIR / "gift_manager" / "static",
]
STATICFILES_IGNORE_PATTERNS = [
    ".venv/*",
    ".vercel/*",
    "build/*",
]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# Media files (Uploaded files)
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Production settings define an enforced policy. Non-production defaults to no
# CSP header so local tools and tests can opt in deliberately.
CONTENT_SECURITY_POLICY = ""

# Default primary key field type
# https://docs.djangoproject.com/en/5.1/ref/settings/#default-auto-field
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"

# Site ID configuration
SITE_ID = 1

# Public base URL (scheme and host, no trailing slash) used to build absolute links outside
# a request, e.g. in the reminder digest email sent by ``manage.py send_gift_digest``.
SITE_BASE_URL = os.environ.get("SITE_BASE_URL", "").rstrip("/")

# Secret that protects ``/cron/send-gift-digest/``, which Vercel Cron calls with
# ``Authorization: Bearer <CRON_SECRET>``. The endpoint does not exist while this is unset or
# shorter than ``MIN_CRON_SECRET_LENGTH`` (Vercel recommends at least 16 characters).
CRON_SECRET = os.environ.get("CRON_SECRET", "")
MIN_CRON_SECRET_LENGTH = 16

# MCP endpoint (``/mcp/``) that lets AI agents read a user's data with a personal agent token.
# Off by default: while it is off the endpoint answers 404 and users cannot create tokens.
MCP_ENABLED = get_bool_env("MCP_ENABLED", default=False)

# AI Gift Suggestions
# Provider name: "" (disabled), "anthropic", or "openai"
GIFT_SUGGESTIONS_AI_PROVIDER = os.environ.get("GIFT_SUGGESTIONS_AI_PROVIDER", "").strip().lower()
GIFT_SUGGESTIONS_AI_API_KEY = os.environ.get("GIFT_SUGGESTIONS_AI_API_KEY", "")
GIFT_SUGGESTIONS_AI_MODEL = os.environ.get(
    "GIFT_SUGGESTIONS_AI_MODEL",
    "claude-haiku-5-5" if GIFT_SUGGESTIONS_AI_PROVIDER == "anthropic" else "",
)
GIFT_SUGGESTIONS_AI_BASE_URL = os.environ.get("GIFT_SUGGESTIONS_AI_BASE_URL", "")
try:
    GIFT_SUGGESTIONS_AI_TIMEOUT = float(os.environ.get("GIFT_SUGGESTIONS_AI_TIMEOUT", "15.0"))
except (TypeError, ValueError):
    GIFT_SUGGESTIONS_AI_TIMEOUT = 15.0
GIFT_SUGGESTIONS_AI_EFFORT = os.environ.get("GIFT_SUGGESTIONS_AI_EFFORT", "low")
try:
    GIFT_SUGGESTIONS_AI_DAILY_LIMIT = int(os.environ.get("GIFT_SUGGESTIONS_AI_DAILY_LIMIT", "20"))
except (TypeError, ValueError):
    GIFT_SUGGESTIONS_AI_DAILY_LIMIT = 20


# Logging configuration
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {module} {process:d} {thread:d} {message}",
            "style": "{",
        },
        "simple": {
            "format": "{levelname} {asctime} {module} {message}",
            "style": "{",
        },
        "json": {
            "format": (
                '{"level": "%(levelname)s",'
                ' "time": "%(asctime)s",'
                ' "module": "%(module)s",'
                ' "message": "%(message)s"}'
            ),
        },
    },
    "filters": {
        "require_debug_false": {
            "()": "django.utils.log.RequireDebugFalse",
        },
        "require_debug_true": {
            "()": "django.utils.log.RequireDebugTrue",
        },
        "ignore_chrome_devtools": {
            "()": "django.utils.log.CallbackFilter",
            "callback": lambda record: "/.well-known/appspecific/" not in record.getMessage(),
        },
    },
    "handlers": {
        "console": {
            "level": "INFO",
            "class": "logging.StreamHandler",
            "formatter": "simple",
        },
        "mail_admins": {
            "level": "ERROR",
            "filters": ["require_debug_false"],
            "class": "django.utils.log.AdminEmailHandler",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "WARNING",
    },
    "loggers": {
        "django": {
            "handlers": ["console", "mail_admins"],
            "level": "INFO",
            "propagate": False,
        },
        "django.request": {
            "handlers": ["mail_admins"],
            "level": "ERROR",
            "filters": ["ignore_chrome_devtools"],
            "propagate": False,
        },
        "gift_manager": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
    },
}
