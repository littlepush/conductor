# conductor service

The conductor service holds the user accounts, the registered podium services
and the browser authorization flow that let a podium be reached from outside
the local network (the plan and design standard: `$HOME/.agents/plans/conductor-service-design.md`).

## What it does today (workspace task B)

- Account registration and login with scrypt-hashed passwords; the browser
  session cookie (`conductor_session`, HttpOnly / Secure / SameSite=Lax).
- iOS app tokens (bearer, 30-day fixed expiry) and their revocation.
- Podium device authorization: device codes, user codes, browser approval,
  one-time polling that creates the device and its single service.
- Service listing per account (online status from live connections) and
  device removal with immediate connection teardown.
- Fixed-window rate limits per IP / email / code / account (design doc §6).
- SQLite storage with a monotonic `schema_version` and single-transaction
  migrations (design doc §9); unattended upgrades back the file up, verify
  the upgraded service, and restore the backup when the checks fail (see
  "Unattended upgrade behavior" below).

The outbound podium connection endpoint (`/connect/v1`) and the HTTP /
WebSocket proxying are task D of the same plan; the site pages below are
task E.

## Site pages (workspace task E)

The service serves its own website straight from the package
(`src/conductor_service/site/`, plain HTML / CSS / JS, no build step).
The visuals follow the finalized S4 boards in `designs/web/` with the
terminal-skin token values; page behavior lives in `site.js` and talks to
the account APIs.

| Path | Page |
|---|---|
| `/` | Product home (intro + sign-in / register entries) |
| `/login`, `/register` | Account pages; honor `?next=` to return to the original page |
| `/services` | Signed-in service list (session checked by the page; 401 jumps to `/login?next=`) |
| `/activate?code=...` | Podium device authorization confirmation |
| `/site/{asset}` | Page assets (css, js, fonts) |

Same-build musical support: the musical frontend build uses relative asset
URLs, so one build loads both under podium's `/web/` and under the proxied
`/p/{service_id}/web/` prefix (design doc §8). `/p/{id}/web` without the
trailing slash redirects to `/p/{id}/web/` so the relative asset URLs keep
resolving inside the service prefix.

## Unattended upgrade behavior (design doc §9)

At startup the service reads the `schema_version` recorded in the database's
`meta` table:

| Recorded version | What happens |
|---|---|
| none (fresh file) | The schema is created at the current version; nothing is backed up. |
| current version | The service starts as it is. |
| older version | The file is first copied to `conductor-service.db.pre-upgrade` in the same directory, then the pending migrations run inside one transaction. |
| newer version | The service refuses to start (exit code 1); a newer database must not be opened by an older program. |

A migration failure rolls the whole startup step back: the file keeps its
old version, no service starts, and the process exits with code 1.

After a real upgrade the service binds its port and runs automatic checks
before settling in: the recorded version, the stored digest shapes that the
account login and the device handshake paths read, the account / device /
service references, and the live request paths (site page, account APIs,
a proxied service path, and a `/connect/v1` handshake with an invalid token
being rejected). The checks use only GET requests and no credentials, so
they leave no rate-limit traces. When any check fails, the process stops,
the pre-upgrade backup is restored over the database, and the exit code is
1 — the previous program version can run against that file again, and
podium devices reconnect with their persisted tokens. On success the backup
file stays in place as the rollback point for a downgrade.

The service never rolls back its own program files; that belongs to the
installation tooling, which is outside this design. An upgrade never
regenerates device tokens or sessions, so no one signs in again and every
service keeps its id.

## Run locally

```bash
uv run conductor-service --help
uv run conductor-service --port 8420 --home /tmp/conductor-service-dev
```

Configuration comes from flags and environment variables (flags win):

| Flag | Environment variable | Default |
|---|---|---|
| `--host` | `CONDUCTOR_SERVICE_HOST` | `127.0.0.1` |
| `--port` | `CONDUCTOR_SERVICE_PORT` | `8420` |
| `--home` | `CONDUCTOR_SERVICE_HOME` | `~/.local/share/conductor-service` |
| `--public-url` | `CONDUCTOR_SERVICE_PUBLIC_URL` | `http://127.0.0.1:<port>` |

`public-url` must be the scheme/host(/port) origin only — no path, query or
fragment. Remote entry points are HTTPS-only (design doc §3): non-loopback
origins must use HTTPS, and the service refuses to start with a plain-HTTP
public URL for any other host. Plain HTTP is allowed for loopback hosts
(localhost / 127.x / ::1) where local development terminates TLS elsewhere.

## Test

```bash
uv run pytest conductor/tests
```

## API surface (task B scope)

The authoritative contract is the design document §4–§6. The endpoints
implemented here live under `/api/conductor/*`:

- `POST /register`, `POST /login`, `POST /logout`, `GET /me`
- `GET /services`
- `POST /app-tokens`, `DELETE /app-tokens/current`
- `POST /device-codes`, `GET /device-codes/{user_code}`,
  `POST /device-codes/approve`, `POST /device-codes/poll`
- `DELETE /devices/{device_id}`
