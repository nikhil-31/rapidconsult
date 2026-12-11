import {ReadyState} from "react-use-websocket";
import {Conversation} from "../models/ActiveConversation";
import {deserializeMessage, Message} from "../models/Message";

// Pure helpers shared by ChatView, Vox, OnCall and NotificationContext.
// Nothing in here touches React state, sockets or the DOM.

// ---------------------------------------------------------------------------
// Socket plumbing
// ---------------------------------------------------------------------------

/** Parse a websocket frame. Returns null for anything that is not a JSON object. */
export function parseSocketEvent(raw: unknown): Record<string, any> | null {
    if (typeof raw !== "string") return null;
    try {
        const data = JSON.parse(raw);
        return data && typeof data === "object" && !Array.isArray(data) ? data : null;
    } catch {
        return null;
    }
}

/** User-facing text for a websocket ready state. */
export function connectionLabel(readyState: ReadyState): string {
    switch (readyState) {
        case ReadyState.CONNECTING:
            return "Connecting…";
        case ReadyState.OPEN:
            return "Connected";
        case ReadyState.CLOSING:
        case ReadyState.CLOSED:
            return "Disconnected";
        default:
            return "Not connected";
    }
}

// ---------------------------------------------------------------------------
// Messages
// ---------------------------------------------------------------------------

const toTime = (value: string | undefined | null): number => {
    const time = value ? new Date(value).getTime() : NaN;
    return Number.isNaN(time) ? 0 : time;
};

/**
 * Merge `incoming` into `existing` by message id, oldest first. An incoming
 * copy replaces the one already held (it carries fresher read receipts).
 */
export function mergeMessages(existing: Message[], incoming: Message[]): Message[] {
    if (incoming.length === 0) return existing;

    const byId = new Map<string, Message>();
    const withoutId: Message[] = [];
    [...existing, ...incoming].forEach((msg) => {
        if (msg.id) {
            byId.set(msg.id, msg);
        } else {
            withoutId.push(msg);
        }
    });

    // Array.prototype.sort is stable, so equal timestamps keep arrival order.
    return [...Array.from(byId.values()), ...withoutId].sort(
        (a, b) => toTime(a.timestamp) - toTime(b.timestamp)
    );
}

/**
 * Apply the "latest N messages" snapshot the chat socket sends on every
 * (re)connect. Messages already loaded (older pages included) are kept.
 *
 * If the snapshot does not overlap what is loaded and the server says there is
 * more history, messages were missed while disconnected and merging would
 * leave a silent hole, so the snapshot replaces the list instead.
 */
export function mergeHistorySnapshot(
    existing: Message[],
    snapshot: Message[],
    snapshotHasMore: boolean
): { messages: Message[]; replaced: boolean } {
    if (existing.length === 0) {
        return {messages: mergeMessages([], snapshot), replaced: true};
    }
    const known = new Set(existing.map((m) => m.id));
    const overlaps = snapshot.some((m) => known.has(m.id));
    if (!overlaps && snapshotHasMore && snapshot.length > 0) {
        return {messages: mergeMessages([], snapshot), replaced: true};
    }
    return {messages: mergeMessages(existing, snapshot), replaced: false};
}

/**
 * Record that `userId` has read everything up to `readAt`. Returns the same
 * array when nothing changed so React can skip the render.
 */
export function applyReadReceipt(
    messages: Message[],
    userId: string | number | undefined | null,
    readAt: string | undefined | null
): Message[] {
    if (userId === undefined || userId === null || userId === "" || !readAt) {
        return messages;
    }
    const reader = String(userId);
    const readTime = toTime(readAt);
    if (!readTime) return messages;

    let changed = false;
    const next = messages.map((msg) => {
        if (toTime(msg.timestamp) > readTime) return msg;
        const readBy = msg.readBy ?? [];
        if (readBy.some((r) => String(r.userId) === reader)) return msg;
        changed = true;
        return {...msg, readBy: [...readBy, {userId: reader, readAt}]};
    });
    return changed ? next : messages;
}

export type ReadStatus = "sent" | "read" | "read-by-some" | "read-by-all";

export interface ReadState {
    status: ReadStatus;
    /** People other than the sender who have read the message. */
    readerCount: number;
    label: string;
}

/**
 * Read state of a message from its sender's point of view.
 * `recipientCount` is the number of participants other than the sender
 * (1 for a direct chat, memberCount - 1 for a group); omit it when unknown.
 */
export function getReadState(
    msg: Pick<Message, "senderId" | "readBy">,
    isGroup: boolean,
    recipientCount?: number
): ReadState {
    const sender = String(msg.senderId);
    const readers = new Set(
        (msg.readBy ?? []).map((r) => String(r.userId)).filter((id) => id !== sender)
    );
    const readerCount = readers.size;

    if (readerCount === 0) {
        return {status: "sent", readerCount, label: "Sent"};
    }
    if (!isGroup) {
        return {status: "read", readerCount, label: "Read"};
    }
    if (recipientCount && recipientCount > 0 && readerCount >= recipientCount) {
        return {status: "read-by-all", readerCount, label: "Read by everyone"};
    }
    return {status: "read-by-some", readerCount, label: `Read by ${readerCount}`};
}

// ---------------------------------------------------------------------------
// Typing indicator (other people typing)
// ---------------------------------------------------------------------------

export interface TypingUser {
    userId: string;
    name: string;
}

export function addTypingUser(users: TypingUser[], userId: string, name: string): TypingUser[] {
    return users.some((u) => u.userId === userId) ? users : [...users, {userId, name}];
}

export function removeTypingUser(users: TypingUser[], userId: string): TypingUser[] {
    return users.some((u) => u.userId === userId)
        ? users.filter((u) => u.userId !== userId)
        : users;
}

// ---------------------------------------------------------------------------
// Conversation list
// ---------------------------------------------------------------------------

const sameConversation = (conv: Conversation, conversationId: string) =>
    String(conv.conversationId) === String(conversationId);

export function findConversation(
    conversations: Conversation[],
    conversationId: string
): Conversation | undefined {
    return conversations.find((c) => sameConversation(c, conversationId));
}

/** Put `conversation` first, dropping any older copy of it. */
export function prependConversation(
    conversations: Conversation[],
    conversation: Conversation
): Conversation[] {
    return [
        conversation,
        ...conversations.filter((c) => !sameConversation(c, conversation.conversationId)),
    ];
}

/** Keep the first occurrence of each conversation. */
export function dedupeConversations(conversations: Conversation[]): Conversation[] {
    const seen = new Set<string>();
    return conversations.filter((c) => {
        const id = String(c.conversationId);
        if (seen.has(id)) return false;
        seen.add(id);
        return true;
    });
}

export function toLastMessage(message: Message): NonNullable<Conversation["lastMessage"]> {
    return {
        messageId: message.id,
        content: message.content,
        senderId: message.senderId,
        senderName: message.senderName,
        timestamp: message.timestamp,
        type: message.type,
    };
}

/** Copy of `conversation` with `message` as its latest message. */
export function withLastMessage(conversation: Conversation, message: Message): Conversation {
    return {
        ...conversation,
        lastMessage: toLastMessage(message),
        updatedAt: message.timestamp || conversation.updatedAt,
    };
}

/**
 * A new message arrived for `conversationId`: set it as that conversation's
 * last message, optionally bump its unread count, and move it to the top.
 *
 * The same message can reach the list twice (the open chat's socket and the
 * notifications socket), so a message that is already the conversation's last
 * message changes nothing. Returns the same array when the conversation is not
 * in the list; the caller decides whether to fetch it.
 */
export function applyIncomingMessage(
    conversations: Conversation[],
    conversationId: string,
    message: Message,
    options: { incrementUnread: boolean }
): Conversation[] {
    const current = findConversation(conversations, conversationId);
    if (!current) return conversations;
    if (message.id && current.lastMessage?.messageId === message.id) return conversations;

    // A late event for an older message must not replace a newer preview.
    const isOlder =
        !!current.lastMessage &&
        toTime(message.timestamp) > 0 &&
        toTime(message.timestamp) < toTime(current.lastMessage.timestamp);

    const updated: Conversation = {
        ...(isOlder ? current : withLastMessage(current, message)),
        unreadCount: options.incrementUnread
            ? (current.unreadCount || 0) + 1
            : current.unreadCount,
    };
    return isOlder
        ? conversations.map((c) => (c === current ? updated : c))
        : prependConversation(conversations, updated);
}

/**
 * The user has read `conversationId`: zero its unread count and, when given,
 * record the new `lastReadAt`. Same array when nothing changes.
 */
export function markConversationRead(
    conversations: Conversation[],
    conversationId: string,
    lastReadAt?: string | null
): Conversation[] {
    const current = findConversation(conversations, conversationId);
    if (!current) return conversations;
    const nextLastReadAt = lastReadAt || current.lastReadAt;
    if (!current.unreadCount && nextLastReadAt === current.lastReadAt) return conversations;
    return conversations.map((c) =>
        c === current ? {...c, unreadCount: 0, lastReadAt: nextLastReadAt} : c
    );
}

// ---------------------------------------------------------------------------
// Notifications socket
// ---------------------------------------------------------------------------

export interface MessageNotification {
    conversationId: string;
    message: Message;
}

/**
 * Normalise a `new_message_notification` event. The conversation id is taken
 * from the event or, failing that, from the message. Returns null when there
 * is no usable conversation id or message.
 */
export function parseMessageNotification(data: Record<string, any> | null): MessageNotification | null {
    if (!data || !data.message || typeof data.message !== "object") return null;
    const conversationId =
        data.conversationId ?? data.conversation_id ?? data.message.conversationId;
    if (conversationId === undefined || conversationId === null || conversationId === "") {
        return null;
    }
    const message = deserializeMessage({...data.message, conversationId: String(conversationId)});
    return {conversationId: String(conversationId), message};
}

/** Read the count out of an `unread_count` event; null when it is not a number. */
export function parseUnreadCount(data: Record<string, any> | null): number | null {
    const value = Number(data?.unread_count ?? data?.unreadCount);
    return Number.isFinite(value) && value >= 0 ? value : null;
}
