"""REST API of the Mongo chat: participant checks, conversation-create rules,
save-message validation, and the events / push a saved message triggers."""

from unittest import mock

import pytest
from bson import ObjectId
from django.core.files.uploadedfile import SimpleUploadedFile

from rapidconsult.chats import presence
from rapidconsult.chats.events import notification_group_name
from rapidconsult.chats.mongo.models import Conversation
from rapidconsult.chats.mongo.models import Message as MongoMessage
from rapidconsult.chats.mongo.models import UserConversation

pytestmark = pytest.mark.django_db

MESSAGES_URL = "/api/messages/"
CONVERSATIONS_URL = "/api/active-conversations/"
SAVE_MESSAGE_URL = "/api/save-message/"


@pytest.fixture
def colleague_client(api_client_factory, colleague):
    return api_client_factory(colleague)


@pytest.fixture
def third_client(api_client_factory, third_member):
    return api_client_factory(third_member)


@pytest.fixture
def group_send():
    """Records every channel-layer ``group_send`` made by the chat events."""
    with mock.patch("rapidconsult.chats.events._group_send") as sent:
        yield sent


def events_for(group_send, group):
    return [call.args[1] for call in group_send.call_args_list if call.args[0] == group]


# GET /api/messages/
# ------------------------------------------------------------------------------
class TestMessageList:
    def test_participant_gets_the_messages(
        self, member_api_client, direct_conversation, message_factory, colleague, org_params,
    ):
        message_factory(direct_conversation, colleague, "hello")

        response = member_api_client.get(
            MESSAGES_URL, {"conversation_id": str(direct_conversation.id), **org_params},
        )

        assert response.status_code == 200
        assert [m["content"] for m in response.data["results"]] == ["hello"]

    def test_non_participant_of_the_same_org_is_refused(
        self, third_client, direct_conversation, message_factory, colleague, org_params,
    ):
        message_factory(direct_conversation, colleague, "private")

        response = third_client.get(
            MESSAGES_URL, {"conversation_id": str(direct_conversation.id), **org_params},
        )

        assert response.status_code == 403
        assert "private" not in str(response.data)

    @pytest.mark.parametrize("conversation_id", [str(ObjectId()), "not-an-object-id"])
    def test_unknown_conversation_is_404(self, member_api_client, org_params, conversation_id):
        response = member_api_client.get(
            MESSAGES_URL, {"conversation_id": conversation_id, **org_params},
        )
        assert response.status_code == 404

    def test_missing_conversation_id_is_400(self, member_api_client, org_params):
        assert member_api_client.get(MESSAGES_URL, org_params).status_code == 400

    def test_org_and_location_are_required(self, member_api_client, direct_conversation):
        response = member_api_client.get(
            MESSAGES_URL, {"conversation_id": str(direct_conversation.id)},
        )
        assert response.status_code == 403

    def test_anonymous_is_refused(self, anon_api_client, direct_conversation, org_params):
        response = anon_api_client.get(
            MESSAGES_URL, {"conversation_id": str(direct_conversation.id), **org_params},
        )
        assert response.status_code in (401, 403)


# GET /api/active-conversations/
# ------------------------------------------------------------------------------
class TestInbox:
    def test_no_conversations_is_an_empty_page(self, member_api_client, org_params):
        response = member_api_client.get(CONVERSATIONS_URL, org_params)

        assert response.status_code == 200
        assert response.data["count"] == 0
        assert response.data["results"] == []

    def test_lists_own_conversations_with_unread_count(
        self, member_api_client, direct_conversation, message_factory, colleague, org_params,
    ):
        message_factory(direct_conversation, colleague, "one")
        message_factory(direct_conversation, colleague, "two")

        response = member_api_client.get(CONVERSATIONS_URL, org_params)

        assert response.status_code == 200
        assert [(c["conversationId"], c["unreadCount"]) for c in response.data["results"]] == [
            (str(direct_conversation.id), 2),
        ]

    def test_camel_case_org_params_are_accepted(self, member_api_client, organization, location):
        response = member_api_client.get(
            CONVERSATIONS_URL,
            {"organizationId": str(organization.id), "locationId": str(location.id)},
        )
        assert response.status_code == 200

    def test_retrieve_returns_the_callers_row(
        self, member_api_client, direct_conversation, org_member, colleague, org_params,
    ):
        # user_id in the query string is ignored
        response = member_api_client.get(
            f"{CONVERSATIONS_URL}{direct_conversation.id}/",
            {"user_id": str(colleague.id), **org_params},
        )

        assert response.status_code == 200
        assert response.data["userId"] == str(org_member.id)

    def test_retrieve_cannot_read_someone_elses_row(
        self, third_client, direct_conversation, colleague, org_params,
    ):
        response = third_client.get(
            f"{CONVERSATIONS_URL}{direct_conversation.id}/",
            {"user_id": str(colleague.id), **org_params},
        )
        assert response.status_code == 404


# POST /api/active-conversations/
# ------------------------------------------------------------------------------
class TestConversationCreate:
    def test_direct_between_caller_and_colleague(
        self, member_api_client, org_member, colleague, org_params,
    ):
        response = member_api_client.post(
            CONVERSATIONS_URL,
            {"type": "direct", "user1_id": org_member.id, "user2_id": colleague.id, **org_params},
            format="json",
        )

        assert response.status_code == 201
        conversation = Conversation.objects.get(id=response.data["conversation_id"])
        assert {p.userId for p in conversation.participants} == {
            str(org_member.id), str(colleague.id),
        }
        assert UserConversation.objects(conversationId=str(conversation.id)).count() == 2

    def test_direct_caller_may_be_user2(
        self, member_api_client, org_member, colleague, org_params,
    ):
        response = member_api_client.post(
            CONVERSATIONS_URL,
            {"type": "direct", "user1_id": colleague.id, "user2_id": org_member.id, **org_params},
            format="json",
        )
        assert response.status_code == 201

    def test_direct_between_two_other_users_is_refused(
        self, member_api_client, colleague, third_member, org_params,
    ):
        response = member_api_client.post(
            CONVERSATIONS_URL,
            {"type": "direct", "user1_id": colleague.id, "user2_id": third_member.id, **org_params},
            format="json",
        )

        assert response.status_code == 403
        assert Conversation.objects.count() == 0

    def test_direct_with_a_user_of_another_org_is_refused(
        self, member_api_client, org_member, other_org_admin, org_params,
    ):
        response = member_api_client.post(
            CONVERSATIONS_URL,
            {"type": "direct", "user1_id": org_member.id, "user2_id": other_org_admin.id, **org_params},
            format="json",
        )

        assert response.status_code == 403
        assert Conversation.objects.count() == 0

    def test_cannot_create_in_an_org_the_caller_is_not_in(
        self, member_api_client, org_member, other_org_admin, other_organization, other_org_location,
    ):
        response = member_api_client.post(
            CONVERSATIONS_URL,
            {
                "type": "direct",
                "user1_id": org_member.id,
                "user2_id": other_org_admin.id,
                "organization_id": other_organization.id,
                "location_id": other_org_location.id,
            },
            format="json",
        )
        assert response.status_code == 403

    def test_group_adds_the_caller_as_owner(
        self, member_api_client, org_member, colleague, third_member, org_params,
    ):
        response = member_api_client.post(
            CONVERSATIONS_URL,
            {
                "type": "group",
                "name": "Night shift",
                "member_ids": [colleague.id, third_member.id],
                "unit_id": 0,
                **org_params,
            },
            format="json",
        )

        assert response.status_code == 201
        conversation = Conversation.objects.get(id=response.data["conversation_id"])
        roles = {p.userId: p.role for p in conversation.participants}
        assert roles == {
            str(org_member.id): "owner",
            str(colleague.id): "member",
            str(third_member.id): "member",
        }

    def test_group_with_a_member_of_another_org_is_refused(
        self, member_api_client, colleague, other_org_admin, org_params,
    ):
        response = member_api_client.post(
            CONVERSATIONS_URL,
            {
                "type": "group",
                "name": "Mixed",
                "member_ids": [colleague.id, other_org_admin.id],
                "unit_id": 0,
                **org_params,
            },
            format="json",
        )

        assert response.status_code == 403
        assert Conversation.objects.count() == 0

    def test_group_for_a_unit_needs_an_org_admin(
        self, member_api_client, admin_api_client, colleague, third_member, department, org_params,
    ):
        from rapidconsult.scheduling.models import Unit

        unit = Unit.objects.create(name="ICU", department=department)
        payload = {
            "type": "group",
            "name": "ICU",
            "member_ids": [colleague.id, third_member.id],
            "unit_id": unit.id,
            **org_params,
        }

        assert member_api_client.post(CONVERSATIONS_URL, payload, format="json").status_code == 403
        assert admin_api_client.post(CONVERSATIONS_URL, payload, format="json").status_code == 201

    def test_invalid_type_is_400(self, member_api_client, org_params):
        response = member_api_client.post(
            CONVERSATIONS_URL, {"type": "broadcast", **org_params}, format="json",
        )
        assert response.status_code == 400


# POST /api/save-message/
# ------------------------------------------------------------------------------
class TestSaveMessage:
    def payload(self, conversation, organization, location, **extra):
        return {
            "conversationId": str(conversation.id),
            "organizationId": str(organization.id),
            "locationId": str(location.id),
            **extra,
        }

    def test_participant_saves_a_text_message(
        self, member_api_client, direct_conversation, org_member, organization, location, group_send,
    ):
        response = member_api_client.post(
            SAVE_MESSAGE_URL,
            self.payload(direct_conversation, organization, location, content="hello"),
            format="json",
        )

        assert response.status_code == 200
        msg = MongoMessage.objects.get(id=response.data["id"])
        assert msg.conversationId == str(direct_conversation.id)
        assert msg.senderId == str(org_member.id)
        assert msg.type == "text"
        assert msg.organizationId == str(organization.id)
        assert msg.locationId == str(location.id)

    def test_snake_case_org_params_are_accepted(
        self, member_api_client, direct_conversation, org_params, group_send,
    ):
        response = member_api_client.post(
            SAVE_MESSAGE_URL,
            {"conversationId": str(direct_conversation.id), "content": "hello", **org_params},
            format="json",
        )
        assert response.status_code == 200

    def test_org_and_location_come_from_the_conversation(
        self, member_api_client, direct_conversation, org_member, organization, location,
        other_location, org_member_profile, group_send,
    ):
        # The caller may use other_location too, and asks for it; the message
        # still carries the conversation's own location.
        org_member_profile.allowed_locations.add(other_location)

        response = member_api_client.post(
            SAVE_MESSAGE_URL,
            {
                "conversationId": str(direct_conversation.id),
                "content": "hello",
                "organizationId": str(organization.id),
                "locationId": str(other_location.id),
            },
            format="json",
        )

        assert response.status_code == 200
        assert response.data["locationId"] == str(location.id)

    def test_non_participant_is_refused(
        self, third_client, direct_conversation, organization, location, group_send, push_delay,
    ):
        response = third_client.post(
            SAVE_MESSAGE_URL,
            self.payload(direct_conversation, organization, location, content="intruder"),
            format="json",
        )

        assert response.status_code == 403
        assert MongoMessage.objects.count() == 0
        group_send.assert_not_called()
        push_delay.assert_not_called()

    def test_unknown_conversation_is_404(self, member_api_client, organization, location):
        response = member_api_client.post(
            SAVE_MESSAGE_URL,
            {
                "conversationId": str(ObjectId()),
                "content": "hello",
                "organizationId": str(organization.id),
                "locationId": str(location.id),
            },
            format="json",
        )
        assert response.status_code == 404

    def test_malformed_conversation_id_is_400(self, member_api_client, org_params):
        response = member_api_client.post(
            SAVE_MESSAGE_URL, {"conversationId": "nope", "content": "x", **org_params}, format="json",
        )
        assert response.status_code == 400

    def test_empty_message_is_400(self, member_api_client, direct_conversation, organization, location):
        response = member_api_client.post(
            SAVE_MESSAGE_URL,
            self.payload(direct_conversation, organization, location, content="   "),
            format="json",
        )
        assert response.status_code == 400

    @pytest.mark.parametrize("reply_to", [str(ObjectId()), "not-an-object-id"])
    def test_unknown_reply_to_is_404(
        self, member_api_client, direct_conversation, organization, location, reply_to,
    ):
        response = member_api_client.post(
            SAVE_MESSAGE_URL,
            self.payload(direct_conversation, organization, location, content="re", replyTo=reply_to),
            format="json",
        )

        assert response.status_code == 404
        assert MongoMessage.objects.count() == 0

    def test_reply_to_a_message_of_another_conversation_is_404(
        self, member_api_client, direct_conversation, group_conversation, message_factory,
        colleague, organization, location,
    ):
        elsewhere = message_factory(group_conversation, colleague, "other thread")

        response = member_api_client.post(
            SAVE_MESSAGE_URL,
            self.payload(
                direct_conversation, organization, location, content="re", replyTo=str(elsewhere.id),
            ),
            format="json",
        )
        assert response.status_code == 404

    def test_reply_carries_the_replied_to_messages_media(
        self, member_api_client, direct_conversation, message_factory, colleague,
        organization, location, group_send,
    ):
        original = message_factory(
            direct_conversation,
            colleague,
            "see scan",
            type="file",
            media={"url": "https://files.example/scan.pdf", "filename": "scan.pdf",
                   "size": 10, "mimeType": "application/pdf"},
        )

        response = member_api_client.post(
            SAVE_MESSAGE_URL,
            self.payload(
                direct_conversation, organization, location, content="thanks", replyTo=str(original.id),
            ),
            format="json",
        )

        assert response.status_code == 200
        reply_to = response.data["replyTo"]
        assert reply_to["id"] == str(original.id)
        assert reply_to["media"]["filename"] == "scan.pdf"
        # The reply itself has no attachment
        assert response.data.get("media") is None

    def test_file_message_is_uploaded_and_saved(
        self, member_api_client, direct_conversation, organization, location, group_send,
    ):
        upload = SimpleUploadedFile("scan.pdf", b"%PDF-1.4 data", content_type="application/pdf")

        with mock.patch(
            "rapidconsult.chats.api.views.upload_to_spaces",
            return_value="https://files.example/chat/scan.pdf",
        ) as upload_to_spaces:
            response = member_api_client.post(
                SAVE_MESSAGE_URL,
                self.payload(direct_conversation, organization, location, file=upload),
                format="multipart",
            )

        assert response.status_code == 200
        upload_to_spaces.assert_called_once()
        assert response.data["type"] == "file"
        assert response.data["media"]["url"] == "https://files.example/chat/scan.pdf"
        assert response.data["media"]["mimeType"] == "application/pdf"

    def test_file_over_the_size_limit_is_413(
        self, member_api_client, direct_conversation, organization, location, settings,
    ):
        settings.CHAT_MAX_UPLOAD_SIZE = 10
        upload = SimpleUploadedFile("scan.pdf", b"x" * 11, content_type="application/pdf")

        with mock.patch("rapidconsult.chats.api.views.upload_to_spaces") as upload_to_spaces:
            response = member_api_client.post(
                SAVE_MESSAGE_URL,
                self.payload(direct_conversation, organization, location, file=upload),
                format="multipart",
            )

        assert response.status_code == 413
        upload_to_spaces.assert_not_called()
        assert MongoMessage.objects.count() == 0

    @pytest.mark.parametrize(
        ("filename", "content_type"),
        [
            ("page.html", "text/html"),
            ("vector.svg", "image/svg+xml"),
            ("run.exe", "application/octet-stream"),
            # allowed extension, but declared as something a browser would render
            ("photo.png", "text/html"),
        ],
    )
    def test_disallowed_file_type_is_415(
        self, member_api_client, direct_conversation, organization, location, filename, content_type,
    ):
        upload = SimpleUploadedFile(filename, b"data", content_type=content_type)

        with mock.patch("rapidconsult.chats.api.views.upload_to_spaces") as upload_to_spaces:
            response = member_api_client.post(
                SAVE_MESSAGE_URL,
                self.payload(direct_conversation, organization, location, file=upload),
                format="multipart",
            )

        assert response.status_code == 415
        upload_to_spaces.assert_not_called()
        assert MongoMessage.objects.count() == 0


# Events and push triggered by POST /api/save-message/
# ------------------------------------------------------------------------------
class TestSaveMessageSideEffects:
    def post(self, client, conversation, organization, location, content="hello"):
        return client.post(
            SAVE_MESSAGE_URL,
            {
                "conversationId": str(conversation.id),
                "content": content,
                "organizationId": str(organization.id),
                "locationId": str(location.id),
            },
            format="json",
        )

    def test_notification_events_go_to_the_other_participants(
        self, member_api_client, group_conversation, org_member, colleague, org_admin,
        organization, location, group_send, message_factory,
    ):
        # colleague (and org_member) already have one unread message, sent by org_admin
        message_factory(group_conversation, org_admin, "earlier")

        response = self.post(member_api_client, group_conversation, organization, location)

        assert response.status_code == 200
        conversation_id = str(group_conversation.id)
        message = dict(response.data)

        # chat socket echo
        assert events_for(group_send, conversation_id) == [
            {"type": "chat_message_echo", "message": message},
        ]
        # colleague: notification, then the new total (earlier + this one)
        assert events_for(group_send, notification_group_name(colleague.id, colleague.username)) == [
            {"type": "new_message_notification", "conversationId": conversation_id, "message": message},
            {"type": "unread_count", "unread_count": 2},
        ]
        # org_admin sent "earlier", so only this message is unread for them
        assert events_for(group_send, notification_group_name(org_admin.id, org_admin.username)) == [
            {"type": "new_message_notification", "conversationId": conversation_id, "message": message},
            {"type": "unread_count", "unread_count": 1},
        ]
        # nothing for the sender
        assert events_for(group_send, notification_group_name(org_member.id, org_member.username)) == []

    def test_push_task_is_enqueued_for_a_direct_message(
        self, member_api_client, direct_conversation, org_member, organization, location,
        group_send, push_delay,
    ):
        response = self.post(
            member_api_client, direct_conversation, organization, location, content="x" * 150,
        )

        assert response.status_code == 200
        push_delay.assert_called_once_with(
            str(direct_conversation.id),
            org_member.id,
            f"New message from {org_member.name}",
            "x" * 100,
            {
                "conversation_id": str(direct_conversation.id),
                "conversation_name": org_member.name,
            },
            [],
        )

    def test_push_for_a_group_uses_the_group_name_and_skips_viewers(
        self, member_api_client, group_conversation, org_member, colleague, org_admin,
        organization, location, group_send, push_delay,
    ):
        conversation_id = str(group_conversation.id)
        # colleague has the conversation open and is online: no push for them
        presence.mark_online(colleague.id)
        presence.add_conversation_viewer(conversation_id, colleague.id, "chan-colleague")
        # org_admin's chat socket entry was left behind, but they are offline: still pushed
        presence.add_conversation_viewer(conversation_id, org_admin.id, "chan-admin")
        # the sender viewing their own conversation is not listed (the task drops the sender)
        presence.mark_online(org_member.id)
        presence.add_conversation_viewer(conversation_id, org_member.id, "chan-member")

        response = self.post(member_api_client, group_conversation, organization, location)

        assert response.status_code == 200
        push_delay.assert_called_once_with(
            conversation_id,
            org_member.id,
            f"New message from {org_member.name}",
            "hello",
            {"conversation_id": conversation_id, "conversation_name": "Ward 5"},
            [colleague.id],
        )

    def test_file_without_text_pushes_a_placeholder_body(
        self, member_api_client, direct_conversation, organization, location, group_send, push_delay,
    ):
        upload = SimpleUploadedFile("scan.pdf", b"%PDF", content_type="application/pdf")
        with mock.patch("rapidconsult.chats.api.views.upload_to_spaces", return_value="https://f/x"):
            response = member_api_client.post(
                SAVE_MESSAGE_URL,
                {
                    "conversationId": str(direct_conversation.id),
                    "organizationId": str(organization.id),
                    "locationId": str(location.id),
                    "file": upload,
                },
                format="multipart",
            )

        assert response.status_code == 200
        assert push_delay.call_args.args[3] == "Sent a file"

    def test_failed_enqueue_does_not_fail_the_save(
        self, member_api_client, direct_conversation, organization, location, group_send, push_delay,
    ):
        push_delay.side_effect = ConnectionError("broker down")

        response = self.post(member_api_client, direct_conversation, organization, location)

        assert response.status_code == 200
        assert MongoMessage.objects.count() == 1
