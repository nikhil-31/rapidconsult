# RapidConsult frontend

React 19 + TypeScript single-page app built with Create React App (`react-scripts` 5) and Ant Design 5.
It talks to the Django backend over REST (`/api/`) and WebSockets, and uses Firebase Cloud Messaging for web push.

## Setup

Requires Node 22 (the version CI uses) and a running backend.

```bash
cd frontend
npm install
cp .env.example .env.local   # then fill in the values
npm start                    # http://localhost:3000
```

## Environment variables

Create React App reads `.env`, `.env.local`, `.env.<mode>` and `.env.<mode>.local` (all `*.local` files are gitignored).
Variables are baked into the bundle at build time, so changing one needs a restart of `npm start` or a new build.
`.env.example` lists all of them.

| Variable | Required | Purpose |
| --- | --- | --- |
| `REACT_APP_API_URL` | yes | Backend origin without a trailing slash, e.g. `http://localhost:8000`. Requests go to `<origin>/api/`. |
| `REACT_APP_WS_URL` | yes | WebSocket origin, e.g. `ws://localhost:8000` (`wss://` in production). |
| `REACT_APP_FIREBASE_API_KEY` | for push | Firebase web app config. |
| `REACT_APP_FIREBASE_AUTH_DOMAIN` | for push | Firebase web app config. |
| `REACT_APP_FIREBASE_PROJECT_ID` | for push | Firebase web app config. Must be the same project as the backend's service account. |
| `REACT_APP_FIREBASE_STORAGE_BUCKET` | for push | Firebase web app config. |
| `REACT_APP_FIREBASE_MESSAGING_SENDER_ID` | for push | Firebase web app config. |
| `REACT_APP_FIREBASE_APP_ID` | for push | Firebase web app config. |
| `REACT_APP_FIREBASE_VAPID_KEY` | for push | Web Push certificate key pair (Firebase console: Project settings > Cloud Messaging > Web configuration). |

The Firebase variables are optional. Without them the app works and web push is switched off.

## Firebase web push

The page reads the Firebase config from the `REACT_APP_FIREBASE_*` variables in the bundle.
The service worker (`public/firebase-messaging-sw.js`) cannot read those, so it loads `public/firebase-config.js` instead.

`scripts/write-firebase-config.js` generates that file. It runs automatically:

- `prestart` runs it in `development` mode before `npm start`
- `prebuild` runs it in `production` mode before `npm run build`

The script reads the same env files as `react-scripts` for that mode (real environment variables win over files) and writes:

- `self.firebaseConfig`: the `REACT_APP_FIREBASE_*` values (the VAPID key is not included, only the page needs it)
- `self.firebaseVersion`: the version of the installed `firebase` npm package, so the service worker loads the matching build from the CDN

`public/firebase-config.js` is gitignored: do not edit or commit it. If the Firebase variables are empty the script
writes an empty config and logs a warning; the service worker then skips Firebase. The script fails if `node_modules`
is missing, so run `npm install` first.

To run it by hand: `node scripts/write-firebase-config.js development` (or `production`).

## Scripts

| Command | What it does |
| --- | --- |
| `npm start` | Dev server on http://localhost:3000 with hot reload (generates `firebase-config.js` first). |
| `npm run build` | Production build into `build/` (generates `firebase-config.js` first). With `CI=true`, lint warnings fail the build; CI runs it with `CI=false`. |
| `npm test` | Jest + React Testing Library in watch mode. For a single run: `CI=true npm test -- --watchAll=false`. |
| `npm run typecheck` | `tsc --noEmit`. |
| `npm run lint` | ESLint over `src` (`react-app` config). |

CI (`.github/workflows/ci.yml`, job `frontend`) runs `npm ci`, `typecheck`, `lint`, `build` and the tests.

## Testing notes

- CRA runs Jest with `resetMocks: true`: a `jest.fn(() => value)` inside a `jest.mock` factory loses its implementation
  before each test. Use plain functions in factories, or set return values in `beforeEach`.
- `src/App.test.tsx` has reusable mocks for `./api/axios`, `react-use-websocket` and Firebase.

## Layout

```
src/
  api/         axios instance, endpoint paths, API calls (services.tsx)
  components/  pages and modals
  contexts/    auth, selected location, notifications
  firebase/    Firebase web config
  hooks/       shared hooks (useIsOrgAdmin)
  models/      API types
  services/    auth storage, push registration
  utils/       permissions, pagination and API error helpers
```

## Roles in the UI

The backend enforces permissions; the UI only hides what a user cannot use (`src/utils/permissions.ts`).

- Org admin: the user's profile in an organization has the role `admin` (case-insensitive). Admins get the Admin page
  (`/admin`) for the organizations they administer.
- Shifts can be added, edited and deleted by admins and by roles with the `assign_shifts` permission (managers).

Roles come from the login response, so a role change takes effect after the user signs in again.
