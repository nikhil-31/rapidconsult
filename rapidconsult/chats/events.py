"""Real-time side effects of the Mongo chat: socket events and push.

Used by both ways a message can be saved (the ``VoxChatConsumer`` websocket and
the ``/api/save-message/`` REST endpoint) so they emit exactly the same events.

Events sent to a user's notification socket (group ``<username>__notifications``,
see ``NotificationConsumer``):

* ``{"type": "new_message_notification", "conversationId": ..., "message": {...}}``
  to every participant except the sender when a message is saved. ``message`` is
  the ``MongoMessageSerializer`` payload, the same one ``chat_message_echo``
  carries on the chat socket.
* ``{"type": "unread_count", "unread_count": N}`` whenever the user's total
  unread count changes; ``N`` is the total across all their conversations.
"""

import logging
import re

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth import get_user_model

from rapidconsult.chats import presence
from rapidconsult.chats.api.serializers import MongoMessageSerializer
from rapidconsult.chats.utils import get_total_unread_count
from rapidconsult.notifications.tasks import send_message_push

logger = logging.getLogger(__name__)

# Channels group names: ASCII alphanumerics, hyphens, underscores or periods, < 100 chars.
_GROUP_NAME_RE = re.compile(r"^[a-zA-Z0-9._-]+$")
_GROUP_NAME_MAX_LENGTH = 99

PUSH_BODY_MAX_LENGTH = 100


def notification_group_name(user_id, username) -> str:
    """Group of a user's notification sockets: ``<username>__notifications``.

    Usernames may contain characters Channels does not allow in a group name
    (``@``, ``+``); those users get ``user_<id>__notifications`` instead.
    """
    name = f"{username}__notifications"
    if _GROUP_NAME_RE.match(name) and len(name) <= _GROUP_NAME_MAX_LENGTH:
        return name
    return f"user_{user_id}__notifications"


def presence_group_name(organization_id) -> str:
    """Group that receives online/offline events of one organization's users."""
    return f"presence_updates_org_{organization_id}"


def presence_group_names_for_user(user) -> list[str]:
    organization_ids = (
        user.org_profiles.exclude(organization__isnull=True)
        .values_list("organization_id", flat=True)
        .distinct()
    )
    return [presence_group_name(organization_id) for organization_id in organization_ids]


def _group_send(group, event):
    async_to_sync(get_channel_layer().group_send)(group, event)


def send_unread_count(user_id, username):
    """Send the user's current total unread count to their notification sockets."""
    _group_send(
        notification_group_name(user_id, username),
        {"type": "unread_count", "unread_count": get_total_unread_count(user_id)},
    )


def _recipient_users(conversation, sender_id):
    """``(id, username)`` of the conversation's participants other than the sender."""
    sender_id = str(sender_id)
    participant_ids = {
        str(p.userId) for p in conversation.participants if p.userId is not None
    } - {sender_id}
    numeric_ids = [int(user_id) for user_id in participant_ids if user_id.isdigit()]
    if not numeric_ids:
        return []
    return list(
        get_user_model().objects.filter(id__in=numeric_ids).values_list("id", "username")
    )


def broadcast_new_message(msg, conversation, serialized=None):
    """Tell everyone concerned that ``msg`` was saved in ``conversation``.

    * ``chat_message_echo`` to the conversation's chat sockets;
    * ``new_message_notification`` followed by ``unread_count`` to the
      notification sockets of every participant except the sender.

    Call it after ``update_user_conversation(msg)`` so the unread counts are
    already incremented. Returns the serialized message.
    """
    if serialized is None:
        serialized = MongoMessageSerializer(msg).data
    conversation_id = str(conversation.id)

    _group_send(conversation_id, {"type": "chat_message_echo", "message": serialized})

    for user_id, username in _recipient_users(conversation, msg.senderId):
        try:
            _group_send(
                notification_group_name(user_id, username),
                {
                    "type": "new_message_notification",
                    "conversationId": conversation_id,
                    "message": serialized,
                },
            )
            send_unread_count(user_id, username)
        except Exception:
            # One recipient must not stop the others (or the save) from going through.
            logger.exception(
                "Could not notify user %s about a message in conversation %s.",
                user_id,
                conversation_id,
            )
    return serialized


def enqueue_message_push(msg, conversation, sender):
    """Queue the push notification for a saved message.

    The task (``notifications.tasks.send_message_push``) drops the sender and
    anyone who muted the conversation; users who currently have this
    conversation open on a chat socket are excluded here. A failure to enqueue
    (e.g. the broker is down) is logged and swallowed: the message is already
    saved and must not fail because of it.
    """
    conversation_id = str(conversation.id)
    # Receivers of a direct message see the sender's name; group members see the group name
    if conversation.type == "group":
        conversation_name = conversation.name or "Group chat"
    else:
        conversation_name = sender.name
    title = f"New message from {sender.name}"
    body = msg.content[:PUSH_BODY_MAX_LENGTH] if msg.content else "Sent a file"
    data = {"conversation_id": conversation_id, "conversation_name": conversation_name}

    try:
        viewer_ids = presence.get_conversation_viewer_ids(conversation_id)
    except Exception:
        # Without presence data nobody is excluded: an extra push beats a missed one.
        logger.exception("Could not read the viewers of conversation %s.", conversation_id)
        viewer_ids = set()
    exclude_user_ids = sorted(
        int(user_id)
        for user_id in viewer_ids
        if user_id.isdigit() and int(user_id) != sender.id
    )

    try:
        send_message_push.delay(
            conversation_id, sender.id, title, body, data, exclude_user_ids
        )
    except Exception:
        logger.exception(
            "Could not enqueue the push for conversation %s.", conversation_id
        )
