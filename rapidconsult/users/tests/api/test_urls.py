from django.urls import resolve
from django.urls import reverse

from rapidconsult.users.models import User


def test_user_detail(user: User):
    assert (
        reverse("api:users-detail", kwargs={"username": user.username})
        == f"/api/users/{user.username}/"
    )
    assert resolve(f"/api/users/{user.username}/").view_name == "api:users-detail"


def test_user_list():
    assert reverse("api:users-list") == "/api/users/"
    assert resolve("/api/users/").view_name == "api:users-list"


def test_user_register():
    assert reverse("api:users-register-user") == "/api/users/register/"
    assert resolve("/api/users/register/").view_name == "api:users-register-user"


def test_user_all():
    assert reverse("api:users-all") == "/api/users/all/"
    assert resolve("/api/users/all/").view_name == "api:users-all"


def test_user_search():
    assert reverse("api:users-search") == "/api/users/search/"
    assert resolve("/api/users/search/").view_name == "api:users-search"
