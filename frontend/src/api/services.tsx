// src/api/services.ts
import api from "./axios";
import endpoints from "./endpoints";
import {PaginatedResponse} from "../models/PaginatedResponse";
import {Conversation} from "../models/ActiveConversation";
import {Department} from "../models/Department";
import {Location} from "../models/Location";
import {UserModel} from "../models/UserModel";
import {Unit} from "../models/Unit";
import {Message} from "../models/Message";
import {ProfileData} from "../models/ProfileData";
import {Contact} from "../models/Contact";
import {Shift} from "../models/Shift";
import {UnitMembership} from "../models/UnitMembership";
import {Role} from "../models/Role";
import {Consultation} from "../models/Consultation";
import {collectAllPages} from "../utils/pagination";

// Get all pages of a page-numbered list endpoint
const fetchAllPages = async <T, >(
    endpoint: string,
    params: Record<string, any> = {}
): Promise<T[]> =>
    collectAllPages<T>(async (page) => {
        const res = await api.get<PaginatedResponse<T> | T[]>(endpoint, {
            params: page > 1 ? {...params, page} : params,
        });
        return res.data;
    });

// Get active conversations
export const getActiveConversations = async (
    userId: string,
    organizationId: number,
    locationId: number,
    page_no: number,
    search: string,
): Promise<PaginatedResponse<Conversation>> => {
    const res = await api.get<PaginatedResponse<Conversation>>(
        endpoints.activeConversations,
        {
            params: {
                user_id: userId,
                organization_id: organizationId,
                location_id: locationId,
                page: page_no,
                search: search,
            },
        }
    );
    return res.data;
};

export const getActiveConversationDetail = async (
    userId: string,
    conversationId: string,
    locationId: number,
    organizationId: number
): Promise<Conversation> => {
    const res = await api.get<Conversation>(
        `${endpoints.activeConversations}${conversationId}`,
        {
            params: {
                user_id: userId,
                location_id: locationId,
                organization_id: organizationId,
            },
        }
    );
    return res.data;
};

// Get Locations
export const getLocations = async (
    organizationId: string,
    page: number = 1,
    pageSize: number = 20
): Promise<PaginatedResponse<Location>> => {
    const res = await api.get<PaginatedResponse<Location>>(endpoints.locations, {
        params: {
            organization_id: organizationId,
            page: page,
            page_size: pageSize,
        },
    });
    return res.data;
};

// Get departments
export const getDepartments = async (
    organizationId: string,
    page: number = 1,
    pageSize: number = 20
): Promise<PaginatedResponse<Department>> => {
    const res = await api.get<PaginatedResponse<Department>>(endpoints.departmentsOrg, {
        params: {
            organization_id: organizationId,
            page,
            page_size: pageSize,
        },
    });
    return res.data;
};

// Get Users
export const getUsers = async (
    organizationId: string,
    page: number = 1,
    pageSize: number = 20,
): Promise<PaginatedResponse<UserModel>> => {
    const res = await api.get<PaginatedResponse<UserModel>>(
        endpoints.usersAll,
        {
            params: {
                organization_id: organizationId,
                page: page,
                page_size: pageSize,
            },
        });
    return res.data;
};

// Get users location
export const getUsersLocation = async (
    organizationId: string,
    locationId: string,
    page: number = 1,
    pageSize: number = 20,
): Promise<PaginatedResponse<UserModel>> => {
    const res = await api.get<PaginatedResponse<UserModel>>(
        endpoints.usersAll,
        {
            params: {
                organization_id: organizationId,
                location_id: locationId,
                page: page,
                page_size: pageSize,
            },
        });
    return res.data;
};

// Get units with pagination
export const getUnits = async (
    organizationId: string,
    page: number = 1,
    pageSize: number = 20,
): Promise<PaginatedResponse<Unit>> => {
    const res = await api.get<PaginatedResponse<Unit>>(
        endpoints.units,
        {
            params: {
                organization_id: organizationId,
                page,
                page_size: pageSize,
            },
        });
    return res.data;
};

// Get messages
export const getMessages = async (
    conversationId: string,
    organizationId: number,
    locationId: number,
    page: number,
    pageSize: number = 50,
): Promise<PaginatedResponse<Message>> => {
    const res = await api.get<PaginatedResponse<Message>>(endpoints.messages, {
        params: {
            conversation_id: conversationId,
            page,
            page_size: pageSize,
            organization_id: organizationId,
            location_id: locationId,
        }
    });
    return res.data;
};

// Create a Text/ Image message
export const sendMessage = async (
    conversationId: string,
    organizationId: string,
    locationId: string,
    content: string,
    file?: File
): Promise<Message> => {
    const formData = new FormData();
    formData.append("conversationId", conversationId);
    formData.append("content", content);
    formData.append("organization_id", String(organizationId));
    formData.append("location_id", String(locationId));

    if (file) {
        formData.append("file", file);
    }

    const res = await api.post<Message>(
        endpoints.saveMessage, formData
    );

    return res.data;
};

// Get user profile
export const getUserProfile = async (userId: string): Promise<ProfileData> => {
    const res = await api.get<ProfileData>(`${endpoints.userProfile}${userId}/`);
    return res.data;
};

// Search users
export const searchUsers = async (query: string,
                                  organization_id: number | undefined,
                                  location_id: number | undefined): Promise<UserModel[]> => {
    const res = await api.get(endpoints.userSearch, {
        params: {
            q: query,
            organization_id: organization_id,
            location_id: location_id,
        },
    });

    // Normalize response to always be an array
    if (Array.isArray(res.data)) {
        return res.data;
    } else if (Array.isArray(res.data.results)) {
        return res.data.results;
    } else {
        return [];
    }
};

// Create department
export const createDepartment = async (formData: FormData) => {
    const res = await api.post(endpoints.departments, formData, {
        headers: {"Content-Type": "multipart/form-data"},
    });
    return res.data;
};

// Update department
export const updateDepartment = async (departmentId: number, formData: FormData) => {
    const res = await api.patch(`${endpoints.departments}${departmentId}/`, formData, {
        headers: {"Content-Type": "multipart/form-data"},
    });
    return res.data;
};

// Get profile
export const getProfile = async (): Promise<ProfileData> => {
    const res = await api.get<ProfileData>(endpoints.profileMe);
    return res.data;
};

// Update profile (with FormData for file upload)
export const updateProfile = async (formData: FormData) => {
    const res = await api.patch(endpoints.profileMe, formData, {
        headers: {"Content-Type": "multipart/form-data"},
    });
    return res.data;
};

// Add contact
export const addContact = async (contact: Partial<Contact>) => {
    const res = await api.post(endpoints.contacts, contact);
    return res.data;
};

// Update contact
export const updateContact = async (contactId: number, contact: Partial<Contact>) => {
    const res = await api.put(`${endpoints.contacts}${contactId}/`, contact);
    return res.data;
};

// Delete contact
export const deleteContact = async (contactId: number) => {
    const res = await api.delete(`${endpoints.contacts}${contactId}/`);
    return res.data;
};

// Create location
export const createLocation = async (formData: FormData): Promise<Location> => {
    const res = await api.post<Location>(endpoints.locations, formData, {
        headers: {"Content-Type": "multipart/form-data"},
    });
    return res.data;
};

// update location
export const updateLocation = async (
    id: string | number,
    formData: FormData
): Promise<Location> => {
    const res = await api.patch<Location>(`${endpoints.locations}${id}/`, formData, {
        headers: {"Content-Type": "multipart/form-data"},
    });
    return res.data;
};

// Delete location
export const deleteLocation = async (id: string | number): Promise<void> => {
    await api.delete(`${endpoints.locations}${id}/`);
};

// Delete department
export const deleteDepartment = async (departmentId: number): Promise<void> => {
    await api.delete(`${endpoints.departments}${departmentId}/`);
};

// Delete unit
export const deleteUnit = async (unitId: number): Promise<void> => {
    await api.delete(`${endpoints.units}${unitId}/`);
};

// Remove a user from an organization by deleting their org profile. There is
// no endpoint that deletes the user account itself.
export const removeUserFromOrganization = async (orgProfileId: number): Promise<void> => {
    await api.delete(`${endpoints.allowedLocations}${orgProfileId}/`);
};

// Create or get a direct conversation
export const startDirectConversation = async (
    user1Id: string | undefined,
    user2Id: string | number | undefined,
    organizationId: string | number | undefined,
    locationId: string | number | undefined
): Promise<{ conversation_id: string }> => {
    const res = await api.post(endpoints.activeConversations, {
        type: "direct",
        user1_id: user1Id,
        user2_id: user2Id,
        organization_id: organizationId,
        location_id: locationId,
    });
    return res.data;
};

// Create group conversation
export const createGroupConversation = async (
    name: string,
    description: string,
    organization_id: string,
    location_id: string,
    member_ids: number[],
): Promise<Conversation> => {
    const response = await api.post(endpoints.activeConversations, {
            type: "group",
            name: name,
            description: description,
            organization_id: organization_id,
            location_id: location_id,
            member_ids: member_ids,
            unit_id: 0,
        },
    );
    return response.data;
};

// Get departments by location
export const getDepartmentsByLocation = async (
    locationId: number,
    page: number = 1,
    pageSize: number = 20
): Promise<Department[]> => {
    const res = await api.get<PaginatedResponse<Department>>(endpoints.departments, {
        params: {
            location_id: locationId,
            page,
            page_size: pageSize,
        },
    });
    return res.data.results;
};

// Get units by department
export const getUnitsByDepartment = async (
    departmentId: number,
    page: number = 1,
    pageSize: number = 20
): Promise<Unit[]> => {
    const res = await api.get<PaginatedResponse<Unit>>(endpoints.units, {
        params: {
            department_id: departmentId,
            page,
            page_size: pageSize,
        },
    });
    return res.data.results;
};

// Login request
export const loginRequest = async (username: string, password: string): Promise<UserModel> => {
    const response = await api.post(endpoints.authToken, {username, password});
    return response.data;
};

// Get shifts by unit
export const getShiftsByUnit = async (
    unitId: number,
    shiftType: string | undefined,
    start_date: string,
    end_date: string
): Promise<Shift[]> => {
    const params = {
        unit: unitId,
        shift_type: shiftType,
        start_date: start_date,
        end_date: end_date
    };
    return await fetchAllPages<Shift>(endpoints.shifts, params);
};

// Get my shifts
export const getMyShifts = async (
    userOrgProfileId: string | null,
    selectedLocationId: number | null,
    shiftType: string | undefined,
    start_date: string,
    end_date: string
): Promise<Shift[]> => {
    const params = {
        user: userOrgProfileId,
        location: selectedLocationId,
        shift_type: shiftType,
        start_date: start_date,
        end_date: end_date
    };
    return await fetchAllPages<Shift>(endpoints.shifts, params);
};

// Delete shift
export const deleteShift = async (id: number): Promise<void> => {
    const url = `${endpoints.shifts}${id}/`;
    return await api.delete(url);
};

// Update shift
export const updateShift = async (
    shiftId: number,
    start_time: string,
    end_time: string
) => {
    const res = await api.patch(`${endpoints.shifts}${shiftId}/`, {
        start_time,
        end_time
    });
    return res.data;
};

// Create shift
export const createShift = async (payload: {
    user: number;
    unit: number;
    start_time: string;
    end_time: string;
    shift_type: string;
}): Promise<Shift> => {
    const res = await api.post<Shift>(endpoints.shifts, payload);
    return res.data;
};

// Get unit details by id
export const getUnitById = async (unitId: number): Promise<Unit> => {
    const res = await api.get<Unit>(`${endpoints.units}${unitId}/`);
    return res.data;
};

// Add a user as a member to unit
export const addUnitMember = async (
    unitId: number,
    orgUserId: number,
    isAdmin: boolean = false
): Promise<UnitMembership> => {
    const res = await api.post<UnitMembership>(`${endpoints.unitMemberships}`, {
        unit: unitId,
        user: orgUserId,
        is_admin: isAdmin,
    });
    return res.data;
};

// Remove unit members for a user
export const deleteUnitMember = async (id: number): Promise<void> => {
    return await api.delete(`${endpoints.unitMemberships}${id}/`);
};

// Add or remove admin status for unit members
export const updateUnitMemberAdminStatus = async (
    id: number,
    isAdmin: boolean
): Promise<UnitMembership> => {
    const res = await api.patch<UnitMembership>(
        `${endpoints.unitMemberships}${id}/`,
        {is_admin: isAdmin}
    );
    return res.data;
};

// Create unit
export const createUnit = async (formData: FormData): Promise<Unit> => {
    const res = await api.post<Unit>(`${endpoints.units}`, formData, {
        headers: {
            'Content-Type': 'multipart/form-data',
        },
    });
    return res.data;
};

// Update unit
export const updateUnit = async (
    unitId: number,
    formData: FormData
): Promise<Unit> => {
    const res = await api.patch<Unit>(
        `${endpoints.units}${unitId}/`,
        formData,
        {
            headers: {
                'Content-Type': 'multipart/form-data',
            },
        }
    );
    return res.data;
};

// Fetch roles
export const fetchRoles = async (): Promise<Role[]> => {
    const res = await api.get<PaginatedResponse<Role>>(`${endpoints.roles}`);
    return res.data.results;
};

// Create user
export const createUser = async (
    formData: FormData
): Promise<UserModel> => {
    const res = await api.post<UserModel>(`${endpoints.userRegister}`, formData, {
        headers: {
            'Content-Type': 'multipart/form-data',
        },
    });
    return res.data;
};

// Update user
export const updateUser = async (
    username: string,
    formData: FormData
): Promise<UserModel> => {
    const res = await api.patch<UserModel>(
        `${endpoints.users}${username}/`,
        formData,
        {
            headers: {
                'Content-Type': 'multipart/form-data',
            },
        }
    );
    return res.data;
};

// Allowed locations
export const updateAllowedLocations = async (
    orgProfileId: number,
    allowedLocations: number[]
): Promise<void> => {
    return await api.patch(
        `${endpoints.allowedLocations}${orgProfileId}/update-locations/`,
        {allowed_locations: allowedLocations},
        {
            headers: {
                'Content-Type': 'application/json',
            },
        }
    );
};

// Create consultation
export const createConsultation = async (
    values: Partial<Consultation>
): Promise<Consultation> => {
    const res = await api.post<Consultation>(`${endpoints.consultations}`, values);
    return res.data;
};

export type ConsultationStatus = "pending" | "in_progress" | "completed" | "closed";

// Get every consultation with this status (all pages)
export const getConsultationsByStatus = async (
    status: ConsultationStatus,
    organization_id: string,
    location_id: string
): Promise<Consultation[]> => {
    return await fetchAllPages<Consultation>(endpoints.consultations, {
        status: status,
        organization_id: organization_id,
        location_id: location_id,
    });
};

export interface ConsultationStatusPayload {
    status: ConsultationStatus;
    consultant_remarks: string;
    consultant_review: string;
    organization_id: number;
    location_id: number;
    closed_at?: string;
}

// closed_at is only set when the consultation ends ("closed" or "completed")
export const buildConsultationStatusPayload = (
    status: ConsultationStatus,
    remarks: string,
    review: string,
    organization_id: number,
    location_id: number,
    now: Date = new Date()
): ConsultationStatusPayload => {
    const payload: ConsultationStatusPayload = {
        status,
        consultant_remarks: remarks,
        consultant_review: review,
        organization_id,
        location_id,
    };
    if (status === "closed" || status === "completed") {
        payload.closed_at = now.toISOString();
    }
    return payload;
};

/**
 * Update a consultation's status and remarks.
 * @param id Consultation ID
 * @param status New status value ("in_progress", "completed", "closed", etc.)
 * @param remarks Consultant remarks
 * @param review Consultant review
 * @param organization_id - Selected organization id
 * @param location_id - selected location id
 */
export const updateConsultationStatus = async (
    id: number,
    status: ConsultationStatus,
    remarks: string,
    review: string,
    organization_id: number,
    location_id: number
) => {
    const payload = buildConsultationStatusPayload(status, remarks, review, organization_id, location_id);
    const res = await api.patch(`${endpoints.consultations}${id}/`, payload);
    return res.data;
};

export const updateConsultation = async (
    id: number,
    values: Partial<Consultation>
): Promise<Consultation> => {
    const res = await api.put(`${endpoints.consultations}${id}/`, values);
    return res.data;
};

export const registerDevice = async (payload: {
    registration_id: string;
    type: "fcm" | "apns" | "web";
    device_type?: string;
}): Promise<void> => {
    await api.post(endpoints.devices, payload);
};

export const unregisterDevice = async (registrationId: string): Promise<void> => {
    await api.post(endpoints.devicesUnregister, {
        registration_id: registrationId,
    });
};

