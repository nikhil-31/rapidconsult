from django.db.models.signals import m2m_changed, post_delete, post_save
from django.dispatch import receiver
from django.utils import timezone
from rapidconsult.chats.mongo.models import User as MongoUser
from mongoengine import DoesNotExist

from rapidconsult.scheduling.models import UserOrgProfile
from .models import User


@receiver(post_save, sender=User)
def sync_user_to_mongo(sender, instance, created, **kwargs):
    try:
        mongo_user = MongoUser.objects.get(sql_user_id=str(instance.pk))
    except DoesNotExist:
        mongo_user = MongoUser(sql_user_id=str(instance.pk))

    mongo_user.username = instance.username
    mongo_user.email = instance.email
    mongo_user.displayName = instance.name
    mongo_user.profile_picture = instance.profile_picture.url if instance.profile_picture else None
    mongo_user.status = mongo_user.status or "offline"
    mongo_user.lastSeen = instance.last_login
    mongo_user.createdAt = getattr(instance, "date_joined", None)
    mongo_user.updatedAt = timezone.now()

    # Saving allowed locations into mongo
    allowed_location_ids = (
        UserOrgProfile.objects.filter(user=instance).values_list("allowed_locations__id", flat=True)
    )
    mongo_user.allowed_locations = [str(loc_id) for loc_id in allowed_location_ids if loc_id]

    mongo_user.save()


@receiver(post_delete, sender=User)
def delete_mongo_user(sender, instance, **kwargs):
    MongoUser.objects(sql_user_id=str(instance.pk)).delete()


def _resync_users(user_ids):
    """Refresh the Mongo copy (incl. allowed locations) of the given SQL users."""
    for user in User.objects.filter(pk__in={user_id for user_id in user_ids if user_id}):
        sync_user_to_mongo(sender=User, instance=user, created=False)


@receiver(m2m_changed, sender=UserOrgProfile.allowed_locations.through)
def sync_allowed_locations_to_mongo(sender, instance, action, reverse, pk_set, **kwargs):
    """Keep the Mongo user's ``allowed_locations`` in step with the m2m.

    Covers ``profile.allowed_locations.add/remove/set/clear`` (what the
    ``update-locations`` API action and the admin do) and the reverse side,
    ``location.permitted_users.add/remove/clear``.
    """
    if not reverse:
        # instance is the UserOrgProfile
        if action in ("post_add", "post_remove", "post_clear"):
            _resync_users([instance.user_id])
        return

    # instance is the Location; pk_set holds UserOrgProfile ids
    if action == "pre_clear":
        # post_clear carries no pk_set: remember who is affected
        instance._cleared_profile_user_ids = list(
            instance.permitted_users.values_list("user_id", flat=True)
        )
    elif action == "post_clear":
        _resync_users(getattr(instance, "_cleared_profile_user_ids", []))
    elif action in ("post_add", "post_remove"):
        _resync_users(
            UserOrgProfile.objects.filter(pk__in=pk_set or []).values_list("user_id", flat=True)
        )


@receiver(post_delete, sender=UserOrgProfile)
def sync_mongo_user_on_profile_delete(sender, instance, **kwargs):
    """A deleted profile takes its allowed locations with it."""
    _resync_users([instance.user_id])
