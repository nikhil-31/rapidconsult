"""Push providers (FCM for Android / web, APNs for iOS).

A provider reports what happened to each token in a ``SendResult`` so callers
can tell three cases apart:

* ``invalid_tokens``: the push service said the token is permanently dead.
  These are the only tokens a caller may deactivate.
* ``retryable_tokens``: a transient failure (service unavailable, quota,
  network). The token is fine; the send can be tried again later.
* ``skipped``: the provider is not usable at all (not configured, library not
  installed). Nothing was sent and nothing is known about the tokens.

Notification titles and bodies carry patient data and tokens are credentials,
so neither is ever logged: only counts, ids and a short token suffix.
"""

import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from threading import Lock

import firebase_admin
from django.conf import settings
from firebase_admin import credentials, exceptions as firebase_exceptions, messaging

logger = logging.getLogger(__name__)

# FCM accepts at most 500 tokens per multicast message.
FCM_MAX_TOKENS_PER_BATCH = 500

_TOKEN_SUFFIX_LENGTH = 6


def mask_token(token):
    """Return a short, non-reversible label for a push token, safe to log."""
    token = str(token or "")
    if len(token) <= _TOKEN_SUFFIX_LENGTH * 2:
        return "***"
    return f"...{token[-_TOKEN_SUFFIX_LENGTH:]}"


def chunked(items, size):
    """Yield consecutive slices of ``items`` holding at most ``size`` entries."""
    items = list(items)
    for start in range(0, len(items), size):
        yield items[start:start + size]


@dataclass
class SendResult:
    """Outcome of one provider send."""

    success_count: int = 0
    # Permanently dead tokens: safe to deactivate.
    invalid_tokens: list = field(default_factory=list)
    # Transient failures: leave the token alone, retry later.
    retryable_tokens: list = field(default_factory=list)
    # Failures that are neither the token's fault nor worth retrying
    # (bad payload, wrong credentials). Leave the token alone.
    rejected_tokens: list = field(default_factory=list)
    # True when the provider was unavailable and nothing was attempted.
    skipped: bool = False

    @classmethod
    def unavailable(cls):
        return cls(skipped=True)

    def merge(self, other):
        self.success_count += other.success_count
        self.invalid_tokens.extend(other.invalid_tokens)
        self.retryable_tokens.extend(other.retryable_tokens)
        self.rejected_tokens.extend(other.rejected_tokens)
        self.skipped = self.skipped or other.skipped
        return self


PERMANENT = "permanent"
TRANSIENT = "transient"
REJECTED = "rejected"


def classify_fcm_error(exc):
    """Classify a per-token FCM failure as PERMANENT, TRANSIENT or REJECTED."""
    if isinstance(exc, messaging.UnregisteredError):
        return PERMANENT

    if isinstance(exc, firebase_exceptions.InvalidArgumentError):
        # INVALID_ARGUMENT is returned both for a malformed registration token
        # and for a malformed payload. Only the first says anything about the
        # token; treating the second as permanent would deactivate every
        # device the message was addressed to.
        if "registration token" in str(exc).lower():
            return PERMANENT
        return REJECTED

    transient_types = (
        firebase_exceptions.UnavailableError,
        firebase_exceptions.InternalError,
        firebase_exceptions.DeadlineExceededError,
        firebase_exceptions.ResourceExhaustedError,  # includes QuotaExceededError
        firebase_exceptions.AbortedError,
        firebase_exceptions.CancelledError,
        firebase_exceptions.UnknownError,
        ConnectionError,
        TimeoutError,
    )
    if isinstance(exc, transient_types):
        return TRANSIENT

    # SenderIdMismatch, ThirdPartyAuth, PermissionDenied, Unauthenticated, ...
    # are configuration problems on our side, not dead tokens.
    return REJECTED


# apns2 raises one exception class per APNs "reason" string. The library is
# optional, so classify by class name instead of importing it.
APNS_PERMANENT_REASONS = frozenset({"BadDeviceToken", "Unregistered"})
APNS_TRANSIENT_REASONS = frozenset({
    "ServiceUnavailable",
    "InternalServerError",
    "TooManyRequests",
    "Shutdown",
    "IdleTimeout",
    "TooManyProviderTokenUpdates",
    "ConnectionFailed",
})


def classify_apns_error(exc):
    """Classify a per-token APNs failure as PERMANENT, TRANSIENT or REJECTED."""
    reason = type(exc).__name__
    if reason in APNS_PERMANENT_REASONS:
        return PERMANENT
    if reason in APNS_TRANSIENT_REASONS or isinstance(exc, (OSError, TimeoutError)):
        return TRANSIENT
    return REJECTED


def _stringify_data(data):
    """FCM data payloads must be a dict of string keys and string values."""
    if not data:
        return {}
    return {
        str(key): "" if value is None else str(value)
        for key, value in data.items()
    }


def _build_webpush_config(data):
    """Open the matching conversation when a web notification is clicked."""
    frontend_url = getattr(settings, "FRONTEND_URL", "") or ""
    if not frontend_url:
        return None

    link = frontend_url.rstrip("/") + "/"
    conversation_id = (data or {}).get("conversation_id")
    if conversation_id:
        link = f"{link}?conversation={conversation_id}"

    return messaging.WebpushConfig(
        fcm_options=messaging.WebpushFCMOptions(link=link),
    )


class BaseNotificationProvider(ABC):
    name = "base"

    @abstractmethod
    def is_available(self):
        """Return True when the provider is configured and able to send."""
        raise NotImplementedError

    @abstractmethod
    def send(self, tokens, title, body, data=None):
        """Send a push notification to the given device tokens.

        Returns a ``SendResult``. Must not raise for an unavailable provider or
        a failed send.
        """
        raise NotImplementedError


class FCMNotificationProvider(BaseNotificationProvider):
    """Firebase Cloud Messaging provider (Android / web)."""

    name = "fcm"

    def _initialize_firebase(self):
        """Initialize Firebase Admin SDK if not already initialized."""
        if firebase_admin._apps:
            return

        cred_path = getattr(settings, "FIREBASE_SERVICE_ACCOUNT_PATH", None)
        if not cred_path:
            logger.warning(
                "FIREBASE_SERVICE_ACCOUNT_PATH is not set. FCM push is disabled."
            )
            return

        cred_path = str(cred_path)
        if not os.path.exists(cred_path):
            logger.warning(
                "Firebase credentials file not found at %s. FCM push is disabled.",
                cred_path,
            )
            return

        try:
            firebase_admin.initialize_app(credentials.Certificate(cred_path))
            logger.info("Firebase Admin SDK initialized.")
        except Exception:  # noqa: BLE001
            logger.exception("Failed to initialize Firebase Admin SDK")

    def is_available(self):
        # Initialised on first use, not at import (gunicorn / daphne / celery
        # workers each need their own app, and imports must not touch disk).
        if not firebase_admin._apps:
            self._initialize_firebase()
        return bool(firebase_admin._apps)

    def send(self, tokens, title, body, data=None):
        tokens = list(tokens or [])
        if not tokens:
            return SendResult()

        if not self.is_available():
            logger.warning(
                "FCM is not available; skipped push to %s token(s).", len(tokens)
            )
            return SendResult.unavailable()

        result = SendResult()
        for batch in chunked(tokens, FCM_MAX_TOKENS_PER_BATCH):
            result.merge(self._send_batch(batch, title, body, data))

        logger.info(
            "FCM send complete: %s sent, %s invalid, %s retryable, %s rejected",
            result.success_count,
            len(result.invalid_tokens),
            len(result.retryable_tokens),
            len(result.rejected_tokens),
        )
        return result

    def _send_batch(self, tokens, title, body, data):
        result = SendResult()

        try:
            message = messaging.MulticastMessage(
                notification=messaging.Notification(title=title, body=body),
                data=_stringify_data(data),
                tokens=tokens,
                webpush=_build_webpush_config(data),
            )
            # HTTP v1 API: one request per token, no legacy /batch endpoint.
            response = messaging.send_each_for_multicast(message)
        except (ValueError, TypeError) as exc:
            # The SDK refused to build or encode the message. Retrying the same
            # payload cannot help, and it says nothing about the tokens.
            logger.error(
                "FCM rejected the message for %s token(s): %s",
                len(tokens),
                type(exc).__name__,
            )
            result.rejected_tokens.extend(tokens)
            return result
        except Exception as exc:  # noqa: BLE001
            # The whole batch failed (network, auth, outage). Nothing is known
            # about the individual tokens, so none may be deactivated.
            logger.error(
                "FCM batch send failed for %s token(s): %s",
                len(tokens),
                type(exc).__name__,
            )
            result.retryable_tokens.extend(tokens)
            return result

        for token, resp in zip(tokens, response.responses):
            if resp.success:
                result.success_count += 1
                continue

            kind = classify_fcm_error(resp.exception)
            logger.warning(
                "FCM send failed for token %s: %s (%s)",
                mask_token(token),
                type(resp.exception).__name__,
                kind,
            )
            if kind == PERMANENT:
                result.invalid_tokens.append(token)
            elif kind == TRANSIENT:
                result.retryable_tokens.append(token)
            else:
                result.rejected_tokens.append(token)

        return result


class APNSNotificationProvider(BaseNotificationProvider):
    """Apple Push Notification service provider (iOS).

    Needs the optional ``apns2`` package and the ``APNS_*`` settings. Without
    them the provider reports itself unavailable and sends are skipped.
    """

    name = "apns"

    def __init__(self):
        self._client = None
        self._bundle_id = None
        self._payload_class = None
        self._initialized = False

    def _initialize_apns(self):
        """Create the APNs client if the library and credentials are present."""
        self._initialized = True

        try:
            from apns2.client import APNsClient  # type: ignore[import-not-found]
            from apns2.credentials import (  # type: ignore[import-not-found]
                TokenCredentials,
            )
            from apns2.payload import Payload  # type: ignore[import-not-found]
        except Exception:  # noqa: BLE001
            logger.warning("apns2 package is not installed. APNs push is disabled.")
            return

        auth_key_path = getattr(settings, "APNS_AUTH_KEY_PATH", None)
        auth_key_id = getattr(settings, "APNS_AUTH_KEY_ID", None)
        team_id = getattr(settings, "APNS_TEAM_ID", None)
        bundle_id = getattr(settings, "APNS_BUNDLE_ID", None)
        use_sandbox = getattr(settings, "APNS_USE_SANDBOX", True)

        if not all([auth_key_path, auth_key_id, team_id, bundle_id]):
            logger.warning(
                "APNS settings incomplete (APNS_AUTH_KEY_PATH / APNS_AUTH_KEY_ID / "
                "APNS_TEAM_ID / APNS_BUNDLE_ID). APNs push is disabled."
            )
            return

        try:
            apns_credentials = TokenCredentials(
                auth_key_path=str(auth_key_path),
                team_id=str(team_id),
                key_id=str(auth_key_id),
            )
            self._client = APNsClient(
                credentials=apns_credentials,
                use_sandbox=bool(use_sandbox),
            )
            self._bundle_id = str(bundle_id)
            self._payload_class = Payload
            logger.info("APNs client initialised (sandbox=%s).", bool(use_sandbox))
        except Exception:  # noqa: BLE001
            logger.exception("Failed to initialize APNs client")
            self._client = None

    def is_available(self):
        if not self._initialized:
            self._initialize_apns()
        return self._client is not None and bool(self._bundle_id)

    def send(self, tokens, title, body, data=None):
        tokens = list(tokens or [])
        if not tokens:
            return SendResult()

        if not self.is_available():
            logger.warning(
                "APNs is not available; skipped push to %s token(s).", len(tokens)
            )
            return SendResult.unavailable()

        result = SendResult()

        try:
            payload = self._payload_class(
                alert={"title": title, "body": body},
                sound="default",
                badge=1,
                custom=data or {},
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "APNs rejected the payload for %s token(s): %s",
                len(tokens),
                type(exc).__name__,
            )
            result.rejected_tokens.extend(tokens)
            return result

        for token in tokens:
            try:
                self._client.send_notification(token, payload, topic=self._bundle_id)
            except Exception as exc:  # noqa: BLE001
                kind = classify_apns_error(exc)
                logger.warning(
                    "APNs send failed for token %s: %s (%s)",
                    mask_token(token),
                    type(exc).__name__,
                    kind,
                )
                if kind == PERMANENT:
                    result.invalid_tokens.append(token)
                elif kind == TRANSIENT:
                    result.retryable_tokens.append(token)
                else:
                    result.rejected_tokens.append(token)
            else:
                result.success_count += 1

        logger.info(
            "APNs send complete: %s sent, %s invalid, %s retryable, %s rejected",
            result.success_count,
            len(result.invalid_tokens),
            len(result.retryable_tokens),
            len(result.rejected_tokens),
        )
        return result


_PROVIDER_CLASSES = {
    FCMNotificationProvider.name: FCMNotificationProvider,
    APNSNotificationProvider.name: APNSNotificationProvider,
}
_providers = {}
_providers_lock = Lock()


def get_provider(name):
    """Return the shared provider instance for ``name`` ("fcm" or "apns").

    Instances are created on first use rather than at import time.
    """
    provider = _providers.get(name)
    if provider is None:
        with _providers_lock:
            provider = _providers.get(name)
            if provider is None:
                provider = _PROVIDER_CLASSES[name]()
                _providers[name] = provider
    return provider
