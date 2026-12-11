import React, {
    createContext,
    ReactNode,
    useCallback,
    useContext,
    useEffect,
    useMemo,
    useRef,
    useState,
} from "react";
import {useNavigate} from "react-router-dom";
import useWebSocket, {ReadyState} from "react-use-websocket";
import {notification} from "antd";
import {AuthContext} from "./AuthContext";
import AuthService from "../services/AuthService";
import {
    getPushPermission,
    listenForNotificationClicks,
    onForegroundPush,
    PushPermission,
    PushRegistrationStatus,
    registerPushNotifications,
} from "../services/pushNotifications";
import {
    connectionLabel,
    MessageNotification,
    parseMessageNotification,
    parseSocketEvent,
    parseUnreadCount,
} from "../chat/chatLogic";

export type MessageNotificationHandler = (event: MessageNotification) => void;

// "signed-out": nobody is logged in; "error": registration threw (network,
// Firebase, backend). The rest come straight from the push service.
export type PushEnableResult = PushRegistrationStatus | "signed-out" | "error";

export interface NotificationProps {
    unreadMessageCount: number;
    connectionStatus: string;
    /** The most recent `new_message_notification`, or null if none yet. */
    lastMessageNotification: MessageNotification | null;
    /**
     * Be called for every `new_message_notification` (a message from someone
     * else in any of the user's conversations). Returns unsubscribe.
     */
    subscribeToMessageNotifications: (handler: MessageNotificationHandler) => () => void;
    pushPermission: PushPermission;
    enablePushNotifications: () => Promise<PushEnableResult>;
}

const DefaultProps: NotificationProps = {
    unreadMessageCount: 0,
    connectionStatus: connectionLabel(ReadyState.UNINSTANTIATED),
    lastMessageNotification: null,
    subscribeToMessageNotifications: () => () => undefined,
    pushPermission: "unsupported",
    enablePushNotifications: async () => "unsupported",
};

export const NotificationContext =
    createContext<NotificationProps>(DefaultProps);

export const NotificationContextProvider: React.FC<{ children: ReactNode }> = ({
                                                                                   children,
                                                                               }) => {
    const {user} = useContext(AuthContext);
    const navigate = useNavigate();
    const [unreadMessageCount, setUnreadMessageCount] = useState(0);
    const [lastMessageNotification, setLastMessageNotification] =
        useState<MessageNotification | null>(null);
    const messageHandlers = useRef(new Set<MessageNotificationHandler>());
    const [pushPermission, setPushPermission] =
        useState<PushPermission>(getPushPermission);
    const [notificationApi, notificationHolder] = notification.useNotification();
    const wsUrl = process.env.REACT_APP_WS_URL;

    const socketUrl = useMemo(
        () => (user ? `${wsUrl}/notifications/` : null),
        [user, wsUrl]
    );

    const {readyState, sendMessage} = useWebSocket(socketUrl, {
        queryParams: {
            token: user ? user.token : "",
        },
        shouldReconnect: () => true,
        reconnectAttempts: Infinity,
        reconnectInterval: 5000,
        onMessage: (e) => {
            const data = parseSocketEvent(e.data);
            if (!data) {
                console.error("Ignoring malformed notification frame");
                return;
            }
            switch (data.type) {
                case "unread_count": {
                    const count = parseUnreadCount(data);
                    if (count !== null) {
                        setUnreadMessageCount(count);
                    }
                    break;
                }
                case "new_message_notification": {
                    // The badge is not bumped here: the server follows up with
                    // an authoritative `unread_count`.
                    const event = parseMessageNotification(data);
                    if (!event) break;
                    setLastMessageNotification(event);
                    messageHandlers.current.forEach((handler) => {
                        try {
                            handler(event);
                        } catch (error) {
                            console.error("Message notification handler failed", error);
                        }
                    });
                    break;
                }
                default:
                    // pong, user_status and anything newer need no action here.
                    break;
            }
        },
    });

    const subscribeToMessageNotifications = useCallback(
        (handler: MessageNotificationHandler) => {
            messageHandlers.current.add(handler);
            return () => {
                messageHandlers.current.delete(handler);
            };
        },
        []
    );

    // Nothing from the previous session should survive a sign-out.
    useEffect(() => {
        if (!user) {
            setUnreadMessageCount(0);
            setLastMessageNotification(null);
        }
    }, [user]);

    // Reads the session from storage instead of closing over `user`: Login
    // calls this right after login() resolves, before this provider has
    // re-rendered with the new user.
    const enablePushNotifications = useCallback(async (): Promise<PushEnableResult> => {
        if (!AuthService.getToken()) {
            return "signed-out";
        }
        try {
            const {status} = await registerPushNotifications();
            return status;
        } catch (error) {
            console.error("Failed to enable push notifications", error);
            return "error";
        } finally {
            setPushPermission(getPushPermission());
        }
    }, []);

    useEffect(() => {
        if (!user) {
            return;
        }
        if (getPushPermission() === "granted") {
            void enablePushNotifications();
        }
    }, [user, enablePushNotifications]);

    useEffect(() => {
        return listenForNotificationClicks((conversationId) => {
            navigate(`/?conversation=${conversationId}`);
        });
    }, [navigate]);

    // Pushes that arrive while the page is visible are not shown by the
    // browser, so show them in-app and open the conversation on click.
    useEffect(() => {
        return onForegroundPush((push) => {
            const key = `push-${push.conversationId || Date.now()}`;
            notificationApi.open({
                key,
                message: push.title,
                description: push.body,
                placement: "topRight",
                style: push.conversationId ? {cursor: "pointer"} : undefined,
                onClick: () => {
                    notificationApi.destroy(key);
                    if (push.conversationId) {
                        navigate(`/?conversation=${push.conversationId}`);
                    }
                },
            });
        });
    }, [navigate, notificationApi]);

    useEffect(() => {
        if (readyState === ReadyState.OPEN) {
            const interval = setInterval(() => {
                sendMessage(JSON.stringify({type: "heartbeat"}));
            }, 20000);
            return () => clearInterval(interval);
        }
    }, [readyState, sendMessage]);

    const connectionStatus = connectionLabel(readyState);

    return (
        <NotificationContext.Provider
            value={{
                unreadMessageCount,
                connectionStatus,
                lastMessageNotification,
                subscribeToMessageNotifications,
                pushPermission,
                enablePushNotifications,
            }}
        >
            {notificationHolder}
            {children}
        </NotificationContext.Provider>
    );
};
