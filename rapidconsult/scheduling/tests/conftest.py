"""Fixtures for the scheduling API tests (on top of rapidconsult/conftest.py)."""

from unittest import mock

import pytest

from rapidconsult.scheduling.models import Department
from rapidconsult.scheduling.models import Unit


@pytest.fixture
def unit(department) -> Unit:
    return Unit.objects.create(name="Cath Lab", department=department)


@pytest.fixture
def other_org_department(other_org_location) -> Department:
    return Department.objects.create(name="Other Cardiology", location=other_org_location)


@pytest.fixture
def other_org_unit(other_org_department) -> Unit:
    return Unit.objects.create(name="Other Cath Lab", department=other_org_department)


@pytest.fixture
def other_org_client(api_client_factory, other_org_admin):
    """Authenticated as the admin of ``other_organization``."""
    return api_client_factory(other_org_admin)


@pytest.fixture
def superuser_client(api_client_factory, django_user_model):
    superuser = django_user_model.objects.create_superuser(
        username="root", email="root@example.com", password="Zx9!vortex-Lamp-42",  # noqa: S106
    )
    return api_client_factory(superuser)


@pytest.fixture
def chat_mocks():
    """Replace the Mongo chat helpers the scheduling views call, and expose the mocks."""
    base = "rapidconsult.scheduling.api.views."
    with (
        mock.patch(base + "create_group_chat") as create_group_chat,
        mock.patch(base + "add_user_to_group_chat") as add_user_to_group_chat,
        mock.patch(base + "remove_user_from_group_chat") as remove_user_from_group_chat,
        mock.patch(base + "handle_consult_update_system_message") as consult_message,
    ):
        yield mock.Mock(
            create_group_chat=create_group_chat,
            add_user_to_group_chat=add_user_to_group_chat,
            remove_user_from_group_chat=remove_user_from_group_chat,
            handle_consult_update_system_message=consult_message,
        )
