"""One allowed and one denied case for every permission rule of the scheduling API."""

from datetime import timedelta

import pytest
from django.utils import timezone

from rapidconsult.scheduling.models import Consultation
from rapidconsult.scheduling.models import Department
from rapidconsult.scheduling.models import Location
from rapidconsult.scheduling.models import OnCallShift
from rapidconsult.scheduling.models import Organization
from rapidconsult.scheduling.models import Role
from rapidconsult.scheduling.models import Unit
from rapidconsult.scheduling.models import UnitMembership
from rapidconsult.scheduling.models import UserOrgProfile

pytestmark = pytest.mark.django_db


def _ids(response):
    data = response.data
    rows = data["results"] if isinstance(data, dict) else data
    return {row["id"] for row in rows}


# /api/profile/
# ------------------------------------------------------------------------------
class TestUserProfile:
    def test_member_can_read_colleague_profile(self, member_api_client, org_admin):
        response = member_api_client.get(f"/api/profile/{org_admin.id}/")

        assert response.status_code == 200
        assert response.data["username"] == org_admin.username

    def test_member_cannot_read_other_org_profile(self, member_api_client, other_org_admin):
        assert member_api_client.get(f"/api/profile/{other_org_admin.id}/").status_code == 404

    def test_member_cannot_update_colleague_profile(self, member_api_client, org_admin):
        response = member_api_client.patch(f"/api/profile/{org_admin.id}/", {"name": "Hacked"})

        assert response.status_code == 403
        org_admin.refresh_from_db()
        assert org_admin.name != "Hacked"

    def test_org_admin_can_update_member_profile(self, admin_api_client, org_member):
        response = admin_api_client.patch(f"/api/profile/{org_member.id}/", {"name": "Renamed"})

        assert response.status_code == 200
        org_member.refresh_from_db()
        assert org_member.name == "Renamed"

    def test_other_org_admin_cannot_update_profile(self, other_org_client, org_member):
        assert other_org_client.patch(f"/api/profile/{org_member.id}/", {"name": "Hacked"}).status_code == 404

    def test_user_can_update_own_profile(self, member_api_client, org_member):
        by_id = member_api_client.patch(f"/api/profile/{org_member.id}/", {"name": "By Id"})
        assert by_id.status_code == 200

        via_me = member_api_client.patch("/api/profile/me/", {"name": "Via Me"})
        assert via_me.status_code == 200
        org_member.refresh_from_db()
        assert org_member.name == "Via Me"

    def test_profile_update_cannot_change_org_profile(
        self, member_api_client, org_member, org_member_profile, organization, admin_role,
    ):
        response = member_api_client.patch(
            "/api/profile/me/",
            {"organizations": [{"id": org_member_profile.id, "role": {"name": "admin"}}]},
            format="json",
        )

        assert response.status_code == 200
        org_member_profile.refresh_from_db()
        assert org_member_profile.role != admin_role


# /api/allowed-location/ (UserOrgProfile)
# ------------------------------------------------------------------------------
class TestUserOrgProfile:
    def test_list_is_org_scoped(
        self, member_api_client, org_member_profile, org_admin_profile, other_org_admin_profile,
    ):
        response = member_api_client.get("/api/allowed-location/")

        assert response.status_code == 200
        assert _ids(response) == {org_member_profile.id, org_admin_profile.id}

    def test_retrieve_other_org_profile_is_404(self, member_api_client, other_org_admin_profile):
        assert member_api_client.get(f"/api/allowed-location/{other_org_admin_profile.id}/").status_code == 404

    def test_member_cannot_update_locations(self, member_api_client, org_member_profile, location, other_location):
        response = member_api_client.patch(
            f"/api/allowed-location/{org_member_profile.id}/update-locations/",
            {"allowed_locations": [location.id, other_location.id]},
            format="json",
        )

        assert response.status_code == 403
        assert set(org_member_profile.allowed_locations.all()) == {location}

    def test_org_admin_can_update_locations(self, admin_api_client, org_member_profile, location, other_location):
        response = admin_api_client.patch(
            f"/api/allowed-location/{org_member_profile.id}/update-locations/",
            {"allowed_locations": [location.id, other_location.id]},
            format="json",
        )

        assert response.status_code == 200
        assert set(org_member_profile.allowed_locations.all()) == {location, other_location}

    def test_other_org_admin_cannot_update_locations(self, other_org_client, org_member_profile, location):
        response = other_org_client.patch(
            f"/api/allowed-location/{org_member_profile.id}/update-locations/",
            {"allowed_locations": []},
            format="json",
        )

        assert response.status_code == 404
        assert set(org_member_profile.allowed_locations.all()) == {location}

    def test_member_cannot_delete_profile(self, member_api_client, org_admin_profile):
        assert member_api_client.delete(f"/api/allowed-location/{org_admin_profile.id}/").status_code == 403
        assert UserOrgProfile.objects.filter(pk=org_admin_profile.pk).exists()

    def test_org_admin_can_delete_profile(self, admin_api_client, org_member_profile):
        assert admin_api_client.delete(f"/api/allowed-location/{org_member_profile.id}/").status_code == 204
        assert not UserOrgProfile.objects.filter(pk=org_member_profile.pk).exists()

    def test_profiles_cannot_be_created_or_edited_directly(
        self, admin_api_client, org_member_profile, organization, admin_role, org_admin,
    ):
        created = admin_api_client.post(
            "/api/allowed-location/",
            {"user": org_admin.id, "organization": organization.id, "role": admin_role.id},
            format="json",
        )
        patched = admin_api_client.patch(
            f"/api/allowed-location/{org_member_profile.id}/", {"job_title": "x"}, format="json",
        )

        assert created.status_code == 405
        assert patched.status_code == 405


# /api/organizations/
# ------------------------------------------------------------------------------
class TestOrganization:
    def test_list_is_scoped_to_own_orgs(self, member_api_client, organization, other_organization):
        response = member_api_client.get("/api/organizations/")

        assert response.status_code == 200
        assert _ids(response) == {organization.id}

    def test_retrieve_other_org_is_404(self, member_api_client, other_organization):
        assert member_api_client.get(f"/api/organizations/{other_organization.id}/").status_code == 404

    def test_member_cannot_update(self, member_api_client, organization):
        response = member_api_client.patch(
            f"/api/organizations/{organization.id}/", {"name": "Hacked"}, format="json",
        )

        assert response.status_code == 403
        organization.refresh_from_db()
        assert organization.name != "Hacked"

    def test_org_admin_can_update_with_nested_address(self, admin_api_client, organization):
        response = admin_api_client.patch(
            f"/api/organizations/{organization.id}/",
            {"name": "Renamed Hospital", "address": {"city": "Pune", "label": "HQ"}},
            format="json",
        )

        assert response.status_code == 200
        organization.refresh_from_db()
        assert organization.name == "Renamed Hospital"
        assert organization.address.city == "Pune"

    def test_other_org_admin_cannot_update(self, other_org_client, organization):
        response = other_org_client.patch(
            f"/api/organizations/{organization.id}/", {"name": "Hacked"}, format="json",
        )

        assert response.status_code == 404

    def test_org_admin_cannot_create(self, admin_api_client):
        response = admin_api_client.post("/api/organizations/", {"name": "My Own Org"}, format="json")

        assert response.status_code == 403
        assert not Organization.objects.filter(name="My Own Org").exists()

    def test_superuser_can_create_with_nested_address(self, superuser_client):
        response = superuser_client.post(
            "/api/organizations/",
            {"name": "New Hospital", "address": {"address_1": "1 Main St", "city": "Mumbai"}},
            format="json",
        )

        assert response.status_code == 201
        created = Organization.objects.get(name="New Hospital")
        assert created.address.city == "Mumbai"

    def test_superuser_can_create_without_address(self, superuser_client):
        response = superuser_client.post("/api/organizations/", {"name": "No Address"}, format="json")

        assert response.status_code == 201
        assert Organization.objects.get(name="No Address").address is None


# /api/roles/
# ------------------------------------------------------------------------------
class TestRole:
    def test_member_can_list(self, member_api_client, member_role, admin_role):
        response = member_api_client.get("/api/roles/")

        assert response.status_code == 200
        assert {member_role.id, admin_role.id} <= _ids(response)

    def test_org_admin_cannot_write(self, admin_api_client, admin_role):
        created = admin_api_client.post("/api/roles/", {"name": "overlord"}, format="json")
        renamed = admin_api_client.patch(f"/api/roles/{admin_role.id}/", {"name": "nobody"}, format="json")
        deleted = admin_api_client.delete(f"/api/roles/{admin_role.id}/")

        assert {created.status_code, renamed.status_code, deleted.status_code} == {403}
        assert not Role.objects.filter(name="overlord").exists()
        admin_role.refresh_from_db()
        assert admin_role.name == "admin"

    def test_superuser_can_create(self, superuser_client):
        response = superuser_client.post("/api/roles/", {"name": "pharmacist"}, format="json")

        assert response.status_code == 201
        assert Role.objects.filter(name="pharmacist").exists()


# /api/locations/
# ------------------------------------------------------------------------------
class TestLocation:
    def test_list_without_org_param_returns_only_own_orgs(self, member_api_client, location, other_org_location):
        response = member_api_client.get("/api/locations/")

        assert response.status_code == 200
        assert _ids(response) == {location.id}

    def test_list_for_other_org_is_denied(self, member_api_client, other_organization, other_org_location):
        response = member_api_client.get("/api/locations/", {"organization_id": other_organization.id})

        assert response.status_code == 403

    def test_list_for_own_org(self, member_api_client, organization, location):
        response = member_api_client.get("/api/locations/", {"organization_id": organization.id})

        assert response.status_code == 200
        assert _ids(response) == {location.id}

    def test_member_cannot_create(self, member_api_client, organization):
        response = member_api_client.post(
            "/api/locations/",
            {"name": "Rogue", "organization": organization.id, "address": {"city": "X"}},
            format="json",
        )

        assert response.status_code == 403
        assert not Location.objects.filter(name="Rogue").exists()

    def test_org_admin_can_create(self, admin_api_client, organization):
        response = admin_api_client.post(
            "/api/locations/",
            {"name": "North Wing", "organization": organization.id, "address": {"city": "X"}},
            format="json",
        )

        assert response.status_code == 201
        assert Location.objects.filter(name="North Wing", organization=organization).exists()

    def test_admin_cannot_create_in_other_org(self, admin_api_client, other_organization):
        response = admin_api_client.post(
            "/api/locations/",
            {"name": "Rogue", "organization": other_organization.id, "address": {"city": "X"}},
            format="json",
        )

        assert response.status_code == 403
        assert not Location.objects.filter(name="Rogue").exists()

    def test_member_cannot_update_or_delete(self, member_api_client, location):
        patched = member_api_client.patch(f"/api/locations/{location.id}/", {"name": "Hacked"}, format="json")
        deleted = member_api_client.delete(f"/api/locations/{location.id}/")

        assert patched.status_code == 403
        assert deleted.status_code == 403
        location.refresh_from_db()
        assert location.name != "Hacked"

    def test_org_admin_can_update(self, admin_api_client, location):
        response = admin_api_client.patch(f"/api/locations/{location.id}/", {"name": "Renamed"}, format="json")

        assert response.status_code == 200
        location.refresh_from_db()
        assert location.name == "Renamed"


# /api/departments/
# ------------------------------------------------------------------------------
class TestDepartment:
    def test_list_without_org_param_returns_only_own_orgs(self, member_api_client, department, other_org_department):
        response = member_api_client.get("/api/departments/")

        assert response.status_code == 200
        assert _ids(response) == {department.id}

    def test_list_by_location_of_other_org_is_empty(self, member_api_client, other_org_department):
        response = member_api_client.get(
            "/api/departments/", {"location_id": other_org_department.location_id},
        )

        assert response.status_code == 200
        assert _ids(response) == set()

    def test_list_by_own_location(self, member_api_client, department, location):
        response = member_api_client.get("/api/departments/", {"location_id": location.id})

        assert _ids(response) == {department.id}

    def test_org_action_denied_for_other_org(self, member_api_client, other_organization):
        response = member_api_client.get("/api/departments/org/", {"organization_id": other_organization.id})

        assert response.status_code == 403

    def test_org_action_for_own_org(self, member_api_client, organization, department):
        response = member_api_client.get("/api/departments/org/", {"organization_id": organization.id})

        assert response.status_code == 200
        assert _ids(response) == {department.id}

    def test_member_cannot_create(self, member_api_client, location):
        response = member_api_client.post("/api/departments/", {"name": "Rogue", "location": location.id})

        assert response.status_code == 403
        assert not Department.objects.filter(name="Rogue").exists()

    def test_org_admin_can_create(self, admin_api_client, location):
        response = admin_api_client.post("/api/departments/", {"name": "Neurology", "location": location.id})

        assert response.status_code == 201
        assert Department.objects.filter(name="Neurology", location=location).exists()

    def test_member_cannot_delete(self, member_api_client, department):
        assert member_api_client.delete(f"/api/departments/{department.id}/").status_code == 403
        assert Department.objects.filter(pk=department.pk).exists()

    def test_org_admin_can_delete(self, admin_api_client, department):
        assert admin_api_client.delete(f"/api/departments/{department.id}/").status_code == 204
        assert not Department.objects.filter(pk=department.pk).exists()


# /api/units/
# ------------------------------------------------------------------------------
class TestUnit:
    def test_list_without_org_param_returns_only_own_orgs(self, member_api_client, unit, other_org_unit):
        response = member_api_client.get("/api/units/")

        assert response.status_code == 200
        assert _ids(response) == {unit.id}

    def test_list_by_department_of_other_org_is_empty(self, member_api_client, other_org_unit):
        response = member_api_client.get("/api/units/", {"department_id": other_org_unit.department_id})

        assert _ids(response) == set()

    def test_retrieve_other_org_unit_is_404(self, member_api_client, other_org_unit):
        assert member_api_client.get(f"/api/units/{other_org_unit.id}/").status_code == 404

    def test_member_cannot_create(self, member_api_client, department, chat_mocks):
        response = member_api_client.post("/api/units/", {"name": "Rogue", "department": department.id})

        assert response.status_code == 403
        assert not Unit.objects.filter(name="Rogue").exists()
        chat_mocks.create_group_chat.assert_not_called()

    def test_org_admin_can_create(self, admin_api_client, org_admin, department, chat_mocks):
        response = admin_api_client.post("/api/units/", {"name": "ICU", "department": department.id})

        assert response.status_code == 201
        created = Unit.objects.get(name="ICU")
        kwargs = chat_mocks.create_group_chat.call_args.kwargs
        assert kwargs["created_by_id"] == str(org_admin.id)
        assert kwargs["member_ids"] == [str(org_admin.id)]
        assert kwargs["unit_id"] == str(created.id)
        assert kwargs["organization_id"] == str(department.location.organization_id)

    def test_create_passes_django_user_ids_to_chat(
        self, user, admin_api_client, org_admin, org_member, org_member_profile, department, chat_mocks,
    ):
        # The bug this guards against only shows when profile id and user id differ
        assert org_member_profile.id != org_member.id

        response = admin_api_client.post(
            "/api/units/",
            {"name": "ICU", "department": department.id, "members": [{"user": org_member_profile.id}]},
            format="json",
        )

        assert response.status_code == 201
        member_ids = chat_mocks.create_group_chat.call_args.kwargs["member_ids"]
        assert sorted(member_ids) == sorted([str(org_member.id), str(org_admin.id)])

    def test_create_rejects_members_of_other_org(
        self, admin_api_client, department, other_org_admin_profile, chat_mocks,
    ):
        response = admin_api_client.post(
            "/api/units/",
            {"name": "ICU", "department": department.id, "members": [{"user": other_org_admin_profile.id}]},
            format="json",
        )

        assert response.status_code == 400
        assert not Unit.objects.filter(name="ICU").exists()

    def test_admin_cannot_create_in_other_org(self, admin_api_client, other_org_department, chat_mocks):
        response = admin_api_client.post("/api/units/", {"name": "Rogue", "department": other_org_department.id})

        assert response.status_code == 403
        assert not Unit.objects.filter(name="Rogue").exists()

    def test_member_cannot_update(self, member_api_client, unit):
        assert member_api_client.patch(f"/api/units/{unit.id}/", {"name": "Hacked"}).status_code == 403

    def test_org_admin_can_update(self, admin_api_client, unit):
        response = admin_api_client.patch(f"/api/units/{unit.id}/", {"name": "Renamed"})

        assert response.status_code == 200
        unit.refresh_from_db()
        assert unit.name == "Renamed"


# /api/unit-memberships/
# ------------------------------------------------------------------------------
class TestUnitMembership:
    @pytest.fixture
    def membership(self, unit, org_member_profile):
        return UnitMembership.objects.create(unit=unit, user=org_member_profile)

    @pytest.fixture
    def other_org_membership(self, other_org_unit, other_org_admin_profile):
        return UnitMembership.objects.create(unit=other_org_unit, user=other_org_admin_profile)

    def test_list_without_org_param_returns_only_own_orgs(self, member_api_client, membership, other_org_membership):
        response = member_api_client.get("/api/unit-memberships/")

        assert response.status_code == 200
        assert _ids(response) == {membership.id}

    def test_list_for_other_org_is_denied(self, member_api_client, other_organization, other_org_membership):
        response = member_api_client.get("/api/unit-memberships/", {"organization_id": other_organization.id})

        assert response.status_code == 403

    def test_member_cannot_create(self, member_api_client, unit, org_member_profile, chat_mocks):
        response = member_api_client.post(
            "/api/unit-memberships/", {"unit": unit.id, "user": org_member_profile.id, "is_admin": True},
        )

        assert response.status_code == 403
        assert not UnitMembership.objects.exists()
        chat_mocks.add_user_to_group_chat.assert_not_called()

    def test_org_admin_can_create(self, admin_api_client, unit, org_member, org_member_profile, chat_mocks):
        response = admin_api_client.post(
            "/api/unit-memberships/", {"unit": unit.id, "user": org_member_profile.id, "is_admin": False},
        )

        assert response.status_code == 201
        assert UnitMembership.objects.filter(unit=unit, user=org_member_profile).exists()
        chat_mocks.add_user_to_group_chat.assert_called_once_with(
            unit_id=unit.id, user_id=str(org_member.id), is_admin=False,
        )

    def test_admin_cannot_add_user_of_other_org(self, admin_api_client, unit, other_org_admin_profile, chat_mocks):
        response = admin_api_client.post(
            "/api/unit-memberships/", {"unit": unit.id, "user": other_org_admin_profile.id},
        )

        assert response.status_code == 403
        assert not UnitMembership.objects.exists()

    def test_member_cannot_update_or_delete(self, member_api_client, membership, chat_mocks):
        patched = member_api_client.patch(f"/api/unit-memberships/{membership.id}/", {"is_admin": True})
        deleted = member_api_client.delete(f"/api/unit-memberships/{membership.id}/")

        assert patched.status_code == 403
        assert deleted.status_code == 403
        membership.refresh_from_db()
        assert not membership.is_admin

    def test_org_admin_can_update_and_delete(self, admin_api_client, membership, chat_mocks):
        patched = admin_api_client.patch(f"/api/unit-memberships/{membership.id}/", {"is_admin": True})
        assert patched.status_code == 200
        membership.refresh_from_db()
        assert membership.is_admin

        deleted = admin_api_client.delete(f"/api/unit-memberships/{membership.id}/")
        assert deleted.status_code == 204
        assert not UnitMembership.objects.filter(pk=membership.pk).exists()


# /api/shifts/
# ------------------------------------------------------------------------------
class TestOnCallShift:
    @pytest.fixture
    def window(self):
        # In the future, so serializing the unit does not look up "current on-call" chats
        start = timezone.now() + timedelta(days=3)
        return start, start + timedelta(hours=8)

    @pytest.fixture
    def shift(self, unit, org_member_profile, window):
        return OnCallShift.objects.create(
            unit=unit, user=org_member_profile, start_time=window[0], end_time=window[1],
        )

    @pytest.fixture
    def other_org_shift(self, other_org_unit, other_org_admin_profile, window):
        return OnCallShift.objects.create(
            unit=other_org_unit, user=other_org_admin_profile, start_time=window[0], end_time=window[1],
        )

    def _payload(self, unit, profile, window):
        return {
            "unit": unit.id,
            "user": profile.id,
            "shift_type": "oncall",
            "start_time": window[0].isoformat(),
            "end_time": window[1].isoformat(),
        }

    def test_list_returns_only_own_orgs(self, member_api_client, shift, other_org_shift):
        response = member_api_client.get("/api/shifts/")

        assert response.status_code == 200
        assert _ids(response) == {shift.id}

    def test_list_by_unit_of_other_org_is_empty(self, member_api_client, other_org_shift):
        response = member_api_client.get("/api/shifts/", {"unit": other_org_shift.unit_id})

        assert _ids(response) == set()

    def test_member_cannot_create(self, member_api_client, unit, org_member_profile, window):
        response = member_api_client.post(
            "/api/shifts/", self._payload(unit, org_member_profile, window), format="json",
        )

        assert response.status_code == 403
        assert not OnCallShift.objects.exists()

    def test_org_admin_can_create(self, admin_api_client, unit, org_member_profile, window):
        response = admin_api_client.post(
            "/api/shifts/", self._payload(unit, org_member_profile, window), format="json",
        )

        assert response.status_code == 201
        assert OnCallShift.objects.filter(unit=unit, user=org_member_profile).exists()

    def test_role_with_assign_shifts_can_create(
        self, api_client_factory, org_profile_factory, organization, location, unit, org_member_profile, window,
    ):
        manager = org_profile_factory(organization, role="manager", locations=[location])

        response = api_client_factory(manager.user).post(
            "/api/shifts/", self._payload(unit, org_member_profile, window), format="json",
        )

        assert response.status_code == 201

    def test_admin_cannot_create_in_other_org(
        self, admin_api_client, other_org_unit, other_org_admin_profile, window,
    ):
        response = admin_api_client.post(
            "/api/shifts/", self._payload(other_org_unit, other_org_admin_profile, window), format="json",
        )

        assert response.status_code == 403
        assert not OnCallShift.objects.exists()

    def test_shift_user_must_belong_to_unit_org(self, admin_api_client, unit, other_org_admin_profile, window):
        response = admin_api_client.post(
            "/api/shifts/", self._payload(unit, other_org_admin_profile, window), format="json",
        )

        assert response.status_code == 400
        assert not OnCallShift.objects.exists()

    def test_member_cannot_update_or_delete(self, member_api_client, shift, window):
        new_end = (window[1] + timedelta(hours=1)).isoformat()
        patched = member_api_client.patch(f"/api/shifts/{shift.id}/", {"end_time": new_end}, format="json")
        deleted = member_api_client.delete(f"/api/shifts/{shift.id}/")

        assert patched.status_code == 403
        assert deleted.status_code == 403
        assert OnCallShift.objects.filter(pk=shift.pk, end_time=window[1]).exists()

    def test_org_admin_can_update_and_delete(self, admin_api_client, shift, window):
        new_end = window[1] + timedelta(hours=1)
        patched = admin_api_client.patch(
            f"/api/shifts/{shift.id}/", {"end_time": new_end.isoformat()}, format="json",
        )
        assert patched.status_code == 200
        shift.refresh_from_db()
        assert shift.end_time == new_end

        assert admin_api_client.delete(f"/api/shifts/{shift.id}/").status_code == 204

    def test_other_org_admin_cannot_delete(self, other_org_client, shift):
        assert other_org_client.delete(f"/api/shifts/{shift.id}/").status_code == 404
        assert OnCallShift.objects.filter(pk=shift.pk).exists()


# /api/consultations/
# ------------------------------------------------------------------------------
class TestConsultation:
    def _payload(self, organization, location, referred_to, **overrides):
        payload = {
            "patient_name": "Jane Doe",
            "patient_age": 54,
            "urgency": "routine",
            "status": "pending",
            "organization_id": organization.id,
            "location_id": location.id,
            "referred_to_doctor_id": referred_to.id,
        }
        payload.update(overrides)
        return payload

    def test_create_valid(
        self, member_api_client, organization, location, department, unit,
        org_member_profile, org_admin_profile, chat_mocks,
    ):
        response = member_api_client.post(
            "/api/consultations/",
            self._payload(organization, location, org_admin_profile, department_id=department.id, unit_id=unit.id),
            format="json",
        )

        assert response.status_code == 201
        consult = Consultation.objects.get()
        assert consult.referred_by_doctor == org_member_profile
        assert consult.referred_to_doctor == org_admin_profile
        assert consult.unit == unit
        chat_mocks.handle_consult_update_system_message.assert_called_once()

    def test_referred_by_is_forced_to_caller(
        self, member_api_client, organization, location, org_member_profile, org_admin_profile,
        org_profile_factory, chat_mocks,
    ):
        someone_else = org_profile_factory(organization, locations=[location])

        response = member_api_client.post(
            "/api/consultations/",
            self._payload(organization, location, org_admin_profile, referred_by_doctor_id=someone_else.id),
            format="json",
        )

        assert response.status_code == 201
        assert Consultation.objects.get().referred_by_doctor == org_member_profile

    def test_referred_by_cannot_be_changed_on_update(
        self, member_api_client, organization, location, org_member_profile, org_admin_profile,
        org_profile_factory, chat_mocks,
    ):
        someone_else = org_profile_factory(organization, locations=[location])
        consult = Consultation.objects.create(
            patient_name="Jane Doe", organization=organization, location=location,
            referred_by_doctor=org_member_profile, referred_to_doctor=org_admin_profile,
        )

        response = member_api_client.patch(
            f"/api/consultations/{consult.id}/",
            {
                "organization_id": organization.id,
                "location_id": location.id,
                "referred_by_doctor_id": someone_else.id,
                "diagnosis": "Updated",
            },
            format="json",
        )

        assert response.status_code == 200
        consult.refresh_from_db()
        assert consult.diagnosis == "Updated"
        assert consult.referred_by_doctor == org_member_profile

    def test_referred_to_must_belong_to_org(
        self, member_api_client, organization, location, other_org_admin_profile, chat_mocks,
    ):
        response = member_api_client.post(
            "/api/consultations/",
            self._payload(organization, location, other_org_admin_profile),
            format="json",
        )

        assert response.status_code == 400
        assert "referred_to_doctor_id" in response.data
        assert not Consultation.objects.exists()

    def test_unit_must_belong_to_org(
        self, member_api_client, organization, location, org_admin_profile, other_org_unit, chat_mocks,
    ):
        response = member_api_client.post(
            "/api/consultations/",
            self._payload(organization, location, org_admin_profile, unit_id=other_org_unit.id),
            format="json",
        )

        assert response.status_code == 400
        assert "unit_id" in response.data
        assert not Consultation.objects.exists()

    def test_department_must_belong_to_org(
        self, member_api_client, organization, location, org_admin_profile, other_org_department, chat_mocks,
    ):
        response = member_api_client.post(
            "/api/consultations/",
            self._payload(organization, location, org_admin_profile, department_id=other_org_department.id),
            format="json",
        )

        assert response.status_code == 400
        assert "department_id" in response.data
        assert not Consultation.objects.exists()

    def test_cannot_create_in_other_org(
        self, member_api_client, other_organization, other_org_location, other_org_admin_profile, chat_mocks,
    ):
        response = member_api_client.post(
            "/api/consultations/",
            self._payload(other_organization, other_org_location, other_org_admin_profile),
            format="json",
        )

        assert response.status_code == 403
        assert not Consultation.objects.exists()
