"""SQL -> Mongo user sync (rapidconsult/users/signals.py), which the chat relies on."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from rapidconsult.chats.mongo.models import User as MongoUser

pytestmark = pytest.mark.django_db

# 1x1 transparent GIF
GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00"
    b"\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
)


def mongo_user(user):
    return MongoUser.objects.get(sql_user_id=str(user.id))


def test_profile_picture_is_synced(user):
    assert mongo_user(user).profile_picture is None

    user.profile_picture = SimpleUploadedFile("me.gif", GIF, content_type="image/gif")
    user.save()

    assert mongo_user(user).profile_picture == user.profile_picture.url


def test_allowed_locations_follow_the_m2m(org_member, org_member_profile, location, other_location):
    assert mongo_user(org_member).allowed_locations == [str(location.id)]

    org_member_profile.allowed_locations.add(other_location)
    assert sorted(mongo_user(org_member).allowed_locations) == sorted(
        [str(location.id), str(other_location.id)],
    )

    org_member_profile.allowed_locations.remove(location)
    assert mongo_user(org_member).allowed_locations == [str(other_location.id)]

    org_member_profile.allowed_locations.clear()
    assert mongo_user(org_member).allowed_locations == []


def test_allowed_locations_follow_the_reverse_side(org_member, org_member_profile, other_location):
    other_location.permitted_users.add(org_member_profile)
    assert str(other_location.id) in mongo_user(org_member).allowed_locations

    other_location.permitted_users.clear()
    assert str(other_location.id) not in mongo_user(org_member).allowed_locations


def test_update_locations_api_refreshes_mongo(
    admin_api_client, org_member, org_member_profile, location, other_location,
):
    response = admin_api_client.patch(
        f"/api/allowed-location/{org_member_profile.id}/update-locations/",
        {"allowed_locations": [other_location.id]},
        format="json",
    )

    assert response.status_code == 200
    assert mongo_user(org_member).allowed_locations == [str(other_location.id)]


def test_deleting_a_profile_removes_its_locations(org_member, org_member_profile):
    org_member_profile.delete()
    assert mongo_user(org_member).allowed_locations == []
