"""The `podium account` command group (design doc §6, §8).

The three commands drive the local podium management API over loopback HTTP
(the same endpoints stand uses), so they work everywhere stand does not:

    podium account login --site https://conductor.example
    podium account login --device-name "CI runner"
    podium account status                # show the account / connection state
    podium account logout                # remove the device from the conductor

All commands accept --host/--port (mirroring PODIUM_HOST / PODIUM_PORT; a
wildcard listen address is dialed through the loopback). ``login`` prints the
verification URL before optionally opening it and waits for approval.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import ipaddress
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
import webbrowser

# How long `login` waits for the browser approval before giving up (the
# device code itself expires after five minutes at the conductor).
LOGIN_WAIT_TIMEOUT_SECONDS = 330.0
LOGIN_POLL_INTERVAL_SECONDS = 2.0
DEFAULT_ACCOUNT_PORT = 4099


def build_account_parser(subparsers: argparse._SubParsersAction) -> None:
    """Register the `account` subcommand group on the top-level parser."""
    account = subparsers.add_parser(
        "account",
        help="Show or change the conductor account of the local podium (login / status / logout)",
    )
    account_sub = account.add_subparsers(dest="account_command", required=True, metavar="command")
    for name in ("login", "status", "logout"):
        sub = account_sub.add_parser(name, help=f"{name} the conductor account of the local podium")
        sub.add_argument(
            "--host",
            help="podium listen address (default: PODIUM_HOST, else the loopback; "
            "a wildcard address is dialed through 127.0.0.1)",
        )
        sub.add_argument(
            "--port",
            type=int,
            help=f"podium listen port (default: PODIUM_PORT, else {DEFAULT_ACCOUNT_PORT})",
        )
    login = account_sub.choices["login"]
    login.add_argument(
        "--device-name",
        help="Name shown on the conductor approval page (default: this machine's host name)",
    )
    login.add_argument(
        "--site",
        help="HTTPS Site origin (uses the saved address when omitted)",
    )
    login.add_argument(
        "--no-browser",
        action="store_true",
        help="Print the verification URL without trying to open a local browser",
    )


def build_remote_parser(subparsers: argparse._SubParsersAction) -> None:
    """Register ``podium remote enable|disable``."""
    remote = subparsers.add_parser(
        "remote",
        help="Enable or disable the Site connection of the local podium",
    )
    commands = remote.add_subparsers(dest="remote_command", required=True, metavar="command")
    for name in ("enable", "disable"):
        sub = commands.add_parser(name, help=f"{name} remote access")
        sub.add_argument("--host", help="podium listen address")
        sub.add_argument("--port", type=int, help="podium listen port")
    commands.choices["enable"].add_argument(
        "--device-name",
        help="Name registered at the Site (uses the login name when omitted)",
    )


def resolve_endpoint(args: argparse.Namespace) -> tuple[str, int]:
    """The loopback host:port of the local podium (flag > environment > default)."""
    host = getattr(args, "host", None) or os.environ.get("PODIUM_HOST") or "127.0.0.1"
    if host in ("0.0.0.0", "::", "*", ""):
        host = "127.0.0.1"
    unbracketed = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    if unbracketed.lower() == "localhost":
        unbracketed = "127.0.0.1"
    try:
        address = ipaddress.ip_address(unbracketed)
    except ValueError:
        address = None
    if address is None or not address.is_loopback:
        print(
            f"podium: --host must be a loopback address, not {host!r}",
            file=sys.stderr,
        )
        raise SystemExit(2)
    host = unbracketed
    port_arg = getattr(args, "port", None)
    if port_arg is not None:
        return host, port_arg
    env_port = os.environ.get("PODIUM_PORT")
    if env_port:
        try:
            return host, int(env_port)
        except ValueError:
            print(
                f"podium account: environment variable PODIUM_PORT is not a valid port: {env_port!r}",
                file=sys.stderr,
            )
            raise SystemExit(2) from None
    return host, DEFAULT_ACCOUNT_PORT


def _auth_headers() -> dict[str, str]:
    """Attach the local Basic/API credential when configured via the environment (§6)."""
    token = os.environ.get("PODIUM_API_TOKEN")
    if token:
        return {"Authorization": f"Bearer {token}"}
    user = os.environ.get("PODIUM_AUTH_USER")
    password = os.environ.get("PODIUM_AUTH_PASSWORD")
    if user and password:
        encoded = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
        return {"Authorization": f"Basic {encoded}"}
    return {}


def _request(
    method: str,
    path: str,
    args: argparse.Namespace,
    *,
    payload: dict | None = None,
) -> tuple[int, dict | None]:
    """One loopback management-API call; returns (status, body-or-None)."""
    host, port = resolve_endpoint(args)
    url_host = f"[{host}]" if ":" in host else host
    url = f"http://{url_host}:{port}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    for name, value in _auth_headers().items():
        request.add_header(name, value)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            raw = response.read()
            return response.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            body = json.loads(raw) if raw else None
        except ValueError:
            body = None
        return exc.code, body
    except urllib.error.URLError as exc:
        print(
            f"podium account: the local podium is not reachable at {host}:{port} ({exc.reason}); "
            "start it with 'podium serve' first",
            file=sys.stderr,
        )
        raise SystemExit(1) from None


def _error_message(body: dict | None, status: int) -> str:
    """The server's error message, or a fallback for malformed error bodies."""
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
    return f"the request failed with status {status}"


def run_account_login(args: argparse.Namespace) -> int:
    """`podium account login`: create the authorization, open the browser, wait."""
    device_name = args.device_name or socket.gethostname()
    status, body = _request(
        "POST",
        "/api/conductor/account/login",
        args,
        payload={"device_name": device_name, "site_url": getattr(args, "site", None)},
    )
    if status != 201 or not isinstance(body, dict):
        print(f"podium account: login failed: {_error_message(body, status)}", file=sys.stderr)
        return 1
    verification_url = body.get("verification_url", "")
    print("Open this link to sign in and approve this Podium:")
    print(f"  {verification_url}")
    if body.get("user_code"):
        print(f"Confirmation code: {body['user_code']}")
    if body.get("expires_at"):
        print(f"Expires at: {body['expires_at']}")
    if verification_url and not getattr(args, "no_browser", False):
        with contextlib.suppress(Exception):
            webbrowser.open(verification_url)
    print("Waiting for the approval ...")
    deadline = time.monotonic() + LOGIN_WAIT_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(LOGIN_POLL_INTERVAL_SECONDS)
        poll_status, poll_body = _request("GET", "/api/conductor/account", args)
        if poll_status != 200 or not isinstance(poll_body, dict):
            continue
        account_status = poll_body.get("account_status")
        if account_status == "signed_in":
            print(f"Signed in as {poll_body['account_email']}.")
            if poll_body.get("connection_status") == "connected":
                print("The remote connection to the conductor is live.")
            else:
                print(
                    "The remote connection is not active yet; "
                    "enable remote access to connect (stand settings or PUT /api/conductor/remote)."
                )
            return 0
        if account_status in ("signed_out", "expired"):
            print(
                "podium account: login did not complete; start a new login or sign out first",
                file=sys.stderr,
            )
            return 1
    print(
        "podium account: the approval did not arrive in time; the request may have expired, "
        "run the command again",
        file=sys.stderr,
    )
    return 1


def run_account_status(args: argparse.Namespace) -> int:
    """`podium account status`: print the account and connection state."""
    status, body = _request("GET", "/api/conductor/account", args)
    if status != 200 or not isinstance(body, dict):
        print(f"podium account: status failed: {_error_message(body, status)}", file=sys.stderr)
        return 1
    remote = "enabled" if body.get("remote_enabled") else "disabled"
    print(f"Remote access: {remote}")
    print(f"Conductor:     {body.get('conductor_url') or '(not set)'}")
    email = body.get("account_email")
    print(f"Account:       {email if email else '(not signed in)'}")
    print(f"Account state: {body.get('account_status')}")
    if body.get("service_id"):
        print(f"Service id:    {body['service_id']}")
    print(f"Connection:    {body.get('connection_status')}")
    return 0


def run_account_logout(args: argparse.Namespace) -> int:
    """`podium account logout`: remove this device from the conductor."""
    status, body = _request("DELETE", "/api/conductor/account", args)
    if status == 204:
        print("Signed out; this podium was removed from the conductor.")
        return 0
    print(f"podium account: logout failed: {_error_message(body, status)}", file=sys.stderr)
    return 1


def run_remote_update(args: argparse.Namespace) -> int:
    """``podium remote enable|disable``: update the local remote switch."""
    status, current = _request("GET", "/api/conductor/account", args)
    if status != 200 or not isinstance(current, dict):
        print(f"podium remote: status failed: {_error_message(current, status)}", file=sys.stderr)
        return 1
    enabled = args.remote_command == "enable"
    payload = {
        "remote_enabled": enabled,
        "conductor_url": current.get("conductor_url"),
    }
    device_name = getattr(args, "device_name", None)
    if device_name is not None:
        payload["device_name"] = device_name
    status, body = _request("PUT", "/api/conductor/remote", args, payload=payload)
    if status != 200 or not isinstance(body, dict):
        print(f"podium remote: update failed: {_error_message(body, status)}", file=sys.stderr)
        return 1
    state = "enabled" if enabled else "disabled"
    print(f"Remote access is {state}.")
    print(f"Connection: {body.get('connection_status')}")
    if body.get("service_id"):
        print(f"Service id: {body['service_id']}")
    return 0
