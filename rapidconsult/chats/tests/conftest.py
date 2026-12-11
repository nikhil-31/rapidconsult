"""Fixtures for the chat tests.

Needs Postgres, Mongo (see rapidconsult/conftest.py) and Redis: presence is
stored in Redis through ``rapidconsult.chats.presence`` (``REDIS_URL``). The
channel layer is the in-memory one from ``config.settings.test``.
"""

from unittest import mock

import pytest
from channels.layers import channel_layers
from rest_framework.authtoken.models import Token

from rapidconsult.chats import presence
from rapidconsult.chats.api.mongo import create_direct_message_conv
from rapidconsult.chats.api.mongo import create_group_chat
from rapidconsult.chats.mongo.models import Message as MongoMessage
from rapidconsult.chats.utils import update_user_conversation


def _delete_presence_keys():
    keys = list(presence.r.scan_iter("presence:*"))
    if keys:
        presence.r.delete(*keys)


@pytest.fixture(autouse=True)
def _clean_presence():
    """Presence lives in Redis, outside any test transaction."""
    _delete_presence_keys()
    yield
    _delete_presence_keys()


@pytest.fixture(autouse=True)
def _fresh_channel_layer():
    """The in-memory layer keeps groups (and event-loop bound queues) between tests."""
    channel_layers.backends.clear()
    yield
    channel_layers.backends.clear()


@pytest.fixture(autouse=True)
def push_delay():
    """``send_message_push.delay`` as called by the chat code; never hits a broker."""
    with mock.patch("rapidconsult.chats.events.send_message_push.delay") as delay:
        yield delay


@pytest.fixture
def colleague_profile(org_profile_factory, organization, location, member_role):
    """A second non-admin member of ``organization``, allowed in ``location``."""
    return org_profile_factory(organization, role=member_role, locations=[location])


@pytest.fixture
def colleague(colleague_profile):
    return colleague_profile.user


@pytest.fixture
def third_member(org_profile_factory, organization, location, member_role):
    """A member of ``organization`` who takes part in no conversation."""
    return org_profile_factory(organization, role=member_role, locations=[location]).user


@pytest.fixture
def org_params(organization, location):
    return {"organization_id": str(organization.id), "location_id": str(location.id)}


@pytest.fixture
def direct_conversation(org_member, colleague, organization, location):
    """Direct conversation between ``org_member`` and ``colleague``."""
    return create_direct_message_conv(
        str(org_member.id),
        str(colleague.id),
        organization_id=str(organization.id),
        location_id=str(location.id),
    )


@pytest.fixture
def group_conversation(org_member, colleague, org_admin, organization, location):
    """Group of ``org_member`` (owner), ``colleague`` and ``org_admin``."""
    return create_group_chat(
        created_by_id=str(org_member.id),
        name="Ward 5",
        description="",
        member_ids=[str(colleague.id), str(org_admin.id)],
        location_id=str(location.id),
        organization_id=str(organization.id),
        unit_id="0",
    )


@pytest.fixture
def message_factory():
    """``message_factory(conversation, sender, content="hi", **fields)`` -> saved message.

    Also updates the ``UserConversation`` rows (last message, unread counts) the
    way the real save paths do.
    """

    def make_message(conversation, sender, content="hi", **fields):
        from django.utils import timezone

        msg = MongoMessage.objects.create(
            conversationId=str(conversation.id),
            senderId=str(sender.id),
            senderName=str(sender.name),
            content=content,
            type=fields.pop("type", "text"),
            timestamp=timezone.now(),
            **fields,
        )
        update_user_conversation(msg)
        return msg

    return make_message


@pytest.fixture
def token_factory(db):
    def make_token(user) -> str:
        return Token.objects.get_or_create(user=user)[0].key

    return make_token
