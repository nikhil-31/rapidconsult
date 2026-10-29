/* eslint-disable no-undef */
importScripts("https://www.gstatic.com/firebasejs/10.14.1/firebase-app-compat.js");
importScripts("https://www.gstatic.com/firebasejs/10.14.1/firebase-messaging-compat.js");
importScripts("/firebase-config.js");

if (self.firebaseConfig && self.firebaseConfig.apiKey) {
    firebase.initializeApp(self.firebaseConfig);
    const messaging = firebase.messaging();

    // Notification+data messages are displayed by the browser. Only show a
    // system notification here for data-only payloads.
    messaging.onBackgroundMessage((payload) => {
        if (payload.notification) {
            return;
        }

        const title = (payload.data && payload.data.title) || "RapidConsult";
        const options = {
            body: (payload.data && payload.data.body) || "",
            icon: "/logo192.png",
            data: payload.data || {},
        };
        return self.registration.showNotification(title, options);
    });
}

self.addEventListener("notificationclick", (event) => {
    event.notification.close();
    const data = event.notification.data || {};
    const conversationId = data.conversation_id;
    const targetUrl = conversationId
        ? `/?conversation=${conversationId}`
        : "/";

    event.waitUntil(
        clients
            .matchAll({type: "window", includeUncontrolled: true})
            .then((windowClients) => {
                for (const client of windowClients) {
                    if ("focus" in client) {
                        client.postMessage({
                            type: "NOTIFICATION_CLICK",
                            conversationId: conversationId || null,
                        });
                        return client.focus();
                    }
                }
                if (clients.openWindow) {
                    return clients.openWindow(targetUrl);
                }
                return undefined;
            }),
    );
});
