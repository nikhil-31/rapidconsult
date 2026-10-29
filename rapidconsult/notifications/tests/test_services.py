from unittest.mock import patch

import pytest

from rapidconsult.notifications.models import UserDevice
from rapidconsult.notifications.providers import _stringify_data
from rapidconsult.notifications.services import send_notification


@pytest.mark.django_db
def test_send_notification_includes_web_tokens(user):
    UserDevice.objects.create(
        user=user,
        registration_id="web-token",
        type="web",
        active=True,
    )
    UserDevice.objects.create(
        user=user,
        registration_id="fcm-token",
        type="fcm",
        active=True,
    )

    with (
        patch("rapidconsult.notifications.services.fcm_provider") as fcm_provider,
        patch("rapidconsult.notifications.services.apns_provider") as apns_provider,
    ):
        fcm_provider.send.return_value = []
        send_notification(user, "Hello", "World", {"conversation_id": 12})

    sent_tokens = set(fcm_provider.send.call_args.args[0])
    assert sent_tokens == {"web-token", "fcm-token"}
    apns_provider.send.assert_not_called()


@pytest.mark.django_db
def test_send_notification_skips_users_without_devices(user):
    with patch("rapidconsult.notifications.services.fcm_provider") as fcm_provider:
        send_notification(user, "Hello", "World")
    fcm_provider.send.assert_not_called()


@pytest.mark.django_db
def test_send_notification_deactivates_failed_tokens(user):
    UserDevice.objects.create(
        user=user,
        registration_id="bad-token",
        type="web",
        active=True,
    )

    with patch("rapidconsult.notifications.services.fcm_provider") as fcm_provider:
        fcm_provider.send.return_value = ["bad-token"]
        send_notification(user, "Hello", "World")

    device = UserDevice.objects.get(registration_id="bad-token")
    assert device.active is False


def test_stringify_data_coerces_values_to_strings():
    assert _stringify_data({"conversation_id": 42, "empty": None}) == {
        "conversation_id": "42",
        "empty": "",
    }
    assert _stringify_data(None) == {}
