from unittest.mock import MagicMock, patch

import pytest

from rapidconsult.notifications.models import UserDevice
from rapidconsult.notifications.providers import SendResult, _stringify_data
from rapidconsult.notifications.services import deliver, send_notification


@pytest.fixture
def providers():
    """Replace both push providers with mocks; yields {"fcm": ..., "apns": ...}."""
    mocks = {"fcm": MagicMock(name="fcm"), "apns": MagicMock(name="apns")}
    for mock in mocks.values():
        mock.send.return_value = SendResult()
    with patch(
        "rapidconsult.notifications.services.get_provider",
        side_effect=lambda name: mocks[name],
    ):
        yield mocks


def _device(user, token, type="web", active=True):
    return UserDevice.objects.create(
        user=user, registration_id=token, type=type, active=active
    )


@pytest.mark.django_db
def test_send_notification_includes_web_tokens(user, providers):
    _device(user, "web-token", "web")
    _device(user, "fcm-token", "fcm")

    send_notification(user, "Hello", "World", {"conversation_id": 12})

    sent_tokens = set(providers["fcm"].send.call_args.args[0])
    assert sent_tokens == {"web-token", "fcm-token"}
    providers["apns"].send.assert_not_called()


@pytest.mark.django_db
def test_send_notification_routes_apns_tokens_to_apns(user, providers):
    _device(user, "ios-token", "apns")

    send_notification(user, "Hello", "World")

    assert providers["apns"].send.call_args.args[0] == ["ios-token"]
    providers["fcm"].send.assert_not_called()


@pytest.mark.django_db
def test_send_notification_skips_users_without_devices(user, providers):
    send_notification(user, "Hello", "World")
    providers["fcm"].send.assert_not_called()
    providers["apns"].send.assert_not_called()


@pytest.mark.django_db
def test_send_notification_skips_inactive_devices(user, providers):
    _device(user, "old-token", "web", active=False)
    send_notification(user, "Hello", "World")
    providers["fcm"].send.assert_not_called()


@pytest.mark.django_db
def test_send_notification_deactivates_permanently_invalid_tokens(user, providers):
    _device(user, "bad-token")
    _device(user, "good-token")
    providers["fcm"].send.return_value = SendResult(
        success_count=1, invalid_tokens=["bad-token"]
    )

    send_notification(user, "Hello", "World")

    assert UserDevice.objects.get(registration_id="bad-token").active is False
    assert UserDevice.objects.get(registration_id="good-token").active is True


@pytest.mark.django_db
def test_send_notification_keeps_tokens_on_transient_failure(user, providers):
    _device(user, "flaky-token")
    providers["fcm"].send.return_value = SendResult(retryable_tokens=["flaky-token"])

    send_notification(user, "Hello", "World")

    assert UserDevice.objects.get(registration_id="flaky-token").active is True


@pytest.mark.django_db
def test_send_notification_keeps_tokens_on_rejected_payload(user, providers):
    _device(user, "a-token")
    providers["fcm"].send.return_value = SendResult(rejected_tokens=["a-token"])

    send_notification(user, "Hello", "World")

    assert UserDevice.objects.get(registration_id="a-token").active is True


@pytest.mark.django_db
def test_send_notification_keeps_tokens_when_provider_unavailable(user, providers):
    _device(user, "web-token", "web")
    _device(user, "ios-token", "apns")
    providers["fcm"].send.return_value = SendResult.unavailable()
    providers["apns"].send.return_value = SendResult.unavailable()

    send_notification(user, "Hello", "World")

    assert UserDevice.objects.filter(active=True).count() == 2


@pytest.mark.django_db
def test_deliver_does_not_raise_or_deactivate_when_provider_raises(user, providers):
    _device(user, "web-token")
    providers["fcm"].send.side_effect = RuntimeError("boom")

    result = deliver("fcm", ["web-token"], "Hello", "World")

    assert result.retryable_tokens == ["web-token"]
    assert UserDevice.objects.get(registration_id="web-token").active is True


@pytest.mark.django_db
def test_send_notification_does_not_log_content_or_tokens(user, providers, caplog):
    token = "secret-registration-token-0123456789"
    _device(user, token)
    providers["fcm"].send.return_value = SendResult(invalid_tokens=[token])

    with caplog.at_level("DEBUG"):
        send_notification(user, "Patient John Doe", "Potassium 6.8 in bed 4")

    assert "John Doe" not in caplog.text
    assert "Potassium" not in caplog.text
    assert token not in caplog.text


def test_importing_services_does_not_create_providers():
    from rapidconsult.notifications import services

    assert not hasattr(services, "fcm_provider")
    assert not hasattr(services, "apns_provider")


def test_stringify_data_coerces_values_to_strings():
    assert _stringify_data({"conversation_id": 42, "empty": None}) == {
        "conversation_id": "42",
        "empty": "",
    }
    assert _stringify_data(None) == {}
