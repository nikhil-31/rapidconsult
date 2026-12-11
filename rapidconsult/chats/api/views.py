import logging
import os

from asgiref.sync import async_to_sync
from bson import ObjectId
from channels.layers import get_channel_layer
from django.conf import settings
from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.mixins import ListModelMixin, RetrieveModelMixin
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import GenericViewSet

from config.utils import upload_to_spaces
from rapidconsult.chats.models import Conversation, Message, User
from rapidconsult.chats.mongo.models import UserConversation, Message as MongoMessage
from rapidconsult.scheduling.api.permissions import is_org_admin
from rapidconsult.scheduling.models import Unit, UserOrgProfile
from .mongo import create_direct_message_conv, create_group_chat
from .paginaters import MessagePagination
from .pagination import UserConversationPagination
from .permissions import HasOrgLocationAccess, get_location_id, get_organization_id
from .serializers import ConversationSerializer, MessageSerializer, UserConversationSerializer, DirectMessageSerializer, \
    GroupChatSerializer, MongoMessageSerializer
from ..events import broadcast_new_message, enqueue_message_push
from ..utils import get_conversation, get_reply_target, is_participant, update_user_conversation

logger = logging.getLogger(__name__)

# Attachments of chat messages (POST /api/save-message/). Both can be overridden in settings.
CHAT_MAX_UPLOAD_SIZE = 25 * 1024 * 1024  # bytes
# extension -> content types accepted for it. Anything a browser would render as
# a page or script (html, svg, js) is left out on purpose: uploads are public.
CHAT_ALLOWED_UPLOAD_TYPES = {
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".png": {"image/png"},
    ".gif": {"image/gif"},
    ".webp": {"image/webp"},
    ".heic": {"image/heic", "image/heif"},
    ".heif": {"image/heic", "image/heif"},
    ".pdf": {"application/pdf"},
    ".txt": {"text/plain"},
    ".csv": {"text/csv", "application/vnd.ms-excel"},
    ".doc": {"application/msword"},
    ".docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
    ".xls": {"application/vnd.ms-excel"},
    ".xlsx": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
    ".ppt": {"application/vnd.ms-powerpoint"},
    ".pptx": {"application/vnd.openxmlformats-officedocument.presentationml.presentation"},
    ".mp3": {"audio/mpeg", "audio/mp3"},
    ".m4a": {"audio/mp4", "audio/x-m4a", "audio/m4a"},
    ".aac": {"audio/aac"},
    ".wav": {"audio/wav", "audio/x-wav", "audio/wave"},
    ".ogg": {"audio/ogg"},
    ".mp4": {"video/mp4"},
    ".mov": {"video/quicktime"},
    ".webm": {"video/webm", "audio/webm"},
    ".dcm": {"application/dicom"},
}
# Sent by clients that do not know the type; stored and served as a plain download.
GENERIC_CONTENT_TYPE = "application/octet-stream"


def validate_chat_upload(file):
    """Return ``None`` when the attachment is acceptable, else ``(status, error)``."""
    max_size = getattr(settings, "CHAT_MAX_UPLOAD_SIZE", CHAT_MAX_UPLOAD_SIZE)
    allowed = getattr(settings, "CHAT_ALLOWED_UPLOAD_TYPES", CHAT_ALLOWED_UPLOAD_TYPES)

    name = getattr(file, "name", None)
    size = getattr(file, "size", None)
    if not name or size is None:
        return status.HTTP_400_BAD_REQUEST, "file must be an uploaded file"
    if size == 0:
        return status.HTTP_400_BAD_REQUEST, "The file is empty"
    if size > max_size:
        return (
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"File is too large (maximum {max_size // (1024 * 1024)} MB)",
        )

    extension = os.path.splitext(name)[1].lower()
    content_type = (getattr(file, "content_type", None) or GENERIC_CONTENT_TYPE).split(";")[0].strip().lower()
    if extension not in allowed or content_type not in (allowed[extension] | {GENERIC_CONTENT_TYPE}):
        return status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "This file type is not allowed"
    return None


def _users_in_organization(user_ids, organization_id) -> bool:
    """True when every SQL user id has a profile in the organization."""
    user_ids = {str(user_id) for user_id in user_ids}
    if not all(user_id.isdigit() for user_id in user_ids):
        return False
    found = (
        UserOrgProfile.objects.filter(organization_id=organization_id, user_id__in=user_ids)
        .values_list("user_id", flat=True)
        .distinct()
        .count()
    )
    return found == len(user_ids)


class ConversationViewSet(ListModelMixin, RetrieveModelMixin, GenericViewSet):
    serializer_class = ConversationSerializer
    queryset = Conversation.objects.none()
    lookup_field = "name"

    def get_queryset(self):
        queryset = Conversation.objects.filter(
            name__contains=self.request.user.username
        )
        return queryset

    def get_serializer_context(self):
        return {"request": self.request, "user": self.request.user}


class MessageViewSet(ListModelMixin, GenericViewSet):
    serializer_class = MessageSerializer
    queryset = Message.objects.none()
    pagination_class = MessagePagination

    def get_queryset(self):
        conversation_name = self.request.GET.get("conversation")
        queryset = (
            Message.objects.filter(
                conversation__name__contains=self.request.user.username,
            )
            .filter(conversation__name=conversation_name)
            .order_by("-timestamp")
        )
        return queryset


class ImageMessageUploadView(APIView):
    parser_classes = [MultiPartParser]
    permission_classes = [IsAuthenticated]

    def get_message_receiver(self, conversation_name, user):
        usernames = conversation_name.split("__")
        for username in usernames:
            if username != user.username:
                # This is the receiver
                return User.objects.get(username=username)
        return User.objects.get_or_create(username="test")

    def post(self, request):
        file = request.data.get('file')
        conversation_name = request.data.get('conversation')
        content = request.data.get('content') or ""

        if not file or not conversation_name:
            return Response({'error': 'Missing data'}, status=400)

        conversation, _ = Conversation.objects.get_or_create(name=conversation_name)
        msg = Message.objects.create(
            from_user=request.user,
            to_user=self.get_message_receiver(conversation_name, request.user),
            file=file,
            conversation=conversation,
            content=content  # optional
        )

        channel_layer = get_channel_layer()
        async_to_sync(channel_layer.group_send)(
            conversation_name,
            {
                "type": "chat_message_echo",
                "name": request.user.username,
                "message": MessageSerializer(msg).data,
            }
        )
        return Response(MessageSerializer(msg).data)


class UserConversationViewSet(viewsets.ViewSet):
    """
    The caller's Mongo conversations (inbox).
    Example:
        GET /api/active-conversations/?organization_id=1&location_id=1
    """
    pagination_class = UserConversationPagination
    permission_classes = [IsAuthenticated, HasOrgLocationAccess]

    def create(self, request):
        conv_type = request.data.get("type")
        # HasOrgLocationAccess already checked the caller belongs to this
        # organization and may use this location.
        organization_id = get_organization_id(request)
        location_id = get_location_id(request)
        user_id = str(request.user.id)

        if conv_type == "direct":
            serializer = DirectMessageSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data
            user1_id, user2_id = data["user1_id"], data["user2_id"]

            if user_id not in (user1_id, user2_id):
                raise PermissionDenied("You can only create conversations you take part in.")
            if not _users_in_organization([user1_id, user2_id], organization_id):
                raise PermissionDenied("Both users must belong to this organization.")

            conv = create_direct_message_conv(user1_id, user2_id, organization_id=organization_id,
                                              location_id=location_id, )
            return Response({"conversation_id": str(conv.id)}, status=status.HTTP_201_CREATED)

        elif conv_type == "group":
            serializer = GroupChatSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data

            # The caller is always a member (and the owner) of the group they create
            member_ids = list(dict.fromkeys([*data["member_ids"], user_id]))
            if not _users_in_organization(member_ids, organization_id):
                raise PermissionDenied("All members must belong to this organization.")

            # A unit's group chat is created by the server together with the unit.
            # Attaching a conversation to a unit by hand is for that organization's admins.
            unit_id = data["unit_id"]
            if unit_id not in ("", "0"):
                unit_in_org = unit_id.isdigit() and Unit.objects.filter(
                    id=unit_id, department__location__organization_id=organization_id
                ).exists()
                if not unit_in_org or not is_org_admin(request.user, organization_id):
                    raise PermissionDenied("Only organization admins can create a unit conversation.")

            conv = create_group_chat(
                created_by_id=user_id,
                name=data["name"],
                description=data.get("description", ""),
                member_ids=member_ids,
                location_id=location_id,
                organization_id=organization_id,
                unit_id=unit_id,
            )
            return Response({"conversation_id": str(conv.id)}, status=status.HTTP_201_CREATED)

        return Response({"error": "Invalid type"}, status=status.HTTP_400_BAD_REQUEST)

    def list(self, request):
        user_id = str(request.user.id)
        organization_id = get_organization_id(request)
        location_id = get_location_id(request)
        search = request.query_params.get("search", "").strip()

        # Base queryset. A user without conversations gets an empty page.
        queryset = UserConversation.objects(
            userId=user_id,
            organizationId=str(organization_id),
            locationId=str(location_id)
        ).order_by("-updatedAt")

        # Apply search filter if provided
        if search:
            # Search in direct message participant name or group chat name
            queryset = queryset.filter(
                __raw__={
                    "$or": [
                        {"directMessage.otherParticipantName": {"$regex": search, "$options": "i"}},
                        {"groupChat.name": {"$regex": search, "$options": "i"}},
                    ]
                }
            )

        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request)

        serializer = UserConversationSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    def retrieve(self, request, pk=None):
        """
        Retrieve the caller's own row for a conversation.
        Example:
            GET /api/active-conversations/{conversation_id}/?organization_id=1&location_id=1

        Always the authenticated user's row; a ``user_id`` query parameter is ignored.
        """
        conversation = UserConversation.objects(
            conversationId=str(pk), userId=str(request.user.id)
        ).first()
        if conversation is None:
            return Response(
                {"error": f"Conversation '{pk}' not found or not accessible."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = UserConversationSerializer(conversation)
        return Response(serializer.data, status=status.HTTP_200_OK)


class MongoMessageViewSet(viewsets.ViewSet):
    """
    Returns paginated messages for a given conversation. Participants only.
    Example:
        GET /api/messages/?conversation_id=abc123&organization_id=1&location_id=1&page=1&page_size=50
    """
    pagination_class = MessagePagination
    permission_classes = [IsAuthenticated, HasOrgLocationAccess]

    def list(self, request):
        conversation_id = request.query_params.get("conversation_id")

        if not conversation_id:
            return Response({"error": "conversation_id is required"}, status=status.HTTP_400_BAD_REQUEST)

        conversation = get_conversation(conversation_id)
        if conversation is None:
            return Response({"error": "Conversation not found"}, status=status.HTTP_404_NOT_FOUND)
        if not is_participant(conversation, request.user.id):
            raise PermissionDenied("You are not a participant of this conversation.")

        filters = {"conversationId": str(conversation.id)}

        queryset = MongoMessage.objects(**filters).order_by("-timestamp")

        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request)
        serializer = MongoMessageSerializer(page, many=True)

        return paginator.get_paginated_response(serializer.data)


class ImageMessageViewSet(viewsets.ViewSet):
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    permission_classes = [IsAuthenticated, HasOrgLocationAccess]

    def create(self, request):
        conversation_id = request.data.get("conversationId")
        content = request.data.get("content") or ""
        file = request.data.get("file")
        reply_to = request.data.get("replyTo") or ""

        if not conversation_id:
            return Response({"error": "Missing conversationId"}, status=400)
        conversation_id = str(conversation_id)

        # Validate ObjectId format
        if not ObjectId.is_valid(conversation_id):
            return Response({"error": "Invalid conversationId"}, status=status.HTTP_400_BAD_REQUEST)

        conversation = get_conversation(conversation_id)
        if conversation is None:
            return Response({"error": "Conversation not found"}, status=status.HTTP_404_NOT_FOUND)
        if not is_participant(conversation, request.user.id):
            raise PermissionDenied("You are not a participant of this conversation.")

        if not isinstance(content, str):
            return Response({"error": "content must be text"}, status=status.HTTP_400_BAD_REQUEST)

        if file:
            upload_error = validate_chat_upload(file)
            if upload_error:
                error_status, error = upload_error
                return Response({"error": error}, status=error_status)
        elif not content.strip():
            return Response({"error": "Message must have text or file"}, status=400)

        replied_to_message = None
        if reply_to:
            replied_to_message = get_reply_target(conversation_id, reply_to)
            if replied_to_message is None:
                return Response({"error": "replyTo message not found"}, status=status.HTTP_404_NOT_FOUND)

        message_fields = dict(
            conversationId=conversation_id,
            senderId=str(request.user.id),
            senderName=str(request.user.name),
            content=content,
            timestamp=timezone.now(),
            replyTo=replied_to_message,
            # Server-side values: the conversation's own, else the ones the
            # permission check validated for this caller.
            locationId=conversation.locationId or str(get_location_id(request)),
            organizationId=conversation.organizationId or str(get_organization_id(request)),
        )

        # Detect a message type
        if file:
            # Upload image/file to DigitalOcean Spaces
            try:
                file_url = upload_to_spaces(file, folder="chat")
            except Exception:
                logger.exception("Upload failed for a file in conversation %s.", conversation_id)
                return Response({"error": "File upload failed"}, status=status.HTTP_502_BAD_GATEWAY)

            msg = MongoMessage.objects.create(
                type="file",
                media={
                    "url": file_url,
                    "filename": file.name,
                    "size": file.size,
                    "mimeType": file.content_type,
                },
                **message_fields,
            )
        else:
            # Plain text message
            msg = MongoMessage.objects.create(type="text", **message_fields)

        # Update user conversation
        update_user_conversation(msg)

        # Broadcast over WebSocket: chat_message_echo to the conversation, plus
        # new_message_notification / unread_count to the other participants
        serialized = MongoMessageSerializer(msg).data
        try:
            broadcast_new_message(msg, conversation, serialized=serialized)
        except Exception:
            # The message is saved; clients will pick it up on their next fetch.
            logger.exception("Could not broadcast a message in conversation %s.", conversation_id)

        # Push notification (Celery), skipping users who have this conversation open
        enqueue_message_push(msg, conversation, request.user)

        return Response(serialized)
