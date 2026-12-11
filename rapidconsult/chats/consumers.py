import json
import logging
from uuid import UUID

from django.utils import timezone
from channels.generic.websocket import JsonWebsocketConsumer
from asgiref.sync import async_to_sync

from rapidconsult.chats.api.serializers import MongoMessageSerializer
from rapidconsult.chats import presence
from rapidconsult.chats.events import (
    broadcast_new_message,
    enqueue_message_push,
    notification_group_name,
    presence_group_names_for_user,
    send_unread_count,
)
from rapidconsult.chats.presence import is_online, get_last_seen
from rapidconsult.chats.utils import (
    get_conversation,
    get_reply_target,
    get_total_unread_count,
    is_participant,
    update_user_conversation,
)
from rapidconsult.chats.models import Conversation, Message, User
from rapidconsult.chats.api.serializers import MessageSerializer
from rapidconsult.chats.mongo.models import Message as MongoMessage, UserConversation
from mongoengine.queryset.visitor import Q

logger = logging.getLogger(__name__)


class UUIDEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, UUID):
            return obj.hex
        return json.JSONEncoder.default(self, obj)


class SafeJsonMixin:
    """Ignore frames that are not a JSON object instead of crashing the socket."""

    def receive(self, text_data=None, bytes_data=None, **kwargs):
        if not text_data:
            return
        try:
            content = self.decode_json(text_data)
        except ValueError:
            return
        if not isinstance(content, dict):
            return
        self.receive_json(content, **kwargs)


class ChatConsumer(SafeJsonMixin, JsonWebsocketConsumer):
    """Legacy Postgres-backed chat. Kept working; new clients use ``VoxChatConsumer``."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = None
        self.conversation_name = None
        self.conversation = None

    def connect(self):
        self.user = self.scope.get("user")
        if self.user is None or not self.user.is_authenticated:
            self.close()
            return

        self.accept()
        self.conversation_name = self.scope['url_route']['kwargs']['conversation_name']
        self.conversation, _ = Conversation.objects.get_or_create(name=self.conversation_name)

        async_to_sync(self.channel_layer.group_add)(
            self.conversation_name,
            self.channel_name,
        )

        # Send last 50 messages
        messages = self.conversation.messages.all().order_by("-timestamp")[:50]
        message_count = self.conversation.messages.count()

        self.send_json({
            "type": "last_50_messages",
            "messages": MessageSerializer(messages, many=True).data,
            "message_count": message_count,
            "has_more": message_count > 50,
        })

        self.send_json({
            "type": "online_user_list",
            "users": [user.username for user in self.conversation.online.all()],
        })

        async_to_sync(self.channel_layer.group_send)(
            self.conversation_name,
            {
                "type": "user_join",
                "user": self.user.username,
            },
        )

        self.conversation.online.add(self.user)

        # Initial unread count
        unread_count = Message.objects.filter(to_user=self.user, read=False).count()
        self.send_json({
            "type": "unread_count",
            "unread_count": unread_count,
        })

    def disconnect(self, code):
        # ``conversation`` is only set once an authenticated user was accepted
        if self.conversation is not None:
            async_to_sync(self.channel_layer.group_send)(
                self.conversation_name,
                {
                    "type": "user_leave",
                    "user": self.user.username,
                },
            )
            self.conversation.online.remove(self.user)

        return super().disconnect(code)

    def receive_json(self, content, **kwargs):
        message_type = content.get("type")

        if message_type == "chat_message":
            message = Message.objects.create(
                from_user=self.user,
                to_user=self.get_message_receiver(),
                content=content.get("message", ""),
                conversation=self.conversation
            )

            async_to_sync(self.channel_layer.group_send)(
                self.conversation_name,
                {
                    "type": "chat_message_echo",
                    "name": content.get("name", ""),
                    "message": MessageSerializer(message).data,
                },
            )

        elif message_type == "typing":
            async_to_sync(self.channel_layer.group_send)(
                self.conversation_name,
                {
                    "type": "typing",
                    "user": self.user.username,
                    "typing": content.get("typing", False),
                },
            )

        elif message_type == "read_messages":
            # Mark all messages sent *to me* as read
            messages_to_me = self.conversation.messages.filter(to_user=self.user, read=False)

            for msg in messages_to_me:
                async_to_sync(self.channel_layer.group_send)(
                    self.conversation_name,
                    {
                        "type": "message_read",
                        "message_id": str(msg.id),
                    }
                )

            # Update unread count for user
            unread_count = Message.objects.filter(to_user=self.user, read=False).count()
            async_to_sync(self.channel_layer.group_send)(
                notification_group_name(self.user.id, self.user.username),
                {
                    "type": "unread_count",
                    "unread_count": unread_count,
                },
            )
            messages_to_me.update(read=True)

        elif message_type == "ping":
            # Reply to the sender only
            self.send_json({"type": "pong"})

        return super().receive_json(content, **kwargs)

    def get_message_receiver(self):
        usernames = self.conversation_name.split("__")
        for username in usernames:
            if username != self.user.username:
                # This is the receiver
                return User.objects.get(username=username)
        return User.objects.get_or_create(username="test")

    def chat_message_echo(self, event):
        self.send_json(event)

    def typing(self, event):
        self.send_json(event)

    def user_join(self, event):
        self.send_json(event)

    def user_leave(self, event):
        self.send_json(event)

    def unread_count(self, event):
        self.send_json(event)

    def pong(self, event):
        self.send_json(event)

    def message_read(self, event):
        self.send_json(event)

    @classmethod
    def encode_json(cls, content):
        return json.dumps(content, cls=UUIDEncoder)


class NotificationConsumer(SafeJsonMixin, JsonWebsocketConsumer):
    """Per-user socket: unread badge, new-message notifications and presence.

    Server -> client events:
      * ``{"type": "unread_count", "unread_count": N}`` on connect and whenever
        the user's total unread count changes.
      * ``{"type": "new_message_notification", "conversationId": ..., "message": {...}}``
        when another participant saves a message.
      * ``{"type": "user_status", "user_id": ..., "status": "online"|"offline"}``
        for users of the organizations this user belongs to.
      * ``{"type": "pong"}`` in reply to ``heartbeat`` / ``ping`` (sender only).
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = None
        self.notification_group_name = None
        self.presence_groups = []

    def connect(self):
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            self.close()
            return
        self.user = user
        self.accept()

        self.notification_group_name = notification_group_name(user.id, user.username)
        async_to_sync(self.channel_layer.group_add)(
            self.notification_group_name,
            self.channel_name,
        )

        # Presence updates are scoped to the user's organization(s)
        self.presence_groups = presence_group_names_for_user(user)
        for group in self.presence_groups:
            async_to_sync(self.channel_layer.group_add)(group, self.channel_name)

        # Register this connection; the user may have several tabs/devices open
        was_online = is_online(user.id)
        presence.add_connection(user.id, self.channel_name)
        if not was_online:
            self.broadcast_status("online")

        # Initial unread count (total across the user's Mongo conversations)
        self.send_json({
            "type": "unread_count",
            "unread_count": get_total_unread_count(user.id),
        })

    def disconnect(self, code):
        # Nothing was joined for a rejected (unauthenticated) connection
        if self.user is None or self.notification_group_name is None:
            return super().disconnect(code)

        async_to_sync(self.channel_layer.group_discard)(
            self.notification_group_name,
            self.channel_name,
        )

        # Offline only when this was the user's last open connection
        remaining = presence.remove_connection(self.user.id, self.channel_name)
        if remaining == 0:
            self.broadcast_status("offline")

        for group in self.presence_groups:
            async_to_sync(self.channel_layer.group_discard)(group, self.channel_name)
        return super().disconnect(code)

    def broadcast_status(self, status):
        for group in self.presence_groups:
            async_to_sync(self.channel_layer.group_send)(
                group,
                {
                    "type": "user_status",
                    "user_id": str(self.user.id),
                    "status": status,
                },
            )

    def receive_json(self, content, **kwargs):
        """
        Handle incoming messages from the frontend.
        Mainly used for heartbeats (ping).
        """
        msg_type = content.get("type")

        if msg_type == "heartbeat":
            was_online = is_online(self.user.id)
            presence.heartbeat(self.user.id, connection_id=self.channel_name)
            if not was_online:
                # The heartbeat had lapsed (e.g. a throttled background tab)
                self.broadcast_status("online")
            self.send_json({"type": "pong"})

        elif msg_type == "ping":
            self.send_json({"type": "pong"})

        return super().receive_json(content, **kwargs)

    def new_message_notification(self, event):
        self.send_json(event)

    def unread_count(self, event):
        self.send_json(event)

    def user_status(self, event):
        self.send_json(event)

    @classmethod
    def encode_json(cls, content):
        return json.dumps(content, cls=UUIDEncoder)


class VoxChatConsumer(SafeJsonMixin, JsonWebsocketConsumer):
    """Chat socket of one Mongo conversation. Participants only."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = None
        self.conversation_id = None
        self.conversation = None
        # Set for direct conversations only: the participant whose presence is shown
        self.other_user_id = None
        self.presence_groups = []
        self.joined = False

    def send_last_50_messages(self):
        last_msgs = MongoMessage.objects(conversationId=self.conversation_id).order_by("-timestamp")[:50]
        total_count = MongoMessage.objects(conversationId=self.conversation_id).count()
        has_more = total_count > 50
        serialized = [MongoMessageSerializer(msg).data for msg in reversed(last_msgs)]

        self.send_json({
            "type": "last_50_messages",
            "messages": serialized,
            "message_count": len(serialized),
            "has_more": has_more,
        })

    def send_error(self, code, message):
        self.send_json({"type": "error", "code": code, "message": message})

    def send_presence(self, user_id, status=None):
        if status is None:
            status = "online" if is_online(user_id) else "offline"
        self.send_json({
            "type": "presence",
            "user_id": str(user_id),
            "status": status,
            "last_seen": get_last_seen(user_id),
        })

    def handle_presence(self):
        """Presence is shown for the other participant of a direct conversation."""
        if self.conversation.type != "direct":
            return
        other = next(
            (p for p in self.conversation.participants if str(p.userId) != str(self.user.id)),
            None,
        )
        if other is None:
            return
        self.other_user_id = str(other.userId)

        # Immediately inform frontend about other participant's status
        self.send_presence(self.other_user_id)

        # Listen for presence updates of the user's organization(s)
        self.presence_groups = presence_group_names_for_user(self.user)
        for group in self.presence_groups:
            async_to_sync(self.channel_layer.group_add)(group, self.channel_name)

    def connect(self):
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            self.close()
            return
        self.user = user

        # Only participants may open the conversation. An unknown conversation is
        # refused the same way, before the handshake is accepted.
        conversation_id = str(self.scope["url_route"]["kwargs"]["conversation_id"])
        conversation = get_conversation(conversation_id)
        if not is_participant(conversation, user.id):
            self.close()
            return

        self.conversation_id = conversation_id
        self.conversation = conversation
        self.accept()

        async_to_sync(self.channel_layer.group_add)(
            self.conversation_id,
            self.channel_name,
        )
        self.joined = True
        self.track_viewer()

        # Sending last 50 messages
        self.send_last_50_messages()

        # Handle online/offline and last_seen
        self.handle_presence()

    def track_viewer(self):
        """Record that this user is looking at the conversation (used to skip pushes)."""
        try:
            presence.touch_conversation_viewer(self.conversation_id, self.user.id, self.channel_name)
        except Exception:
            logger.exception("Could not record the viewer of conversation %s.", self.conversation_id)

    def disconnect(self, code):
        if self.joined:
            async_to_sync(self.channel_layer.group_discard)(
                self.conversation_id,
                self.channel_name,
            )
            for group in self.presence_groups:
                async_to_sync(self.channel_layer.group_discard)(group, self.channel_name)
            try:
                presence.remove_conversation_viewer(self.conversation_id, self.user.id, self.channel_name)
            except Exception:
                logger.exception("Could not remove the viewer of conversation %s.", self.conversation_id)
        return super().disconnect(code)

    def save_message(self, content):
        # The conversation comes from the URL this socket was opened on, never from
        # the payload. Membership is re-checked: the user may have been removed
        # from the conversation since connecting.
        conversation = get_conversation(self.conversation_id)
        if not is_participant(conversation, self.user.id):
            self.send_error("not_participant", "You are not a participant of this conversation.")
            self.close(code=4403)
            return
        self.conversation = conversation

        text = content.get("content")
        if not isinstance(text, str) or not text.strip():
            self.send_error("empty_message", "Message must have text.")
            return

        replied_to_message = None
        if content.get("replyTo"):
            replied_to_message = get_reply_target(self.conversation_id, content["replyTo"])
            if replied_to_message is None:
                self.send_error("reply_not_found", "The message being replied to was not found.")
                return

        msg = MongoMessage(
            conversationId=self.conversation_id,
            senderId=str(self.user.id),
            senderName=str(self.user.name),
            content=text,
            # Files go through /api/save-message/; system and consult messages are server-made
            type="text",
            timestamp=timezone.now(),
            replyTo=replied_to_message,
            # Server-side values, not the client's
            locationId=conversation.locationId,
            organizationId=conversation.organizationId,
        )
        msg.save()

        # Update user conversation
        update_user_conversation(msg)

        # chat_message_echo to the conversation, new_message_notification + unread_count
        # to the other participants' notification sockets
        broadcast_new_message(msg, conversation)

        # Push notification (Celery), skipping users who have this conversation open
        enqueue_message_push(msg, conversation, self.user)

        # Updating lastReadAt for the user, user read the messages before he sent the message
        self.update_last_read_at()

    def typing_status(self, content):
        status = content.get("status")
        async_to_sync(self.channel_layer.group_send)(
            self.conversation_id,
            {
                "type": "typing",
                "userId": str(self.user.id),
                "username": str(self.user.name),
                "conversationId": self.conversation_id,
                "status": status,
            },
        )

    def update_last_read_at(self):
        now = timezone.now()

        # Update UserConversation doc
        UserConversation.objects(
            userId=str(self.user.id), conversationId=self.conversation_id
        ).update_one(set__lastReadAt=now, set__unreadCount=0)

        # Update the message readBy till now
        MongoMessage.objects(
            Q(conversationId=self.conversation_id) &
            Q(timestamp__lte=now) &
            Q(readBy__not__elemMatch={"userId": self.user.id})
        ).update(
            add_to_set__readBy={"userId": self.user.id, "readAt": now}
        )

        # Broadcast back to group (so other clients of this user or admins know)
        async_to_sync(self.channel_layer.group_send)(
            self.conversation_id,
            {
                "type": "last_read_update",
                "userId": str(self.user.id),
                "conversationId": self.conversation_id,
                "lastReadAt": now.isoformat(),
            },
        )

        # Broadcast user details who read the message
        async_to_sync(self.channel_layer.group_send)(
            self.conversation_id,
            {
                "type": "message_read_by_user",
                "userId": str(self.user.id),
                "userName": str(self.user.name),
                "conversationId": self.conversation_id,
                "readAt": now.isoformat(),
            },
        )

        # Ack to the same client (so UI updates divider)
        self.send_json({
            "type": "read_messages_ack",
            "conversationId": self.conversation_id,
            "lastReadAt": now.isoformat(),
        })

        # The user's total unread count changed: update the badge on all their sockets
        send_unread_count(self.user.id, self.user.username)

    def receive_json(self, content, **kwargs):
        message_type = content.get("type")

        # Any activity keeps this socket counted as viewing the conversation
        self.track_viewer()

        if message_type == "chat_message":
            self.save_message(content)

        elif message_type == "typing":
            self.typing_status(content)

        elif message_type == "presence_updates":
            # A client may ask for the other participant's status. The answer is
            # the server's own view and goes to the asker only; clients cannot
            # announce someone else's presence.
            if self.other_user_id is not None:
                self.send_presence(self.other_user_id)

        elif message_type == "read_messages":
            self.update_last_read_at()

        elif message_type == "ping":
            # Connection check: reply to the sender only
            self.send_json({"type": "pong"})

        return super().receive_json(content, **kwargs)

    # --- Presence handler ---
    def user_status(self, event):
        """
        Handles presence updates (online/offline) of the organization's users;
        only the other participant's are passed on to the client.
        """
        user_id = str(event.get("user_id"))
        if self.other_user_id is None or user_id != self.other_user_id:
            return
        self.send_presence(user_id, status=event.get("status"))

    def chat_message_echo(self, event):
        self.send_json(event)

    def typing(self, event):
        self.send_json(event)

    def user_join(self, event):
        self.send_json(event)

    def user_leave(self, event):
        self.send_json(event)

    def unread_count(self, event):
        self.send_json(event)

    def pong(self, event):
        self.send_json(event)

    def message_read(self, event):
        self.send_json(event)

    def presence(self, event):
        self.send_json(event)

    def last_read_update(self, event):
        self.send_json(event)

    def message_read_by_user(self, event):
        self.send_json(event)

    @classmethod
    def encode_json(cls, content):
        return json.dumps(content, cls=UUIDEncoder)
