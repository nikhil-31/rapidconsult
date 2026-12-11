from django.db.models.query_utils import Q
from rest_framework import status
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.mixins import ListModelMixin
from rest_framework.mixins import RetrieveModelMixin
from rest_framework.mixins import UpdateModelMixin
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet
from rest_framework.authtoken.models import Token

from rapidconsult.users.models import User, Contact
from rapidconsult.scheduling.api.permissions import (
    IsSelfOrOrgAdminOrReadOnly,
    admin_org_ids,
    check_org_admin_or_raise,
    visible_users_queryset,
)
from rapidconsult.scheduling.api.serializers import OrganizationSerializer, RoleSerializer, LocationSerializer

from .serializers import UserSerializer
from config.roles import get_permissions_for_role
from rest_framework import viewsets, permissions
from .serializers import ContactSerializer


class UserViewSet(RetrieveModelMixin, ListModelMixin, UpdateModelMixin, GenericViewSet):
    """
    Read: the caller and the members of the caller's organizations.
    Update: the user themselves, or an admin of one of the user's organizations.
    Changing an org profile (role, job title) and registering users is for
    admins of that organization only.
    """
    serializer_class = UserSerializer
    permission_classes = [IsSelfOrOrgAdminOrReadOnly]
    queryset = User.objects.all()
    lookup_field = "username"

    def get_queryset(self):
        return visible_users_queryset(self.request.user, User.objects.all()).order_by("id")

    def perform_update(self, serializer):
        actor = self.request.user
        target = serializer.instance
        data = serializer.validated_data

        # Changing another user's credentials lets the admin log in as them. For a
        # user who also belongs to organizations the caller does not administer,
        # that would hand over access to those organizations too.
        changes_credentials = (
            "password" in data
            or data.get("username", target.username) != target.username
            or data.get("email", target.email) != target.email
        )
        if changes_credentials and actor.pk != target.pk and not actor.is_superuser:
            if target.org_profiles.exclude(organization_id__in=admin_org_ids(actor)).exists():
                raise PermissionDenied(
                    "This user also belongs to an organization you do not administer; "
                    "you cannot change their username, email or password."
                )

        org_profile_data = data.get("org_profile")
        if org_profile_data:
            org = org_profile_data.get("organization")
            if org is None:
                raise ValidationError({"org_profile": {"organization": ["This field is required."]}})
            # Roles and job titles are assigned by the organization's admins, never by the user
            check_org_admin_or_raise(actor, org)
            if not target.org_profiles.filter(organization=org).exists():
                raise ValidationError({"org_profile": {"organization": ["User does not belong to this organization."]}})
        serializer.save()

    @action(detail=False, methods=["post"], url_path="register")
    def register_user(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Users can only be created by an admin, inside an organization they administer
        check_org_admin_or_raise(request.user, serializer.validated_data["org_profile"]["organization"])
        user = serializer.save()
        return Response(
            UserSerializer(user, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=False, methods=["get"])
    def all(self, request):
        org_id = request.query_params.get("organization_id")
        location_id = request.query_params.get("location_id")
        queryset = self.get_queryset()

        # Exclude the user making the request
        queryset = queryset.exclude(id=request.user.id)

        if org_id:
            queryset = queryset.filter(
                org_profiles__organization_id=org_id
            ).distinct()

        if location_id:
            queryset = queryset.filter(
                org_profiles__allowed_locations__id=location_id
            ).distinct()

        # Apply pagination if available
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = UserSerializer(
                page, many=True, context={"request": request}
            )
            return self.get_paginated_response(serializer.data)

        # Fallback: no pagination configured
        serializer = UserSerializer(
            queryset, many=True, context={"request": request}
        )
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=False, methods=["get"], url_path="search")
    def search(self, request):
        query = request.query_params.get("q", "").strip()
        if not query:
            return Response({"detail": "Missing search query"}, status=status.HTTP_400_BAD_REQUEST)

        queryset = self.get_queryset().filter(Q(name__icontains=query)).distinct()
        org_id = request.query_params.get("organization_id")
        location_id = request.query_params.get("location_id")

        # Exclude the user making the request
        queryset = queryset.exclude(id=request.user.id)

        if org_id:
            queryset = queryset.filter(
                org_profiles__organization_id=org_id
            ).distinct()

        if location_id:
            queryset = queryset.filter(
                org_profiles__allowed_locations__id=location_id
            ).distinct()
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = UserSerializer(page, many=True, context={"request": request})
            return self.get_paginated_response(serializer.data)

        serializer = UserSerializer(queryset, many=True, context={"request": request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class CustomObtainAuthTokenView(ObtainAuthToken):
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        token, created = Token.objects.get_or_create(user=user)

        org_profiles = user.org_profiles.select_related('organization', 'role')
        orgs_data = []
        for profile in org_profiles:
            org_data = {
                "id": profile.id,
                "organization": OrganizationSerializer(profile.organization).data,
                "role": RoleSerializer(profile.role).data if profile.role else None,
                "job_title": profile.job_title,
                "permissions": get_permissions_for_role(profile.role.name) if profile.role else [],
                "allowed_locations": LocationSerializer(profile.allowed_locations.all(), many=True).data,
            }
            orgs_data.append(org_data)

        return Response({
            "id": user.id,
            "token": token.key,
            "username": user.username,
            "profile_picture": request.build_absolute_uri(user.profile_picture.url)
            if user.profile_picture else None,
            "organizations": orgs_data
        })


class ContactViewSet(viewsets.ModelViewSet):
    serializer_class = ContactSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Contact.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)
