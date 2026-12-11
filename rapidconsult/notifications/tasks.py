import logging

from celery import shared_task
from django.contrib.auth import get_user_model
from django.db import InterfaceError, OperationalError
from mongoengine.errors import ValidationError as MongoValidationError
from pymongo.errors import PyMongoError

from .providers import FCM_MAX_TOKENS_PER_BATCH, chunked
from .services import PROVIDER_DEVICE_TYPES, deliver, tokens_for_users

logger = logging.getLogger(__name__)

# Tokens handled by one ``deliver_push_batch`` task. FCM caps a multicast
# message at 500 tokens. APNs is sent one request per token, so its batches are
# kept small enough to finish inside the Celery soft time limit.
BATCH_SIZES = {
    "fcm": FCM_MAX_TOKENS_PER_BATCH,
    "apns": 100,
}

MAX_RETRIES = 5
RETRY_BASE_SECONDS = 30
RETRY_MAX_SECONDS = 600


def _retry_countdown(retries):
    """Exponential backoff: 30s, 60s, 120s, ... capped at 10 minutes."""
    return min(RETRY_BASE_SECONDS * (2 ** retries), RETRY_MAX_SECONDS)


def resolve_recipient_user_ids(conversation_id, sender_id, exclude_user_ids=None):
    """Return the SQL user ids that should get a push for a new message.

    Recipients are the conversation's participants, minus the sender, minus
    ``exclude_user_ids``, minus participants who muted the conversation, minus
    inactive accounts. Returns an empty list for an unknown conversation.
    """
    # Imported here so importing this module does not pull in the chat models.
    from rapidconsult.chats.mongo.models import Conversation, UserConversation

    conversation_id = str(conversation_id)
    try:
        conversation = Conversation.objects(id=conversation_id).first()
    except MongoValidationError:
        conversation = None
    if conversation is None:
        logger.warning("Push skipped: conversation %s not found.", conversation_id)
        return []

    excluded = {str(sender_id)}
    excluded.update(str(user_id) for user_id in (exclude_user_ids or []))

    # Participant.userId holds the SQL user id as a string.
    candidates = {
        str(participant.userId)
        for participant in conversation.participants
        if participant.userId is not None
    } - excluded
    if not candidates:
        return []

    muted = set(
        UserConversation.objects(
            conversationId=conversation_id,
            userId__in=list(candidates),
            isMuted=True,
        ).scalar("userId")
    )
    candidates -= {str(user_id) for user_id in muted}

    numeric_ids = [int(user_id) for user_id in candidates if user_id.isdigit()]
    if not numeric_ids:
        return []

    return sorted(
        get_user_model()
        .objects.filter(id__in=numeric_ids, is_active=True)
        .values_list("id", flat=True)
    )


@shared_task(
    bind=True,
    ignore_result=True,
    max_retries=MAX_RETRIES,
    autoretry_for=(PyMongoError, OperationalError, InterfaceError),
    retry_backoff=RETRY_BASE_SECONDS,
    retry_backoff_max=RETRY_MAX_SECONDS,
    retry_jitter=True,
)
def send_message_push(
    self,
    conversation_id,
    sender_id,
    title,
    body,
    data=None,
    exclude_user_ids=None,
):
    """Push a new-message notification to the other members of a conversation.

    Args:
        conversation_id: Mongo ``Conversation`` id (ObjectId as a string).
        sender_id: SQL ``User`` id of the author (int or numeric string). The
            sender never receives the push.
        title: notification title.
        body: notification body.
        data: optional dict delivered with the push. ``conversation_id`` is
            added when missing.
        exclude_user_ids: optional iterable of SQL ``User`` ids that must not
            be notified, e.g. users currently viewing the conversation.

    Resolves the recipients, then queues one ``deliver_push_batch`` task per
    provider per batch of tokens. Database / Mongo outages while resolving are
    retried with backoff. Returns the number of batches queued.
    """
    recipient_ids = resolve_recipient_user_ids(
        conversation_id, sender_id, exclude_user_ids
    )
    if not recipient_ids:
        logger.info("Push for conversation %s: no recipients.", conversation_id)
        return 0

    payload = dict(data or {})
    payload.setdefault("conversation_id", str(conversation_id))

    queued = 0
    for provider_name in PROVIDER_DEVICE_TYPES:
        tokens = tokens_for_users(recipient_ids, provider_name)
        for batch in chunked(tokens, BATCH_SIZES[provider_name]):
            deliver_push_batch.delay(provider_name, batch, title, body, payload)
            queued += 1

    logger.info(
        "Push for conversation %s: %s recipient(s), %s batch(es) queued.",
        conversation_id,
        len(recipient_ids),
        queued,
    )
    return queued


@shared_task(bind=True, ignore_result=True, max_retries=MAX_RETRIES)
def deliver_push_batch(self, provider_name, tokens, title, body, data=None):
    """Send one batch of tokens through one provider.

    Permanently invalid tokens are deactivated. Tokens that failed for a
    transient reason are retried on their own (so devices that already got the
    push are not notified twice) with exponential backoff. An unavailable
    provider is logged and skipped. Returns the number of successful sends.
    """
    result = deliver(provider_name, tokens, title, body, data)

    if result.skipped:
        return 0

    if result.retryable_tokens:
        if self.request.retries >= self.max_retries:
            logger.error(
                "Giving up on %s %s token(s) after %s retries.",
                len(result.retryable_tokens),
                provider_name,
                self.request.retries,
            )
        else:
            raise self.retry(
                args=(provider_name, result.retryable_tokens, title, body, data),
                kwargs={},
                countdown=_retry_countdown(self.request.retries),
            )

    return result.success_count
