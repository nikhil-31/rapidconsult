import {FirebaseApp, getApp, getApps, initializeApp} from "firebase/app";
import {
    deleteToken,
    getMessaging,
    getToken,
    isSupported,
    Messaging,
    onMessage,
} from "firebase/messaging";
import {registerDevice, unregisterDevice} from "../api/services";
import {getFirebaseWebConfig} from "../firebase/config";

const FCM_TOKEN_KEY = "fcm_registration_id";

let messagingInstance: Messaging | null = null;
let foregroundUnsubscribe: (() => void) | null = null;

function getFirebaseApp(): FirebaseApp | null {
    const config = getFirebaseWebConfig();
    if (!config) {
        return null;
    }

    const {vapidKey: _vapidKey, ...firebaseConfig} = config;
    return getApps().length ? getApp() : initializeApp(firebaseConfig);
}

async function getMessagingInstance(): Promise<Messaging | null> {
    if (messagingInstance) {
        return messagingInstance;
    }
    if (typeof window === "undefined" || !("Notification" in window)) {
        return null;
    }
    if (!(await isSupported())) {
        return null;
    }

    const app = getFirebaseApp();
    if (!app) {
        return null;
    }

    messagingInstance = getMessaging(app);
    return messagingInstance;
}

async function ensureServiceWorker(): Promise<ServiceWorkerRegistration | null> {
    if (!("serviceWorker" in navigator)) {
        return null;
    }
    return navigator.serviceWorker.register("/firebase-messaging-sw.js");
}

export function getStoredPushToken(): string | null {
    return localStorage.getItem(FCM_TOKEN_KEY);
}

export function getPushPermission(): NotificationPermission | "unsupported" {
    if (typeof window === "undefined" || !("Notification" in window)) {
        return "unsupported";
    }
    return Notification.permission;
}

export async function registerPushNotifications(): Promise<string | null> {
    const config = getFirebaseWebConfig();
    if (!config) {
        console.warn("Firebase web config is missing; push notifications are disabled.");
        return null;
    }

    const messaging = await getMessagingInstance();
    const registration = await ensureServiceWorker();
    if (!messaging || !registration) {
        return null;
    }

    if (Notification.permission === "denied") {
        return null;
    }

    if (Notification.permission !== "granted") {
        const permission = await Notification.requestPermission();
        if (permission !== "granted") {
            return null;
        }
    }

    const token = await getToken(messaging, {
        vapidKey: config.vapidKey,
        serviceWorkerRegistration: registration,
    });

    if (!token) {
        return null;
    }

    await registerDevice({
        registration_id: token,
        type: "web",
        device_type: "web",
    });
    localStorage.setItem(FCM_TOKEN_KEY, token);
    listenForForegroundMessages(messaging);
    return token;
}

export async function unregisterPushNotifications(): Promise<void> {
    const token = getStoredPushToken();
    if (token) {
        try {
            await unregisterDevice(token);
        } catch (error) {
            console.error("Failed to unregister push device", error);
        }
        localStorage.removeItem(FCM_TOKEN_KEY);
    }

    const messaging = messagingInstance;
    if (messaging) {
        try {
            await deleteToken(messaging);
        } catch (error) {
            console.error("Failed to delete FCM token", error);
        }
    }

    if (foregroundUnsubscribe) {
        foregroundUnsubscribe();
        foregroundUnsubscribe = null;
    }
}

function listenForForegroundMessages(messaging: Messaging) {
    if (foregroundUnsubscribe) {
        return;
    }

    foregroundUnsubscribe = onMessage(messaging, (payload) => {
        if (typeof document !== "undefined" && !document.hidden) {
            return;
        }

        const title = payload.notification?.title || "RapidConsult";
        const body = payload.notification?.body || "";
        const data = payload.data || {};

        if (!("Notification" in window) || Notification.permission !== "granted") {
            return;
        }

        const notification = new Notification(title, {
            body,
            icon: "/logo192.png",
            data,
        });
        notification.onclick = () => {
            window.focus();
            const conversationId = data.conversation_id;
            if (conversationId) {
                window.location.assign(`/?conversation=${conversationId}`);
            }
        };
    });
}

export function listenForNotificationClicks(
    onConversation: (conversationId: string) => void,
): () => void {
    if (!("serviceWorker" in navigator)) {
        return () => undefined;
    }

    const handler = (event: MessageEvent) => {
        if (event.data?.type === "NOTIFICATION_CLICK" && event.data.conversationId) {
            onConversation(String(event.data.conversationId));
        }
    };

    navigator.serviceWorker.addEventListener("message", handler);
    return () => navigator.serviceWorker.removeEventListener("message", handler);
}
