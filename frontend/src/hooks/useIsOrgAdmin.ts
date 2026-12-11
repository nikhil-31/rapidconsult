import {useContext} from "react";
import {AuthContext} from "../contexts/AuthContext";
import {isAnyOrgAdmin, isOrgAdmin} from "../utils/permissions";

/**
 * With an organization id: is the signed-in user an admin of that organization.
 * Without one: is the user an admin of at least one organization, which is
 * what gates the Admin page (it has its own organization picker).
 */
export function useIsOrgAdmin(organizationId?: number | string | null): boolean {
    const {user} = useContext(AuthContext);
    if (organizationId === undefined) {
        return isAnyOrgAdmin(user);
    }
    return isOrgAdmin(user, organizationId);
}
