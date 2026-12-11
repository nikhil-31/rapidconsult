"""Shared pytest fixtures.

Mongo: ``config.settings.test`` connects mongoengine to a throwaway database
(``test_<MONGO_DB_NAME>``). ``_mongo_test_database`` drops it at the start and end
of the session and ``_clean_mongo`` empties it after every test, so Mongo state
never leaks between tests even though it is not covered by Django's transaction
rollback. Every ``User`` save writes to Mongo (rapidconsult/users/signals.py), so
the suite needs a reachable Mongo server.

Org fixtures: ``organization`` / ``location`` / ``other_location`` / ``department``,
``role_factory`` / ``admin_role`` / ``member_role``, ``org_profile_factory``,
``org_admin`` / ``org_member`` (users) with ``org_admin_profile`` /
``org_member_profile``,
``other_organization`` / ``other_org_admin`` for cross-org denial tests, and the
``api_client`` / ``api_client_factory`` / ``admin_api_client`` / ``member_api_client``
DRF clients.
"""

import pytest
from django.conf import settings as django_settings
from mongoengine.connection import get_db
from rest_framework.test import APIClient

from rapidconsult.scheduling.models import Department
from rapidconsult.scheduling.models import Location
from rapidconsult.scheduling.models import Organization
from rapidconsult.scheduling.models import Role
from rapidconsult.scheduling.models import UserOrgProfile
from rapidconsult.users.models import User
from rapidconsult.users.tests.factories import UserFactory

# Role name the permission code treats as organization admin
# (rapidconsult.scheduling.api.permissions.ADMIN_ROLE_NAME).
ADMIN_ROLE_NAME = "admin"
MEMBER_ROLE_NAME = "doctor"


# Mongo isolation
# ------------------------------------------------------------------------------
def _mongo_test_db():
    db = get_db()
    if not db.name.startswith("test_") or db.name != django_settings.MONGO_TEST_DB_NAME:
        msg = f"Refusing to clean Mongo database {db.name!r}: not the test database."
        raise RuntimeError(msg)
    return db


@pytest.fixture(scope="session", autouse=True)
def _mongo_test_database():
    """Start from an empty test database and leave nothing behind."""
    db = _mongo_test_db()
    db.client.drop_database(db.name)
    yield
    db.client.drop_database(db.name)


@pytest.fixture(autouse=True)
def _clean_mongo(_mongo_test_database):
    """Empty every collection after each test (indexes are kept)."""
    yield
    db = _mongo_test_db()
    for name in db.list_collection_names():
        if not name.startswith("system."):
            db[name].delete_many({})


# Existing fixtures
# ------------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _media_storage(settings, tmpdir) -> None:
    settings.MEDIA_ROOT = tmpdir.strpath


@pytest.fixture
def user(db) -> User:
    """A user with no organization profile."""
    return UserFactory()


# Organizations, roles and profiles
# ------------------------------------------------------------------------------
@pytest.fixture
def organization(db) -> Organization:
    return Organization.objects.create(name="Test Hospital")


@pytest.fixture
def location(organization) -> Location:
    """A location of ``organization``; the profile fixtures are allowed in it."""
    return Location.objects.create(name="Main Campus", organization=organization)


@pytest.fixture
def other_location(organization) -> Location:
    """A second location of ``organization`` that no fixture profile is allowed in."""
    return Location.objects.create(name="Satellite Clinic", organization=organization)


@pytest.fixture
def department(location) -> Department:
    return Department.objects.create(name="Cardiology", location=location)


@pytest.fixture
def role_factory(db):
    """``role_factory(name="doctor")`` -> Role (get-or-create; Role.name is unique)."""

    def make_role(name: str = MEMBER_ROLE_NAME) -> Role:
        return Role.objects.get_or_create(name=name)[0]

    return make_role


@pytest.fixture
def admin_role(role_factory) -> Role:
    return role_factory(ADMIN_ROLE_NAME)


@pytest.fixture
def member_role(role_factory) -> Role:
    """A non-admin role."""
    return role_factory(MEMBER_ROLE_NAME)


@pytest.fixture
def org_profile_factory(db, role_factory):
    """Create a ``UserOrgProfile`` (and by default a new user).

    ``org_profile_factory(organization, role=None, user=None, locations=(),
    job_title="Doctor", **user_kwargs)``

    ``role`` may be a ``Role`` or a role name; it defaults to the non-admin role.
    ``locations`` become ``allowed_locations``. The user is saved once more
    afterwards so the Mongo copy of the user picks up ``allowed_locations``.
    """

    def make_profile(
        organization,
        role=None,
        user=None,
        locations=(),
        job_title="Doctor",
        **user_kwargs,
    ) -> UserOrgProfile:
        if user is None:
            user = UserFactory(**user_kwargs)
        if role is None or isinstance(role, str):
            role = role_factory(role or MEMBER_ROLE_NAME)
        profile = UserOrgProfile.objects.create(
            user=user,
            organization=organization,
            role=role,
            job_title=job_title,
        )
        if locations:
            profile.allowed_locations.set(locations)
            user.save()
        return profile

    return make_profile


@pytest.fixture
def org_admin_profile(
    org_profile_factory, organization, location, admin_role,
) -> UserOrgProfile:
    """Profile with the admin role in ``organization``, allowed in ``location``."""
    return org_profile_factory(
        organization,
        role=admin_role,
        locations=[location],
        job_title="Administrator",
    )


@pytest.fixture
def org_member_profile(
    org_profile_factory, organization, location, member_role,
) -> UserOrgProfile:
    """Profile with a non-admin role in ``organization``, allowed in ``location``."""
    return org_profile_factory(organization, role=member_role, locations=[location])


@pytest.fixture
def org_admin(org_admin_profile) -> User:
    """User who is an admin of ``organization``."""
    return org_admin_profile.user


@pytest.fixture
def org_member(org_member_profile) -> User:
    """User who is a non-admin member of ``organization``."""
    return org_member_profile.user


@pytest.fixture
def other_organization(db) -> Organization:
    """A second organization the ``organization`` users do not belong to."""
    return Organization.objects.create(name="Other Hospital")


@pytest.fixture
def other_org_location(other_organization) -> Location:
    return Location.objects.create(name="Other Campus", organization=other_organization)


@pytest.fixture
def other_org_admin_profile(
    org_profile_factory,
    other_organization,
    other_org_location,
    admin_role,
) -> UserOrgProfile:
    """Admin of ``other_organization`` only; must not get access to ``organization``."""
    return org_profile_factory(
        other_organization,
        role=admin_role,
        locations=[other_org_location],
        job_title="Administrator",
    )


@pytest.fixture
def other_org_admin(other_org_admin_profile) -> User:
    return other_org_admin_profile.user


# API clients
# ------------------------------------------------------------------------------
@pytest.fixture
def api_client_factory():
    """``api_client_factory(user=None)`` -> ``APIClient``, authenticated if ``user``.

    Uses ``force_authenticate``, so no token is created and the authentication
    classes are bypassed; use ``rest_framework.authtoken`` directly to test those.
    """

    def make_client(user=None) -> APIClient:
        client = APIClient()
        if user is not None:
            client.force_authenticate(user=user)
        return client

    return make_client


@pytest.fixture
def anon_api_client(api_client_factory) -> APIClient:
    return api_client_factory()


@pytest.fixture
def api_client(api_client_factory, user) -> APIClient:
    """Authenticated as ``user`` (no organization profile)."""
    return api_client_factory(user)


@pytest.fixture
def admin_api_client(api_client_factory, org_admin) -> APIClient:
    """Authenticated as ``org_admin``."""
    return api_client_factory(org_admin)


@pytest.fixture
def member_api_client(api_client_factory, org_member) -> APIClient:
    """Authenticated as ``org_member``."""
    return api_client_factory(org_member)
