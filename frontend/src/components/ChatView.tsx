import React, {useCallback, useContext, useEffect, useRef, useState} from "react";
import {Button, Input, List, message as antdMessage, Spin, Typography, Upload} from "antd";
import {CloseOutlined, SendOutlined, SmileOutlined, UploadOutlined} from "@ant-design/icons";
import type {RcFile} from "antd/es/upload/interface";
import Picker, {EmojiClickData} from "emoji-picker-react";
import {Conversation} from "../models/ActiveConversation";
import useWebSocket, {ReadyState} from "react-use-websocket";
import {AuthContext} from "../contexts/AuthContext";
import {useOrgLocation} from "../contexts/LocationContext";
import {deserializeMessage, Message} from "../models/Message";
import InfiniteScroll from "react-infinite-scroll-component";
import {ChatBubble} from "./ChatBubble";
import {ChatDivider} from "./ChatDivider";
import {getMessages} from "../api/services";
import {sendFileMessage} from "../chat/sendFileMessage";
import {setActivePushConversation} from "../services/pushNotifications";
import {
    addTypingUser,
    applyReadReceipt,
    connectionLabel,
    mergeHistorySnapshot,
    mergeMessages,
    parseSocketEvent,
    removeTypingUser,
    TypingUser,
} from "../chat/chatLogic";

const {Text} = Typography;

type QueuedFile = RcFile & { preview?: string };

type ChatListItem =
    | { type: "divider"; id: string; dateLabel: string; style?: string }
    | { type: "message"; data: Message };

type Timer = ReturnType<typeof setTimeout>;

// "I am typing" is re-announced this often while keystrokes continue, and
// withdrawn this long after the last keystroke.
const LOCAL_TYPING_RESEND_MS = 4000;
const LOCAL_TYPING_IDLE_MS = 3000;
// Someone else's indicator is dropped if no update arrives for this long
// (covers a lost "stop_typing").
const REMOTE_TYPING_TIMEOUT_MS = 10000;
// Unread divider stays visible this long after opening before the chat is marked read.
const READ_ON_OPEN_DELAY_MS = 3000;
const READ_ON_MESSAGE_DELAY_MS = 500;
const RECONNECT_ATTEMPTS = 20;
const RECONNECT_INTERVAL_MS = 5000;

interface ChatViewProps {
    conversation: Conversation;
    /** A message was added to this conversation (from anyone, including me). */
    onNewMessage?: (conversationId: string, message: Message) => void;
    /** The server confirmed this user has read the conversation. */
    onConversationRead?: (conversationId: string, lastReadAt: string | null) => void;
}

const releasePreview = (file: QueuedFile) => {
    if (file.preview) {
        URL.revokeObjectURL(file.preview);
        file.preview = undefined;
    }
};

const describeError = (error: unknown): string => {
    const data = (error as any)?.response?.data;
    const detail = data?.error || data?.detail;
    return typeof detail === "string" ? detail : "Please try again.";
};

const isPageHidden = () => typeof document !== "undefined" && document.hidden;

// Format a date into "Today", "Yesterday", or short date
const formatDateHeader = (date: string) => {
    const msgDate = new Date(date);
    const isToday = msgDate.toDateString() === new Date().toDateString();
    const isYesterday =
        msgDate.toDateString() === new Date(Date.now() - 86400000).toDateString();

    if (isToday) return "Today";
    if (isYesterday) return "Yesterday";

    return msgDate.toLocaleDateString([], {
        month: "short",
        day: "numeric",
        year: "numeric",
    });
};

const ChatView: React.FC<ChatViewProps> = ({conversation, onNewMessage, onConversationRead}) => {
    const wsUrl = process.env.REACT_APP_WS_URL;

    const {user} = useContext(AuthContext);
    const {selectedLocation} = useOrgLocation();
    const conversationId = conversation?.conversationId ? String(conversation.conversationId) : "";
    const myId = user?.id !== undefined && user?.id !== null ? String(user.id) : "";
    const isGroup = conversation?.conversationType === "group";
    const memberCount = conversation?.groupChat?.memberCount;
    const recipientCount = isGroup ? (memberCount ? memberCount - 1 : undefined) : 1;

    // messagesRef is the source of truth so that several socket events handled
    // before the next render all build on each other.
    const [messages, setMessages] = useState<Message[]>([]);
    const messagesRef = useRef<Message[]>([]);
    const updateMessages = useCallback((update: (prev: Message[]) => Message[]) => {
        const next = update(messagesRef.current);
        if (next !== messagesRef.current) {
            messagesRef.current = next;
            setMessages(next);
        }
    }, []);

    const [input, setInput] = useState("");
    const [files, setFiles] = useState<QueuedFile[]>([]);
    const filesRef = useRef<QueuedFile[]>([]);
    filesRef.current = files;
    const [sending, setSending] = useState(false);
    const [showEmoji, setShowEmoji] = useState(false);
    const [replyTo, setReplyTo] = useState<Message | null>(null);

    // Infinite scroll
    const [page, setPage] = useState(1);
    const [hasMore, setHasMore] = useState(true);
    const listRef = useRef<HTMLDivElement | null>(null);
    const [loadError, setLoadError] = useState(false);
    const loadingMoreRef = useRef(false);

    // Typing: what I am doing (refs, never rendered) is kept apart from who
    // else is typing (state, rendered).
    const localTypingRef = useRef(false);
    const localTypingSentAtRef = useRef(0);
    const localTypingTimerRef = useRef<Timer | null>(null);
    const [typingUsers, setTypingUsers] = useState<TypingUser[]>([]);
    const remoteTypingTimersRef = useRef<Record<string, Timer>>({});

    // status changes
    const [otherUserStatus, setOtherUserStatus] = useState<"online" | "offline" | null>(null);
    const [lastSeen, setLastSeen] = useState<string | null>(null);

    // unread messages
    const [lastReadAt, setLastReadAt] = useState<string | null>(conversation?.lastReadAt ?? null);
    const initialLastReadAtRef = useRef<string | null>(null);
    initialLastReadAtRef.current = conversation?.lastReadAt ?? null;
    const scrolledToUnreadRef = useRef(false);
    const readTimerRef = useRef<Timer | null>(null);
    const pendingReadRef = useRef(false);

    // connection
    const [reconnectStopped, setReconnectStopped] = useState(false);
    const [connectEnabled, setConnectEnabled] = useState(true);
    const conversationIdRef = useRef(conversationId);
    conversationIdRef.current = conversationId;

    const clearRemoteTyping = useCallback((userId: string) => {
        const timer = remoteTypingTimersRef.current[userId];
        if (timer) {
            clearTimeout(timer);
            delete remoteTypingTimersRef.current[userId];
        }
        setTypingUsers((prev) => removeTypingUser(prev, userId));
    }, []);

    const handleSocketMessage = (e: MessageEvent) => {
        const data = parseSocketEvent(e.data);
        if (!data) {
            console.error("Ignoring malformed chat frame");
            return;
        }
        switch (data.type) {
            case "chat_message_echo": {
                if (!data.message || typeof data.message !== "object") break;
                const newMessage = deserializeMessage(data.message);
                updateMessages((prev) => mergeMessages(prev, [newMessage]));
                clearRemoteTyping(newMessage.senderId);
                onNewMessage?.(conversationId, newMessage);
                if (newMessage.senderId !== myId) {
                    scheduleMarkRead(READ_ON_MESSAGE_DELAY_MS);
                }
                break;
            }
            case "last_50_messages": {
                // Sent on every (re)connect: merge so older pages already
                // loaded survive a reconnect.
                const snapshot: Message[] = Array.isArray(data.messages)
                    ? data.messages.map(deserializeMessage)
                    : [];
                const result = mergeHistorySnapshot(messagesRef.current, snapshot, !!data.has_more);
                updateMessages(() => result.messages);
                if (result.replaced) {
                    setHasMore(!!data.has_more);
                    setPage(1);
                }
                break;
            }
            case "typing": {
                const typingUserId = String(data.userId ?? "");
                if (!typingUserId || typingUserId === myId) break;
                if (data.status === "typing") {
                    setTypingUsers((prev) =>
                        addTypingUser(prev, typingUserId, data.username || "Someone")
                    );
                    const timers = remoteTypingTimersRef.current;
                    if (timers[typingUserId]) clearTimeout(timers[typingUserId]);
                    timers[typingUserId] = setTimeout(
                        () => clearRemoteTyping(typingUserId),
                        REMOTE_TYPING_TIMEOUT_MS
                    );
                } else if (data.status === "stop_typing") {
                    clearRemoteTyping(typingUserId);
                }
                break;
            }
            case "presence":
                if (String(data.user_id) !== myId) {
                    setOtherUserStatus(data.status === "online" ? "online" : "offline");
                    setLastSeen(data.status !== "online" && data.last_seen ? data.last_seen : null);
                }
                break;
            case "read_messages_ack":
                if (data.lastReadAt) setLastReadAt(data.lastReadAt);
                onConversationRead?.(conversationId, data.lastReadAt ?? null);
                break;
            case "last_read_update":
                if (String(data.userId) === myId) {
                    // Me, possibly from another tab or device.
                    if (data.lastReadAt) setLastReadAt(data.lastReadAt);
                    onConversationRead?.(conversationId, data.lastReadAt ?? null);
                } else {
                    updateMessages((prev) => applyReadReceipt(prev, data.userId, data.lastReadAt));
                }
                break;
            case "message_read_by_user":
                updateMessages((prev) => applyReadReceipt(prev, data.userId, data.readAt));
                break;
            case "error":
                // The server refused a message (empty, bad reply target, not a participant).
                antdMessage.error(
                    typeof data.message === "string" ? data.message : "Message could not be sent."
                );
                break;
            default:
                break;
        }
    };

    // No URL (so no connection) until there is a conversation to connect to.
    const socketUrl =
        user?.token && wsUrl && conversationId ? `${wsUrl}/voxchats/${conversationId}/` : null;

    const {readyState, sendJsonMessage} = useWebSocket(
        socketUrl,
        {
            // A failed socket fires both `error` and `close`; reconnecting on
            // close alone avoids two attempts per failure.
            retryOnError: false,
            reconnectAttempts: RECONNECT_ATTEMPTS,
            reconnectInterval: RECONNECT_INTERVAL_MS,
            shouldReconnect: (closeEvent) => closeEvent.code !== 1000,
            queryParams: {token: user?.token ?? ""},
            onOpen: () => setReconnectStopped(false),
            onClose: (closeEvent) => {
                // A normal closure by the server is not retried automatically.
                if (closeEvent.code === 1000) setReconnectStopped(true);
            },
            onReconnectStop: () => setReconnectStopped(true),
            onMessage: handleSocketMessage,
        },
        connectEnabled
    );

    // Manual retry: switching `connect` off and on again makes the socket hook
    // start over with a fresh attempt budget.
    const retryConnection = () => {
        setReconnectStopped(false);
        setConnectEnabled(false);
    };
    useEffect(() => {
        if (!connectEnabled) setConnectEnabled(true);
    }, [connectEnabled]);

    // Tell the server this user has read the conversation. Deferred while the
    // tab is hidden; a request already on its way covers later messages too.
    const scheduleMarkRead = useCallback(
        (delayMs: number) => {
            if (!conversationId) return;
            if (isPageHidden()) {
                pendingReadRef.current = true;
                return;
            }
            if (readTimerRef.current) return;
            readTimerRef.current = setTimeout(() => {
                readTimerRef.current = null;
                if (isPageHidden()) {
                    pendingReadRef.current = true;
                    return;
                }
                pendingReadRef.current = false;
                // keep=false: if the socket is down, the on-open effect below
                // sends it after the reconnect instead of queueing it here.
                sendJsonMessage({type: "read_messages", conversationId}, false);
            }, delayMs);
        },
        [conversationId, sendJsonMessage]
    );

    // Mark read shortly after the chat opens and after every reconnect.
    useEffect(() => {
        if (!conversationId || readyState !== ReadyState.OPEN) return;
        scheduleMarkRead(READ_ON_OPEN_DELAY_MS);
        return () => {
            if (readTimerRef.current) {
                clearTimeout(readTimerRef.current);
                readTimerRef.current = null;
            }
        };
    }, [conversationId, readyState, scheduleMarkRead]);

    // Messages that arrived while the tab was hidden are read once it is shown.
    useEffect(() => {
        const onVisibilityChange = () => {
            if (!isPageHidden() && pendingReadRef.current) {
                scheduleMarkRead(READ_ON_MESSAGE_DELAY_MS);
            }
        };
        document.addEventListener("visibilitychange", onVisibilityChange);
        return () => document.removeEventListener("visibilitychange", onVisibilityChange);
    }, [scheduleMarkRead]);

    // Reset when the conversation changes
    useEffect(() => {
        updateMessages(() => []);
        setPage(1);
        setHasMore(true);
        setLoadError(false);
        setInput("");
        setFiles((prev) => {
            prev.forEach(releasePreview);
            return [];
        });
        setReplyTo(null);
        setTypingUsers([]);
        setOtherUserStatus(null);
        setLastSeen(null);
        setLastReadAt(initialLastReadAtRef.current);
        setReconnectStopped(false);
        scrolledToUnreadRef.current = false;
        pendingReadRef.current = false;
        localTypingRef.current = false;

        const remoteTimers = remoteTypingTimersRef.current;
        return () => {
            Object.keys(remoteTimers).forEach((key) => {
                clearTimeout(remoteTimers[key]);
                delete remoteTimers[key];
            });
            if (localTypingTimerRef.current) {
                clearTimeout(localTypingTimerRef.current);
                localTypingTimerRef.current = null;
            }
        };
    }, [conversationId, updateMessages]);

    // Foreground push toasts are suppressed for the conversation on screen.
    useEffect(() => {
        if (!conversationId) return;
        setActivePushConversation(conversationId);
        return () => setActivePushConversation(null);
    }, [conversationId]);

    // Release any preview URLs still held when the chat goes away.
    useEffect(() => {
        return () => filesRef.current.forEach(releasePreview);
    }, []);

    // On first load, bring the "Unread messages" divider into view. Without
    // one the list is already at the bottom (it is laid out column-reverse).
    useEffect(() => {
        if (scrolledToUnreadRef.current || messages.length === 0) return;
        scrolledToUnreadRef.current = true;
        const divider = document.getElementById("divider-unread");
        if (divider && typeof divider.scrollIntoView === "function") {
            divider.scrollIntoView({block: "center"});
        }
    }, [messages]);

    // Fetch an older page of messages via REST
    const fetchMessages = async (pageNum: number) => {
        if (!user?.token || !conversationId || !selectedLocation || loadingMoreRef.current) return;

        loadingMoreRef.current = true;
        try {
            const res = await getMessages(
                conversationId,
                selectedLocation.organization.id,
                selectedLocation.location.id,
                pageNum
            );
            if (conversationIdRef.current !== conversationId) return;

            const olderMessages: Message[] = res.results.map(deserializeMessage);
            const list = listRef.current;
            const prevScrollHeight = list?.scrollHeight ?? 0;

            // Merging by id also drops rows repeated because newer messages
            // shifted the page boundaries.
            updateMessages((prev) => mergeMessages(prev, olderMessages));

            if (list) {
                requestAnimationFrame(() => {
                    list.scrollTop = list.scrollHeight - prevScrollHeight + list.scrollTop;
                });
            }

            setHasMore(!!res.next);
            setPage(pageNum);
            setLoadError(false);
        } catch (err) {
            console.error("Failed to fetch messages:", err);
            setLoadError(true);
        } finally {
            loadingMoreRef.current = false;
        }
    };

    // Load more when the user scrolls to the top
    const loadMore = () => {
        if (hasMore) {
            void fetchMessages(page + 1);
        }
    };

    const sendTypingEvent = (status: "typing" | "stop_typing") => {
        // keep=false: a stale typing state is not worth queueing while offline.
        sendJsonMessage(
            {
                type: "typing",
                conversationId,
                userId: user?.id,
                username: user?.name,
                status,
            },
            false
        );
    };

    const stopLocalTyping = () => {
        if (localTypingTimerRef.current) {
            clearTimeout(localTypingTimerRef.current);
            localTypingTimerRef.current = null;
        }
        if (localTypingRef.current) {
            localTypingRef.current = false;
            sendTypingEvent("stop_typing");
        }
    };

    const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
        const value = e.target.value;
        setInput(value);

        if (!value) {
            stopLocalTyping();
            return;
        }

        // Announce on the first keystroke, then again every few seconds so the
        // other side's indicator does not time out mid-sentence.
        const now = Date.now();
        if (!localTypingRef.current || now - localTypingSentAtRef.current >= LOCAL_TYPING_RESEND_MS) {
            localTypingRef.current = true;
            localTypingSentAtRef.current = now;
            sendTypingEvent("typing");
        }

        // Stop 3 s after the last keystroke
        if (localTypingTimerRef.current) clearTimeout(localTypingTimerRef.current);
        localTypingTimerRef.current = setTimeout(stopLocalTyping, LOCAL_TYPING_IDLE_MS);
    };

    const handleEmojiClick = (emojiData: EmojiClickData) => {
        setInput((prev) => prev + emojiData.emoji);
        setShowEmoji(false);
        const textarea = document.querySelector("textarea");
        if (textarea) textarea.focus();
    };

    const title =
        conversation.conversationType === "direct"
            ? conversation.directMessage?.otherParticipantName
            : conversation.groupChat?.name;

    const handleSendText = () => {
        if (!input.trim()) return;
        if (reconnectStopped) {
            antdMessage.error("Not connected. Press Retry, then send again.");
            return;
        }
        // If the socket is between reconnect attempts this is queued and goes
        // out as soon as it is open again.
        sendJsonMessage({
            type: "chat_message",
            conversationId: conversationId,
            content: input,
            messageType: "text",
            replyTo: replyTo ? replyTo.id : null,
            locationId: selectedLocation?.location.id,
            organizationId: selectedLocation?.organization.id,
        });
        stopLocalTyping();
        setInput("");
        setReplyTo(null);
    };

    // Files go over REST, one request per file, in the order they were queued.
    // The typed text and the reply target travel with the first file.
    const handleSendFiles = async () => {
        if (!conversationId || !selectedLocation) {
            antdMessage.error("Select a location before sending files.");
            return;
        }

        const queue = [...files];
        const text = input;
        const replyToId = replyTo ? replyTo.id : null;
        let sentCount = 0;

        setSending(true);
        stopLocalTyping();
        try {
            for (let i = 0; i < queue.length; i++) {
                const file = queue[i];
                const saved = await sendFileMessage({
                    conversationId,
                    organizationId: selectedLocation.organization.id,
                    locationId: selectedLocation.location.id,
                    content: i === 0 ? text : "",
                    replyTo: i === 0 ? replyToId : null,
                    file,
                });
                sentCount += 1;

                releasePreview(file);
                setFiles((prev) => prev.filter((f) => f.uid !== file.uid));
                if (i === 0) {
                    setInput("");
                    setReplyTo(null);
                }

                // The server also echoes it on the socket; merging by id makes
                // whichever copy arrives second a no-op.
                if (saved.id && conversationIdRef.current === conversationId) {
                    updateMessages((prev) => mergeMessages(prev, [saved]));
                    onNewMessage?.(conversationId, saved);
                }
            }
        } catch (error) {
            console.error("Failed to send file:", error);
            const failed = queue[sentCount];
            const remaining = queue.length - sentCount;
            antdMessage.error(
                `Couldn't send ${failed?.name ?? "the file"}` +
                (remaining > 1 ? ` (${remaining} files not sent)` : "") +
                `. ${describeError(error)}`
            );
        } finally {
            setSending(false);
        }
    };

    const handleSend = () => {
        if (sending) return;
        if (files.length > 0) {
            void handleSendFiles();
        } else {
            handleSendText();
        }
    };

    const removeQueuedFile = (file: QueuedFile) => {
        releasePreview(file);
        setFiles((prev) => prev.filter((f) => f.uid !== file.uid));
    };

    // Build an array with dividers, unread divider, and messages
    const renderMessagesWithDates = (): ChatListItem[] => {
        const items: ChatListItem[] = [];
        let lastDate: string | null = null;
        let unreadInserted = false;

        messages.forEach((msg) => {
            const msgDateStr = new Date(msg.timestamp).toDateString();

            // date divider
            if (lastDate !== msgDateStr) {
                items.push({
                    type: "divider",
                    id: `divider-${msgDateStr}`,
                    dateLabel: formatDateHeader(msg.timestamp),
                });
                lastDate = msgDateStr;
            }

            // unread divider: before the first message from someone else that
            // is newer than my last read
            if (
                lastReadAt &&
                !unreadInserted &&
                msg.senderId !== myId &&
                new Date(msg.timestamp) > new Date(lastReadAt)
            ) {
                items.push({
                    type: "divider",
                    id: "divider-unread",
                    dateLabel: "Unread messages",
                    style: "unread",
                });
                unreadInserted = true;
            }

            items.push({
                type: "message",
                data: msg,
            });
        });

        return items;
    };

    // Nothing is shown while connected; otherwise say what is going on.
    let connectionNotice: string | null = null;
    if (reconnectStopped) {
        connectionNotice = "Connection lost. New messages will not appear until you reconnect.";
    } else if (readyState === ReadyState.CLOSING || readyState === ReadyState.CLOSED) {
        connectionNotice = `${connectionLabel(readyState)}. Trying to reconnect…`;
    } else if (readyState !== ReadyState.OPEN) {
        connectionNotice = connectionLabel(readyState);
    }

    return (
        <div className="flex flex-col h-full relative">

            {/* Header */}
            <div className="p-4 border-b bg-white shadow-sm flex items-center justify-center gap-2">
                <Text strong className="text-base">{title}</Text>
                {!isGroup && otherUserStatus && (
                    <span
                        className={`text-xs font-medium px-2 py-0.5 rounded-full ${
                            otherUserStatus === "online"
                                ? "bg-green-100 text-green-600"
                                : "bg-gray-100 text-gray-500"
                        }`}
                    >
                        {otherUserStatus === "online"
                            ? "Online"
                            : lastSeen
                                ? `Last seen ${new Date(lastSeen).toLocaleString([], {
                                    month: "short",
                                    day: "numeric",
                                    hour: "2-digit",
                                    minute: "2-digit"
                                })}`
                                : "Offline"}
                    </span>
                )}
            </div>

            {connectionNotice && (
                <div
                    role="status"
                    className={`px-3 py-1 flex items-center justify-between gap-2 text-xs border-b ${
                        reconnectStopped
                            ? "bg-red-50 border-red-200 text-red-600"
                            : "bg-yellow-50 border-yellow-200 text-yellow-700"
                    }`}
                >
                    <span>{connectionNotice}</span>
                    {reconnectStopped && (
                        <Button size="small" type="primary" danger onClick={retryConnection}>
                            Retry
                        </Button>
                    )}
                </div>
            )}

            {/* Messages */}
            <div className="flex-1 overflow-y-auto p-3 bg-gray-50 flex flex-col-reverse">
                <div
                    id="scrollableDiv"
                    ref={listRef}
                    className="flex-1 overflow-y-auto p-3 bg-gray-50"
                    style={{display: "flex", flexDirection: "column-reverse"}}
                >
                    <InfiniteScroll
                        dataLength={messages.length}
                        next={loadMore}
                        inverse={true}
                        hasMore={hasMore}
                        loader={
                            loadError ? (
                                <div
                                    className="w-full flex items-center justify-between bg-red-50 border border-red-200 text-red-600 px-4 py-2">
                                    <span className="text-sm font-medium">
                                      Couldn’t load messages
                                    </span>
                                    <Button
                                        type="primary"
                                        size="small"
                                        danger
                                        onClick={() => fetchMessages(page + 1)}
                                    >
                                        Retry
                                    </Button>
                                </div>
                            ) : (
                                <div className="flex flex-col items-center justify-center py-4 text-gray-500">
                                    <Spin size="small"/>
                                    <span className="mt-2 text-xs tracking-wide uppercase">Loading</span>
                                </div>
                            )
                        }
                        scrollableTarget="scrollableDiv"
                        style={{display: "flex", flexDirection: "column-reverse"}}
                    >
                        <List
                            dataSource={renderMessagesWithDates()}
                            renderItem={(item) => {

                                if (item.type === "divider") {
                                    return (
                                        <ChatDivider
                                            id={item.id}
                                            style={item.style}
                                            dateLabel={item.dateLabel}
                                        />
                                    );
                                }

                                return (
                                    <ChatBubble
                                        msg={item.data}
                                        userId={myId || undefined}
                                        setReplyTo={setReplyTo}
                                        isGroup={isGroup}
                                        recipientCount={recipientCount}
                                    />
                                );
                            }}
                        />
                    </InfiniteScroll>
                </div>
            </div>

            {/* Other people typing */}
            {typingUsers.length > 0 && (
                <div className="px-3 pb-2 pt-2 text-xs text-gray-500 italic animate-pulse">
                    <span className="font-medium text-gray-600">
                      {typingUsers.map((u) => u.name).join(", ")}
                    </span>{" "}
                    {typingUsers.length > 1 ? "are" : "is"} typing<span className="animate-ping">...</span>
                </div>
            )}

            {/* Reply Context */}
            {replyTo && (
                <div
                    className="w-full text-xs text-gray-600 bg-gray-100 border-l-2 border-red-500
                    pl-2 pr-3 py-3 rounded mb-1 flex justify-between items-start"
                >
                    <div>
                        <div className="italic text-gray-500">Replying to:</div>
                        <div>
                            <div className="font-semibold">{replyTo.senderName}</div>
                            <div className="text-gray-700 truncate">{replyTo.content}</div>
                        </div>
                    </div>
                    <Button
                        size="small"
                        type="text"
                        icon={<CloseOutlined/>}
                        onClick={() => setReplyTo(null)}
                        className="ml-2"
                    />
                </div>
            )}

            {/* Preview Area */}
            {files.length > 0 && (
                <div className="p-2 flex justify-end">
                    <div className="flex gap-2 overflow-x-auto max-w-[70%]">
                        {files.map((file) => (
                            <div key={file.uid} className="relative">
                                {file.preview ? (
                                    <img
                                        src={file.preview}
                                        alt={file.name}
                                        className="h-40 rounded shadow object-contain"
                                    />
                                ) : (
                                    <div className="p-3 bg-gray-200 rounded">{file.name}</div>
                                )}
                                <Button
                                    size="small"
                                    type="text"
                                    icon={<CloseOutlined/>}
                                    className="absolute top-0 right-0 bg-white"
                                    disabled={sending}
                                    onClick={() => removeQueuedFile(file)}
                                />
                            </div>
                        ))}
                    </div>
                </div>
            )}

            {/* Input Area */}
            <div className="p-2 border-t bg-white flex items-center gap-2">
                <Upload
                    multiple
                    disabled={sending}
                    beforeUpload={(file) => {
                        const queued: QueuedFile = file;
                        if (file.type.startsWith("image/")) {
                            queued.preview = URL.createObjectURL(file);
                        }
                        setFiles((prev) => [...prev, queued]);
                        return false;
                    }}
                    showUploadList={false}
                >
                    <Button icon={<UploadOutlined/>} disabled={sending}/>
                </Upload>

                <Button
                    icon={<SmileOutlined/>}
                    onClick={() => setShowEmoji((v) => !v)}
                />

                <Input.TextArea
                    value={input}
                    onChange={handleInputChange}
                    placeholder="Type a message..."
                    autoSize={{minRows: 1, maxRows: 4}}
                    onPressEnter={(e) => {
                        if (!e.shiftKey) {
                            e.preventDefault();
                            handleSend();
                        }
                    }}
                />

                <Button
                    type="primary"
                    danger
                    icon={<SendOutlined/>}
                    loading={sending}
                    onClick={handleSend}
                    aria-label="Send"
                />
            </div>

            {/* Emoji Picker */}
            {showEmoji && (
                <div className="absolute bottom-16 left-4 z-50 bg-white border rounded-xl shadow-lg">
                    <Picker
                        onEmojiClick={handleEmojiClick}
                        width={300}
                        height={400}
                        previewConfig={{showPreview: false}}
                        searchPlaceHolder="Search emojis..."
                    />
                </div>
            )}

        </div>
    );
};

export default ChatView;
