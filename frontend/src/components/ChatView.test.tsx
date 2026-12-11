import React from "react";
import {act, fireEvent, render, screen} from "@testing-library/react";
import ChatView from "./ChatView";
import {AuthContext} from "../contexts/AuthContext";
import {Conversation} from "../models/ActiveConversation";

// CRA runs jest with resetMocks, so the factories below use plain functions
// and record calls in these holders instead of relying on jest.fn().
const mockSocket: {
    url: string | null;
    options: any;
    connect: boolean | undefined;
    connectHistory: Array<boolean | undefined>;
    readyState: number;
    sent: Array<{ payload: any; keep: boolean | undefined }>;
} = {url: null, options: null, connect: undefined, connectHistory: [], readyState: 1, sent: []};

const mockPush: { calls: Array<string | number | null> } = {calls: []};

jest.mock("react-use-websocket", () => ({
    __esModule: true,
    default: (url: string | null, options: any, connect?: boolean) => {
        mockSocket.url = url;
        mockSocket.options = options;
        mockSocket.connect = connect;
        mockSocket.connectHistory.push(connect);
        return {
            readyState: mockSocket.readyState,
            sendMessage: () => undefined,
            sendJsonMessage: mockSendJson,
            lastMessage: null,
            lastJsonMessage: null,
        };
    },
    ReadyState: {UNINSTANTIATED: -1, CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3},
}));

// Stable identity, like the real hook's sendJsonMessage.
function mockSendJson(payload: any, keep?: boolean) {
    mockSocket.sent.push({payload, keep});
}

jest.mock("../api/axios", () => ({
    __esModule: true,
    default: {
        get: () => Promise.resolve({data: {results: [], count: 0, next: null, previous: null}}),
        post: () => Promise.resolve({data: {}}),
        put: () => Promise.resolve({data: {}}),
        patch: () => Promise.resolve({data: {}}),
        delete: () => Promise.resolve({data: {}}),
    },
    setUnauthorizedHandler: () => undefined,
}));

jest.mock("../services/pushNotifications", () => ({
    setActivePushConversation: (id: string | number | null) => {
        mockPush.calls.push(id);
    },
    unregisterPushNotifications: () => Promise.resolve(),
}));

jest.mock("../contexts/LocationContext", () => ({
    useOrgLocation: () => ({
        selectedLocation: {organization: {id: 10, name: "Org"}, location: {id: 20, name: "Loc"}},
    }),
}));

const me = {
    id: "1",
    username: "drsmith",
    name: "Dr Smith",
    token: "test-token",
    email: "",
    profile_picture: "",
    organizations: [],
};

const conversation = (extra: Partial<Conversation> = {}): Conversation => ({
    _id: "uc1",
    user_id: "1",
    conversationId: "conv-1",
    conversationType: "direct",
    directMessage: {
        otherParticipantId: "2",
        otherParticipantName: "Asha Rao",
        otherParticipantAvatar: null,
        otherParticipantStatus: "offline",
    },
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

const wireMessage = (id: string, senderId: string, minute: number, extra: object = {}) => ({
    id,
    conversationId: "conv-1",
    senderId,
    senderName: senderId === "1" ? "Dr Smith" : "Asha Rao",
    content: `text ${id}`,
    type: "text",
    timestamp: `2026-01-01T10:${String(minute).padStart(2, "0")}:00Z`,
    readBy: [],
    ...extra,
});

const emit = (payload: unknown) => {
    act(() => {
        mockSocket.options.onMessage({
            data: typeof payload === "string" ? payload : JSON.stringify(payload),
        });
    });
};

const sentOfType = (type: string) => mockSocket.sent.filter((s) => s.payload.type === type);

type Callbacks = {
    onNewMessage?: jest.Mock;
    onConversationRead?: jest.Mock;
};

const renderChat = (conv: Conversation = conversation(), callbacks: Callbacks = {}) =>
    render(
        <AuthContext.Provider value={{user: me, login: () => null, logout: () => undefined}}>
            <ChatView conversation={conv} {...callbacks}/>
        </AuthContext.Provider>
    );

const originalWsUrl = process.env.REACT_APP_WS_URL;

beforeEach(() => {
    jest.useFakeTimers();
    process.env.REACT_APP_WS_URL = "ws://test";
    mockSocket.url = null;
    mockSocket.options = null;
    mockSocket.connect = undefined;
    mockSocket.connectHistory = [];
    mockSocket.readyState = 1;
    mockSocket.sent = [];
    mockPush.calls = [];
    Object.defineProperty(document, "hidden", {configurable: true, value: false});
});

afterEach(() => {
    act(() => {
        jest.runOnlyPendingTimers();
    });
    jest.useRealTimers();
    process.env.REACT_APP_WS_URL = originalWsUrl;
});

test("connects to the conversation's socket, and not at all without a conversation id", () => {
    const {unmount} = renderChat();
    expect(mockSocket.url).toBe("ws://test/voxchats/conv-1/");
    unmount();

    renderChat(conversation({conversationId: ""}));
    expect(mockSocket.url).toBeNull();
});

test("shows a read tick on my message once the other person reads it", () => {
    renderChat();
    emit({
        type: "last_50_messages",
        has_more: false,
        messages: [wireMessage("m1", "1", 1), wireMessage("m2", "2", 2)],
    });

    // only my own message carries a read state
    const before = screen.getAllByTestId("read-state");
    expect(before).toHaveLength(1);
    expect(before[0]).toHaveAttribute("data-read-status", "sent");

    emit({
        type: "message_read_by_user",
        userId: "2",
        userName: "Asha Rao",
        conversationId: "conv-1",
        readAt: "2026-01-01T10:05:00Z",
    });

    expect(screen.getByTestId("read-state")).toHaveAttribute("data-read-status", "read");
});

test("last_read_update from the other person also marks my messages read", () => {
    renderChat();
    emit({type: "last_50_messages", has_more: false, messages: [wireMessage("m1", "1", 1)]});
    emit({type: "last_read_update", userId: "2", conversationId: "conv-1", lastReadAt: "2026-01-01T10:05:00Z"});
    expect(screen.getByTestId("read-state")).toHaveAttribute("data-read-status", "read");
});

test("group chats show how many people have read my message", () => {
    renderChat(
        conversation({
            conversationType: "group",
            directMessage: null,
            groupChat: {
                name: "Cardiology",
                description: "",
                avatar: null,
                memberCount: 4,
                adminIds: [],
                myRole: "member",
            },
        })
    );
    emit({type: "last_50_messages", has_more: false, messages: [wireMessage("m1", "1", 1)]});
    emit({type: "message_read_by_user", userId: "2", readAt: "2026-01-01T10:05:00Z"});
    emit({type: "message_read_by_user", userId: "3", readAt: "2026-01-01T10:06:00Z"});

    expect(screen.getByTestId("read-state")).toHaveTextContent("Read by 2");
});

test("a reconnect snapshot keeps messages that were already loaded", () => {
    renderChat();
    emit({
        type: "last_50_messages",
        has_more: true,
        messages: [wireMessage("m1", "2", 1), wireMessage("m2", "2", 2)],
    });
    // reconnect: the server sends its latest window again
    emit({
        type: "last_50_messages",
        has_more: true,
        messages: [wireMessage("m2", "2", 2), wireMessage("m3", "2", 3)],
    });

    expect(screen.getByText("text m1")).toBeInTheDocument();
    expect(screen.getAllByText("text m2")).toHaveLength(1);
    expect(screen.getByText("text m3")).toBeInTheDocument();
});

test("someone else typing does not stop my own typing events, and my stop timer leaves their indicator alone", () => {
    renderChat();
    emit({type: "typing", userId: "2", username: "Ben Okoye", conversationId: "conv-1", status: "typing"});
    expect(screen.getByText("Ben Okoye")).toBeInTheDocument();
    expect(screen.getByText(/is typing/)).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText("Type a message..."), {target: {value: "h"}});
    expect(sentOfType("typing").map((s) => s.payload.status)).toEqual(["typing"]);

    // 3 s after my last keystroke I stop typing; the other person still is
    act(() => {
        jest.advanceTimersByTime(3000);
    });
    expect(sentOfType("typing").map((s) => s.payload.status)).toEqual(["typing", "stop_typing"]);
    expect(screen.getByText(/is typing/)).toBeInTheDocument();

    emit({type: "typing", userId: "2", username: "Ben Okoye", conversationId: "conv-1", status: "stop_typing"});
    expect(screen.queryByText(/is typing/)).not.toBeInTheDocument();
});

test("my own typing echo is not shown as someone typing", () => {
    renderChat();
    emit({type: "typing", userId: "1", username: "Dr Smith", conversationId: "conv-1", status: "typing"});
    expect(screen.queryByText(/is typing/)).not.toBeInTheDocument();
});

test("a remote typing indicator expires if no stop event arrives", () => {
    renderChat();
    emit({type: "typing", userId: "2", username: "Asha Rao", status: "typing"});
    act(() => {
        jest.advanceTimersByTime(10000);
    });
    expect(screen.queryByText(/is typing/)).not.toBeInTheDocument();
});

test("marks the chat read on open and again when someone else's message arrives", () => {
    const onNewMessage = jest.fn();
    renderChat(conversation(), {onNewMessage});

    act(() => {
        jest.advanceTimersByTime(3000);
    });
    expect(sentOfType("read_messages")).toHaveLength(1);
    expect(sentOfType("read_messages")[0].payload).toEqual({type: "read_messages", conversationId: "conv-1"});

    emit({type: "chat_message_echo", message: wireMessage("m9", "2", 9)});
    expect(onNewMessage).toHaveBeenCalledWith("conv-1", expect.objectContaining({id: "m9"}));
    act(() => {
        jest.advanceTimersByTime(500);
    });
    expect(sentOfType("read_messages")).toHaveLength(2);

    // my own message needs no read receipt from me
    emit({type: "chat_message_echo", message: wireMessage("m10", "1", 10)});
    act(() => {
        jest.advanceTimersByTime(500);
    });
    expect(sentOfType("read_messages")).toHaveLength(2);
});

test("a message that arrives while the tab is hidden is marked read when the tab is shown", () => {
    renderChat();
    act(() => {
        jest.advanceTimersByTime(3000);
    });
    expect(sentOfType("read_messages")).toHaveLength(1);

    Object.defineProperty(document, "hidden", {configurable: true, value: true});
    emit({type: "chat_message_echo", message: wireMessage("m9", "2", 9)});
    act(() => {
        jest.advanceTimersByTime(5000);
    });
    expect(sentOfType("read_messages")).toHaveLength(1);

    Object.defineProperty(document, "hidden", {configurable: true, value: false});
    act(() => {
        document.dispatchEvent(new Event("visibilitychange"));
        jest.advanceTimersByTime(500);
    });
    expect(sentOfType("read_messages")).toHaveLength(2);
});

test("read_messages_ack tells the parent the conversation was read", () => {
    const onConversationRead = jest.fn();
    renderChat(conversation(), {onConversationRead});
    emit({type: "read_messages_ack", conversationId: "conv-1", lastReadAt: "2026-01-01T10:30:00Z"});
    expect(onConversationRead).toHaveBeenCalledWith("conv-1", "2026-01-01T10:30:00Z");
});

test("malformed and unknown frames are ignored", () => {
    const consoleError = jest.spyOn(console, "error").mockImplementation(() => undefined);
    renderChat();
    emit("this is not json");
    emit({type: "something_new"});
    emit({type: "chat_message_echo"});
    emit({type: "last_50_messages"});
    expect(screen.getByPlaceholderText("Type a message...")).toBeInTheDocument();
    consoleError.mockRestore();
});

test("shows nothing while connected and a friendly notice while reconnecting", () => {
    const {unmount} = renderChat();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    unmount();

    mockSocket.readyState = 3;
    renderChat();
    expect(screen.getByRole("status")).toHaveTextContent("Disconnected. Trying to reconnect…");
    expect(screen.queryByText("Closed")).not.toBeInTheDocument();
});

test("offers a manual retry once automatic reconnects run out", () => {
    mockSocket.readyState = 3;
    renderChat();
    act(() => {
        mockSocket.options.onReconnectStop(20);
    });
    expect(screen.getByRole("status")).toHaveTextContent("Connection lost");

    mockSocket.connectHistory = [];
    fireEvent.click(screen.getByRole("button", {name: "Retry"}));

    // the hook was switched off and on again, and the notice is back to "reconnecting"
    expect(mockSocket.connectHistory).toContain(false);
    expect(mockSocket.connect).toBe(true);
    expect(screen.getByRole("status")).toHaveTextContent("Trying to reconnect");
    expect(screen.queryByRole("button", {name: "Retry"})).not.toBeInTheDocument();
});

test("suppresses foreground push for the open conversation and restores it on unmount", () => {
    const {unmount} = renderChat();
    expect(mockPush.calls).toEqual(["conv-1"]);
    unmount();
    expect(mockPush.calls).toEqual(["conv-1", null]);
});
