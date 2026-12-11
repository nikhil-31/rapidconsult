"""Websocket consumers, driven through the real ASGI stack
(``TokenAuthMiddleware`` + the URL router) with ``WebsocketCommunicator``.

The tests are transactional: the consumers run in another thread and must see
the rows the fixtures committed.
"""

import pytest
import pytest_asyncio
from asgiref.sync import sync_to_async
from bson import ObjectId
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator

from config.routing import websocket_urlpatterns
from rapidconsult.chats import presence
from rapidconsult.chats.middleware import TokenAuthMiddleware
from rapidconsult.chats.mongo.models import Message as MongoMessage
from rapidconsult.chats.mongo.models import UserConversation

pytestmark = [pytest.mark.asyncio, pytest.mark.django_db(transaction=True)]

application = TokenAuthMiddleware(URLRouter(websocket_urlpatterns))


class Socket:
    """Small wrapper around ``WebsocketCommunicator``."""

    def __init__(self, path, token=None):
        url = f"{path}?token={token}" if token is not None else path
        self.communicator = WebsocketCommunicator(application, url)
        self.connected = False
        self.closed = False

    async def connect(self):
        self.connected, _ = await self.communicator.connect()
        return self.connected

    async def send(self, payload):
        await self.communicator.send_json_to(payload)

    async def send_text(self, text):
        await self.communicator.send_to(text_data=text)

    async def receive(self, timeout=2):
        return await self.communicator.receive_json_from(timeout=timeout)

    async def receive_type(self, event_type, timeout=2):
        """Next event of the given type; other events before it are skipped."""
        while True:
            event = await self.receive(timeout=timeout)
            if event["type"] == event_type:
                return event

    async def drain(self, wait=0.2):
        """Everything already sent or arriving within ``wait`` seconds.

        Uses ``receive_nothing``: a ``receive`` that times out cancels the
        consumer, which would end the connection under test.
        """
        events = []
        while not await self.communicator.receive_nothing(timeout=wait):
            events.append(await self.receive())
        return events

    async def close(self):
        """Disconnect; also for a refused connection, so its consumer task ends
        (and ``disconnect()`` of a never-accepted consumer gets exercised)."""
        if not self.closed:
            self.closed = True
            self.connected = False
            await self.communicator.disconnect()


@pytest_asyncio.fixture
async def open_socket(token_factory):
    """``await open_socket(path, user)`` -> connected ``Socket``; closed at teardown.

    Connects with ``user``'s DRF token, or with the literal ``token`` when given
    (``None`` = no ``?token`` at all).
    """
    sockets = []

    async def _open(path, user=None, expect_connected=True, **kwargs):
        if "token" in kwargs:
            token = kwargs["token"]
        else:
            token = await sync_to_async(token_factory)(user)
        socket = Socket(path, token)
        sockets.append(socket)
        connected = await socket.connect()
        assert connected is expect_connected
        return socket

    yield _open
    for socket in sockets:
        await socket.close()


def chat_path(conversation):
    return f"/voxchats/{conversation.id}/"


NOTIFICATIONS = "/notifications/"


# Authentication and participant checks
# ------------------------------------------------------------------------------
class TestChatSocketAccess:
    async def test_participant_connects_and_gets_history(
        self, open_socket, direct_conversation, org_member, colleague, message_factory,
    ):
        message_factory(direct_conversation, colleague, "hello")

        socket = await open_socket(chat_path(direct_conversation), org_member)

        history = await socket.receive()
        assert history["type"] == "last_50_messages"
        assert [m["content"] for m in history["messages"]] == ["hello"]
        assert history["message_count"] == 1
        assert history["has_more"] is False

        # then the other participant's presence
        assert await socket.receive() == {
            "type": "presence",
            "user_id": str(colleague.id),
            "status": "offline",
            "last_seen": None,
        }

    async def test_non_participant_is_refused_and_gets_no_messages(
        self, open_socket, direct_conversation, third_member, colleague, message_factory,
    ):
        message_factory(direct_conversation, colleague, "private")

        await open_socket(
            chat_path(direct_conversation), third_member, expect_connected=False,
        )

        assert presence.get_conversation_viewer_ids(
            str(direct_conversation.id), require_online=False,
        ) == set()

    async def test_user_of_another_org_is_refused(
        self, open_socket, direct_conversation, other_org_admin,
    ):
        await open_socket(
            chat_path(direct_conversation), other_org_admin, expect_connected=False,
        )

    @pytest.mark.parametrize("conversation_id", [str(ObjectId()), "not-an-object-id"])
    async def test_unknown_conversation_is_refused(
        self, open_socket, org_member, conversation_id,
    ):
        await open_socket(
            f"/voxchats/{conversation_id}/", org_member, expect_connected=False,
        )

    @pytest.mark.parametrize("token", [None, "", "not-a-real-token"])
    @pytest.mark.parametrize("path", ["chat", NOTIFICATIONS, "/chats/alice__bob/"])
    async def test_missing_or_invalid_token_is_refused(
        self, open_socket, direct_conversation, path, token,
    ):
        if path == "chat":
            path = chat_path(direct_conversation)
        await open_socket(path, token=token, expect_connected=False)


# Messages over the chat socket
# ------------------------------------------------------------------------------
class TestChatSocketMessages:
    async def test_message_is_saved_in_the_sockets_conversation_with_server_side_org(
        self, open_socket, direct_conversation, group_conversation, org_member,
        organization, location,
    ):
        socket = await open_socket(chat_path(direct_conversation), org_member)

        # The client claims another conversation, organization and location
        await socket.send({
            "type": "chat_message",
            "conversationId": str(group_conversation.id),
            "content": "hello",
            "messageType": "system",
            "organizationId": "999",
            "locationId": "999",
        })
        echo = await socket.receive_type("chat_message_echo")

        message = echo["message"]
        assert message["conversationId"] == str(direct_conversation.id)
        assert message["senderId"] == str(org_member.id)
        assert message["content"] == "hello"
        assert message["type"] == "text"
        assert message["organizationId"] == str(organization.id)
        assert message["locationId"] == str(location.id)

        saved = await sync_to_async(list)(MongoMessage.objects.all())
        assert [m.conversationId for m in saved] == [str(direct_conversation.id)]

    async def test_other_participant_gets_notification_then_unread_count(
        self, open_socket, direct_conversation, org_member, colleague, push_delay,
    ):
        notifications = await open_socket(NOTIFICATIONS, colleague)
        assert await notifications.receive() == {"type": "unread_count", "unread_count": 0}
        sender_notifications = await open_socket(NOTIFICATIONS, org_member)
        assert await sender_notifications.receive() == {"type": "unread_count", "unread_count": 0}
        await notifications.drain()  # user_status of the sender coming online

        chat = await open_socket(chat_path(direct_conversation), org_member)
        await chat.send({"type": "chat_message", "content": "hello"})
        echo = await chat.receive_type("chat_message_echo")

        assert await notifications.receive() == {
            "type": "new_message_notification",
            "conversationId": str(direct_conversation.id),
            "message": echo["message"],
        }
        assert await notifications.receive() == {"type": "unread_count", "unread_count": 1}

        # The sender gets no new_message_notification; sending marks their side read
        sender_events = await sender_notifications.drain()
        assert [e["type"] for e in sender_events if e["type"] != "user_status"] == ["unread_count"]
        assert sender_events[-1] == {"type": "unread_count", "unread_count": 0}

        # Push is queued; the receiver is not viewing the conversation, so nobody is excluded
        push_delay.assert_called_once_with(
            str(direct_conversation.id),
            org_member.id,
            f"New message from {org_member.name}",
            "hello",
            {"conversation_id": str(direct_conversation.id), "conversation_name": org_member.name},
            [],
        )

    async def test_receiver_viewing_the_conversation_is_excluded_from_the_push(
        self, open_socket, direct_conversation, org_member, colleague, push_delay,
    ):
        # colleague is online (notification socket) and has the conversation open
        await open_socket(NOTIFICATIONS, colleague)
        await open_socket(chat_path(direct_conversation), colleague)

        chat = await open_socket(chat_path(direct_conversation), org_member)
        await chat.send({"type": "chat_message", "content": "hello"})
        await chat.receive_type("chat_message_echo")

        assert push_delay.call_args.args[5] == [colleague.id]

    async def test_viewer_is_forgotten_when_the_chat_socket_closes(
        self, open_socket, direct_conversation, org_member, colleague, push_delay,
    ):
        await open_socket(NOTIFICATIONS, colleague)
        colleague_chat = await open_socket(chat_path(direct_conversation), colleague)
        await colleague_chat.close()

        chat = await open_socket(chat_path(direct_conversation), org_member)
        await chat.send({"type": "chat_message", "content": "hello"})
        await chat.receive_type("chat_message_echo")

        assert push_delay.call_args.args[5] == []

    async def test_failed_push_enqueue_does_not_break_the_socket(
        self, open_socket, direct_conversation, org_member, push_delay,
    ):
        push_delay.side_effect = ConnectionError("broker down")
        chat = await open_socket(chat_path(direct_conversation), org_member)

        await chat.send({"type": "chat_message", "content": "hello"})
        await chat.receive_type("chat_message_echo")
        await chat.send({"type": "ping"})

        assert await chat.receive_type("pong") == {"type": "pong"}

    async def test_reading_messages_resets_the_unread_count(
        self, open_socket, direct_conversation, org_member, colleague, message_factory,
    ):
        message_factory(direct_conversation, org_member, "one")
        message_factory(direct_conversation, org_member, "two")

        notifications = await open_socket(NOTIFICATIONS, colleague)
        assert await notifications.receive() == {"type": "unread_count", "unread_count": 2}

        sender_chat = await open_socket(chat_path(direct_conversation), org_member)
        await sender_chat.drain()
        chat = await open_socket(chat_path(direct_conversation), colleague)
        await chat.send({"type": "read_messages"})

        ack = await chat.receive_type("read_messages_ack")
        assert ack["conversationId"] == str(direct_conversation.id)
        assert ack["lastReadAt"]
        assert await notifications.receive_type("unread_count") == {
            "type": "unread_count", "unread_count": 0,
        }

        # The sender's open chat is told who read up to when
        last_read = await sender_chat.receive_type("last_read_update")
        assert last_read == {
            "type": "last_read_update",
            "userId": str(colleague.id),
            "conversationId": str(direct_conversation.id),
            "lastReadAt": ack["lastReadAt"],
        }
        read_by = await sender_chat.receive_type("message_read_by_user")
        assert read_by == {
            "type": "message_read_by_user",
            "userId": str(colleague.id),
            "userName": str(colleague.name),
            "conversationId": str(direct_conversation.id),
            "readAt": ack["lastReadAt"],
        }

        row = await sync_to_async(
            lambda: UserConversation.objects.get(
                userId=str(colleague.id), conversationId=str(direct_conversation.id),
            ),
        )()
        assert row.unreadCount == 0

    async def test_unknown_reply_to_is_an_error_event_and_nothing_is_saved(
        self, open_socket, direct_conversation, org_member,
    ):
        chat = await open_socket(chat_path(direct_conversation), org_member)

        await chat.send({"type": "chat_message", "content": "re", "replyTo": str(ObjectId())})

        error = await chat.receive_type("error")
        assert error["code"] == "reply_not_found"
        assert await sync_to_async(MongoMessage.objects.count)() == 0

    async def test_ping_is_answered_to_the_sender_only(
        self, open_socket, direct_conversation, org_member, colleague,
    ):
        chat = await open_socket(chat_path(direct_conversation), org_member)
        other = await open_socket(chat_path(direct_conversation), colleague)
        await chat.drain()
        await other.drain()

        await chat.send({"type": "ping"})

        assert await chat.receive() == {"type": "pong"}
        assert await other.drain() == []

    async def test_frames_without_a_type_or_that_are_not_json_objects_are_ignored(
        self, open_socket, direct_conversation, org_member,
    ):
        chat = await open_socket(chat_path(direct_conversation), org_member)
        await chat.drain()

        await chat.send({"content": "no type"})
        await chat.send_text("this is not json")
        await chat.send_text("[1, 2, 3]")
        await chat.send({"type": "typing"})  # no status
        await chat.send({"type": "ping"})

        assert await chat.receive_type("pong") == {"type": "pong"}

    async def test_client_cannot_announce_someone_elses_presence(
        self, open_socket, direct_conversation, org_member, colleague,
    ):
        chat = await open_socket(chat_path(direct_conversation), org_member)
        other = await open_socket(chat_path(direct_conversation), colleague)
        await chat.drain()
        await other.drain()

        await chat.send({"type": "presence_updates", "user_id": str(colleague.id), "status": "online"})

        # Answered with the server's own view, to the asker only
        assert await chat.receive() == {
            "type": "presence",
            "user_id": str(colleague.id),
            "status": "offline",
            "last_seen": None,
        }
        assert await other.drain() == []


# Notification socket
# ------------------------------------------------------------------------------
class TestNotificationSocket:
    async def test_connect_sends_the_total_unread_count(
        self, open_socket, direct_conversation, group_conversation,
        org_member, colleague, org_admin, message_factory,
    ):
        message_factory(direct_conversation, colleague, "dm 1")
        message_factory(direct_conversation, colleague, "dm 2")
        message_factory(group_conversation, org_admin, "group 1")

        socket = await open_socket(NOTIFICATIONS, org_member)

        assert await socket.receive() == {"type": "unread_count", "unread_count": 3}

    async def test_heartbeat_and_ping_are_answered_with_pong(
        self, open_socket, org_member, colleague,
    ):
        socket = await open_socket(NOTIFICATIONS, org_member)
        other = await open_socket(NOTIFICATIONS, colleague)
        await socket.drain()
        await other.drain()

        await socket.send({"type": "heartbeat"})
        assert await socket.receive() == {"type": "pong"}
        await socket.send({"type": "ping"})
        assert await socket.receive() == {"type": "pong"}
        await socket.send({"no": "type"})
        await socket.send({"type": "ping"})
        assert await socket.receive() == {"type": "pong"}

        assert await other.drain() == []

    async def test_user_stays_online_until_the_last_connection_closes(
        self, open_socket, org_member, colleague,
    ):
        watcher = await open_socket(NOTIFICATIONS, colleague)
        await watcher.drain()

        first = await open_socket(NOTIFICATIONS, org_member)
        second = await open_socket(NOTIFICATIONS, org_member)
        # connect() has finished once the initial unread_count arrived
        await first.receive_type("unread_count")
        await second.receive_type("unread_count")
        assert presence.connection_count(org_member.id) == 2
        assert await watcher.drain() == [
            {"type": "user_status", "user_id": str(org_member.id), "status": "online"},
        ]

        await first.close()
        assert presence.is_online(org_member.id)
        assert await watcher.drain() == []

        await second.close()
        assert not presence.is_online(org_member.id)
        assert await watcher.drain() == [
            {"type": "user_status", "user_id": str(org_member.id), "status": "offline"},
        ]

    async def test_presence_is_not_sent_to_other_organizations(
        self, open_socket, org_member, other_org_admin,
    ):
        outsider = await open_socket(NOTIFICATIONS, other_org_admin)
        await outsider.drain()

        socket = await open_socket(NOTIFICATIONS, org_member)
        await socket.close()

        assert await outsider.drain() == []


# Presence on the chat socket
# ------------------------------------------------------------------------------
class TestChatSocketPresence:
    async def test_only_the_other_participants_status_is_forwarded(
        self, open_socket, direct_conversation, org_member, colleague, third_member,
    ):
        chat = await open_socket(chat_path(direct_conversation), org_member)
        await chat.drain()

        # Someone else of the same organization comes online: not this chat's business
        await open_socket(NOTIFICATIONS, third_member)
        assert await chat.drain() == []

        colleague_socket = await open_socket(NOTIFICATIONS, colleague)
        online = await chat.receive()
        assert online["type"] == "presence"
        assert online["user_id"] == str(colleague.id)
        assert online["status"] == "online"

        await colleague_socket.close()
        offline = await chat.receive()
        assert offline["type"] == "presence"
        assert offline["user_id"] == str(colleague.id)
        assert offline["status"] == "offline"
        # last seen of the user the event is about
        assert offline["last_seen"] == presence.get_last_seen(colleague.id)
        assert offline["last_seen"] is not None

    async def test_group_conversation_connects_without_presence(
        self, open_socket, group_conversation, org_member, colleague,
    ):
        chat = await open_socket(chat_path(group_conversation), org_member)
        assert [e["type"] for e in await chat.drain()] == ["last_50_messages"]

        await open_socket(NOTIFICATIONS, colleague)
        assert await chat.drain() == []
