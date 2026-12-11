import pytest
from rest_framework import status
from rest_framework.test import APIClient

from rapidconsult.notifications.models import UserDevice


@pytest.fixture
def api_client(user) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.django_db
def test_register_device(api_client, user):
    response = api_client.post(
        "/api/devices/",
        {
            "registration_id": "web-token-abc",
            "type": "web",
            "device_type": "web",
        },
        format="json",
    )

    assert response.status_code == status.HTTP_201_CREATED
    device = UserDevice.objects.get(registration_id="web-token-abc")
    assert device.user == user
    assert device.type == "web"
    assert device.active is True


@pytest.mark.django_db
def test_register_device_updates_existing_token(api_client, user):
    UserDevice.objects.create(
        user=user,
        registration_id="same-token",
        type="fcm",
        active=False,
    )

    response = api_client.post(
        "/api/devices/",
        {
            "registration_id": "same-token",
            "type": "web",
            "device_type": "web",
        },
        format="json",
    )

    assert response.status_code == status.HTTP_201_CREATED
    device = UserDevice.objects.get(registration_id="same-token")
    assert device.user == user
    assert device.type == "web"
    assert device.active is True
    assert UserDevice.objects.filter(registration_id="same-token").count() == 1


@pytest.mark.django_db
def test_unregister_device(api_client, user):
    UserDevice.objects.create(
        user=user,
        registration_id="token-to-remove",
        type="web",
    )

    response = api_client.post(
        "/api/devices/unregister/",
        {"registration_id": "token-to-remove"},
        format="json",
    )

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert not UserDevice.objects.filter(registration_id="token-to-remove").exists()


@pytest.mark.django_db
def test_unregister_device_requires_registration_id(api_client):
    response = api_client.post("/api/devices/unregister/", {}, format="json")
    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
@pytest.mark.parametrize(
    "payload",
    [
        {"type": "web"},
        {"registration_id": None, "type": "web"},
        {"registration_id": "", "type": "web"},
        {"registration_id": "   ", "type": "web"},
        {"registration_id": "some-token"},
        {"registration_id": "some-token", "type": None},
        {"registration_id": "some-token", "type": "carrier-pigeon"},
    ],
)
def test_register_device_requires_token_and_valid_type(api_client, payload):
    response = api_client.post("/api/devices/", payload, format="json")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert UserDevice.objects.count() == 0


@pytest.mark.django_db
def test_register_without_token_cannot_take_over_another_device(api_client, user):
    from rapidconsult.users.tests.factories import UserFactory

    other = UserFactory()
    theirs = UserDevice.objects.create(
        user=other, registration_id="their-token", type="web"
    )

    response = api_client.post("/api/devices/", {"type": "web"}, format="json")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    theirs.refresh_from_db()
    assert theirs.user == other
    assert not UserDevice.objects.filter(user=user).exists()
