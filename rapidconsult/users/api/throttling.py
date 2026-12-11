from django.conf import settings
from rest_framework.throttling import SimpleRateThrottle


class AuthTokenRateThrottle(SimpleRateThrottle):
    """Limits login attempts on ``POST /api/auth-token/`` per client IP.

    The rate comes from ``REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["auth_token"]``
    (env ``AUTH_TOKEN_THROTTLE_RATE``, default ``10/min``); ``None`` disables it.
    The rate is read from Django settings on every request rather than from the
    class attribute DRF caches at import, so it can be overridden in tests.

    The client IP is taken from ``X-Forwarded-For`` when present. Behind a reverse
    proxy set ``REST_FRAMEWORK["NUM_PROXIES"]`` so that header cannot be spoofed.
    """

    scope = "auth_token"

    def get_rate(self):
        return settings.REST_FRAMEWORK.get("DEFAULT_THROTTLE_RATES", {}).get(self.scope)

    def get_cache_key(self, request, view):
        return self.cache_format % {
            "scope": self.scope,
            "ident": self.get_ident(request),
        }
