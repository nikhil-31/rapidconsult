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
import {AuthContext} from "./AuthContext";
import {
    getPushPermission,
    listenForNotificationClicks,
    registerPushNotifications,
} from "../services/pushNotifications";

const DefaultProps = {
    unreadMessageCount: 0,
    connectionStatus: "Uninstantiated",
    pushPermission: "unsupported" as NotificationPermission | "unsupported",
    enablePushNotifications: async () => false,
};

export interface NotificationProps {
    unreadMessageCount: number;
    connectionStatus: string;
    pushPermission: NotificationPermission | "unsupported";
    enablePushNotifications: () => Promise<boolean>;
}

export const NotificationContext =
    createContext<NotificationProps>(DefaultProps);

export const NotificationContextProvider: React.FC<{ children: ReactNode }> = ({
                                                                                   children,
                                                                               }) => {
    const {user} = useContext(AuthContext);
    const navigate = useNavigate();
    const [unreadMessageCount, setUnreadMessageCount] = useState(0);
    const [pushPermission, setPushPermission] = useState<
        NotificationPermission | "unsupported"
    >(getPushPermission);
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

    const enablePushNotifications = useCallback(async () => {
        if (!user) {
            return false;
        }
        try {
            const token = await registerPushNotifications();
            setPushPermission(getPushPermission());
            return Boolean(token);
        } catch (error) {
            console.error("Failed to enable push notifications", error);
            setPushPermission(getPushPermission());
            return false;
        }
    }, [user]);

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
            {children}
        </NotificationContext.Provider>
    );
};
