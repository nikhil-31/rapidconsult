import logging

from .models import UserDevice
from .providers import SendResult, get_provider

logger = logging.getLogger(__name__)

# Which provider delivers each ``UserDevice.type``. Web tokens go through FCM.
PROVIDER_DEVICE_TYPES = {
    "fcm": ("fcm", "web"),
    "apns": ("apns",),
}


def tokens_for_users(user_ids, provider_name):
    """Return the active, non-empty push tokens of the given users for a provider."""
    tokens = UserDevice.objects.filter(
        user_id__in=list(user_ids),
        active=True,
        type__in=PROVIDER_DEVICE_TYPES[provider_name],
    ).values_list("registration_id", flat=True)
    return [token for token in tokens if token and str(token).strip()]


def deliver(provider_name, tokens, title, body, data=None):
    """Send to ``tokens`` through one provider and deactivate dead tokens.

    Only tokens the push service reported as permanently invalid are
    deactivated. An unavailable provider, a transient failure or a rejected
    payload never touches a device row. Never raises for a provider problem;
    returns the provider's ``SendResult`` so callers can retry
    ``retryable_tokens``.
    """
    tokens = list(tokens or [])
    if not tokens:
        return SendResult()

    try:
        result = get_provider(provider_name).send(tokens, title, body, data)
    except Exception as exc:  # noqa: BLE001
        # Providers are meant to catch their own errors; if one leaks, nothing
        # is known about the tokens, so treat the send as retryable.
        logger.error(
            "%s provider raised %s for %s token(s)",
            provider_name,
            type(exc).__name__,
            len(tokens),
        )
        return SendResult(retryable_tokens=tokens)

    if result.invalid_tokens:
        deactivated = UserDevice.objects.filter(
            registration_id__in=result.invalid_tokens,
            type__in=PROVIDER_DEVICE_TYPES[provider_name],
        ).update(active=False)
        logger.info(
            "Deactivated %s permanently invalid %s token(s).",
            deactivated,
            provider_name,
        )

    return result


def send_notification(user, title, body, data=None):
    """Send a notification synchronously to all active devices of ``user``.

    Android / web go through FCM, iOS through APNs. Prefer the
    ``send_message_push`` Celery task for chat messages: it resolves the
    recipients itself, honours mutes and retries transient failures.
    """
    sent = 0
    for provider_name in PROVIDER_DEVICE_TYPES:
        tokens = tokens_for_users([user.id], provider_name)
        if not tokens:
            continue
        result = deliver(provider_name, tokens, title, body, data)
        sent += result.success_count

    logger.info("Push to user %s: delivered to %s device(s).", user.id, sent)
