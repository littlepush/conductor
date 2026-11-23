"""The remote account state machine (design doc §6, §7.1).

`RemoteManager` owns the persisted settings and credentials, the device
authorization polling, the connector lifecycle and the status snapshot the
local management API serves. Everything here runs inside the podium server
process; the local mode (nothing enabled, nothing authorized) never starts a
task.

States (design doc §6 `connection_status`):
- `disabled` — remote_enabled is false (the authorization is kept when set);
- `login_required` — enabled but no authorization stored;
- `connected` — the tunnel handshake succeeded;
- `disconnected` — enabled and authorized but no live tunnel.

Usage examples:
    manager = RemoteManager(config, home=config.home)
    await manager.start()                       # no-op when disabled
    status = manager.status()                    # the GET /api/conductor/account body
    login = await manager.begin_login("My Mac") # POST /api/conductor/account/login
    await manager.stop()
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import aiohttp

from podium.config import Config
from podium.remote.connector import RemoteConnector
from podium.remote.credentials import CredentialStoreError, create_credential_store
from podium.remote.settings import RemoteSettings, normalize_conductor_url

_logger = logging.getLogger("podium.remote")

# One HTTP client serves the conductor control-plane calls (device-code
# create / poll / delete); the tunnel keeps its own session.
CONDUCTOR_TIMEOUT_SECONDS = 15.0
# Fallback validity window when expires_at cannot be parsed (the conductor
# issues five-minute device codes, §6).
DEFAULT_LOGIN_WINDOW_SECONDS = 300.0


class RemoteError(Exception):
    """A management operation failed; `status`/`code` carry the uniform error answer (§4)."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class LoginPending:
    """An in-flight device authorization (device code kept in memory only, §6)."""

    def __init__(
        self,
        *,
        device_code: str,
        user_code: str,
        verification_url: str,
        expires_at: str,
        interval_seconds: float,
    ) -> None:
        self.device_code = device_code
        self.user_code = user_code
        self.verification_url = verification_url
        self.expires_at = expires_at
        self.interval_seconds = interval_seconds
        self.task: asyncio.Task[None] | None = None


def parse_expires_at(timestamp: str) -> float | None:
    """Epoch seconds for the conductor's fixed UTC format (§5); None when malformed."""
    try:
        moment = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%S.%fZ")
    except (TypeError, ValueError):
        return None
    return moment.replace(tzinfo=UTC).timestamp()


class RemoteManager:
    """Settings, credentials, authorization polling and the tunnel lifecycle."""

    def __init__(
        self,
        config: Config,
        home: Any | None = None,
        *,
        credential_store: Any | None = None,
    ) -> None:
        self._config = config
        self._home = home if home is not None else config.home
        self._settings = RemoteSettings(self._home)
        self._credentials = (
            credential_store
            if credential_store is not None
            else create_credential_store(self._home)
        )
        self._http: aiohttp.ClientSession | None = None
        self._connector: RemoteConnector | None = None
        self._pending: LoginPending | None = None
        self._tunnel_live = False

    # ---- lifecycle -------------------------------------------------------

    async def start(self) -> None:
        """Load the persisted state and start the connector when enabled (§7.1 step 1)."""
        self._settings.load()
        if not self._settings.remote_enabled:
            return
        await self._start_connector_if_authorized()

    async def stop(self) -> None:
        """Cancel the login poller and the connector; the persisted state stays."""
        if self._pending is not None and self._pending.task is not None:
            self._pending.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._pending.task
        if self._connector is not None:
            await self._connector.stop()
            self._connector = None
        if self._http is not None:
            await self._http.close()
            self._http = None

    # ---- status ----------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """The GET /api/conductor/account body (§6)."""
        if not self._settings.remote_enabled:
            connection = "disabled"
        elif not self._settings.authorized:
            connection = "login_required"
        elif self._tunnel_live:
            connection = "connected"
        else:
            connection = "disconnected"
        return {
            "remote_enabled": self._settings.remote_enabled,
            "conductor_url": self._settings.conductor_url,
            "account_email": self._settings.account_email,
            "service_id": self._settings.service_id,
            "connection_status": connection,
        }

    def pending_login(self) -> dict[str, Any] | None:
        """The current authorization request, or None (stand opens the URL from here)."""
        if self._pending is None:
            return None
        return {
            "verification_url": self._pending.verification_url,
            "user_code": self._pending.user_code,
            "expires_at": self._pending.expires_at,
        }

    # ---- settings (PUT /api/conductor/remote) ----------------------------

    async def apply_remote_settings(
        self, remote_enabled: object, conductor_url: object
    ) -> dict[str, Any]:
        """Validate and persist the remote configuration, then rewire the tunnel (§6).

        Disabling keeps the authorization but disconnects; enabling with a
        stored authorization connects immediately. The conductor_url is
        required whenever the feature is switched on.
        """
        if not isinstance(remote_enabled, bool):
            raise RemoteError(400, "bad_request", "remote_enabled must be a boolean")
        url: str | None
        if conductor_url is None or (isinstance(conductor_url, str) and not conductor_url.strip()):
            url = None
        else:
            try:
                url = normalize_conductor_url(conductor_url)
            except ValueError as exc:
                raise RemoteError(400, "bad_request", str(exc)) from exc
        if remote_enabled and not url:
            raise RemoteError(
                400, "bad_request", "conductor_url is required when enabling remote access"
            )
        if url and self._settings.authorized and url != self._settings.conductor_url:
            # A different conductor invalidates the stored identity by design:
            # accounts live per conductor instance, the old device id would be
            # meaningless there. The authorization and token are cleared.
            await self._clear_authorization()
        self._settings.remote_enabled = remote_enabled
        self._settings.conductor_url = url
        self._settings.save()
        await self._rewire_connector()
        return self.status()

    # ---- login (POST /api/conductor/account/login) -----------------------

    async def begin_login(self, device_name: object) -> dict[str, Any]:
        """Create a device authorization at the conductor and start polling (§6)."""
        if self._settings.authorized:
            raise RemoteError(
                409, "conflict", "this podium already has a conductor account; sign out first"
            )
        if self._pending is not None:
            raise RemoteError(409, "conflict", "a device authorization is already in progress")
        if not self._settings.conductor_url:
            raise RemoteError(
                400, "bad_request", "set the conductor URL first (PUT /api/conductor/remote)"
            )
        if not isinstance(device_name, str) or not (1 <= len(device_name.strip()) <= 80):
            raise RemoteError(400, "bad_request", "device_name must be 1 to 80 characters")
        try:
            body = await self._conductor_request(
                "POST",
                "/api/conductor/device-codes",
                json={"device_name": device_name.strip()},
            )
        except aiohttp.ClientError as exc:
            raise RemoteError(
                503, "service_offline", "the conductor is unreachable; try again later"
            ) from exc
        pending = LoginPending(
            device_code=body["device_code"],
            user_code=body["user_code"],
            verification_url=body["verification_url"],
            expires_at=body["expires_at"],
            interval_seconds=float(body.get("interval_seconds", 3)),
        )
        pending.task = asyncio.create_task(self._poll_device_code(pending))
        self._pending = pending
        return {
            "verification_url": pending.verification_url,
            "user_code": pending.user_code,
            "expires_at": pending.expires_at,
        }

    async def _poll_device_code(self, pending: LoginPending) -> None:
        """Poll until approved or expired; the first approval payload is consumed (§6).

        The deadline is compared against the wall clock (`expires_at` is an
        absolute UTC timestamp), and every wait is bounded by it: the sleep
        never runs past the expiry, the expiry is re-checked after waking (so
        a code that expires during the sleep does not produce one more poll
        round), and the in-flight poll request itself is cut off at the
        deadline — a slow or silent conductor cannot keep the pending login
        alive past the expiry, which would block new login attempts with 409.
        """
        expires_epoch = parse_expires_at(pending.expires_at)
        if expires_epoch is None:
            # Malformed timestamp: fall back to the conductor's five-minute
            # window rather than polling unbounded.
            deadline_epoch = time.time() + DEFAULT_LOGIN_WINDOW_SECONDS
        else:
            deadline_epoch = expires_epoch
        try:
            while self._pending is pending:
                remaining = deadline_epoch - time.time()
                if remaining <= 0:
                    break  # expired: no further poll round
                await asyncio.sleep(min(pending.interval_seconds, remaining))
                remaining = deadline_epoch - time.time()
                if self._pending is not pending or remaining <= 0:
                    break  # superseded or expired while waiting
                try:
                    body = await self._conductor_request(
                        "POST",
                        "/api/conductor/device-codes/poll",
                        json={"device_code": pending.device_code},
                        timeout=min(CONDUCTOR_TIMEOUT_SECONDS, remaining),
                    )
                except RemoteError as exc:
                    if exc.status == 404:
                        break  # the code expired or was consumed elsewhere
                    _logger.warning("device-code poll failed: %s", exc.message)
                    continue
                except aiohttp.ClientError as exc:
                    _logger.warning("device-code poll unreachable: %s", exc)
                    continue
                if body.get("status") != "approved":
                    continue
                await self._adopt_approval(pending, body)
                return
        except asyncio.CancelledError:
            raise
        except CredentialStoreError as exc:
            # The approval was consumed but the token could not be stored; the
            # user has to start a new authorization (design doc §6 note).
            _logger.error("device authorization could not be stored: %s", exc)
        finally:
            if self._pending is pending:
                self._pending = None

    async def _adopt_approval(self, pending: LoginPending, body: dict[str, Any]) -> None:
        """Persist the approval payload and connect (design doc §6 poll response)."""
        device_token = body["device_token"]
        self._settings.device_id = body["device_id"]
        self._settings.service_id = body["service_id"]
        self._settings.account_email = body["account_email"]
        await self._credentials.set_token(device_token)
        self._settings.save()
        _logger.info(
            "podium authorized for %s (service %s)", body["account_email"], body["service_id"]
        )
        await self._start_connector_if_authorized()

    # ---- logout (DELETE /api/conductor/account) --------------------------

    async def sign_out(self) -> None:
        """Delete the device and service at the conductor, then forget them locally (§6).

        The conductor being unreachable keeps the authorization (503) so the
        user can retry; a 401/404 means the server already dropped the device
        and the local state is stale, so it is cleared as well.
        """
        if not self._settings.authorized:
            raise RemoteError(409, "conflict", "this podium has no conductor account to sign out")
        if self._pending is not None:
            # A pending authorization is memory-only; cancel it outright.
            if self._pending.task is not None:
                self._pending.task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._pending.task
            self._pending = None
        token = await self._credentials.get_token()
        if token is not None and self._settings.conductor_url:
            try:
                await self._conductor_request(
                    "DELETE",
                    f"/api/conductor/devices/{quote(self._settings.device_id or '', safe='')}",
                    bearer_token=token,
                )
            except aiohttp.ClientError as exc:
                # §6: an unreachable conductor keeps the local authorization.
                raise RemoteError(
                    503,
                    "service_offline",
                    "the conductor is unreachable; the local authorization is kept, try again later",
                ) from exc
            except RemoteError as exc:
                if exc.status not in (401, 404):
                    raise
                _logger.info("the conductor no longer knows this device; clearing local state")
        await self._clear_authorization()

    async def _clear_authorization(self) -> None:
        """Stop the tunnel and remove the stored identity plus the token."""
        if self._connector is not None:
            await self._connector.stop()
            self._connector = None
        self._tunnel_live = False
        self._settings.clear_authorization()
        self._settings.save()
        try:
            await self._credentials.clear()
        except CredentialStoreError as exc:
            _logger.warning("the stored device token could not be removed: %s", exc)

    # ---- connector wiring ------------------------------------------------

    async def _rewire_connector(self) -> None:
        """Start or stop the tunnel so it matches the current settings."""
        if self._settings.remote_enabled and self._settings.authorized:
            await self._start_connector_if_authorized()
        else:
            if self._connector is not None:
                await self._connector.stop()
                self._connector = None
            self._tunnel_live = False

    async def _start_connector_if_authorized(self) -> None:
        """Launch the connector when enabled, authorized, and the token is available."""
        if not self._settings.remote_enabled or not self._settings.authorized:
            return
        if not self._settings.conductor_url:
            _logger.warning("remote access is enabled without a conductor URL; staying offline")
            return
        token = await self._credentials.get_token()
        if not token:
            _logger.warning(
                "the device token is missing; sign in again to restore the remote connection"
            )
            return
        if self._connector is not None:
            await self._connector.stop()
        self._connector = RemoteConnector(
            conductor_url=self._settings.conductor_url,
            device_token=token,
            config=self._config,
            on_connected=self._on_tunnel_connected,
            on_disconnected=self._on_tunnel_disconnected,
            on_stale_credentials=self._on_tunnel_stale,
        )
        self._connector.start()

    def _on_tunnel_connected(self, _service_id: str | None) -> None:
        """The ready handshake succeeded; the tunnel carries requests now."""
        self._tunnel_live = True

    def _on_tunnel_disconnected(self) -> None:
        """The tunnel dropped; the local service is unaffected (§7.1)."""
        self._tunnel_live = False

    async def _on_tunnel_stale(self) -> None:
        """The conductor rejected the token: the authorization no longer exists (§6)."""
        _logger.info("the conductor rejected this device; clearing the stored authorization")
        await self._clear_authorization()

    # ---- conductor control-plane client ----------------------------------

    async def _conductor_request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        bearer_token: str | None = None,
        timeout: float = CONDUCTOR_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        """One control-plane call; non-2xx answers raise RemoteError (§4 error shape).

        Transport problems raise `aiohttp.ClientError` so the poller can tell
        "unreachable" (keep polling) from "rejected" (stop); a request that
        outlives `timeout` seconds raises the 503 RemoteError as well, so a
        caller bounding the timeout by a deadline (the login poller) never
        waits past it.
        """
        url = self._settings.conductor_url
        if not url:
            raise RemoteError(400, "bad_request", "the conductor URL is not configured")
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession()
        headers = {"Accept": "application/json"}
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        try:
            async with self._http.request(
                method,
                f"{url.rstrip('/')}{path}",
                json=json,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as response:
                if response.status == 204:
                    return {}
                try:
                    body = await response.json()
                except (ValueError, aiohttp.ContentTypeError):
                    body = {}
                if response.status >= 400:
                    error = body.get("error", {}) if isinstance(body, dict) else {}
                    raise RemoteError(
                        response.status,
                        error.get("code", "unknown_error"),
                        error.get("message", f"the conductor answered {response.status}"),
                    )
                return body if isinstance(body, dict) else {}
        except TimeoutError as exc:
            raise RemoteError(
                503, "service_offline", "the conductor did not answer in time"
            ) from exc
