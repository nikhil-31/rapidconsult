from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from firebase_admin import exceptions as firebase_exceptions
from firebase_admin import messaging

from rapidconsult.notifications import providers
from rapidconsult.notifications.providers import (
    PERMANENT,
    REJECTED,
    TRANSIENT,
    APNSNotificationProvider,
    FCMNotificationProvider,
    classify_apns_error,
    classify_fcm_error,
    get_provider,
    mask_token,
)

TITLE = "Patient John Doe"
BODY = "Potassium 6.8 in bed 4"


def _apns_error(reason):
    """Build an exception whose class is named like an apns2 error."""
    return type(reason, (Exception,), {})()


# --------------------------------------------------------------------------
# Classification
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (messaging.UnregisteredError("gone"), PERMANENT),
        (
            firebase_exceptions.InvalidArgumentError(
                "The registration token is not a valid FCM registration token"
            ),
            PERMANENT,
        ),
        # INVALID_ARGUMENT about the payload must not kill the token.
        (firebase_exceptions.InvalidArgumentError("Invalid JSON payload"), REJECTED),
        (firebase_exceptions.UnavailableError("down"), TRANSIENT),
        (firebase_exceptions.InternalError("oops"), TRANSIENT),
        (firebase_exceptions.DeadlineExceededError("slow"), TRANSIENT),
        (messaging.QuotaExceededError("quota"), TRANSIENT),
        (ConnectionError("reset"), TRANSIENT),
        # Configuration problems on our side.
        (messaging.SenderIdMismatchError("other project"), REJECTED),
        (messaging.ThirdPartyAuthError("apns cert"), REJECTED),
        (firebase_exceptions.PermissionDeniedError("denied"), REJECTED),
        (None, REJECTED),
    ],
)
def test_classify_fcm_error(exc, expected):
    assert classify_fcm_error(exc) == expected


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (_apns_error("BadDeviceToken"), PERMANENT),
        (_apns_error("Unregistered"), PERMANENT),
        (_apns_error("ServiceUnavailable"), TRANSIENT),
        (_apns_error("TooManyRequests"), TRANSIENT),
        (ConnectionResetError("reset"), TRANSIENT),
        (TimeoutError("slow"), TRANSIENT),
        (_apns_error("BadTopic"), REJECTED),
        (_apns_error("DeviceTokenNotForTopic"), REJECTED),
        (_apns_error("InvalidProviderToken"), REJECTED),
    ],
)
def test_classify_apns_error(exc, expected):
    assert classify_apns_error(exc) == expected


def test_mask_token_never_returns_the_token():
    token = "abcdefghijklmnopqrstuvwxyz"
    assert mask_token(token) == "...uvwxyz"
    assert mask_token("short") == "***"
    assert mask_token(None) == "***"


# --------------------------------------------------------------------------
# FCM
# --------------------------------------------------------------------------
@pytest.fixture
def fcm():
    """An FCM provider that believes Firebase is initialised."""
    provider = FCMNotificationProvider()
    with patch.object(provider, "is_available", return_value=True):
        yield provider


def _batch_response(*exceptions):
    return SimpleNamespace(
        responses=[
            SimpleNamespace(success=exc is None, exception=exc) for exc in exceptions
        ]
    )


def test_fcm_unavailable_skips_without_failing_tokens(settings):
    settings.FIREBASE_SERVICE_ACCOUNT_PATH = None
    provider = FCMNotificationProvider()

    with (
        patch.object(providers.firebase_admin, "_apps", {}),
        patch.object(providers.messaging, "send_each_for_multicast") as send,
    ):
        result = provider.send(["t1", "t2"], TITLE, BODY)

    send.assert_not_called()
    assert result.skipped is True
    assert result.invalid_tokens == []
    assert result.retryable_tokens == []
    assert result.rejected_tokens == []


def test_fcm_missing_credentials_file_is_unavailable(settings, tmp_path):
    settings.FIREBASE_SERVICE_ACCOUNT_PATH = tmp_path / "missing.json"
    with patch.object(providers.firebase_admin, "_apps", {}):
        assert FCMNotificationProvider().is_available() is False


def test_fcm_classifies_each_token(fcm):
    tokens = ["ok", "dead", "badtoken", "flaky", "misconfigured"]
    response = _batch_response(
        None,
        messaging.UnregisteredError("gone"),
        firebase_exceptions.InvalidArgumentError("Invalid registration token"),
        firebase_exceptions.UnavailableError("down"),
        messaging.SenderIdMismatchError("other project"),
    )

    with patch.object(
        providers.messaging, "send_each_for_multicast", return_value=response
    ):
        result = fcm.send(tokens, TITLE, BODY, {"conversation_id": "c1"})

    assert result.skipped is False
    assert result.success_count == 1
    assert result.invalid_tokens == ["dead", "badtoken"]
    assert result.retryable_tokens == ["flaky"]
    assert result.rejected_tokens == ["misconfigured"]


def test_fcm_whole_batch_exception_is_retryable_not_invalid(fcm):
    with patch.object(
        providers.messaging,
        "send_each_for_multicast",
        side_effect=RuntimeError("network down"),
    ):
        result = fcm.send(["t1", "t2"], TITLE, BODY)

    assert result.invalid_tokens == []
    assert result.retryable_tokens == ["t1", "t2"]


def test_fcm_unencodable_message_is_rejected_not_invalid(fcm):
    with patch.object(
        providers.messaging,
        "send_each_for_multicast",
        side_effect=ValueError("bad message"),
    ):
        result = fcm.send(["t1"], TITLE, BODY)

    assert result.invalid_tokens == []
    assert result.retryable_tokens == []
    assert result.rejected_tokens == ["t1"]


def test_fcm_splits_sends_at_500_tokens(fcm):
    tokens = [f"token-{i}" for i in range(1201)]

    def fake_send(message):
        return _batch_response(*([None] * len(message.tokens)))

    with patch.object(
        providers.messaging, "send_each_for_multicast", side_effect=fake_send
    ) as send:
        result = fcm.send(tokens, TITLE, BODY)

    sizes = [len(call.args[0].tokens) for call in send.call_args_list]
    assert sizes == [500, 500, 201]
    assert result.success_count == 1201


def test_fcm_does_not_log_content_or_full_tokens(fcm, caplog):
    token = "secret-registration-token-0123456789"
    response = _batch_response(messaging.UnregisteredError(f"{token} is gone"))

    with (
        caplog.at_level("DEBUG"),
        patch.object(
            providers.messaging, "send_each_for_multicast", return_value=response
        ),
    ):
        fcm.send([token], TITLE, BODY)

    assert "John Doe" not in caplog.text
    assert "Potassium" not in caplog.text
    assert token not in caplog.text
    assert mask_token(token) in caplog.text


# --------------------------------------------------------------------------
# APNs
# --------------------------------------------------------------------------
@pytest.fixture
def apns():
    """An APNs provider with a fake client, as if apns2 were installed."""
    provider = APNSNotificationProvider()
    provider._initialized = True
    provider._client = MagicMock()
    provider._bundle_id = "com.example.app"
    provider._payload_class = MagicMock()
    return provider


def test_apns_without_library_skips_without_failing_tokens():
    provider = APNSNotificationProvider()

    # None in sys.modules makes "import apns2..." raise ImportError.
    with patch.dict(
        "sys.modules",
        {
            "apns2": None,
            "apns2.client": None,
            "apns2.credentials": None,
            "apns2.payload": None,
        },
    ):
        result = provider.send(["ios-1", "ios-2"], TITLE, BODY)

    assert provider.is_available() is False
    assert result.skipped is True
    assert result.invalid_tokens == []
    assert result.retryable_tokens == []
    assert result.rejected_tokens == []


def test_apns_classifies_each_token(apns):
    errors = {
        "dead": _apns_error("BadDeviceToken"),
        "gone": _apns_error("Unregistered"),
        "flaky": _apns_error("ServiceUnavailable"),
        "wrongtopic": _apns_error("DeviceTokenNotForTopic"),
    }

    def fake_send(token, payload, topic):
        if token in errors:
            raise errors[token]

    apns._client.send_notification.side_effect = fake_send

    result = apns.send(["ok", "dead", "gone", "flaky", "wrongtopic"], TITLE, BODY)

    assert result.success_count == 1
    assert result.invalid_tokens == ["dead", "gone"]
    assert result.retryable_tokens == ["flaky"]
    assert result.rejected_tokens == ["wrongtopic"]


def test_apns_does_not_log_content_or_full_tokens(apns, caplog):
    token = "0123456789abcdef0123456789abcdef0123456789abcdef"
    apns._client.send_notification.side_effect = _apns_error("BadDeviceToken")

    with caplog.at_level("DEBUG"):
        apns.send([token], TITLE, BODY)

    assert "John Doe" not in caplog.text
    assert "Potassium" not in caplog.text
    assert token not in caplog.text


# --------------------------------------------------------------------------
# Lazy creation
# --------------------------------------------------------------------------
def test_get_provider_creates_lazily_and_reuses():
    with patch.dict(providers._providers, {}, clear=True):
        first = get_provider("fcm")
        assert isinstance(first, FCMNotificationProvider)
        assert get_provider("fcm") is first
        assert isinstance(get_provider("apns"), APNSNotificationProvider)


def test_creating_providers_does_not_initialise_anything():
    with patch.object(FCMNotificationProvider, "_initialize_firebase") as init_fcm:
        FCMNotificationProvider()
    init_fcm.assert_not_called()

    with patch.object(APNSNotificationProvider, "_initialize_apns") as init_apns:
        APNSNotificationProvider()
    init_apns.assert_not_called()
