import React, {
    createContext,
    ReactNode,
    useCallback,
    useContext,
    useEffect,
    useMemo,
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

// "signed-out": nobody is logged in; "error": registration threw (network,
// Firebase, backend). The rest come straight from the push service.
export type PushEnableResult = PushRegistrationStatus | "signed-out" | "error";

export interface NotificationProps {
    unreadMessageCount: number;
    connectionStatus: string;
    pushPermission: PushPermission;
    enablePushNotifications: () => Promise<PushEnableResult>;
}

const DefaultProps: NotificationProps = {
    unreadMessageCount: 0,
    connectionStatus: "Uninstantiated",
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
        onOpen: () => {
            console.log("Connected to Notifications!");
        },
        onClose: () => {
            console.warn("Disconnected from Notifications!");
        },
        onMessage: (e) => {
            try {
                const data = JSON.parse(e.data);
                switch (data.type) {
                    case "unread_count":
                        setUnreadMessageCount(data.unread_count);
                        break;
                    case "new_message_notification":
                        setUnreadMessageCount((count) => count + 1);
                        break;
                    case "user_status":
                        console.log(`User Status: ${JSON.stringify(data)}`);
                        break;
                    case "pong":
                        console.log("🔄 Pong received (heartbeat ok)");
                        break;
                    default:
                        console.error("⚠️ Unknown message type notification!", data);
                }
            } catch (err) {
                console.error("Failed to parse WS message:", e.data);
            }
        },
    });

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

    const connectionStatus = {
        [ReadyState.CONNECTING]: "Connecting",
        [ReadyState.OPEN]: "Open",
        [ReadyState.CLOSING]: "Closing",
        [ReadyState.CLOSED]: "Closed",
        [ReadyState.UNINSTANTIATED]: "Uninstantiated",
    }[readyState] || "Unknown";

    return (
        <NotificationContext.Provider
            value={{
                unreadMessageCount,
                connectionStatus,
                pushPermission,
                enablePushNotifications,
            }}
        >
            {notificationHolder}
            {children}
        </NotificationContext.Provider>
    );
};
