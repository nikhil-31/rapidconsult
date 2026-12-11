import {render, screen, waitFor} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from './App';
import api from './api/axios';

// Same isolation as App.test.tsx: no network, websocket or Firebase. CRA
// resets jest.fn() implementations before each test, so factories use plain
// functions and return values are set in beforeEach.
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
    isSupported: async () => false,
}));

const mockedApi = api as jest.Mocked<typeof api>;

const orgProfile = (roleName: string) => ({
    id: 11,
    organization: {id: 1, name: 'General Hospital', address: null, display_picture: null},
    role: {id: 1, name: roleName},
    job_title: 'Staff',
    permissions: [],
    allowed_locations: [],
});

const signIn = (roleName: string) => {
    localStorage.setItem('user', JSON.stringify({
        id: 1,
        username: 'drsmith',
        token: 'test-token',
        organizations: [orgProfile(roleName)],
    }));
};

const openProfileMenu = async () => {
    await screen.findByRole('link', {name: /consults/i});
    // The avatar image is the trigger of the profile dropdown
    const avatar = screen.getAllByRole('img').find((img) => img.getAttribute('src') === '/doctor-default.png');
    expect(avatar).toBeDefined();
    userEvent.hover(avatar as HTMLElement);
    await screen.findByRole('link', {name: /profile/i});
};

beforeEach(() => {
    localStorage.clear();
    mockedApi.get.mockResolvedValue({data: {results: [], count: 0, next: null, previous: null}});
    mockedApi.post.mockResolvedValue({data: {}});
});

test('an organization admin can open the admin page', async () => {
    signIn('Admin');
    window.history.pushState({}, '', '/admin');

    render(<App/>);

    expect(await screen.findByRole('heading', {name: /admin page/i})).toBeInTheDocument();
    expect(screen.getByText('General Hospital')).toBeInTheDocument();
});

test('a non-admin who opens /admin gets the 404 page inside the app layout', async () => {
    signIn('doctor');
    window.history.pushState({}, '', '/admin');

    render(<App/>);

    expect(await screen.findByText(/the page you visited does not exist/i)).toBeInTheDocument();
    expect(screen.queryByRole('heading', {name: /admin page/i})).not.toBeInTheDocument();
    // Still inside the Navbar layout
    expect(screen.getByRole('link', {name: /consults/i})).toBeInTheDocument();
    // No admin data was requested
    expect(mockedApi.get.mock.calls.some(([url]) => String(url).startsWith('users/all'))).toBe(false);
});

test('the Admin link in the profile menu is only shown to admins', async () => {
    signIn('doctor');
    window.history.pushState({}, '', '/consults');
    const {unmount} = render(<App/>);
    await openProfileMenu();
    expect(screen.queryByRole('link', {name: /^admin$/i})).not.toBeInTheDocument();
    unmount();

    localStorage.clear();
    signIn('admin');
    render(<App/>);
    await openProfileMenu();
    expect(await screen.findByRole('link', {name: /^admin$/i})).toBeInTheDocument();
});

test('an unknown URL shows the 404 page in the layout, also when signed out', async () => {
    window.history.pushState({}, '', '/no-such-page');

    render(<App/>);

    expect(await screen.findByText(/the page you visited does not exist/i)).toBeInTheDocument();
    // Rendered inside the Navbar layout, not redirected to the login form
    expect(screen.getByRole('link', {name: /rapidconsult/i})).toBeInTheDocument();
    await waitFor(() => expect(window.location.pathname).toBe('/no-such-page'));
});
