from rest_framework.permissions import BasePermission
from rest_framework.exceptions import PermissionDenied
from rapidconsult.scheduling.models import UserOrgProfile

ORGANIZATION_PARAMS = ("organization_id", "organizationId")
LOCATION_PARAMS = ("location_id", "locationId")


def _first_param(request, names):
    """First non-empty value among ``names``, looked up in the body then the query string."""
    for source in (request.data, request.query_params):
        for name in names:
            try:
                value = source.get(name)
            except AttributeError:
                # A JSON body that is not an object (e.g. a list)
                break
            if value not in (None, ""):
                return value
    return None


def get_organization_id(request):
    return _first_param(request, ORGANIZATION_PARAMS)


def get_location_id(request):
    return _first_param(request, LOCATION_PARAMS)


class HasOrgLocationAccess(BasePermission):
    """
    Permission that checks if a user belongs to an organization
    and has access to the given location.

    The ids are read from the request body or the query string, as
    ``organization_id`` / ``location_id`` or ``organizationId`` / ``locationId``.
    """

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False

        organization_id = get_organization_id(request)
        location_id = get_location_id(request)

        if not organization_id or not location_id:
            raise PermissionDenied("You must specify an organization and location")

        try:
            org_profile = UserOrgProfile.objects.filter(
                user_id=user.id,
                organization_id=organization_id
            ).first()
        except (TypeError, ValueError):
            org_profile = None
        if org_profile is None:
            raise PermissionDenied("User is not part of this organization_id")

        allowed_location_ids = [str(loc.id) for loc in org_profile.allowed_locations.all()]
        if str(location_id) not in allowed_location_ids:
            raise PermissionDenied("User does not have access to this location_id")

        return True
