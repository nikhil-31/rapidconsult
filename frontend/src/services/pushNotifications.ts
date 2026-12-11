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
const UNREGISTER_STEP_TIMEOUT_MS = 4000;

export type PushPermission = NotificationPermission | "unsupported";

export type PushRegistrationStatus =
    | "enabled"
    | "denied"
    | "dismissed"
    | "unsupported"
    | "not-configured";

export type PushRegistrationResult = {
    status: PushRegistrationStatus;
    token: string | null;
};

export type ForegroundPush = {
    title: string;
    body: string;
    conversationId: string | null;
    data: Record<string, string>;
};

type ForegroundPushHandler = (push: ForegroundPush) => void;

let messagingInstance: Messaging | null = null;
let foregroundUnsubscribe: (() => void) | null = null;
let registrationInFlight: Promise<PushRegistrationResult> | null = null;
let activeConversationId: string | null = null;
const foregroundHandlers = new Set<ForegroundPushHandler>();

function getFirebaseApp(): FirebaseApp | null {
    const config = getFirebaseWebConfig();
    if (!config) {
        return null;
    }

    const {vapidKey: _vapidKey, ...firebaseConfig} = config;
    return getApps().length ? getApp() : initializeApp(firebaseConfig);
}

function browserHasPushApis(): boolean {
    return (
        typeof window !== "undefined" &&
        "Notification" in window &&
        typeof navigator !== "undefined" &&
        "serviceWorker" in navigator
    );
}

async function getMessagingInstance(): Promise<Messaging | null> {
    if (messagingInstance) {
        return messagingInstance;
    }
    if (!browserHasPushApis()) {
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

function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T | undefined> {
    return new Promise((resolve, reject) => {
        const timer = setTimeout(() => resolve(undefined), ms);
        promise.then(
            (value) => {
                clearTimeout(timer);
                resolve(value);
            },
            (error) => {
                clearTimeout(timer);
                reject(error);
            },
        );
    });
}

export function getStoredPushToken(): string | null {
    return localStorage.getItem(FCM_TOKEN_KEY);
}

export function getPushPermission(): PushPermission {
    if (!browserHasPushApis()) {
        return "unsupported";
    }
    return Notification.permission;
}

export function isPushConfigured(): boolean {
    return getFirebaseWebConfig() !== null;
}

/**
 * Ask the browser for notification permission. Call this synchronously from a
 * user gesture (click/submit handler) -- Safari and Firefox ignore requests
 * made outside one. Does not prompt when push cannot work anyway.
 */
export function requestPushPermission(): Promise<PushPermission> {
    const current = getPushPermission();
    if (current !== "default" || !isPushConfigured()) {
        return Promise.resolve(current);
    }
    try {
        return Promise.resolve(Notification.requestPermission()).catch(() =>
            getPushPermission(),
        );
    } catch (error) {
        return Promise.resolve(getPushPermission());
    }
}

async function doRegisterPushNotifications(): Promise<PushRegistrationResult> {
    const config = getFirebaseWebConfig();
    if (!config) {
        console.warn("Firebase web config is missing; push notifications are disabled.");
        return {status: "not-configured", token: null};
    }

    // Ask first, before any other await, so the prompt stays inside the user
    // gesture when this is called straight from a click handler.
    const permission = await requestPushPermission();
    if (permission === "unsupported") {
        return {status: "unsupported", token: null};
    }
    if (permission === "denied") {
        return {status: "denied", token: null};
    }
    if (permission !== "granted") {
        return {status: "dismissed", token: null};
    }

    const messaging = await getMessagingInstance();
    const registration = await ensureServiceWorker();
    if (!messaging || !registration) {
        return {status: "unsupported", token: null};
    }

    const token = await getToken(messaging, {
        vapidKey: config.vapidKey,
        serviceWorkerRegistration: registration,
    });

    if (!token) {
        throw new Error("Firebase did not return a messaging token");
    }

    await registerDevice({
        registration_id: token,
        type: "web",
        device_type: "web",
    });
    localStorage.setItem(FCM_TOKEN_KEY, token);
    listenForForegroundMessages(messaging);
    return {status: "enabled", token};
}

/**
 * Request permission if needed, get an FCM token and register it with the
 * backend. Concurrent calls share one registration. Rejects on unexpected
 * failures (network, Firebase); expected outcomes are reported via `status`.
 */
export function registerPushNotifications(): Promise<PushRegistrationResult> {
    if (!registrationInFlight) {
        registrationInFlight = doRegisterPushNotifications().finally(() => {
            registrationInFlight = null;
        });
    }
    return registrationInFlight;
}

/**
 * Stop push for this browser: tell the backend, then delete the FCM token so
 * the browser stops receiving even if the backend call fails (for example when
 * the auth token is already invalid). Never throws; each step is time-boxed so
 * logout cannot hang on it. Must run before localStorage is cleared.
 */
export async function unregisterPushNotifications(): Promise<void> {
    const token = getStoredPushToken();
    if (token) {
        try {
            await withTimeout(unregisterDevice(token), UNREGISTER_STEP_TIMEOUT_MS);
        } catch (error) {
            console.error("Failed to unregister push device", error);
        }
        localStorage.removeItem(FCM_TOKEN_KEY);
    }

    try {
        // After a reload the instance is not cached yet, but the FCM token
        // still exists in the browser and has to be deleted.
        const messaging =
            messagingInstance || (token ? await getMessagingInstance() : null);
        if (messaging) {
            await withTimeout(deleteToken(messaging), UNREGISTER_STEP_TIMEOUT_MS);
        }
    } catch (error) {
        console.error("Failed to delete FCM token", error);
    }

    if (foregroundUnsubscribe) {
        foregroundUnsubscribe();
        foregroundUnsubscribe = null;
    }
}

/**
 * Subscribe to pushes that arrive while the page is visible. The subscriber is
 * responsible for showing them (see NotificationContext). Returns unsubscribe.
 */
export function onForegroundPush(handler: ForegroundPushHandler): () => void {
    foregroundHandlers.add(handler);
    return () => {
        foregroundHandlers.delete(handler);
    };
}

/**
 * Tell the push layer which conversation is on screen so a foreground push for
 * it is not shown. Pass null when no conversation is open.
 */
export function setActivePushConversation(conversationId: string | number | null) {
    activeConversationId = conversationId === null ? null : String(conversationId);
}

function listenForForegroundMessages(messaging: Messaging) {
    if (foregroundUnsubscribe) {
        return;
    }

    foregroundUnsubscribe = onMessage(messaging, (payload) => {
        const data = payload.data || {};
        const push: ForegroundPush = {
            title: payload.notification?.title || data.title || "RapidConsult",
            body: payload.notification?.body || data.body || "",
            conversationId: data.conversation_id ? String(data.conversation_id) : null,
            data,
        };
        const pageVisible = typeof document === "undefined" || !document.hidden;

        if (pageVisible) {
            if (push.conversationId && push.conversationId === activeConversationId) {
                return;
            }
            foregroundHandlers.forEach((handler) => {
                try {
                    handler(push);
                } catch (error) {
                    console.error("Foreground push handler failed", error);
                }
            });
            return;
        }

        // Page is open but hidden: the service worker does not get the
        // message, so raise a system notification from here.
        if (!("Notification" in window) || Notification.permission !== "granted") {
            return;
        }
        const systemNotification = new Notification(push.title, {
            body: push.body,
            icon: "/logo192.png",
            data,
        });
        systemNotification.onclick = () => {
            window.focus();
            systemNotification.close();
            if (push.conversationId) {
                window.location.assign(`/?conversation=${push.conversationId}`);
            }
        };
    });
}

export function listenForNotificationClicks(
    onConversation: (conversationId: string) => void,
): () => void {
    if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) {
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
