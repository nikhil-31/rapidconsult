export type FirebaseWebConfig = {
    apiKey: string;
    authDomain?: string;
    projectId: string;
    storageBucket?: string;
    messagingSenderId: string;
    appId: string;
    vapidKey: string;
};

export function getFirebaseWebConfig(): FirebaseWebConfig | null {
    const apiKey = process.env.REACT_APP_FIREBASE_API_KEY;
    const projectId = process.env.REACT_APP_FIREBASE_PROJECT_ID;
    const messagingSenderId = process.env.REACT_APP_FIREBASE_MESSAGING_SENDER_ID;
    const appId = process.env.REACT_APP_FIREBASE_APP_ID;
    const vapidKey = process.env.REACT_APP_FIREBASE_VAPID_KEY;

    if (!apiKey || !projectId || !messagingSenderId || !appId || !vapidKey) {
        return null;
    }

    return {
        apiKey,
        authDomain: process.env.REACT_APP_FIREBASE_AUTH_DOMAIN,
        projectId,
        storageBucket: process.env.REACT_APP_FIREBASE_STORAGE_BUCKET,
        messagingSenderId,
        appId,
        vapidKey,
    };
}
