from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from config.roles import get_permissions_for_role
from rapidconsult.users.models import User, Contact
from rapidconsult.scheduling.models import UserOrgProfile


class ContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = Contact
        fields = ['id', 'label', 'type', 'country_code', 'number', 'primary']
        read_only_fields = ['id']

    def validate(self, data):
        user = self.context['request'].user
        if data.get('primary'):
            Contact.objects.filter(user=user, primary=True).update(primary=False)
        return data


class UserOrgProfileCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserOrgProfile
        fields = ['organization', 'role', 'job_title']
        extra_kwargs = {
            # A profile without an organization would escape every org-scoped check.
            "organization": {"required": True, "allow_null": False},
        }


class UserSerializer(serializers.ModelSerializer):
    """
    Authorization (who may create or edit which user, and in which organization)
    is enforced by UserViewSet; this serializer only validates the data.
    """
    org_profile = UserOrgProfileCreateSerializer(write_only=True)
    password = serializers.CharField(write_only=True)
    organizations = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["username", "name", "email", "profile_picture", "id", "org_profile", "password", "organizations", ]
        extra_kwargs = {
            "profile_picture": {"required": False},
        }

    def get_organizations(self, user):
        from rapidconsult.scheduling.api.serializers import OrganizationSerializer, RoleSerializer, LocationSerializer
        org_profiles = user.org_profiles.select_related("organization", "role")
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
        return orgs_data

    def validate(self, attrs):
        password = attrs.get("password")
        if password is not None:
            # Validate against the user as it will be after this request, so the
            # similarity validator sees the new username / name / email.
            candidate = User(
                username=attrs.get("username", getattr(self.instance, "username", "")),
                name=attrs.get("name", getattr(self.instance, "name", None)),
                email=attrs.get("email", getattr(self.instance, "email", "")),
            )
            try:
                validate_password(password, user=candidate)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"password": list(exc.messages)})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        org_profile_data = validated_data.pop("org_profile")
        password = validated_data.pop("password")
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        UserOrgProfile.objects.create(user=user, **org_profile_data)
        return user

    @transaction.atomic
    def update(self, instance, validated_data):
        password = validated_data.pop("password", None)
        org_profile_data = validated_data.pop("org_profile", None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        if password:
            instance.set_password(password)

        instance.save()

        # Update org profile if included
        if org_profile_data and org_profile_data.get("organization"):
            user_org_profile = instance.org_profiles.filter(
                organization=org_profile_data["organization"]
            ).first()

            if user_org_profile:
                if "role" in org_profile_data:
                    user_org_profile.role = org_profile_data["role"]
                if "job_title" in org_profile_data:
                    user_org_profile.job_title = org_profile_data["job_title"]
                user_org_profile.save()

        return instance
