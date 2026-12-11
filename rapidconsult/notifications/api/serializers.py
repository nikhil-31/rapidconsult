from rest_framework import serializers
from ..models import UserDevice

class UserDeviceSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserDevice
        fields = ['id', 'registration_id', 'type', 'active', 'date_created', 'device_type']
        read_only_fields = ['id', 'date_created']
        extra_kwargs = {
            # Re-registering a known token must reach create()'s update_or_create
            # (which reactivates it) instead of failing the unique check with a 400.
            # Required and non-blank: a missing token must never create or match
            # a device row.
            'registration_id': {'validators': [], 'required': True, 'allow_blank': False},
            # Required and validated against UserDevice.DEVICE_TYPE_CHOICES.
            'type': {'required': True},
        }

    def create(self, validated_data):
        user = self.context['request'].user
        registration_id = validated_data['registration_id']
        type = validated_data['type']
        os = validated_data.get('device_type')

        device, created = UserDevice.objects.update_or_create(
            registration_id=registration_id,
            defaults={
                'user': user,
                'type': type,
                'active': True,
                'device_type': os,
            }
        )
        return device
