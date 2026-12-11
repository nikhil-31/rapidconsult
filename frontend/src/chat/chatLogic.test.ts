import {ReadyState} from "react-use-websocket";
import {Conversation} from "../models/ActiveConversation";
import {deserializeMessage, Message} from "../models/Message";
import {
    addTypingUser,
    applyIncomingMessage,
    applyReadReceipt,
    connectionLabel,
    dedupeConversations,
    getReadState,
    markConversationRead,
    mergeHistorySnapshot,
    mergeMessages,
    parseMessageNotification,
    parseSocketEvent,
    parseUnreadCount,
    prependConversation,
    removeTypingUser,
} from "./chatLogic";

const msg = (id: string, minute: number, extra: Partial<Message> = {}): Message => ({
    id,
    conversationId: "c1",
    senderId: "1",
    senderName: "Dr Smith",
    content: `message ${id}`,
    type: "text",
    timestamp: `2026-01-01T10:${String(minute).padStart(2, "0")}:00Z`,
    readBy: [],
    ...extra,
});

const conv = (id: string, extra: Partial<Conversation> = {}): Conversation => ({
    _id: `uc-${id}`,
    user_id: "1",
    conversationId: id,
    conversationType: "direct",
    directMessage: null,
    groupChat: null,
    lastMessage: null,
    unreadCount: 0,
    lastReadAt: "2026-01-01T09:00:00Z",
    isPinned: false,
    isMuted: false,
    isArchived: false,
    customNotifications: false,
    draft: "",
    updatedAt: "2026-01-01T09:00:00Z",
    ...extra,
});

const ids = (items: { id: string }[]) => items.map((m) => m.id);
const convIds = (items: Conversation[]) => items.map((c) => c.conversationId);

describe("parseSocketEvent", () => {
    test("returns the object for a JSON object frame", () => {
        expect(parseSocketEvent('{"type":"pong"}')).toEqual({type: "pong"});
    });

    test("returns null instead of throwing for anything else", () => {
        expect(parseSocketEvent("not json")).toBeNull();
        expect(parseSocketEvent("[1,2]")).toBeNull();
        expect(parseSocketEvent("null")).toBeNull();
        expect(parseSocketEvent('"text"')).toBeNull();
        expect(parseSocketEvent(undefined)).toBeNull();
    });
});

describe("connectionLabel", () => {
    test("never exposes the raw ready-state names", () => {
        expect(connectionLabel(ReadyState.OPEN)).toBe("Connected");
        expect(connectionLabel(ReadyState.CONNECTING)).toBe("Connecting…");
        expect(connectionLabel(ReadyState.CLOSING)).toBe("Disconnected");
        expect(connectionLabel(ReadyState.CLOSED)).toBe("Disconnected");
        expect(connectionLabel(ReadyState.UNINSTANTIATED)).toBe("Not connected");
    });
});

describe("deserializeMessage", () => {
    test("normalises ids to strings and tolerates missing fields", () => {
        const result = deserializeMessage({id: 7, senderId: 3, readBy: [{userId: 4, readAt: "t"}]});
        expect(result.id).toBe("7");
        expect(result.senderId).toBe("3");
        expect(result.content).toBe("");
        expect(result.readBy).toEqual([{userId: "4", readAt: "t"}]);
        expect(result.media).toBeUndefined();
        expect(result.replyTo).toBeUndefined();
    });

    test("drops a replyTo that is only an id string and keeps a full one", () => {
        expect(deserializeMessage({id: "a", replyTo: "b"}).replyTo).toBeUndefined();
        expect(deserializeMessage({id: "a", replyTo: {id: "b", content: "hi"}}).replyTo).toMatchObject({
            id: "b",
            content: "hi",
        });
    });

    test("does not throw on undefined", () => {
        expect(deserializeMessage(undefined).id).toBe("");
    });
});

describe("mergeMessages", () => {
    test("adds new messages in timestamp order without duplicating ids", () => {
        const existing = [msg("a", 1), msg("c", 3)];
        const merged = mergeMessages(existing, [msg("b", 2), msg("c", 3), msg("d", 4)]);
        expect(ids(merged)).toEqual(["a", "b", "c", "d"]);
    });

    test("an incoming copy replaces the held one", () => {
        const merged = mergeMessages(
            [msg("a", 1)],
            [msg("a", 1, {readBy: [{userId: "2", readAt: "2026-01-01T10:05:00Z"}]})]
        );
        expect(merged).toHaveLength(1);
        expect(merged[0].readBy).toHaveLength(1);
    });

    test("returns the same array when there is nothing to merge", () => {
        const existing = [msg("a", 1)];
        expect(mergeMessages(existing, [])).toBe(existing);
    });
});

describe("mergeHistorySnapshot", () => {
    test("first snapshot becomes the list", () => {
        const result = mergeHistorySnapshot([], [msg("a", 1), msg("b", 2)], true);
        expect(ids(result.messages)).toEqual(["a", "b"]);
        expect(result.replaced).toBe(true);
    });

    test("a reconnect snapshot keeps older pages that were already loaded", () => {
        const loaded = [msg("old1", 1), msg("old2", 2), msg("a", 3), msg("b", 4)];
        const snapshot = [msg("a", 3), msg("b", 4), msg("new", 5)];
        const result = mergeHistorySnapshot(loaded, snapshot, true);
        expect(ids(result.messages)).toEqual(["old1", "old2", "a", "b", "new"]);
        expect(result.replaced).toBe(false);
    });

    test("a snapshot with no overlap and more history replaces the list (messages were missed)", () => {
        const loaded = [msg("old1", 1), msg("old2", 2)];
        const snapshot = [msg("x", 30), msg("y", 31)];
        const result = mergeHistorySnapshot(loaded, snapshot, true);
        expect(ids(result.messages)).toEqual(["x", "y"]);
        expect(result.replaced).toBe(true);
    });

    test("a snapshot with no overlap but no more history is merged", () => {
        const result = mergeHistorySnapshot([msg("a", 1)], [msg("b", 2)], false);
        expect(ids(result.messages)).toEqual(["a", "b"]);
        expect(result.replaced).toBe(false);
    });
});

describe("applyReadReceipt", () => {
    test("marks every message up to readAt as read by that user", () => {
        const messages = [msg("a", 1), msg("b", 2), msg("c", 10)];
        const result = applyReadReceipt(messages, 2, "2026-01-01T10:05:00Z");
        expect(result[0].readBy).toEqual([{userId: "2", readAt: "2026-01-01T10:05:00Z"}]);
        expect(result[1].readBy).toHaveLength(1);
        // sent after the reader's readAt
        expect(result[2].readBy).toEqual([]);
        // input is not mutated
        expect(messages[0].readBy).toEqual([]);
    });

    test("is idempotent and returns the same array when nothing changes", () => {
        const once = applyReadReceipt([msg("a", 1)], "2", "2026-01-01T10:05:00Z");
        const twice = applyReadReceipt(once, "2", "2026-01-01T10:06:00Z");
        expect(twice).toBe(once);
        expect(twice[0].readBy).toHaveLength(1);
    });

    test("ignores events with missing fields", () => {
        const messages = [msg("a", 1)];
        expect(applyReadReceipt(messages, undefined, "2026-01-01T10:05:00Z")).toBe(messages);
        expect(applyReadReceipt(messages, "2", undefined)).toBe(messages);
        expect(applyReadReceipt(messages, "2", "garbage")).toBe(messages);
    });
});

describe("getReadState", () => {
    const readBy = (...users: string[]) => users.map((userId) => ({userId, readAt: "t"}));

    test("the sender's own receipt does not count", () => {
        expect(getReadState(msg("a", 1, {readBy: readBy("1")}), false).status).toBe("sent");
    });

    test("direct chat: read once the other person has read it", () => {
        const state = getReadState(msg("a", 1, {readBy: readBy("1", "2")}), false, 1);
        expect(state).toMatchObject({status: "read", readerCount: 1, label: "Read"});
    });

    test("group chat: read by N, then by everyone", () => {
        const some = getReadState(msg("a", 1, {readBy: readBy("1", "2", "3")}), true, 4);
        expect(some).toMatchObject({status: "read-by-some", readerCount: 2, label: "Read by 2"});

        const all = getReadState(msg("a", 1, {readBy: readBy("2", "3", "4", "5")}), true, 4);
        expect(all).toMatchObject({status: "read-by-all", label: "Read by everyone"});
    });

    test("group chat with unknown size never claims everyone", () => {
        expect(getReadState(msg("a", 1, {readBy: readBy("2")}), true).status).toBe("read-by-some");
    });

    test("duplicate receipts count once", () => {
        expect(getReadState(msg("a", 1, {readBy: readBy("2", "2")}), true, 3).readerCount).toBe(1);
    });
});

describe("typing users", () => {
    test("add is idempotent and remove only touches that user", () => {
        let users = addTypingUser([], "2", "Asha");
        users = addTypingUser(users, "3", "Ben");
        expect(addTypingUser(users, "2", "Asha")).toBe(users);
        expect(removeTypingUser(users, "2")).toEqual([{userId: "3", name: "Ben"}]);
        expect(removeTypingUser(users, "9")).toBe(users);
    });
});

describe("conversation list", () => {
    test("prependConversation moves an existing conversation to the top without duplicating it", () => {
        const list = [conv("a"), conv("b"), conv("c")];
        expect(convIds(prependConversation(list, conv("c", {unreadCount: 2})))).toEqual(["c", "a", "b"]);
        expect(convIds(prependConversation(list, conv("z")))).toEqual(["z", "a", "b", "c"]);
    });

    test("dedupeConversations keeps the first copy", () => {
        const result = dedupeConversations([conv("a", {unreadCount: 1}), conv("b"), conv("a")]);
        expect(convIds(result)).toEqual(["a", "b"]);
        expect(result[0].unreadCount).toBe(1);
    });

    test("a notification updates lastMessage, bumps unread and moves the conversation up", () => {
        const list = [conv("a"), conv("b", {unreadCount: 1}), conv("c")];
        const incoming = msg("m1", 5, {conversationId: "b", senderId: "2", senderName: "Asha", content: "hello"});

        const result = applyIncomingMessage(list, "b", incoming, {incrementUnread: true});

        expect(convIds(result)).toEqual(["b", "a", "c"]);
        expect(result[0].unreadCount).toBe(2);
        expect(result[0].lastMessage).toEqual({
            messageId: "m1",
            content: "hello",
            senderId: "2",
            senderName: "Asha",
            timestamp: incoming.timestamp,
            type: "text",
        });
        expect(result[0].updatedAt).toBe(incoming.timestamp);
        // input is not mutated
        expect(list[1].unreadCount).toBe(1);
    });

    test("the open conversation is updated without bumping unread", () => {
        const list = [conv("a"), conv("b")];
        const result = applyIncomingMessage(list, "b", msg("m1", 5), {incrementUnread: false});
        expect(convIds(result)).toEqual(["b", "a"]);
        expect(result[0].unreadCount).toBe(0);
        expect(result[0].lastMessage?.messageId).toBe("m1");
    });

    test("the same message delivered twice (chat socket and notifications socket) counts once", () => {
        const list = [conv("a"), conv("b")];
        const incoming = msg("m1", 5);
        const once = applyIncomingMessage(list, "b", incoming, {incrementUnread: true});
        const twice = applyIncomingMessage(once, "b", incoming, {incrementUnread: true});
        expect(twice).toBe(once);
        expect(twice[0].unreadCount).toBe(1);
    });

    test("a late event for an older message does not replace a newer preview", () => {
        const list = [conv("a"), conv("b")];
        const afterNew = applyIncomingMessage(list, "b", msg("m2", 8), {incrementUnread: true});
        const afterOld = applyIncomingMessage(afterNew, "b", msg("m1", 5), {incrementUnread: true});
        expect(afterOld[0].lastMessage?.messageId).toBe("m2");
        expect(afterOld[0].unreadCount).toBe(2);
    });

    test("a conversation that is not in the list leaves the list untouched", () => {
        const list = [conv("a")];
        expect(applyIncomingMessage(list, "zzz", msg("m1", 5), {incrementUnread: true})).toBe(list);
    });

    test("markConversationRead zeroes unread and records lastReadAt", () => {
        const list = [conv("a", {unreadCount: 3}), conv("b", {unreadCount: 1})];
        const result = markConversationRead(list, "a", "2026-01-01T11:00:00Z");
        expect(result[0]).toMatchObject({unreadCount: 0, lastReadAt: "2026-01-01T11:00:00Z"});
        expect(result[1].unreadCount).toBe(1);
        // nothing to do: same array back
        expect(markConversationRead(result, "a", "2026-01-01T11:00:00Z")).toBe(result);
        expect(markConversationRead(result, "a")).toBe(result);
        expect(markConversationRead(result, "missing")).toBe(result);
    });
});

describe("notification socket events", () => {
    test("parseMessageNotification reads the contract shape", () => {
        const event = parseMessageNotification({
            type: "new_message_notification",
            conversationId: "c9",
            message: {id: "m1", senderId: 2, senderName: "Asha", content: "hi", type: "text", timestamp: "t"},
        });
        expect(event?.conversationId).toBe("c9");
        expect(event?.message).toMatchObject({id: "m1", senderId: "2", conversationId: "c9", content: "hi"});
    });

    test("falls back to the message's conversationId", () => {
        const event = parseMessageNotification({message: {id: "m1", conversationId: "c3"}});
        expect(event?.conversationId).toBe("c3");
    });

    test("returns null when the message or the conversation id is missing", () => {
        expect(parseMessageNotification(null)).toBeNull();
        expect(parseMessageNotification({conversationId: "c1"})).toBeNull();
        expect(parseMessageNotification({message: {id: "m1"}})).toBeNull();
    });

    test("parseUnreadCount accepts numbers and numeric strings only", () => {
        expect(parseUnreadCount({unread_count: 4})).toBe(4);
        expect(parseUnreadCount({unread_count: "2"})).toBe(2);
        expect(parseUnreadCount({unread_count: 0})).toBe(0);
        expect(parseUnreadCount({})).toBeNull();
        expect(parseUnreadCount({unread_count: "many"})).toBeNull();
        expect(parseUnreadCount({unread_count: -1})).toBeNull();
        expect(parseUnreadCount(null)).toBeNull();
    });
});
