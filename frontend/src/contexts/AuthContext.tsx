import React, {createContext, ReactNode, useCallback, useEffect, useState} from "react";

import {UserModel} from "../models/UserModel"
import AuthService from "../services/AuthService";
import {setUnauthorizedHandler} from "../api/axios";
import {unregisterPushNotifications} from "../services/pushNotifications";

export interface AuthProps {
    login: (username: string, password: string) => any;
    logout: () => void | Promise<void>;
    user: UserModel | null;
}

const DefaultProps: AuthProps = {
    login: () => null,
    logout: () => undefined,
    user: null
};

export const AuthContext = createContext<AuthProps>(DefaultProps);

// Shared by the Logout button and the 401 handler so they cannot run twice.
let logoutInFlight: Promise<void> | null = null;

export const AuthContextProvider: React.FC<{ children: ReactNode }> = ({children}) => {
    const [user, setUser] = useState(() => AuthService.getCurrentUser());

    async function login(username: string, password: string) {
        const data = await AuthService.login(username, password);
        setUser(data);
        return data;
    }

    const logout = useCallback((): Promise<void> => {
        if (!logoutInFlight) {
            logoutInFlight = (async () => {
                // Must happen before storage is cleared: it needs the stored
                // FCM token (and the auth token) to unregister this browser.
                await unregisterPushNotifications();
                AuthService.logout();
                setUser(null);
                window.location.replace("/login");
            })().finally(() => {
                logoutInFlight = null;
            });
        }
        return logoutInFlight;
    }, []);

    // A 401 from the API forces the same logout, including push cleanup.
    useEffect(() => {
        setUnauthorizedHandler(logout);
        return () => setUnauthorizedHandler(null);
    }, [logout]);

    return (
        <AuthContext.Provider value={{user, login, logout}}>
            {children}
        </AuthContext.Provider>
    );
};
