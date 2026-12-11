import React from "react";
import {act, fireEvent, render, screen, waitFor, within} from "@testing-library/react";
import {MemoryRouter, useLocation} from "react-router-dom";
import Vox from "./Vox";
import {AuthContext} from "../contexts/AuthContext";
import {MessageNotificationHandler, NotificationContext} from "../contexts/NotificationContext";
import {Conversation} from "../models/ActiveConversation";
import {Message} from "../models/Message";

// CRA runs jest with resetMocks, so factories use plain functions that read
// from these holders.
const mockApi: {
    lists: Array<{ page: number; search: string }>;
    details: string[];
    conversations: Conversation[];
    extra: Conversation[];
} = {lists: [], details: [], conversations: [], extra: []};

const mockChat: { props: any } = {props: null};

jest.mock("../api/services", () => ({
    getActiveConversations: (_userId: string, _org: number, _loc: number, page: number, search: string) => {
        mockApi.lists.push({page, search});
        const all = [...mockApi.extra, ...mockApi.conversations];
        const results = search
            ? all.filter((c) =>
                (c.directMessage?.otherParticipantName ?? "").toLowerCase().includes(search.toLowerCase())
            )
            : all;
        return Promise.resolve({count: results.length, next: null, previous: null, results});
    },
    getActiveConversationDetail: (_userId: string, conversationId: string) => {
        mockApi.details.push(conversationId);
        const found = [...mockApi.extra, ...mockApi.conversations].find(
            (c) => c.conversationId === conversationId
        );
        return found ? Promise.resolve(found) : Promise.reject(new Error("not found"));
    },
    startDirectConversation: () => Promise.resolve({conversation_id: "new"}),
}));

jest.mock("../api/axios", () => ({
    __esModule: true,
    default: {
        get: () => Promise.resolve({data: {}}),
        post: () => Promise.resolve({data: {}}),
    },
    setUnauthorizedHandler: () => undefined,
}));

jest.mock("../services/pushNotifications", () => ({
    setActivePushConversation: () => undefined,
    unregisterPushNotifications: () => Promise.resolve(),
    getPushPermission: () => "unsupported",
    listenForNotificationClicks: () => () => undefined,
    onForegroundPush: () => () => undefined,
    registerPushNotifications: () => Promise.resolve({status: "unsupported"}),
}));

jest.mock("react-use-websocket", () => ({
    __esModule: true,
    default: () => ({readyState: 3, sendMessage: () => undefined, sendJsonMessage: () => undefined}),
    ReadyState: {UNINSTANTIATED: -1, CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3},
}));

jest.mock("../contexts/LocationContext", () => {
    const selectedLocation = {organization: {id: 10, name: "Org"}, location: {id: 20, name: "Loc"}};
    return {useOrgLocation: () => ({selectedLocation})};
});

jest.mock("./ChatView", () => ({
    __esModule: true,
    default: (props: any) => {
        mockChat.props = props;
        return <div data-testid="chat-view">{props.conversation.conversationId}</div>;
    },
}));

jest.mock("./StartConversationModal", () => ({
    __esModule: true,
    default: () => null,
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

const conv = (id: string, name: string, extra: Partial<Conversation> = {}): Conversation => ({
    _id: `uc-${id}`,
    user_id: "1",
    conversationId: id,
    conversationType: "direct",
    directMessage: {
        otherParticipantId: `u-${id}`,
        otherParticipantName: name,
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

const message = (id: string, conversationId: string, content: string): Message => ({
    id,
    conversationId,
    senderId: "2",
    senderName: "Someone",
    content,
    type: "text",
    timestamp: "2026-01-01T10:00:00Z",
    readBy: [],
});

let notify: MessageNotificationHandler | null = null;
let currentSearch = "";

const LocationProbe: React.FC = () => {
    currentSearch = useLocation().search;
    return null;
};

const renderVox = (initialUrl = "/") =>
    render(
        <MemoryRouter initialEntries={[initialUrl]}>
            <AuthContext.Provider value={{user: me, login: () => null, logout: () => undefined}}>
                <NotificationContext.Provider
                    value={{
                        unreadMessageCount: 0,
                        connectionStatus: "Connected",
                        lastMessageNotification: null,
                        subscribeToMessageNotifications: (handler) => {
                            notify = handler;
                            return () => {
                                notify = null;
                            };
                        },
                        pushPermission: "unsupported",
                        enablePushNotifications: async () => "unsupported",
                    }}
                >
                    <LocationProbe/>
                    <Vox/>
                </NotificationContext.Provider>
            </AuthContext.Provider>
        </MemoryRouter>
    );

const rows = () => screen.queryAllByRole("listitem");

const rowNames = () => rows().map((item) => within(item).getByRole("heading").textContent);

const row = (name: string) => {
    const found = rows().find((item) => within(item).queryByText(name));
    if (!found) throw new Error(`No conversation row for ${name}`);
    return found;
};

const sendNotification = (conversationId: string, msg: Message) => {
    act(() => {
        notify?.({conversationId, message: msg});
    });
};

beforeEach(() => {
    mockApi.lists = [];
    mockApi.details = [];
    mockApi.conversations = [conv("a", "Asha Rao"), conv("b", "Ben Okoye"), conv("c", "Chen Li")];
    mockApi.extra = [];
    mockChat.props = null;
    notify = null;
    currentSearch = "";
});

test("a notification updates the preview, bumps the unread badge and moves the conversation to the top", async () => {
    renderVox();
    await screen.findByText("Chen Li");
    expect(rowNames()).toEqual(["Asha Rao", "Ben Okoye", "Chen Li"]);

    sendNotification("c", message("m1", "c", "Can you call me?"));

    expect(rowNames()).toEqual(["Chen Li", "Asha Rao", "Ben Okoye"]);
    expect(within(row("Chen Li")).getByText("Can you call me?")).toBeInTheDocument();
    expect(within(row("Chen Li")).getByText("1")).toBeInTheDocument();

    sendNotification("c", message("m2", "c", "Urgent"));
    expect(within(row("Chen Li")).getByText("2")).toBeInTheDocument();
});

test("the open conversation gets the preview but no unread badge, and opening clears the badge", async () => {
    renderVox();
    await screen.findByText("Chen Li");

    sendNotification("b", message("m1", "b", "first"));
    expect(within(row("Ben Okoye")).getByText("1")).toBeInTheDocument();

    fireEvent.click(row("Ben Okoye"));
    expect(screen.getByTestId("chat-view")).toHaveTextContent("b");
    expect(within(row("Ben Okoye")).queryByText("1")).not.toBeInTheDocument();

    sendNotification("b", message("m2", "b", "second"));
    expect(within(row("Ben Okoye")).getByText("second")).toBeInTheDocument();
    expect(within(row("Ben Okoye")).queryByText("1")).not.toBeInTheDocument();

    // the chat socket then reports the same message: nothing changes
    act(() => {
        mockChat.props.onNewMessage("b", message("m2", "b", "second"));
    });
    expect(rowNames()[0]).toBe("Ben Okoye");
    expect(within(row("Ben Okoye")).queryByText("1")).not.toBeInTheDocument();
});

test("a notification for a conversation that is not in the list fetches it and puts it on top", async () => {
    renderVox();
    await screen.findByText("Chen Li");

    mockApi.extra = [
        conv("z", "Zoe Park", {
            unreadCount: 1,
            lastMessage: {
                messageId: "m1",
                content: "new here",
                senderId: "2",
                senderName: "Zoe Park",
                timestamp: "2026-01-01T10:00:00Z",
                type: "text",
            },
        }),
    ];
    sendNotification("z", message("m1", "z", "new here"));

    await screen.findByText("Zoe Park");
    expect(rowNames()).toEqual(["Zoe Park", "Asha Rao", "Ben Okoye", "Chen Li"]);
    expect(within(row("Zoe Park")).getByText("1")).toBeInTheDocument();
});

test("clearing the search box reloads the unfiltered list", async () => {
    jest.useFakeTimers();
    try {
        renderVox();
        await act(async () => {
            await Promise.resolve();
        });
        expect(rowNames()).toEqual(["Asha Rao", "Ben Okoye", "Chen Li"]);

        const box = screen.getByPlaceholderText("Search conversations");
        fireEvent.change(box, {target: {value: "ben"}});
        await act(async () => {
            jest.advanceTimersByTime(500);
            await Promise.resolve();
        });
        expect(rowNames()).toEqual(["Ben Okoye"]);

        fireEvent.change(box, {target: {value: ""}});
        await act(async () => {
            await Promise.resolve();
        });
        expect(rowNames()).toEqual(["Asha Rao", "Ben Okoye", "Chen Li"]);
        expect(mockApi.lists.map((l) => l.search)).toEqual(["", "ben", ""]);
    } finally {
        jest.useRealTimers();
    }
});

test("?conversation= opens that conversation and is removed from the URL", async () => {
    renderVox("/?conversation=b");

    await waitFor(() => expect(screen.getByTestId("chat-view")).toHaveTextContent("b"));
    expect(currentSearch).toBe("");
});
