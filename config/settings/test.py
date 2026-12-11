"""
With these settings, tests run faster.
"""

from django.core.exceptions import ImproperlyConfigured
from mongoengine import connect
from mongoengine import disconnect

from .base import *  # noqa: F403
from .base import MONGO_CONNECTION_KWARGS
from .base import MONGO_DB_NAME
from .base import REST_FRAMEWORK
from .base import TEMPLATES
from .base import env

# GENERAL
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#secret-key
SECRET_KEY = env(
    "DJANGO_SECRET_KEY",
    default="ucsAJu4kzjC0Jq6aMxlY6FHBljlhv5L1BfYtePgy1HxbDPyri5wCUtsgTB3OIIwL",
)
# https://docs.djangoproject.com/en/dev/ref/settings/#test-runner
TEST_RUNNER = "django.test.runner.DiscoverRunner"

# PASSWORDS
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#password-hashers
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# EMAIL
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#email-backend
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# DEBUGGING FOR TEMPLATES
# ------------------------------------------------------------------------------
TEMPLATES[0]["OPTIONS"]["debug"] = True  # type: ignore[index]

# MEDIA
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#media-url
MEDIA_URL = "http://media.testserver/"
# MONGO
# ------------------------------------------------------------------------------
# Tests never touch the database base.py connected to: drop that connection and
# reconnect to a separate throwaway database on the same server. The fixtures in
# rapidconsult/conftest.py drop it at session start/end and empty it after each test.
MONGO_TEST_DB_NAME = env("MONGO_TEST_DB_NAME", default=f"test_{MONGO_DB_NAME}")
if not MONGO_TEST_DB_NAME.startswith("test_") or MONGO_TEST_DB_NAME == MONGO_DB_NAME:
    msg = (
        f"Refusing to run tests against Mongo database {MONGO_TEST_DB_NAME!r}: "
        "the test database name must start with 'test_'."
    )
    raise ImproperlyConfigured(msg)
disconnect()
MONGO_DB_NAME = MONGO_TEST_DB_NAME
connect(
    db=MONGO_TEST_DB_NAME,
    # Fail fast instead of hanging 30s per query when Mongo is not reachable.
    serverSelectionTimeoutMS=env.int(
        "MONGO_TEST_SERVER_SELECTION_TIMEOUT_MS",
        default=5000,
    ),
    **MONGO_CONNECTION_KWARGS,
)

# CHANNELS
# ------------------------------------------------------------------------------
# In-process layer, so consumer tests (channels.testing.WebsocketCommunicator)
# do not need Redis.
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

# CACHES
# ------------------------------------------------------------------------------
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "",
    },
}

# THROTTLING
# ------------------------------------------------------------------------------
# Disabled (rate None) so the suite cannot flake on 429s. A test that wants to
# exercise throttling overrides the rate, see config/tests/test_throttling.py.
REST_FRAMEWORK = {
    **REST_FRAMEWORK,
    "DEFAULT_THROTTLE_RATES": {
        **REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],
        "auth_token": None,
    },
}
# Your stuff...
# ------------------------------------------------------------------------------
