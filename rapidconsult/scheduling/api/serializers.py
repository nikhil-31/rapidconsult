from django.contrib.auth import get_user_model
from rest_framework import serializers

from rapidconsult.chats.api.mongo import create_direct_message_conv
from rapidconsult.chats.mongo.models import UserConversation
from config.roles import get_permissions_for_role
from rapidconsult.scheduling.models import Address, Organization, Location, Department, Unit, UserOrgProfile, \
    UnitMembership, Role, OnCallShift, Consultation
from rapidconsult.users.api.serializers import ContactSerializer
from rapidconsult.chats.api.serializers import UserConversationSerializer

User = get_user_model()


class AddressSerializer(serializers.ModelSerializer):
    class Meta:
        model = Address
        fields = '__all__'


class OrganizationSerializer(serializers.ModelSerializer):
    address = AddressSerializer(required=False, allow_null=True)

    class Meta:
        model = Organization
        fields = '__all__'

    def create(self, validated_data):
        address_data = validated_data.pop("address", None)
        if address_data:
            validated_data["address"] = Address.objects.create(**address_data)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        if "address" in validated_data:
            address_data = validated_data.pop("address")
            if address_data is None:
                instance.address = None
            elif instance.address:
                for key, value in address_data.items():
                    setattr(instance.address, key, value)
                instance.address.save()
            else:
                instance.address = Address.objects.create(**address_data)
        return super().update(instance, validated_data)


class LocationSerializer(serializers.ModelSerializer):
    address = AddressSerializer()
    organization = serializers.PrimaryKeyRelatedField(queryset=Organization.objects.all())
    display_picture = serializers.ImageField(required=False, allow_null=True)

    class Meta:
        model = Location
        fields = ["id", "name", "organization", "address", "display_picture"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get('request')
        if instance.display_picture and request:
            data['display_picture'] = request.build_absolute_uri(instance.display_picture.url)
        return data

    def create(self, validated_data):
        address_data = validated_data.pop("address", None)
        if address_data:
            address, _ = Address.objects.get_or_create(**address_data)
            validated_data["address"] = address
        return super().create(validated_data)

    def update(self, instance, validated_data):
        address_data = validated_data.pop("address", None)
        if address_data:
            if instance.address:
                for key, value in address_data.items():
                    setattr(instance.address, key, value)
                instance.address.save()
            else:
                instance.address = Address.objects.create(**address_data)
        return super().update(instance, validated_data)


class DepartmentSerializer(serializers.ModelSerializer):
    location = serializers.PrimaryKeyRelatedField(
        queryset=Location.objects.all(), write_only=True
    )
    location_details = LocationSerializer(source='location', read_only=True)

    class Meta:
        model = Department
        fields = ['id', 'name', 'location', 'location_details', 'display_picture']


class RoleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Role
        fields = ['id', 'name']


class UserOrgProfileLocationUpdateSerializer(serializers.ModelSerializer):
    allowed_locations = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Location.objects.all()
    )

    class Meta:
        model = UserOrgProfile
        fields = ['allowed_locations']

    def validate_allowed_locations(self, locations):
        profile = self.instance or self.context.get("org_profile")
        for loc in locations:
            if loc.organization_id != profile.organization_id:
                raise serializers.ValidationError(
                    f"Location '{loc.name}' does not belong to the same organization."
                )
        return locations


class UserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'name', 'email', 'profile_picture']


class UserOrgProfileSerializer(serializers.ModelSerializer):
    organization = OrganizationSerializer()
    role = RoleSerializer()
    allowed_locations = LocationSerializer(many=True)
    permissions = serializers.SerializerMethodField()
    user = UserSummarySerializer()

    class Meta:
        model = UserOrgProfile
        fields = ['id', 'organization', 'role', 'job_title', 'allowed_locations', 'permissions', 'user']

    def get_permissions(self, obj):
        if obj.role:
            return get_permissions_for_role(obj.role.name)
        return []


class UserProfileSerializer(serializers.ModelSerializer):
    # Contacts are managed through /api/contacts/, org profiles (role, job title,
    # allowed locations) by org admins through /api/users/ and /api/allowed-location/.
    contacts = ContactSerializer(source='phone_numbers', many=True, read_only=True)
    organizations = UserOrgProfileSerializer(source='org_profiles', many=True, read_only=True)

    class Meta:
        model = User
        fields = [
            'id', 'username', 'name', 'email', 'profile_picture',
            'contacts', 'organizations'
        ]
        read_only_fields = ['username']


class UnitMembershipSerializer(serializers.ModelSerializer):
    user = serializers.PrimaryKeyRelatedField(queryset=UserOrgProfile.objects.all())
    user_details = UserOrgProfileSerializer(source='user', read_only=True)

    class Meta:
        model = UnitMembership
        fields = ['id', 'unit', 'user', 'is_admin', 'joined_at', 'user_details']
        read_only_fields = ['id', 'joined_at']


class UnitWriteSerializer(serializers.ModelSerializer):
    department = serializers.PrimaryKeyRelatedField(queryset=Department.objects.all())
    members = UnitMembershipSerializer(source='unitmembership_set', many=True, required=False)

    class Meta:
        model = Unit
        fields = ['id', 'name', 'department', 'display_picture', 'members']

    def create(self, validated_data):
        members_data = validated_data.pop('unitmembership_set', [])
        unit = Unit.objects.create(**validated_data)
        for member in members_data:
            member.pop('unit', None)  # the membership always belongs to the unit being written
            UnitMembership.objects.create(unit=unit, **member)
        return unit

    def update(self, instance, validated_data):
        members_data = validated_data.pop('unitmembership_set', None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if members_data is not None:
            instance.unitmembership_set.all().delete()
            for member in members_data:
                member.pop('unit', None)
                UnitMembership.objects.create(unit=instance, **member)
        return instance


class UnitSerializer(serializers.ModelSerializer):
    department = DepartmentSerializer(read_only=True)
    members = UnitMembershipSerializer(source='unitmembership_set', many=True, required=False)
    oncall = serializers.SerializerMethodField()

    class Meta:
        model = Unit
        fields = ['id', 'name', 'department', 'display_picture', 'members', 'oncall']

    def create(self, validated_data):
        members_data = validated_data.pop('unitmembership_set', [])
        unit = Unit.objects.create(**validated_data)
        for member in members_data:
            UnitMembership.objects.create(unit=unit, **member)
        return unit

    def update(self, instance, validated_data):
        members_data = validated_data.pop('unitmembership_set', None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if members_data is not None:
            # Clear existing and replace
            instance.unitmembership_set.all().delete()
            for member in members_data:
                UnitMembership.objects.create(unit=instance, **member)
        return instance

    def get_oncall(self, obj):
        shifts = obj.get_current_oncall_shifts()

        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return None

        results = []
        for shift in shifts:
            user_profile = shift.user
            user = user_profile.user

            # Find primary contact
            primary_contact = None
            if hasattr(user, "phone_numbers"):
                contact_qs = user.phone_numbers.all()
                primary_contact = contact_qs.filter(primary=True).first() or contact_qs.first()

            request_user_id = str(request.user.id)
            on_call_user_id = str(user.id)
            organization_id = str(user_profile.organization.id)
            location_id = str(shift.unit.department.location.id)

            is_same_id = request_user_id == on_call_user_id
            user_conversation = None
            if not is_same_id:
                user_conversation = UserConversation.objects(
                    userId=request_user_id,
                    conversationType="direct",
                    directMessage__otherParticipantId=on_call_user_id,
                ).first()

                if not user_conversation:
                    conv = create_direct_message_conv(request_user_id, on_call_user_id, organization_id=organization_id,
                                                      location_id=location_id)

                    if conv:
                        user_conversation = UserConversation.objects(
                            userId=request_user_id,
                            conversationType="direct",
                            directMessage__otherParticipantId=on_call_user_id,
                        ).first()

                    print(f'conversation {user_conversation.userId}')

            results.append({
                "id": shift.id,
                "user_id": user_profile.id,
                "name": user.name,
                "job_title": user_profile.job_title,
                "shift_start": shift.start_time,
                "shift_end": shift.end_time,
                "primary_contact": ContactSerializer(primary_contact).data if primary_contact else None,
                "conversation": UserConversationSerializer(user_conversation).data if user_conversation else None,
            })
        return results


class OnCallShiftSerializer(serializers.ModelSerializer):
    user = serializers.PrimaryKeyRelatedField(queryset=UserOrgProfile.objects.all(), write_only=True)
    unit = serializers.PrimaryKeyRelatedField(queryset=Unit.objects.all(), write_only=True)

    user_details = UserOrgProfileSerializer(source='user', read_only=True)
    unit_details = UnitSerializer(source='unit', read_only=True)

    class Meta:
        model = OnCallShift
        fields = ['id', 'user', 'unit', 'shift_type', 'start_time', 'end_time', 'user_details', 'unit_details']


class ConsultationSerializer(serializers.ModelSerializer):
    referred_by_doctor = UserOrgProfileSerializer(read_only=True)
    referred_by_doctor_id = serializers.PrimaryKeyRelatedField(
        queryset=UserOrgProfile.objects.all(),
        source='referred_by_doctor',
        write_only=True,
        required=False
    )
    referred_to_doctor = UserOrgProfileSerializer(read_only=True)
    referred_to_doctor_id = serializers.PrimaryKeyRelatedField(
        queryset=UserOrgProfile.objects.all(),
        source='referred_to_doctor',
        write_only=True,
        required=False
    )

    department = DepartmentSerializer(read_only=True)
    department_id = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.all(),
        source='department',
        write_only=True,
        required=False
    )

    unit = UnitSerializer(read_only=True)
    unit_id = serializers.PrimaryKeyRelatedField(
        queryset=Unit.objects.all(),
        source='unit',
        write_only=True,
        required=False
    )

    organization_id = serializers.PrimaryKeyRelatedField(
        queryset=Organization.objects.all(),
        source='organization',
        write_only=True,
        required=False
    )
    location_id = serializers.PrimaryKeyRelatedField(
        queryset=Location.objects.all(),
        source='location',
        write_only=True,
        required=False
    )

    class Meta:
        model = Consultation
        fields = [
            'id',
            'patient_name',
            'patient_age',
            'patient_sex',
            'ward',
            'referred_by_doctor',
            'referred_by_doctor_id',
            'referred_to_doctor',
            'referred_to_doctor_id',
            'urgency',
            'diagnosis',
            'reason_for_referral',
            'status',
            'consultant_remarks',
            'consultant_review',
            'review_notes',
            'consultation_datetime',
            'closed_at',
            'organization',
            'organization_id',
            'location',
            'location_id',
            'department',
            'department_id',
            'unit',
            'unit_id',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['created_at', 'updated_at']

    def validate(self, attrs):
        request = self.context.get("request")
        user = getattr(request, "user", None)

        if self.instance is None:
            organization = attrs.get("organization")
            location = attrs.get("location")
            if organization is None:
                raise serializers.ValidationError({"organization_id": "This field is required."})
            if location is None:
                raise serializers.ValidationError({"location_id": "This field is required."})
            if location.organization_id != organization.id:
                raise serializers.ValidationError(
                    {"location_id": "Location does not belong to this organization."}
                )

            # The referring doctor is always the caller, whatever the client sent.
            caller_profile = None
            if user is not None and user.is_authenticated:
                caller_profile = user.org_profiles.filter(organization=organization).first()
            if caller_profile is None:
                raise serializers.ValidationError(
                    {"organization_id": "You do not belong to this organization."}
                )
            if not caller_profile.allowed_locations.filter(pk=location.pk).exists():
                raise serializers.ValidationError(
                    {"location_id": "You do not have access to this location."}
                )
            attrs["referred_by_doctor"] = caller_profile

            if attrs.get("referred_to_doctor") is None:
                raise serializers.ValidationError({"referred_to_doctor_id": "This field is required."})
        else:
            # Who referred the patient, and where from, cannot be rewritten afterwards.
            attrs.pop("referred_by_doctor", None)
            attrs.pop("organization", None)
            attrs.pop("location", None)
            organization = self.instance.organization

        organization_id = getattr(organization, "id", None)

        referred_to = attrs.get("referred_to_doctor")
        if referred_to is not None and referred_to.organization_id != organization_id:
            raise serializers.ValidationError(
                {"referred_to_doctor_id": "Doctor does not belong to this organization."}
            )

        department = attrs.get("department")
        if department is not None and (
            department.location is None or department.location.organization_id != organization_id
        ):
            raise serializers.ValidationError(
                {"department_id": "Department does not belong to this organization."}
            )

        unit = attrs.get("unit")
        if unit is not None and (
            unit.department is None
            or unit.department.location is None
            or unit.department.location.organization_id != organization_id
        ):
            raise serializers.ValidationError(
                {"unit_id": "Unit does not belong to this organization."}
            )

        return attrs
