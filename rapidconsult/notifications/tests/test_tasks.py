import inspect
from unittest.mock import MagicMock, patch

import pytest
from celery.exceptions import Retry

from rapidconsult.chats.mongo.models import (
    Conversation,
    Participant,
    UserConversation,
)
from rapidconsult.notifications import tasks
from rapidconsult.notifications.models import UserDevice
from rapidconsult.notifications.providers import SendResult
from rapidconsult.notifications.tasks import (
    deliver_push_batch,
    resolve_recipient_user_ids,
    send_message_push,
)
from rapidconsult.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def providers():
    mocks = {"fcm": MagicMock(name="fcm"), "apns": MagicMock(name="apns")}
    for mock in mocks.values():
        mock.send.return_value = SendResult()
    with patch(
        "rapidconsult.notifications.services.get_provider",
        side_effect=lambda name: mocks[name],
    ):
        yield mocks


@pytest.fixture
def queued():
    """Capture deliver_push_batch.delay calls instead of hitting the broker."""
    with patch.object(tasks.deliver_push_batch, "delay") as delay:
        yield delay


@pytest.fixture
def make_conversation():
    created = []

    def _make(users, muted=()):
        conversation = Conversation(
            type="group",
            name="Ward 4",
            participants=[
                Participant(userId=str(user.id), role="member") for user in users
            ],
        ).save()
        created.append(conversation)
        for user in users:
            UserConversation(
                _id=f"{user.id}_{conversation.id}",
                userId=str(user.id),
                conversationId=str(conversation.id),
                conversationType="group",
                isMuted=user in muted,
            ).save()
        return conversation

    yield _make

    for conversation in created:
        UserConversation.objects(conversationId=str(conversation.id)).delete()
        conversation.delete()


def _device(user, token, type="web", active=True):
    return UserDevice.objects.create(
        user=user, registration_id=token, type=type, active=active
    )


def _queued_tokens(queued, provider_name):
    return sorted(
        token
        for call in queued.call_args_list
        if call.args[0] == provider_name
        for token in call.args[1]
    )


# --------------------------------------------------------------------------
# Contract
# --------------------------------------------------------------------------
def test_send_message_push_signature():
    # Wave 2 calls send_message_push.delay(...) with exactly these arguments.
    params = list(inspect.signature(send_message_push.run).parameters.values())
    assert [p.name for p in params] == [
        "conversation_id",
        "sender_id",
        "title",
        "body",
        "data",
        "exclude_user_ids",
    ]
    assert params[4].default is None
    assert params[5].default is None
    assert send_message_push.name == (
        "rapidconsult.notifications.tasks.send_message_push"
    )
    # Results would keep the notification text in the result backend.
    assert send_message_push.ignore_result is True
    assert deliver_push_batch.ignore_result is True


# --------------------------------------------------------------------------
# Recipient resolution
# --------------------------------------------------------------------------
def test_recipients_are_participants_minus_sender(make_conversation):
    sender, alice, bob = UserFactory(), UserFactory(), UserFactory()
    UserFactory()  # not in the conversation
    conversation = make_conversation([sender, alice, bob])

    recipients = resolve_recipient_user_ids(str(conversation.id), sender.id)

    assert recipients == sorted([alice.id, bob.id])


def test_recipients_accept_string_or_int_ids(make_conversation):
    sender, alice, bob = UserFactory(), UserFactory(), UserFactory()
    conversation = make_conversation([sender, alice, bob])

    assert resolve_recipient_user_ids(
        str(conversation.id), str(sender.id), exclude_user_ids=[str(alice.id)]
    ) == [bob.id]
    assert resolve_recipient_user_ids(
        str(conversation.id), sender.id, exclude_user_ids=[alice.id]
    ) == [bob.id]


def test_recipients_skip_muted_participants(make_conversation):
    sender, alice, bob = UserFactory(), UserFactory(), UserFactory()
    conversation = make_conversation([sender, alice, bob], muted=[alice])

    assert resolve_recipient_user_ids(str(conversation.id), sender.id) == [bob.id]


def test_mute_only_applies_to_that_conversation(make_conversation):
    sender, alice = UserFactory(), UserFactory()
    make_conversation([sender, alice], muted=[alice])
    other = make_conversation([sender, alice])

    assert resolve_recipient_user_ids(str(other.id), sender.id) == [alice.id]


def test_recipients_skip_inactive_and_deleted_users(make_conversation):
    sender, alice, inactive, deleted = (
        UserFactory(),
        UserFactory(),
        UserFactory(is_active=False),
        UserFactory(),
    )
    conversation = make_conversation([sender, alice, inactive, deleted])
    deleted.delete()

    assert resolve_recipient_user_ids(str(conversation.id), sender.id) == [alice.id]


@pytest.mark.parametrize("conversation_id", ["not-an-object-id", "0" * 24])
def test_unknown_conversation_has_no_recipients(conversation_id, queued, providers):
    assert resolve_recipient_user_ids(conversation_id, 1) == []
    assert send_message_push(conversation_id, 1, "t", "b") == 0
    queued.assert_not_called()


# --------------------------------------------------------------------------
# send_message_push
# --------------------------------------------------------------------------
def test_send_message_push_queues_tokens_per_provider(make_conversation, queued):
    sender, alice, bob, muted = (
        UserFactory(),
        UserFactory(),
        UserFactory(),
        UserFactory(),
    )
    conversation = make_conversation([sender, alice, bob, muted], muted=[muted])
    _device(sender, "sender-web")
    _device(alice, "alice-web", "web")
    _device(alice, "alice-android", "fcm")
    _device(alice, "alice-old", "web", active=False)
    _device(bob, "bob-ios", "apns")
    _device(muted, "muted-web")

    count = send_message_push(
        str(conversation.id),
        sender.id,
        "New message",
        "hello",
        {"conversation_name": "Ward 4"},
    )

    assert count == 2
    assert _queued_tokens(queued, "fcm") == ["alice-android", "alice-web"]
    assert _queued_tokens(queued, "apns") == ["bob-ios"]
    for call in queued.call_args_list:
        _, _, title, body, data = call.args
        assert (title, body) == ("New message", "hello")
        assert data == {
            "conversation_name": "Ward 4",
            "conversation_id": str(conversation.id),
        }


def test_send_message_push_honours_exclude_user_ids(make_conversation, queued):
    sender, alice, bob = UserFactory(), UserFactory(), UserFactory()
    conversation = make_conversation([sender, alice, bob])
    _device(alice, "alice-web")
    _device(bob, "bob-web")

    send_message_push(
        str(conversation.id), sender.id, "t", "b", exclude_user_ids=[alice.id]
    )

    assert _queued_tokens(queued, "fcm") == ["bob-web"]


def test_send_message_push_without_devices_queues_nothing(make_conversation, queued):
    sender, alice = UserFactory(), UserFactory()
    conversation = make_conversation([sender, alice])

    assert send_message_push(str(conversation.id), sender.id, "t", "b") == 0
    queued.assert_not_called()


def test_send_message_push_batches_at_fcm_limit(make_conversation, queued):
    sender, alice = UserFactory(), UserFactory()
    conversation = make_conversation([sender, alice])
    UserDevice.objects.bulk_create(
        UserDevice(user=alice, registration_id=f"web-{i}", type="web")
        for i in range(1001)
    )
    UserDevice.objects.bulk_create(
        UserDevice(user=alice, registration_id=f"ios-{i}", type="apns")
        for i in range(150)
    )

    send_message_push(str(conversation.id), sender.id, "t", "b")

    fcm_sizes = [
        len(call.args[1]) for call in queued.call_args_list if call.args[0] == "fcm"
    ]
    apns_sizes = [
        len(call.args[1]) for call in queued.call_args_list if call.args[0] == "apns"
    ]
    assert fcm_sizes == [500, 500, 1]
    assert max(fcm_sizes) <= 500
    assert apns_sizes == [100, 50]
    assert len(_queued_tokens(queued, "fcm")) == 1001


def test_send_message_push_retries_when_mongo_is_down():
    from pymongo.errors import ServerSelectionTimeoutError

    with (
        patch.object(
            tasks,
            "resolve_recipient_user_ids",
            side_effect=ServerSelectionTimeoutError("mongo down"),
        ),
        pytest.raises(Retry),
    ):
        # .apply() runs the task through Celery so autoretry_for is in effect;
        # push a fake request with retries exhausted far from the limit.
        send_message_push.apply(
            args=("0" * 24, 1, "t", "b"), throw=True, retries=0
        ).get()


# --------------------------------------------------------------------------
# deliver_push_batch
# --------------------------------------------------------------------------
def test_deliver_batch_deactivates_only_permanent_failures(providers):
    user = UserFactory()
    _device(user, "dead")
    _device(user, "ok")
    _device(user, "rejected")
    providers["fcm"].send.return_value = SendResult(
        success_count=1, invalid_tokens=["dead"], rejected_tokens=["rejected"]
    )

    assert deliver_push_batch("fcm", ["dead", "ok", "rejected"], "t", "b") == 1

    assert UserDevice.objects.get(registration_id="dead").active is False
    assert UserDevice.objects.get(registration_id="ok").active is True
    assert UserDevice.objects.get(registration_id="rejected").active is True


def test_deliver_batch_provider_unavailable_is_a_quiet_no_op(providers):
    user = UserFactory()
    _device(user, "ios-1", "apns")
    providers["apns"].send.return_value = SendResult.unavailable()

    assert deliver_push_batch("apns", ["ios-1"], "t", "b") == 0

    assert UserDevice.objects.get(registration_id="ios-1").active is True
    assert providers["apns"].send.call_count == 1


def test_deliver_batch_retries_transient_failures(providers):
    user = UserFactory()
    _device(user, "flaky")
    providers["fcm"].send.return_value = SendResult(
        success_count=1, retryable_tokens=["flaky"]
    )

    with (
        patch.object(deliver_push_batch, "retry", side_effect=Retry()) as retry,
        pytest.raises(Retry),
    ):
        deliver_push_batch("fcm", ["ok", "flaky"], "t", "b", {"k": "v"})

    # Only the token that failed is retried, after the first backoff step.
    retry.assert_called_once_with(
        args=("fcm", ["flaky"], "t", "b", {"k": "v"}),
        kwargs={},
        countdown=tasks.RETRY_BASE_SECONDS,
    )
    assert UserDevice.objects.get(registration_id="flaky").active is True


def test_deliver_batch_retry_resends_only_the_failed_tokens(providers):
    user = UserFactory()
    _device(user, "flaky")
    providers["fcm"].send.side_effect = [
        SendResult(success_count=1, retryable_tokens=["flaky"]),
        SendResult(success_count=1),
    ]

    # Eager execution re-runs the retry immediately instead of scheduling it.
    deliver_push_batch.apply(args=("fcm", ["ok", "flaky"], "t", "b", {"k": "v"}))

    calls = providers["fcm"].send.call_args_list
    assert [call.args[0] for call in calls] == [["ok", "flaky"], ["flaky"]]
    assert calls[1].args[1:] == ("t", "b", {"k": "v"})
    assert UserDevice.objects.get(registration_id="flaky").active is True


def test_deliver_batch_gives_up_after_max_retries(providers):
    user = UserFactory()
    _device(user, "flaky")
    providers["fcm"].send.return_value = SendResult(retryable_tokens=["flaky"])

    result = deliver_push_batch.apply(args=("fcm", ["flaky"], "t", "b"))

    assert result.successful()
    assert providers["fcm"].send.call_count == tasks.MAX_RETRIES + 1
    assert UserDevice.objects.get(registration_id="flaky").active is True


def test_retry_backoff_grows_and_is_capped():
    countdowns = [tasks._retry_countdown(n) for n in range(tasks.MAX_RETRIES + 1)]
    assert countdowns == [30, 60, 120, 240, 480, 600]
