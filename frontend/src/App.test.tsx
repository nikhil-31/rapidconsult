import {render, screen, waitFor} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {getMessaging, getToken, isSupported} from 'firebase/messaging';
import App from './App';
import api from './api/axios';
import endpoints from './api/endpoints';

// No network, websocket or Firebase in tests. CRA runs jest with
// resetMocks, which wipes jest.fn() implementations before each test, so
// anything that must return a value is a plain function here or is set up in
// beforeEach.
jest.mock('./api/axios', () => ({
    __esModule: true,
    default: {
        get: jest.fn(),
        post: jest.fn(),
        put: jest.fn(),
        patch: jest.fn(),
        delete: jest.fn(),
    },
    setUnauthorizedHandler: jest.fn(),
}));

jest.mock('react-use-websocket', () => ({
    __esModule: true,
    default: () => ({
        readyState: 3,
        sendMessage: () => undefined,
        sendJsonMessage: () => undefined,
        lastMessage: null,
        lastJsonMessage: null,
    }),
    ReadyState: {UNINSTANTIATED: -1, CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3},
}));

jest.mock('firebase/app', () => ({
    initializeApp: () => ({}),
    getApp: jest.fn(),
    getApps: () => [],
}));

jest.mock('firebase/messaging', () => ({
    getMessaging: jest.fn(),
    getToken: jest.fn(),
    deleteToken: jest.fn(),
    onMessage: jest.fn(),
    isSupported: jest.fn(),
}));

const mockedApi = api as jest.Mocked<typeof api>;
const mockedGetMessaging = getMessaging as jest.MockedFunction<typeof getMessaging>;
const mockedGetToken = getToken as jest.MockedFunction<typeof getToken>;
const mockedIsSupported = isSupported as jest.MockedFunction<typeof isSupported>;
const originalEnv = process.env;

const storedUser = {
    id: 1,
    username: 'drsmith',
    token: 'test-token',
    organizations: [],
};

beforeEach(() => {
    localStorage.clear();
    window.history.pushState({}, '', '/');
    const emptyPage = {data: {results: [], count: 0, next: null, previous: null}};
    mockedApi.get.mockResolvedValue(emptyPage);
    mockedApi.post.mockResolvedValue({data: {}});
    mockedIsSupported.mockResolvedValue(false);
});

afterEach(() => {
    process.env = originalEnv;
    delete (window as any).Notification;
    delete (navigator as any).serviceWorker;
});

test('signed-out visitor is sent to the login form', async () => {
    render(<App/>);

    expect(await screen.findByRole('button', {name: /sign in/i})).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Enter your username')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Enter your password')).toBeInTheDocument();
    expect(window.location.pathname).toBe('/login');
    // The app navigation is only for signed-in users.
    expect(screen.queryByRole('link', {name: /consults/i})).not.toBeInTheDocument();
});

test('signed-in user gets the app navigation instead of the login form', async () => {
    localStorage.setItem('user', JSON.stringify(storedUser));

    render(<App/>);

    expect(await screen.findByRole('link', {name: /consults/i})).toBeInTheDocument();
    expect(screen.getByRole('link', {name: /schedules/i})).toBeInTheDocument();
    expect(screen.getByRole('link', {name: /contacts/i})).toBeInTheDocument();
    expect(screen.getByRole('link', {name: /messages/i})).toBeInTheDocument();
    await waitFor(() => expect(window.location.pathname).toBe('/'));
    expect(screen.queryByRole('button', {name: /sign in/i})).not.toBeInTheDocument();
});

test('logging in asks for notification permission and registers this browser', async () => {
    process.env = {
        ...originalEnv,
        REACT_APP_FIREBASE_API_KEY: 'key',
        REACT_APP_FIREBASE_PROJECT_ID: 'project',
        REACT_APP_FIREBASE_MESSAGING_SENDER_ID: 'sender',
        REACT_APP_FIREBASE_APP_ID: 'app',
        REACT_APP_FIREBASE_VAPID_KEY: 'vapid',
    };
    const notificationStub = {
        permission: 'default',
        requestPermission: jest.fn(async () => {
            notificationStub.permission = 'granted';
            return 'granted';
        }),
    };
    Object.defineProperty(window, 'Notification', {configurable: true, value: notificationStub});
    Object.defineProperty(navigator, 'serviceWorker', {
        configurable: true,
        value: {
            register: async () => ({}),
            addEventListener: () => undefined,
            removeEventListener: () => undefined,
        },
    });
    mockedIsSupported.mockResolvedValue(true);
    mockedGetMessaging.mockReturnValue({} as ReturnType<typeof getMessaging>);
    mockedGetToken.mockResolvedValue('fcm-token-1');
    mockedApi.post.mockImplementation(async (url: string) =>
        url === endpoints.authToken ? {data: storedUser} : {data: {}},
    );

    render(<App/>);
    userEvent.type(await screen.findByPlaceholderText('Enter your username'), 'drsmith');
    userEvent.type(screen.getByPlaceholderText('Enter your password'), 'secret');
    userEvent.click(screen.getByRole('button', {name: /sign in/i}));

    await waitFor(() =>
        expect(mockedApi.post).toHaveBeenCalledWith(endpoints.devices, {
            registration_id: 'fcm-token-1',
            type: 'web',
            device_type: 'web',
        }),
    );
    expect(notificationStub.requestPermission).toHaveBeenCalledTimes(1);
    expect(localStorage.getItem('fcm_registration_id')).toBe('fcm-token-1');
    expect(await screen.findByRole('link', {name: /consults/i})).toBeInTheDocument();
});
