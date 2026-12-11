import api from "../api/axios";
import endpoints from "../api/endpoints";
import {deserializeMessage, Message} from "../models/Message";

export interface FileMessageParams {
    conversationId: string;
    organizationId: number | string;
    locationId: number | string;
    content: string;
    file: File;
    replyTo?: string | null;
}

/**
 * POST one file message to the save-message endpoint.
 *
 * Same request as `sendMessage` in api/services, plus `replyTo`. The org and
 * location go out under both spellings: `organization_id` / `location_id` is
 * what the permission check reads, `organizationId` / `locationId` is what the
 * view stores on the message.
 */
export async function sendFileMessage(params: FileMessageParams): Promise<Message> {
    const formData = new FormData();
    formData.append("conversationId", params.conversationId);
    formData.append("content", params.content);
    formData.append("organization_id", String(params.organizationId));
    formData.append("location_id", String(params.locationId));
    formData.append("organizationId", String(params.organizationId));
    formData.append("locationId", String(params.locationId));
    if (params.replyTo) {
        formData.append("replyTo", params.replyTo);
    }
    formData.append("file", params.file);

    const res = await api.post(endpoints.saveMessage, formData);
    return deserializeMessage(res.data);
}
