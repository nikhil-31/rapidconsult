from django.utils import timezone
from .mongo.models import UserConversation, Message, LastMessageInfo


def update_user_conversation(msg: Message):
    now = timezone.now()

    # # Reset unread count for sender
    # UserConversation.objects(
    #     userId=sender_id,
    #     conversationId=conversation_id
    # ).update_one(
    #     set__unreadCount=0,
    #     set__updatedAt=now
    # )

    last_message_info = LastMessageInfo(
        messageId=str(msg.id),
        content=msg.content,
        senderId=msg.senderId,
        senderName=msg.senderName,
        timestamp=msg.timestamp,
        type=msg.type,
    )

    # Update all UserConversations tied to this conversation
    UserConversation.objects(conversationId=msg.conversationId).update(
        set__lastMessage=last_message_info,
        set__updatedAt=timezone.now()
    )

    # Increment unread count for all others
    UserConversation.objects(
        conversationId=msg.conversationId, userId__ne=msg.senderId
    ).update(inc__unreadCount=1, set__updatedAt=now)


def get_conversation(conversation_id):
    """Return the Mongo ``Conversation`` or ``None`` (also for a malformed id)."""
    # Imported here: ``bson`` / mongoengine errors are only needed for this lookup.
    from bson import ObjectId
    from mongoengine.errors import ValidationError as MongoValidationError

    from .mongo.models import Conversation

    conversation_id = str(conversation_id or "")
    if not ObjectId.is_valid(conversation_id):
        return None
    try:
        return Conversation.objects(id=conversation_id).first()
    except MongoValidationError:
        return None


def is_participant(conversation, user_id) -> bool:
    """True when the SQL user id is one of the conversation's participants."""
    if conversation is None or user_id is None:
        return False
    user_id = str(user_id)
    return any(str(p.userId) == user_id for p in conversation.participants)


def get_total_unread_count(user_id) -> int:
    """Total unread messages of a user across all their Mongo conversations.

    Sums the same per-conversation ``UserConversation.unreadCount`` the inbox
    list (``/api/active-conversations/``) returns.
    """
    return int(UserConversation.objects(userId=str(user_id)).sum("unreadCount") or 0)


def get_reply_target(conversation_id, message_id):
    """Return the message being replied to, or ``None`` when it does not exist
    in that conversation (or the id is malformed)."""
    from bson import ObjectId

    message_id = str(message_id or "")
    if not ObjectId.is_valid(message_id):
        return None
    return Message.objects(id=message_id, conversationId=str(conversation_id)).first()
