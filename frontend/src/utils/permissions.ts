// Mirrors the backend rules in rapidconsult/scheduling/api/permissions.py.
// These helpers only decide what the UI shows; the API enforces the rules.

export const ADMIN_ROLE_NAME = "admin";
export const ASSIGN_SHIFTS_PERMISSION = "assign_shifts";

interface OrgProfileLike {
    organization?: { id: number | string } | null;
    role?: { name?: string | null } | null;
    permissions?: string[] | null;
}

export interface PermissionUser {
    // Not part of the login response today; honoured if the API starts sending it.
    is_superuser?: boolean;
    organizations?: OrgProfileLike[] | null;
}

type OrgId = number | string | null | undefined;

const sameOrg = (profile: OrgProfileLike, organizationId: OrgId): boolean =>
    organizationId !== null &&
    organizationId !== undefined &&
    organizationId !== "" &&
    profile.organization != null &&
    String(profile.organization.id) === String(organizationId);

const hasAdminRole = (profile: OrgProfileLike): boolean =>
    (profile.role?.name ?? "").trim().toLowerCase() === ADMIN_ROLE_NAME;

/** Org profiles of the user in which they hold the admin role. */
export function getAdminOrgProfiles<P extends OrgProfileLike>(
    user: { organizations?: P[] | null } | null | undefined
): P[] {
    return (user?.organizations ?? []).filter(
        (profile) => profile.organization != null && hasAdminRole(profile)
    );
}

/**
 * Org admin = the user's profile in that organization has the role "admin"
 * (case-insensitive), or the user is a superuser.
 */
export function isOrgAdmin(user: PermissionUser | null | undefined, organizationId: OrgId): boolean {
    if (!user) return false;
    if (user.is_superuser) return true;
    return (user.organizations ?? []).some(
        (profile) => sameOrg(profile, organizationId) && hasAdminRole(profile)
    );
}

/** True when the user is admin of at least one organization (or a superuser). */
export function isAnyOrgAdmin(user: PermissionUser | null | undefined): boolean {
    if (!user) return false;
    if (user.is_superuser) return true;
    return getAdminOrgProfiles(user).length > 0;
}

/**
 * Org admins hold every permission; other roles hold the ones listed for them
 * in config/roles.py, which the API returns per org profile as `permissions`.
 */
export function hasOrgPermission(
    user: PermissionUser | null | undefined,
    organizationId: OrgId,
    permission: string
): boolean {
    if (!user) return false;
    if (isOrgAdmin(user, organizationId)) return true;
    return (user.organizations ?? []).some(
        (profile) => sameOrg(profile, organizationId) && (profile.permissions ?? []).includes(permission)
    );
}

/** Shift create/update/delete: admin or a role with `assign_shifts` (manager). */
export function canManageShifts(user: PermissionUser | null | undefined, organizationId: OrgId): boolean {
    return hasOrgPermission(user, organizationId, ASSIGN_SHIFTS_PERMISSION);
}
