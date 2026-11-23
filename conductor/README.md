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
  migrations (design doc §9).

The outbound podium connection endpoint (`/connect/v1`) and the HTTP /
WebSocket proxying are later tasks of the same plan and are not part of this
package yet.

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
