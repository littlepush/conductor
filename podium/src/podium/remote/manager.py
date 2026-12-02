"""Podium account login, remote registration, and tunnel lifecycle."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import time
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import aiohttp

from podium.config import Config, validate_complete_configuration
from podium.remote.connector import RemoteConnector
from podium.remote.credentials import (
    CredentialRecord,
    CredentialStoreError,
    create_credential_store,
)
from podium.remote.settings import RemoteSettings, normalize_conductor_url

_logger = logging.getLogger("podium.remote")

CONDUCTOR_TIMEOUT_SECONDS = 15.0
DEFAULT_LOGIN_WINDOW_SECONDS = 300.0


class RemoteError(Exception):
    """A local management operation failed with an HTTP error response."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class LoginPending:
    """One device-code request whose secret code remains in memory only."""

    def __init__(
        self,
        *,
        origin: str,
        device_name: str,
        device_code: str,
        user_code: str,
        verification_url: str,
        expires_at: str,
        interval_seconds: float,
    ) -> None:
        self.origin = origin
        self.device_name = device_name
        self.device_code = device_code
        self.user_code = user_code
        self.verification_url = verification_url
        self.expires_at = expires_at
        self.interval_seconds = interval_seconds
        self.task: asyncio.Task[None] | None = None


def parse_expires_at(timestamp: str) -> float | None:
    """Convert the Site UTC timestamp to epoch seconds."""
    try:
        moment = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%S.%fZ")
    except (TypeError, ValueError):
        return None
    return moment.replace(tzinfo=UTC).timestamp()


def _valid_device_name(value: object) -> str:
    """Return a normalized device name or raise a management error."""
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80:
        raise RemoteError(400, "bad_request", "device_name must be 1 to 80 characters")
    return value.strip()


class RemoteManager:
    """Own persisted account state, Site requests, and the remote connector."""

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
        self._credentials = credential_store or create_credential_store(self._home)
        self._record: CredentialRecord | None = None
        self._http: aiohttp.ClientSession | None = None
        self._connector: RemoteConnector | None = None
        self._pending: LoginPending | None = None
        self._tunnel_live = False
        self._operation_lock = asyncio.Lock()

    async def start(self) -> None:
        """Load durable state and run the saved remote configuration."""
        self._settings.load()
        try:
            self._record = await self._credentials.get()
        except CredentialStoreError as exc:
            _logger.error("remote credentials could not be loaded: %s", exc)
            return
        if self._record is not None:
            self._apply_record_metadata(self._record)
            try:
                self._settings.save_state()
            except OSError as exc:
                _logger.warning("remote account metadata could not be repaired: %s", exc)
        await self._activate_saved_remote_access()

    async def stop(self) -> None:
        """Stop background work without changing persisted state."""
        if self._pending is not None and self._pending.task is not None:
            self._pending.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._pending.task
        await self._stop_connector()
        if self._http is not None:
            await self._http.close()
            self._http = None

    def _pat_valid(self, record: CredentialRecord | None = None) -> bool:
        current = record if record is not None else self._record
        if current is None or not current.pat:
            return False
        expires = parse_expires_at(current.pat_expires_at)
        return expires is not None and expires > time.time()

    def _registered(self, record: CredentialRecord | None = None) -> bool:
        current = record if record is not None else self._record
        return bool(current and current.reverse_token and current.device_id and current.service_id)

    def status(self) -> dict[str, Any]:
        """Return the account and connection status exposed by the local API."""
        if self._pending is not None:
            account_status = "signing_in"
        elif self._record is None:
            account_status = "signed_out"
        elif self._pat_valid():
            account_status = "signed_in"
        else:
            account_status = "expired"

        if not self._settings.remote_enabled:
            connection_status = "disabled"
        elif self._tunnel_live:
            connection_status = "connected"
        elif not self._registered():
            connection_status = "login_required"
        else:
            connection_status = "disconnected"

        return {
            "remote_enabled": self._settings.remote_enabled,
            "conductor_url": (
                self._record.origin if self._record is not None else self._settings.conductor_url
            ),
            "account_email": self._record.account_email if self._record is not None else None,
            "service_id": self._record.service_id if self._record is not None else None,
            "account_status": account_status,
            "connection_status": connection_status,
        }

    def pending_login(self) -> dict[str, Any] | None:
        """Return the non-secret fields of the active login request."""
        if self._pending is None:
            return None
        return {
            "verification_url": self._pending.verification_url,
            "user_code": self._pending.user_code,
            "expires_at": self._pending.expires_at,
        }

    async def begin_login(self, device_name: object, site_url: object = None) -> dict[str, Any]:
        """Create a Site device code and start polling for a PAT."""
        normalized_name = _valid_device_name(device_name)
        async with self._operation_lock:
            if self._pending is not None:
                raise RemoteError(409, "conflict", "an account login is already in progress")
            if self._pat_valid():
                raise RemoteError(409, "conflict", "this podium is already signed in")

            origin = self._resolve_origin(site_url)
            if self._record is not None and origin != self._record.origin:
                raise RemoteError(
                    409,
                    "conflict",
                    "sign out before changing the Site address",
                )
            try:
                body = await self._conductor_request(
                    "POST",
                    "/api/conductor/device-codes",
                    origin=origin,
                    json={"device_name": normalized_name},
                )
            except aiohttp.ClientError as exc:
                raise RemoteError(
                    503, "service_offline", "the Site is unreachable; try again later"
                ) from exc
            required = ("device_code", "user_code", "verification_url", "expires_at")
            if any(not isinstance(body.get(name), str) or not body[name] for name in required):
                raise RemoteError(
                    502, "invalid_response", "the Site returned an invalid login response"
                )
            interval = body.get("interval_seconds", 3)
            if not isinstance(interval, (int, float)) or interval <= 0:
                interval = 3
            pending = LoginPending(
                origin=origin,
                device_name=normalized_name,
                device_code=body["device_code"],
                user_code=body["user_code"],
                verification_url=body["verification_url"],
                expires_at=body["expires_at"],
                interval_seconds=float(interval),
            )
            self._pending = pending
            pending.task = asyncio.create_task(self._poll_device_code(pending))
            return self.pending_login() or {}

    async def _poll_device_code(self, pending: LoginPending) -> None:
        """Poll until the Site returns a PAT or the five-minute request expires."""
        expires_epoch = parse_expires_at(pending.expires_at)
        deadline_epoch = (
            expires_epoch
            if expires_epoch is not None
            else time.time() + DEFAULT_LOGIN_WINDOW_SECONDS
        )
        try:
            while self._pending is pending:
                remaining = deadline_epoch - time.time()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(pending.interval_seconds, remaining))
                remaining = deadline_epoch - time.time()
                if self._pending is not pending or remaining <= 0:
                    break
                try:
                    body = await self._conductor_request(
                        "POST",
                        "/api/conductor/device-codes/poll",
                        origin=pending.origin,
                        json={"device_code": pending.device_code},
                        timeout=min(CONDUCTOR_TIMEOUT_SECONDS, remaining),
                    )
                except RemoteError as exc:
                    if exc.status == 404:
                        break
                    _logger.warning("device-code poll failed: %s", exc.message)
                    continue
                except aiohttp.ClientError as exc:
                    _logger.warning("device-code poll could not reach the Site: %s", exc)
                    continue
                if body.get("status") != "approved":
                    continue
                await self._adopt_approval(pending, body)
                return
        except asyncio.CancelledError:
            raise
        except CredentialStoreError as exc:
            _logger.error("account credentials could not be stored: %s", exc)
        except RemoteError as exc:
            _logger.error("account login could not be completed: %s", exc.message)
        finally:
            if self._pending is pending:
                self._pending = None

    async def _adopt_approval(self, pending: LoginPending, body: dict[str, Any]) -> None:
        """Persist the PAT before reporting the account as signed in."""
        token = body.get("token")
        expires_at = body.get("expires_at")
        user = body.get("user")
        if (
            not isinstance(token, str)
            or not token
            or not isinstance(expires_at, str)
            or not expires_at
            or not isinstance(user, dict)
            or not isinstance(user.get("id"), str)
            or not user["id"]
            or not isinstance(user.get("email"), str)
            or not user["email"]
        ):
            raise RemoteError(
                502, "invalid_response", "the Site returned an invalid account response"
            )

        async with self._operation_lock:
            old = self._record
            if old is not None and (old.origin != pending.origin or old.account_id != user["id"]):
                await self._best_effort_revoke_pat(pending.origin, token)
                raise RemoteError(
                    409,
                    "account_mismatch",
                    "sign out before signing in with a different account",
                )
            device_name = (
                old.device_name if old is not None and old.device_id else pending.device_name
            )
            record = CredentialRecord(
                origin=pending.origin,
                account_id=user["id"],
                account_email=user["email"],
                pat_expires_at=expires_at,
                device_name=device_name,
                pat=token,
                reverse_token=old.reverse_token if old is not None else None,
                registration_key=old.registration_key if old is not None else None,
                device_id=old.device_id if old is not None else None,
                service_id=old.service_id if old is not None else None,
            )
            try:
                await self._credentials.set(record)
            except CredentialStoreError:
                await self._best_effort_revoke_pat(pending.origin, token)
                raise
            self._record = record
            self._apply_record_metadata(record)
            try:
                self._settings.save_state()
            except OSError as exc:
                _logger.warning("account metadata will be repaired at the next start: %s", exc)
            _logger.info("podium signed in to the Site as %s", record.account_email)

        # A configuration request queued while the credential write held the
        # operation lock must run before login evaluates whether to connect.
        async with self._operation_lock:
            await self._activate_saved_remote_access()

    async def apply_remote_settings(
        self,
        remote_enabled: object,
        conductor_url: object,
        device_name: object = None,
        *,
        complete_configuration: object = None,
    ) -> dict[str, Any]:
        """Persist the remote configuration, then apply it to the running service."""
        if not isinstance(remote_enabled, bool):
            raise RemoteError(400, "bad_request", "remote_enabled must be a boolean")
        if complete_configuration is not None:
            try:
                complete_configuration = validate_complete_configuration(complete_configuration)
            except ValueError as exc:
                raise RemoteError(400, "bad_request", str(exc)) from exc
        normalized_name = None if device_name is None else _valid_device_name(device_name)
        async with self._operation_lock:
            no_saved_origin = self._record is None and not self._settings.conductor_url
            empty_candidate = conductor_url is None or (
                isinstance(conductor_url, str) and not conductor_url.strip()
            )
            origin = (
                None
                if not remote_enabled and no_saved_origin and empty_candidate
                else self._resolve_origin(conductor_url)
            )
            if complete_configuration is not None:
                saved_enabled = complete_configuration.get("remote_enabled")
                saved_url = complete_configuration.get("conductor_url")
                try:
                    saved_origin = (
                        None
                        if not saved_enabled and saved_url is None
                        else normalize_conductor_url(saved_url)
                    )
                except ValueError as exc:
                    raise RemoteError(400, "bad_request", str(exc)) from exc
                if saved_enabled is not remote_enabled or saved_origin != origin:
                    raise RemoteError(
                        400,
                        "bad_request",
                        "configuration remote values must match the requested values",
                    )
            if self._pending is not None and origin is not None and origin != self._pending.origin:
                raise RemoteError(
                    409, "conflict", "account login is using a different Site address"
                )
            if self._record is not None and origin is not None and origin != self._record.origin:
                raise RemoteError(409, "conflict", "sign out before changing the Site address")

            previous = (
                self._settings.remote_enabled,
                self._settings.conductor_url,
                self._settings.device_name,
            )
            self._settings.remote_enabled = remote_enabled
            self._settings.conductor_url = origin
            if normalized_name is not None:
                self._settings.device_name = normalized_name
            try:
                if complete_configuration is not None:
                    self._settings.save_complete_configuration(complete_configuration)
                else:
                    self._settings.save_configuration()
            except OSError as exc:
                (
                    self._settings.remote_enabled,
                    self._settings.conductor_url,
                    self._settings.device_name,
                ) = previous
                raise RemoteError(
                    500, "storage_error", "remote settings could not be saved"
                ) from exc

            if not remote_enabled:
                await self._stop_connector()
                return self.status()

            await self._activate_saved_remote_access(
                device_name=normalized_name,
                allow_reauthorization=True,
            )
            return self.status()

    async def _activate_saved_remote_access(
        self,
        *,
        device_name: str | None = None,
        allow_reauthorization: bool = False,
    ) -> None:
        """Register when possible and connect without changing saved configuration."""
        if not self._settings.remote_enabled:
            await self._stop_connector()
            return
        try:
            if not self._registered():
                if self._settings.reauthorization_required and not allow_reauthorization:
                    return
                if self._record is None or not self._pat_valid():
                    return
                await self._register_reverse_token(device_name or self._record.device_name)
            await self._start_connector_if_registered()
        except (RemoteError, aiohttp.ClientError, CredentialStoreError) as exc:
            message = exc.message if isinstance(exc, RemoteError) else str(exc)
            _logger.warning("saved remote access could not be started: %s", message)

    async def _register_reverse_token(self, device_name: str) -> None:
        """Use the PAT and durable registration key to request a reverse token."""
        record = self._record
        if record is None or not self._pat_valid(record) or not record.pat:
            raise RemoteError(409, "login_required", "sign in again before registering this podium")
        if not record.registration_key:
            record = replace(record, registration_key=secrets.token_urlsafe(32))
            try:
                await self._credentials.set(record)
            except CredentialStoreError as exc:
                raise RemoteError(
                    500, "storage_error", "the registration key could not be saved"
                ) from exc
            self._record = record
        try:
            body = await self._conductor_request(
                "POST",
                "/api/conductor/reverse-tokens",
                origin=record.origin,
                json={"device_name": device_name, "registration_key": record.registration_key},
                bearer_token=record.pat,
            )
        except aiohttp.ClientError as exc:
            raise RemoteError(
                503, "service_offline", "the Site is unreachable; remote access was not enabled"
            ) from exc
        except RemoteError as exc:
            if exc.status == 401:
                expired = replace(record, pat=None)
                try:
                    await self._credentials.set(expired)
                except CredentialStoreError as store_exc:
                    raise RemoteError(
                        500, "storage_error", "the rejected account credential could not be cleared"
                    ) from store_exc
                self._record = expired
            raise
        required = ("device_id", "service_id", "reverse_token")
        if any(not isinstance(body.get(name), str) or not body[name] for name in required):
            raise RemoteError(
                502, "invalid_response", "the Site returned an invalid registration response"
            )
        registered = replace(
            record,
            device_name=device_name,
            device_id=body["device_id"],
            service_id=body["service_id"],
            reverse_token=body["reverse_token"],
        )
        try:
            await self._credentials.set(registered)
        except CredentialStoreError as exc:
            raise RemoteError(
                500, "storage_error", "the reverse credential could not be saved"
            ) from exc
        self._record = registered
        self._apply_record_metadata(registered)
        self._settings.reauthorization_required = False
        try:
            self._settings.save_state()
        except OSError as exc:
            raise RemoteError(
                500,
                "storage_error",
                "the registration was saved, but remote settings could not be saved",
            ) from exc

    async def sign_out(self) -> None:
        """Revoke this installation's device and PAT before clearing local state."""
        async with self._operation_lock:
            if self._pending is not None:
                if self._pending.task is not None:
                    self._pending.task.cancel()
                self._pending = None
            if self._record is None:
                raise RemoteError(409, "conflict", "this podium is not signed in")
            await self._stop_connector()

            record = self._record
            if (record.device_id or record.registration_key) and not record.reverse_token:
                if self._pat_valid(record):
                    await self._register_reverse_token(record.device_name)
                    record = self._record or record
                else:
                    _logger.warning(
                        "no valid device credential remains; clearing local state after "
                        "the podium registration is removed from the Site"
                    )
                    await self._clear_local_account()
                    return

            if record.device_id and record.reverse_token:
                try:
                    await self._conductor_request(
                        "DELETE",
                        f"/api/conductor/devices/{quote(record.device_id, safe='')}",
                        origin=record.origin,
                        bearer_token=record.reverse_token,
                    )
                except aiohttp.ClientError as exc:
                    raise RemoteError(
                        503,
                        "service_offline",
                        "the Site is unreachable; sign-out is still pending",
                    ) from exc
                except RemoteError as exc:
                    if exc.status not in (401, 404):
                        raise
                record = replace(
                    record,
                    reverse_token=None,
                    registration_key=None,
                    device_id=None,
                    service_id=None,
                )
                try:
                    await self._credentials.set(record)
                except CredentialStoreError as exc:
                    raise RemoteError(
                        500, "storage_error", "pending sign-out state could not be saved"
                    ) from exc
                self._record = record

            if record.pat:
                try:
                    await self._conductor_request(
                        "DELETE",
                        "/api/conductor/app-tokens/current",
                        origin=record.origin,
                        bearer_token=record.pat,
                    )
                except aiohttp.ClientError as exc:
                    raise RemoteError(
                        503,
                        "service_offline",
                        "the Site is unreachable; sign-out is still pending",
                    ) from exc
                except RemoteError as exc:
                    if exc.status != 401:
                        raise

            await self._clear_local_account()

    async def _clear_local_account(self) -> None:
        """Disable remote access and remove the signed-out account state."""
        self._settings.clear_account()
        try:
            self._settings.save_configuration()
        except OSError as exc:
            raise RemoteError(500, "storage_error", "remote settings could not be saved") from exc
        self._save_state()
        try:
            await self._credentials.clear()
        except CredentialStoreError as exc:
            raise RemoteError(
                500, "storage_error", "local account credentials could not be removed"
            ) from exc
        self._record = None

    async def _rewire_connector(self) -> None:
        if self._settings.remote_enabled and self._registered():
            await self._start_connector_if_registered()
        else:
            await self._stop_connector()

    async def _start_connector_if_registered(self) -> None:
        """Start the tunnel only with a complete reverse-token registration."""
        record = self._record
        if not self._settings.remote_enabled or not self._registered(record):
            return
        if self._connector is not None:
            await self._connector.stop()
        self._connector = RemoteConnector(
            conductor_url=record.origin,
            reverse_token=record.reverse_token or "",
            expected_service_id=record.service_id or "",
            config=self._config,
            on_connected=self._on_tunnel_connected,
            on_disconnected=self._on_tunnel_disconnected,
            on_stale_credentials=self._on_tunnel_stale,
        )
        self._connector.start()

    async def _stop_connector(self) -> None:
        if self._connector is not None:
            await self._connector.stop()
            self._connector = None
        self._tunnel_live = False

    def _on_tunnel_connected(self, _service_id: str | None) -> None:
        self._tunnel_live = True

    def _on_tunnel_disconnected(self) -> None:
        self._tunnel_live = False

    async def _on_tunnel_stale(self) -> None:
        """Clear only the rejected reverse token and require explicit re-enabling."""
        self._tunnel_live = False
        self._connector = None
        async with self._operation_lock:
            if self._record is None:
                return
            stale = replace(self._record, reverse_token=None)
            try:
                await self._credentials.set(stale)
            except CredentialStoreError as exc:
                _logger.error("rejected reverse credentials could not be cleared: %s", exc)
                return
            self._record = stale
            self._settings.reauthorization_required = True
            try:
                self._settings.save_state()
            except OSError as exc:
                _logger.error("remote reauthorization state could not be saved: %s", exc)
            _logger.info("the Site rejected the reverse token; remote access needs authorization")

    def _resolve_origin(self, candidate: object) -> str:
        if candidate is None or (isinstance(candidate, str) and not candidate.strip()):
            saved = (
                self._record.origin if self._record is not None else self._settings.conductor_url
            )
            if not saved:
                raise RemoteError(
                    400,
                    "bad_request",
                    "a Site address is required; pass --site or configure it first",
                )
            return saved
        try:
            return normalize_conductor_url(candidate)
        except ValueError as exc:
            raise RemoteError(400, "bad_request", str(exc)) from exc

    def _apply_record_metadata(self, record: CredentialRecord) -> None:
        self._settings.apply_credential_metadata(
            account_id=record.account_id,
            account_email=record.account_email,
            pat_expires_at=record.pat_expires_at,
            device_name=record.device_name,
            device_id=record.device_id,
            service_id=record.service_id,
        )

    def _save_state(self) -> None:
        try:
            self._settings.save_state()
        except OSError as exc:
            raise RemoteError(500, "storage_error", "account state could not be saved") from exc

    async def _best_effort_revoke_pat(self, origin: str, token: str) -> None:
        with contextlib.suppress(RemoteError, aiohttp.ClientError):
            await self._conductor_request(
                "DELETE",
                "/api/conductor/app-tokens/current",
                origin=origin,
                bearer_token=token,
            )

    async def _conductor_request(
        self,
        method: str,
        path: str,
        *,
        origin: str,
        json: dict[str, Any] | None = None,
        bearer_token: str | None = None,
        timeout: float = CONDUCTOR_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        """Send one Site request without forwarding credentials to redirects."""
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession()
        headers = {"Accept": "application/json"}
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        try:
            async with self._http.request(
                method,
                f"{origin.rstrip('/')}{path}",
                json=json,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=timeout),
                allow_redirects=False,
            ) as response:
                if 300 <= response.status < 400:
                    raise RemoteError(
                        502, "unexpected_redirect", "the Site redirected an account API request"
                    )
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
                        error.get("message", f"the Site answered {response.status}"),
                    )
                return body if isinstance(body, dict) else {}
        except TimeoutError as exc:
            raise aiohttp.ServerTimeoutError("the Site request timed out") from exc
