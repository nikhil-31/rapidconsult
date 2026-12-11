export interface MessageMedia {
    url: string;
    filename: string;
    size: number;
    mimeType: string;
}

export interface ReadReceipt {
    userId: string;
    readAt: string;
}

export interface Message {
    id: string;
    conversationId: string;
    senderId: string;
    senderName: string;
    content: string;
    type: string;
    timestamp: string;
    replyTo?: Message;
    readBy?: ReadReceipt[];
    media?: MessageMedia;
}

const toId = (value: unknown): string =>
    value === undefined || value === null ? "" : String(value);

function deserializeMedia(media: any): MessageMedia | undefined {
    if (!media || typeof media !== "object" || !media.url) return undefined;
    return {
        url: media.url,
        filename: media.filename ?? "",
        size: Number(media.size) || 0,
        mimeType: media.mimeType ?? "",
    };
}

/**
 * Build a Message from the backend shape (chat socket, notifications socket
 * and REST all use MongoMessageSerializer). Missing fields get safe defaults.
 */
export function deserializeMessage(data: any): Message {
    const source = data && typeof data === "object" ? data : {};
    // The backend falls back to a bare id string when the replied-to message
    // cannot be expanded; there is nothing to render in that case.
    const replyTo =
        source.replyTo && typeof source.replyTo === "object"
            ? deserializeMessage(source.replyTo)
            : undefined;

    return {
        id: toId(source.id),
        conversationId: toId(source.conversationId),
        senderId: toId(source.senderId),
        senderName: source.senderName ?? "",
        content: source.content ?? "",
        type: source.type ?? "text",
        timestamp: source.timestamp ?? "",
        replyTo,
        readBy: Array.isArray(source.readBy)
            ? source.readBy
                .filter((r: any) => r && r.userId !== undefined && r.userId !== null)
                .map((r: any) => ({
                    userId: String(r.userId),
                    readAt: r.readAt ?? "",
                }))
            : [],
        media: deserializeMedia(source.media),
    };
}
