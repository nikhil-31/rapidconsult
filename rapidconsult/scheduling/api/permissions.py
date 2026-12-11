from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied

from config.roles import get_permissions_for_role

ADMIN_ROLE_NAME = "admin"


def _org_id(org):
    return getattr(org, "pk", org)


def user_org_ids(user):
    """Ids of the organizations the user has a profile in."""
    return list(
        user.org_profiles.exclude(organization__isnull=True)
        .values_list("organization_id", flat=True)
        .distinct()
    )


def admin_org_ids(user):
    """Ids of the organizations in which the user holds the admin role."""
    return list(
        user.org_profiles.filter(role__name__iexact=ADMIN_ROLE_NAME)
        .exclude(organization__isnull=True)
        .values_list("organization_id", flat=True)
        .distinct()
    )


def is_org_member(user, org):
    org_id = _org_id(org)
    if org_id is None or not user.is_authenticated:
        return False
    return user.is_superuser or user.org_profiles.filter(organization_id=org_id).exists()


def is_org_admin(user, org):
    """
    An "org admin" is a user with a UserOrgProfile in that organization whose
    role is named "admin" (case-insensitive). Django superusers count as admin
    of every organization.
    """
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    org_id = _org_id(org)
    if org_id is None:
        return False
    return user.org_profiles.filter(
        organization_id=org_id, role__name__iexact=ADMIN_ROLE_NAME
    ).exists()


def has_org_permission(user, org, permission_name):
    """
    True for org admins, and for members of the organization whose role grants
    `permission_name` in config.roles.
    """
    if is_org_admin(user, org):
        return True
    org_id = _org_id(org)
    if org_id is None:
        return False
    profiles = user.org_profiles.filter(organization_id=org_id).select_related("role")
    return any(
        profile.role and permission_name in get_permissions_for_role(profile.role.name)
        for profile in profiles
    )


def check_org_admin_or_raise(user, org):
    if not is_org_admin(user, org):
        raise PermissionDenied("Only organization admins can perform this action.")


def check_org_member_or_raise(user, org):
    if not is_org_member(user, org):
        raise PermissionDenied("You do not belong to this organization.")


class IsOrgAdminForObject(permissions.BasePermission):
    """
    Allows access only to users with an admin-role in the object's organization.
    """

    def has_object_permission(self, request, view, obj):
        return is_org_admin(request.user, obj.organization)


class IsOrgAdminOrReadOnly(permissions.BasePermission):
    """
    Read access for any authenticated user (the view's queryset is expected to
    be scoped to the caller's organizations, see OrgScopedQuerysetMixin).
    Writes on an existing object require the caller to be an admin of the
    object's organization, resolved through `view.get_object_organization(obj)`.

    A view may set `org_write_permission` (a permission name from config.roles)
    to also let non-admin roles holding that permission write.

    Object creation has no object to check: views must call
    `view.check_org_write(org)` in `perform_create`.
    """

    message = "Only organization admins can perform this action."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        return can_write_org(request.user, view, view.get_object_organization(obj))


def can_write_org(user, view, org):
    permission_name = getattr(view, "org_write_permission", None)
    if permission_name:
        return has_org_permission(user, org, permission_name)
    return is_org_admin(user, org)


class OrgScopedQuerysetMixin:
    """
    Restricts a viewset's queryset to rows of the organizations the caller
    belongs to. Set `org_lookup` to the ORM path from the model to its
    Organization ("pk" when the model *is* Organization).

    `?organization_id=` narrows further and is rejected with 403 when the
    caller is not a member of that organization. Without it the caller gets
    the rows of all of their organizations, never every row.
    """

    org_lookup = "organization"

    def scope_to_user_orgs(self, queryset):
        user = self.request.user
        org_id = self.request.query_params.get("organization_id")
        suffix = "" if self.org_lookup == "pk" else "_id"

        if org_id:
            if not str(org_id).isdigit():
                return queryset.none()
            check_org_member_or_raise(user, int(org_id))
            return queryset.filter(**{f"{self.org_lookup}{suffix}": org_id})

        if user.is_superuser:
            return queryset
        return queryset.filter(**{f"{self.org_lookup}{suffix}__in": user_org_ids(user)})

    def get_object_organization(self, obj):
        if self.org_lookup == "pk":
            return obj
        for part in self.org_lookup.split("__"):
            if obj is None:
                return None
            obj = getattr(obj, part, None)
        return obj

    def check_org_write(self, org):
        if not can_write_org(self.request.user, self, org):
            raise PermissionDenied(IsOrgAdminOrReadOnly.message)


def visible_users_queryset(user, queryset):
    """Users the caller may see: themselves and members of their organizations."""
    if user.is_superuser:
        return queryset
    from django.db.models import Q

    return queryset.filter(
        Q(pk=user.pk) | Q(org_profiles__organization_id__in=user_org_ids(user))
    ).distinct()


def can_manage_user(actor, target):
    """
    True when `actor` may modify the account `target`: it is their own account,
    or `actor` is admin of at least one organization `target` belongs to.
    Superuser accounts can only be modified by themselves or another superuser.
    """
    if not actor.is_authenticated:
        return False
    if actor.pk == target.pk or actor.is_superuser:
        return True
    if target.is_superuser:
        return False
    return target.org_profiles.filter(organization_id__in=admin_org_ids(actor)).exists()


class IsSelfOrOrgAdminOrReadOnly(permissions.BasePermission):
    """
    For views whose objects are User rows (queryset scoped with
    `visible_users_queryset`): anyone who can see the user may read it, only
    the user themselves or an admin of one of their organizations may write.
    """

    message = "You can only modify your own account unless you are an organization admin."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        return can_manage_user(request.user, obj)
