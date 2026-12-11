"""Smoke tests for the shared fixtures in rapidconsult/conftest.py."""

import pytest
from django.conf import settings
from mongoengine.connection import get_db

from rapidconsult.chats.mongo.models import User as MongoUser

pytestmark = pytest.mark.django_db


def test_mongo_points_at_throwaway_database():
    assert get_db().name == settings.MONGO_TEST_DB_NAME
    assert get_db().name.startswith("test_")


def test_user_is_synced_to_mongo(user):
    assert MongoUser.objects.get(sql_user_id=str(user.pk)).username == user.username


def test_mongo_is_empty_at_the_start_of_a_test():
    # Relies on the previous test having created a Mongo user.
    assert MongoUser.objects.count() == 0


def test_org_fixtures(  # noqa: PLR0913
    organization,
    location,
    other_location,
    org_admin,
    org_admin_profile,
    org_member,
    org_member_profile,
    other_org_admin_profile,
):
    assert location.organization == organization
    assert org_admin_profile.user == org_admin
    assert org_admin_profile.organization == organization
    assert org_admin_profile.role.name == "admin"
    assert org_member_profile.user == org_member
    assert org_member_profile.role.name != "admin"
    assert list(org_member_profile.allowed_locations.all()) == [location]
    assert other_org_admin_profile.organization != organization

    mongo_member = MongoUser.objects.get(sql_user_id=str(org_member.pk))
    assert mongo_member.allowed_locations == [str(location.pk)]


def test_api_clients(anon_api_client, api_client, admin_api_client, member_api_client):
    url = "/api/roles/"
    assert anon_api_client.get(url).status_code in {401, 403}
    for client in (api_client, admin_api_client, member_api_client):
        assert client.get(url).status_code == 200  # noqa: PLR2004
