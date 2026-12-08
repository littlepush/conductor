"""podium command-line entry (design doc §5.2 cli.py).

Usage examples:
    podium serve                        # default 0.0.0.0:4099
    podium serve --host 127.0.0.1 --port 8080 --home ~/.conductor/podium-dev
    PODIUM_PORT=8080 podium serve       # environment variables mirror the flags (flags win)
    podium serve --auth-user alice --auth-password *** --api-token tok123
    podium serve --webroot ./web-dist                 # serve the Web UI static assets
    podium serve --cors-origin http://localhost:5173  # allow a standalone dev frontend to call the API
    podium account login               # start the conductor device authorization
    podium account status              # show the account / remote connection state
    podium account logout              # remove this podium from the conductor
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from podium import __version__, provider_auth_cli
from podium.config import (
    DEFAULT_BATON_EXEC,
    DEFAULT_HOST,
    DEFAULT_MAX_BATON_PROCESSES,
    DEFAULT_PORT,
    load_config,
)
from podium.remote import cli as remote_cli
from podium.runtime_contract import managed_runtime_capability
from podium.server import serve


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser (each serve flag mirrors one environment variable)."""
    parser = argparse.ArgumentParser(
        prog="podium",
        description=(
            "podium — the local server of conductor: SQLite storage, HTTP + WebSocket, "
            'starts Baton subprocesses. Run "podium serve -h" for server options.'
        ),
    )
    parser.add_argument("--version", action="version", version=f"podium {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="command")

    subparsers.add_parser(
        "managed-runtime-capability",
        help=argparse.SUPPRESS,
    )
    provider_auth_parser = subparsers.add_parser(
        "managed-provider-auth",
        help=argparse.SUPPRESS,
    )
    provider_auth_parser.add_argument("auth_command", choices=("check", "prepare", "exec"))
    provider_auth_parser.add_argument("provider", nargs="?")
    provider_auth_parser.add_argument("provider_args", nargs=argparse.REMAINDER)

    serve_parser = subparsers.add_parser("serve", help="Start the podium server (HTTP + WebSocket)")
    serve_parser.add_argument(
        "--host",
        help=f"Listen address (default {DEFAULT_HOST}; environment variable PODIUM_HOST)",
    )
    serve_parser.add_argument(
        "--port",
        type=int,
        help=f"Listen port (default {DEFAULT_PORT}; environment variable PODIUM_PORT)",
    )
    serve_parser.add_argument(
        "--home",
        help="Data root directory (default $HOME/.conductor/podium; environment variable PODIUM_HOME)",
    )
    serve_parser.add_argument(
        "--auth-user",
        help="Basic auth username (environment variable PODIUM_AUTH_USER)",
    )
    serve_parser.add_argument(
        "--auth-password",
        help="Basic auth password (environment variable PODIUM_AUTH_PASSWORD)",
    )
    serve_parser.add_argument(
        "--api-token",
        help="API token for Bearer auth (environment variable PODIUM_API_TOKEN)",
    )
    serve_parser.add_argument(
        "--baton-exec",
        help="Path to the baton executable. Default lookup order: the baton next to the "
        f"podium executable, then PATH lookup of {DEFAULT_BATON_EXEC!r}. "
        "(environment variable PODIUM_BATON_EXEC)",
    )
    serve_parser.add_argument(
        "--max-baton-processes",
        type=int,
        help="Instance-wide Baton process limit "
        f"(default {DEFAULT_MAX_BATON_PROCESSES}; environment variable "
        "PODIUM_MAX_BATON_PROCESSES)",
    )
    serve_parser.add_argument(
        "--webroot",
        help="Directory of the Web UI static assets (default: derive $PODIUM_HOME/share/web, "
        "then scan sys.path for an installed musical package; the Web UI stays unavailable "
        "until a valid directory is created or set at runtime; "
        "environment variable PODIUM_WEBROOT)",
    )
    serve_parser.add_argument(
        "--cors-origin",
        help="Allowed CORS origin for development (e.g. http://localhost:5173; off by default; "
        "applies to /api/* only; environment variable PODIUM_CORS_ORIGIN)",
    )
    remote_cli.build_account_parser(subparsers)
    remote_cli.build_remote_parser(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Command-line entry: parse flags, merge config, run serve. Returns the process exit code."""
    args = build_parser().parse_args(argv)
    if args.command == "managed-runtime-capability":
        print(json.dumps(managed_runtime_capability(), separators=(",", ":"), sort_keys=True))
        return 0
    if args.command == "managed-provider-auth":
        provider_args = args.provider_args
        if provider_args[:1] == ["--"]:
            provider_args = provider_args[1:]
        return provider_auth_cli.run(args.auth_command, args.provider, provider_args)
    if args.command == "account":
        handlers = {
            "login": remote_cli.run_account_login,
            "status": remote_cli.run_account_status,
            "logout": remote_cli.run_account_logout,
        }
        handler = handlers.get(args.account_command)
        if handler is None:  # pragma: no cover — argparse required=True already rejects this
            build_parser().error(f"unknown account command: {args.account_command}")
        return handler(args)
    if args.command == "remote":
        return remote_cli.run_remote_update(args)
    if args.command != "serve":  # pragma: no cover — argparse required=True already rejects this
        build_parser().error(f"unknown command: {args.command}")
    try:
        config = load_config(
            cli_host=args.host,
            cli_port=args.port,
            cli_home=args.home,
            cli_auth_user=args.auth_user,
            cli_auth_password=args.auth_password,
            cli_api_token=args.api_token,
            cli_baton_exec=args.baton_exec,
            cli_max_baton_processes=args.max_baton_processes,
            cli_webroot=args.webroot,
            cli_cors_origin=args.cors_origin,
        )
    except ValueError as exc:
        print(f"podium: configuration error: {exc}", file=sys.stderr)
        return 2
    try:
        asyncio.run(serve(config))
    except KeyboardInterrupt:
        pass
    except OSError as exc:  # common cases: port already in use / address not bindable
        print(f"podium: failed to start: {exc}", file=sys.stderr)
        return 1
    return 0
