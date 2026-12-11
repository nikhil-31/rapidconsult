import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db

BAD_CREDENTIALS = {"username": "nobody", "password": "wrong"}


@pytest.fixture(autouse=True)
def _clear_throttle_cache():
    cache.clear()
    yield
    cache.clear()


def _with_rate(settings, rate):
    settings.REST_FRAMEWORK = {
        **settings.REST_FRAMEWORK,
        "DEFAULT_THROTTLE_RATES": {
            **settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],
            "auth_token": rate,
        },
    }


def test_auth_token_is_throttled_per_ip(settings):
    _with_rate(settings, "3/min")
    client = APIClient()
    url = reverse("obtain_auth_token")

    for _ in range(3):
        response = client.post(url, BAD_CREDENTIALS)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    response = client.post(url, BAD_CREDENTIALS)
    assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    assert "Retry-After" in response

    # A different client address has its own budget.
    response = client.post(url, BAD_CREDENTIALS, REMOTE_ADDR="10.9.8.7")
    assert response.status_code == status.HTTP_400_BAD_REQUEST


def test_auth_token_throttle_is_off_under_test_settings():
    client = APIClient()
    url = reverse("obtain_auth_token")

    for _ in range(25):
        response = client.post(url, BAD_CREDENTIALS)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
