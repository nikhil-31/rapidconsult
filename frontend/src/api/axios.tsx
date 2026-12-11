import axios from "axios";
import AuthService from "../services/AuthService";

const apiUrl = process.env.REACT_APP_API_URL;
const api = axios.create({
    baseURL: `${apiUrl}/api/`
});

type UnauthorizedHandler = () => void | Promise<void>;

let unauthorizedHandler: UnauthorizedHandler | null = null;
let handlingUnauthorized = false;

/**
 * Registered by AuthContext so a 401 runs the full logout (push unregister,
 * storage clear, redirect). Kept as a callback to avoid importing the push
 * layer here, which itself imports this module.
 */
export function setUnauthorizedHandler(handler: UnauthorizedHandler | null) {
    unauthorizedHandler = handler;
}

function defaultUnauthorizedHandler() {
    AuthService.logout();
    window.location.href = "/login";
}

async function handleUnauthorized() {
    // The logout itself calls the API with the dead token (device unregister)
    // and gets another 401; this flag stops that from re-entering.
    if (handlingUnauthorized) {
        return;
    }
    handlingUnauthorized = true;
    console.error("Unauthorized, logging out...");
    try {
        await (unauthorizedHandler || defaultUnauthorizedHandler)();
    } catch (error) {
        console.error("Forced logout failed, clearing session directly", error);
        defaultUnauthorizedHandler();
    } finally {
        handlingUnauthorized = false;
    }
}

// Request interceptor (e.g., adds auth token)
api.interceptors.request.use(
    (config) => {
        const token = AuthService.getToken();
        if (token) {
            config.headers.Authorization = `Token ${token}`;
        } else {
            delete config.headers.Authorization;
        }
        return config;
    },
    (error) => Promise.reject(error)
);

// Response interceptor (e.g., handle errors, refresh tokens, logging)
api.interceptors.response.use(
    (response) => response,
    (error) => {
        // Only a logged-in session can be logged out; a 401 without a stored
        // token (e.g. on the login request) is just passed to the caller.
        if (error.response?.status === 401 && AuthService.getToken()) {
            void handleUnauthorized();
        }
        return Promise.reject(error);
    }
);

export default api;
