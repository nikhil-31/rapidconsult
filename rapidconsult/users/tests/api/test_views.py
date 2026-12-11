import pytest
from rest_framework.test import APIRequestFactory

from rapidconsult.users.api.views import UserViewSet
from rapidconsult.users.models import User

STRONG_PASSWORD = "Zx9!vortex-Lamp-42"  # noqa: S105


class TestUserViewSetQueryset:
    @pytest.fixture
    def api_rf(self) -> APIRequestFactory:
        return APIRequestFactory()

    def _queryset_for(self, user, api_rf):
        view = UserViewSet()
        request = api_rf.get("/fake-url/")
        request.user = user
        view.request = request
        return view.get_queryset()

    def test_get_queryset_includes_self(self, user: User, api_rf: APIRequestFactory):
        assert user in self._queryset_for(user, api_rf)

    def test_get_queryset_is_org_scoped(self, org_member, org_admin, other_org_admin, user, api_rf):
        queryset = self._queryset_for(org_member, api_rf)

        assert org_member in queryset
        assert org_admin in queryset
        assert other_org_admin not in queryset
        assert user not in queryset


def _usernames(response):
    data = response.data
    rows = data["results"] if isinstance(data, dict) else data
    return {row["username"] for row in rows}


@pytest.mark.django_db
class TestUserRead:
    def test_list_returns_only_own_org(self, member_api_client, org_member, org_admin, other_org_admin):
        response = member_api_client.get("/api/users/")

        assert response.status_code == 200
        assert _usernames(response) == {org_member.username, org_admin.username}

    def test_retrieve_same_org_user(self, member_api_client, org_admin):
        response = member_api_client.get(f"/api/users/{org_admin.username}/")

        assert response.status_code == 200
        assert "password" not in response.data

    def test_retrieve_other_org_user_is_404(self, member_api_client, other_org_admin):
        response = member_api_client.get(f"/api/users/{other_org_admin.username}/")

        assert response.status_code == 404

    def test_all_excludes_self_and_other_orgs(
        self, member_api_client, org_admin, other_org_admin, organization, other_organization,
    ):
        response = member_api_client.get("/api/users/all/", {"organization_id": organization.id})
        assert response.status_code == 200
        assert _usernames(response) == {org_admin.username}

        # Asking for another organization does not reveal its users
        response = member_api_client.get("/api/users/all/", {"organization_id": other_organization.id})
        assert response.status_code == 200
        assert _usernames(response) == set()

    def test_search_is_org_scoped(self, member_api_client, org_admin, other_org_admin):
        User.objects.filter(pk__in=[org_admin.pk, other_org_admin.pk]).update(name="Findable Person")

        response = member_api_client.get("/api/users/search/", {"q": "Findable"})

        assert response.status_code == 200
        assert _usernames(response) == {org_admin.username}

    def test_anonymous_is_rejected(self, anon_api_client):
        assert anon_api_client.get("/api/users/").status_code in (401, 403)


@pytest.mark.django_db
class TestUserUpdate:
    def test_user_can_update_self(self, member_api_client, org_member):
        response = member_api_client.patch(f"/api/users/{org_member.username}/", {"name": "New Name"})

        assert response.status_code == 200
        org_member.refresh_from_db()
        assert org_member.name == "New Name"

    def test_member_cannot_update_other_user(self, member_api_client, org_admin):
        response = member_api_client.patch(
            f"/api/users/{org_admin.username}/",
            {"name": "Hacked", "password": STRONG_PASSWORD},
        )

        assert response.status_code == 403
        org_admin.refresh_from_db()
        assert org_admin.name != "Hacked"
        assert not org_admin.check_password(STRONG_PASSWORD)

    def test_org_admin_can_update_member(self, admin_api_client, org_member):
        response = admin_api_client.patch(
            f"/api/users/{org_member.username}/",
            {"name": "Renamed", "password": STRONG_PASSWORD},
        )

        assert response.status_code == 200
        org_member.refresh_from_db()
        assert org_member.name == "Renamed"
        assert org_member.check_password(STRONG_PASSWORD)

    def test_other_org_admin_cannot_update_user(self, api_client_factory, other_org_admin, org_member):
        client = api_client_factory(other_org_admin)

        response = client.patch(f"/api/users/{org_member.username}/", {"name": "Hacked"})

        assert response.status_code == 404
        org_member.refresh_from_db()
        assert org_member.name != "Hacked"

    def test_admin_cannot_change_credentials_of_user_in_foreign_org(
        self, admin_api_client, org_member, other_organization, org_profile_factory,
    ):
        # org_member also belongs to an organization the admin does not administer
        org_profile_factory(other_organization, user=org_member)

        denied = admin_api_client.patch(f"/api/users/{org_member.username}/", {"password": STRONG_PASSWORD})
        allowed = admin_api_client.patch(f"/api/users/{org_member.username}/", {"name": "Still Editable"})

        assert denied.status_code == 403
        assert allowed.status_code == 200
        org_member.refresh_from_db()
        assert not org_member.check_password(STRONG_PASSWORD)

    def test_self_password_change_valid(self, member_api_client, org_member):
        response = member_api_client.patch(f"/api/users/{org_member.username}/", {"password": STRONG_PASSWORD})

        assert response.status_code == 200
        org_member.refresh_from_db()
        assert org_member.check_password(STRONG_PASSWORD)

    @pytest.mark.parametrize("weak_password", ["12345678", "password", "short"])
    def test_password_change_runs_validators(self, member_api_client, org_member, weak_password):
        response = member_api_client.patch(f"/api/users/{org_member.username}/", {"password": weak_password})

        assert response.status_code == 400
        assert "password" in response.data
        org_member.refresh_from_db()
        assert not org_member.check_password(weak_password)

    def test_member_cannot_change_own_role(
        self, member_api_client, org_member, org_member_profile, organization, admin_role,
    ):
        response = member_api_client.patch(
            f"/api/users/{org_member.username}/",
            {"org_profile": {"organization": organization.id, "role": admin_role.id}},
            format="json",
        )

        assert response.status_code == 403
        org_member_profile.refresh_from_db()
        assert org_member_profile.role != admin_role

    def test_org_admin_can_change_member_role(
        self, admin_api_client, org_member, org_member_profile, organization, role_factory,
    ):
        nurse = role_factory("nurse")

        # Same multipart shape the Admin screen sends
        response = admin_api_client.patch(
            f"/api/users/{org_member.username}/",
            {
                "org_profile.organization": organization.id,
                "org_profile.role": nurse.id,
                "org_profile.job_title": "Head Nurse",
            },
            format="multipart",
        )

        assert response.status_code == 200
        org_member_profile.refresh_from_db()
        assert org_member_profile.role == nurse
        assert org_member_profile.job_title == "Head Nurse"

    def test_admin_cannot_change_role_in_organization_they_do_not_administer(
        self, admin_api_client, org_member, other_organization, org_profile_factory, admin_role,
    ):
        foreign_profile = org_profile_factory(other_organization, user=org_member)

        response = admin_api_client.patch(
            f"/api/users/{org_member.username}/",
            {"org_profile": {"organization": other_organization.id, "role": admin_role.id}},
            format="json",
        )

        assert response.status_code == 403
        foreign_profile.refresh_from_db()
        assert foreign_profile.role != admin_role


@pytest.mark.django_db
class TestUserRegister:
    def _payload(self, organization, role, **overrides):
        payload = {
            "username": "new.doctor",
            "name": "New Doctor",
            "email": "new.doctor@example.com",
            "password": STRONG_PASSWORD,
            "org_profile": {"organization": organization.id, "role": role.id, "job_title": "Registrar"},
        }
        payload.update(overrides)
        return payload

    def test_org_admin_can_register_in_own_org(self, admin_api_client, organization, member_role):
        response = admin_api_client.post(
            "/api/users/register/", self._payload(organization, member_role), format="json",
        )

        assert response.status_code == 201
        created = User.objects.get(username="new.doctor")
        assert created.check_password(STRONG_PASSWORD)
        profile = created.org_profiles.get()
        assert profile.organization == organization
        assert profile.role == member_role
        # The Admin screen reads the new org profile id from the response
        assert response.data["organizations"][0]["id"] == profile.id

    def test_member_cannot_register(self, member_api_client, organization, admin_role):
        response = member_api_client.post(
            "/api/users/register/", self._payload(organization, admin_role), format="json",
        )

        assert response.status_code == 403
        assert not User.objects.filter(username="new.doctor").exists()

    def test_admin_cannot_register_into_other_org(self, admin_api_client, other_organization, admin_role):
        response = admin_api_client.post(
            "/api/users/register/", self._payload(other_organization, admin_role), format="json",
        )

        assert response.status_code == 403
        assert not User.objects.filter(username="new.doctor").exists()

    def test_register_requires_organization(self, admin_api_client, organization, member_role):
        payload = self._payload(organization, member_role)
        payload["org_profile"] = {"role": member_role.id}

        response = admin_api_client.post("/api/users/register/", payload, format="json")

        assert response.status_code == 400
        assert not User.objects.filter(username="new.doctor").exists()

    def test_register_runs_password_validators(self, admin_api_client, organization, member_role):
        response = admin_api_client.post(
            "/api/users/register/",
            self._payload(organization, member_role, password="12345678"),  # noqa: S106
            format="json",
        )

        assert response.status_code == 400
        assert "password" in response.data
        assert not User.objects.filter(username="new.doctor").exists()
