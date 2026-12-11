import {canManageShifts, getAdminOrgProfiles, hasOrgPermission, isAnyOrgAdmin, isOrgAdmin} from "./permissions";

const profile = (orgId: number, roleName: string | null, permissions: string[] = []) => ({
    id: orgId * 10,
    organization: {id: orgId, name: `Org ${orgId}`},
    role: roleName === null ? null : {id: 1, name: roleName},
    permissions,
});

const admin = {organizations: [profile(1, "Admin", ["assign_shifts"]), profile(2, "doctor", ["view_schedule"])]};
const manager = {organizations: [profile(1, "manager", ["assign_shifts", "view_schedule"])]};
const doctor = {organizations: [profile(1, "doctor", ["view_schedule"])]};

describe("isOrgAdmin", () => {
    test("admin role is matched case-insensitively and only in its own organization", () => {
        expect(isOrgAdmin(admin, 1)).toBe(true);
        expect(isOrgAdmin(admin, "1")).toBe(true);
        expect(isOrgAdmin(admin, 2)).toBe(false);
        expect(isOrgAdmin(admin, 3)).toBe(false);
    });

    test("other roles, missing roles and missing users are not admins", () => {
        expect(isOrgAdmin(manager, 1)).toBe(false);
        expect(isOrgAdmin(doctor, 1)).toBe(false);
        expect(isOrgAdmin({organizations: [profile(1, null)]}, 1)).toBe(false);
        expect(isOrgAdmin({organizations: [profile(1, "administrator")]}, 1)).toBe(false);
        expect(isOrgAdmin(null, 1)).toBe(false);
        expect(isOrgAdmin({}, 1)).toBe(false);
    });

    test("no organization id means no admin rights", () => {
        expect(isOrgAdmin(admin, undefined)).toBe(false);
        expect(isOrgAdmin(admin, null)).toBe(false);
        expect(isOrgAdmin(admin, "")).toBe(false);
    });

    test("a superuser is admin of every organization", () => {
        expect(isOrgAdmin({is_superuser: true, organizations: []}, 42)).toBe(true);
        expect(isAnyOrgAdmin({is_superuser: true})).toBe(true);
    });
});

describe("isAnyOrgAdmin / getAdminOrgProfiles", () => {
    test("true when the user administers at least one organization", () => {
        expect(isAnyOrgAdmin(admin)).toBe(true);
        expect(isAnyOrgAdmin(manager)).toBe(false);
        expect(isAnyOrgAdmin({organizations: []})).toBe(false);
        expect(isAnyOrgAdmin(null)).toBe(false);
    });

    test("returns only the profiles with the admin role", () => {
        expect(getAdminOrgProfiles(admin).map((p) => p.organization.id)).toEqual([1]);
        expect(getAdminOrgProfiles(doctor)).toEqual([]);
        expect(getAdminOrgProfiles(null)).toEqual([]);
    });
});

describe("shift permissions", () => {
    test("admins and roles with assign_shifts can manage shifts in their organization", () => {
        expect(canManageShifts(admin, 1)).toBe(true);
        expect(canManageShifts(manager, 1)).toBe(true);
        expect(canManageShifts(doctor, 1)).toBe(false);
    });

    test("the permission does not carry over to another organization", () => {
        expect(canManageShifts(admin, 2)).toBe(false);
        expect(canManageShifts(manager, 2)).toBe(false);
        expect(canManageShifts(manager, undefined)).toBe(false);
    });

    test("an admin holds permissions that are not listed on the profile", () => {
        const bareAdmin = {organizations: [profile(1, "ADMIN", [])]};
        expect(hasOrgPermission(bareAdmin, 1, "assign_shifts")).toBe(true);
        expect(hasOrgPermission(doctor, 1, "view_schedule")).toBe(true);
        expect(hasOrgPermission(doctor, 1, "assign_shifts")).toBe(false);
    });
});
