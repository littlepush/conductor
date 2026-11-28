#!/usr/bin/env python3
"""Serve deterministic JSON responses for Campus product screenshots."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import socket
import struct
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

SUCCESS_EXIT_CODE = 0
INPUT_ERROR_EXIT_CODE = 2


class InputError(ValueError):
    """Report an invalid state file or command argument."""


@dataclass(frozen=True)
class ResponseDefinition:
    """Describe one HTTP response loaded from the state file."""

    status: int
    body: Any


class CampusState:
    """Hold validated responses indexed by an HTTP method and path."""

    def __init__(
        self,
        responses: Mapping[tuple[str, str], ResponseDefinition],
        websocket_enabled: bool = False,
    ) -> None:
        self.responses = dict(responses)
        self.websocket_enabled = websocket_enabled

    @classmethod
    def load(cls, path: Path) -> CampusState:
        """Load and validate a JSON state file."""
        if not path.is_file():
            raise InputError(f"state file does not exist: {path}")
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise InputError(f"state file is not valid UTF-8 JSON: {path}") from error
        if not isinstance(value, dict) or not isinstance(value.get("responses"), list):
            raise InputError("state file must contain a responses array")

        websocket_enabled = value.get("websocket", False)
        if not isinstance(websocket_enabled, bool):
            raise InputError("websocket must be true or false")

        responses: dict[tuple[str, str], ResponseDefinition] = {}
        for index, item in enumerate(value["responses"]):
            if not isinstance(item, dict):
                raise InputError(f"response {index} must be an object")
            method = item.get("method", "GET")
            route = item.get("path")
            status = item.get("status", HTTPStatus.OK)
            if not isinstance(method, str) or not method.isalpha():
                raise InputError(f"response {index} has an invalid method")
            if not isinstance(route, str) or not route.startswith("/") or "?" in route:
                raise InputError(f"response {index} has an invalid path")
            if not isinstance(status, int) or not 100 <= status <= 599:
                raise InputError(f"response {index} has an invalid status")
            key = (method.upper(), route)
            if key in responses:
                raise InputError(f"duplicate response: {key[0]} {key[1]}")
            responses[key] = ResponseDefinition(status=status, body=item.get("body"))
        return cls(responses, websocket_enabled=websocket_enabled)

    def response(self, method: str, path: str) -> ResponseDefinition | None:
        """Return the configured response for one request."""
        return self.responses.get((method.upper(), path))


class CampusStateHTTPServer(ThreadingHTTPServer):
    """Expose one immutable Campus state over HTTP."""

    state: CampusState
    daemon_threads = True


class CampusStateRequestHandler(BaseHTTPRequestHandler):
    """Return configured JSON while ignoring query order and values."""

    server: CampusStateHTTPServer
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        """Serve a configured GET response."""
        if (
            urlsplit(self.path).path == "/ws/client"
            and self.server.state.websocket_enabled
            and self.headers.get("Upgrade", "").lower() == "websocket"
        ):
            self._serve_websocket()
            return
        self._respond()

    def do_POST(self) -> None:
        """Serve a configured POST response."""
        self._discard_request_body()
        self._respond()

    def do_PUT(self) -> None:
        """Serve a configured PUT response."""
        self._discard_request_body()
        self._respond()

    def do_PATCH(self) -> None:
        """Serve a configured PATCH response."""
        self._discard_request_body()
        self._respond()

    def do_DELETE(self) -> None:
        """Serve a configured DELETE response."""
        self._respond()

    def log_message(self, format: str, *args: object) -> None:
        """Keep screenshot commands quiet unless a request fails."""
        if getattr(self, "_last_status", HTTPStatus.OK) >= HTTPStatus.BAD_REQUEST:
            super().log_message(format, *args)

    def _discard_request_body(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        if length > 0:
            self.rfile.read(length)

    def _respond(self) -> None:
        path = urlsplit(self.path).path
        response = self.server.state.response(self.command, path)
        if response is None:
            self._send_json(
                HTTPStatus.NOT_FOUND,
                {"detail": f"No Campus response for {self.command} {path}"},
            )
            return
        self._send_json(response.status, response.body)

    def _serve_websocket(self) -> None:
        key = self.headers.get("Sec-WebSocket-Key")
        if not key:
            self._send_json(HTTPStatus.BAD_REQUEST, {"detail": "Missing WebSocket key"})
            return
        accept = base64.b64encode(
            hashlib.sha1(f"{key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11".encode()).digest()
        ).decode()
        self.send_response(HTTPStatus.SWITCHING_PROTOCOLS)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()

        self.connection.settimeout(1)
        while True:
            try:
                frame = self._read_websocket_frame()
            except (ConnectionError, OSError, TimeoutError):
                continue
            if frame is None:
                return
            opcode, payload = frame
            if opcode == 0x8:
                return
            if opcode == 0x9:
                self._write_websocket_frame(0xA, payload)
            if opcode == 0x1:
                self._handle_websocket_text(payload)

    def _handle_websocket_text(self, payload: bytes) -> None:
        try:
            message = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if not isinstance(message, dict):
            return
        if message.get("frame") == "ping":
            self._write_websocket_json({"frame": "pong"})
            return
        if message.get("frame") != "subscribe":
            return
        scope = message.get("scope")
        if scope == "server":
            scope = {"server": True}
        elif isinstance(message.get("session_id"), str):
            scope = {"session_id": message["session_id"]}
        if not isinstance(scope, dict):
            return
        self._write_websocket_json({"frame": "sub_ack", "scope": scope, "sub_id": "campus-server"})

    def _read_websocket_frame(self) -> tuple[int, bytes] | None:
        header = self.rfile.read(2)
        if len(header) != 2:
            return None
        opcode = header[0] & 0x0F
        masked = bool(header[1] & 0x80)
        length = header[1] & 0x7F
        if length == 126:
            length = struct.unpack("!H", self.rfile.read(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self.rfile.read(8))[0]
        mask = self.rfile.read(4) if masked else b""
        payload = self.rfile.read(length)
        if len(payload) != length:
            return None
        if masked:
            payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        return opcode, payload

    def _write_websocket_frame(self, opcode: int, payload: bytes) -> None:
        header = bytes([0x80 | opcode])
        if len(payload) < 126:
            header += bytes([len(payload)])
        elif len(payload) <= 0xFFFF:
            header += bytes([126]) + struct.pack("!H", len(payload))
        else:
            header += bytes([127]) + struct.pack("!Q", len(payload))
        self.wfile.write(header + payload)
        self.wfile.flush()

    def _write_websocket_json(self, body: Mapping[str, object]) -> None:
        payload = json.dumps(body, separators=(",", ":")).encode()
        self._write_websocket_frame(0x1, payload)

    def _send_json(self, status: int, body: Any) -> None:
        payload = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
        self._last_status = status
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    serve_parser = subparsers.add_parser("serve", help="serve one Campus state file")
    serve_parser.add_argument("--state", required=True, type=Path)
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=0)

    subparsers.add_parser("self-test", help="run deterministic server checks")
    return parser


def _make_server(state: CampusState, host: str, port: int) -> CampusStateHTTPServer:
    if not 0 <= port <= 65535:
        raise InputError("port must be between 0 and 65535")
    server = CampusStateHTTPServer((host, port), CampusStateRequestHandler)
    server.state = state
    return server


def _serve(state_path: Path, host: str, port: int) -> int:
    state = CampusState.load(state_path)
    server = _make_server(state, host, port)
    address, bound_port = server.server_address[:2]
    print(f"Campus state server listening on http://{address}:{bound_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return SUCCESS_EXIT_CODE


def _self_test() -> int:
    state = CampusState(
        {
            ("GET", "/api/health"): ResponseDefinition(
                status=HTTPStatus.OK,
                body={"status": "ok", "name": "Campus"},
            ),
            ("POST", "/api/items"): ResponseDefinition(
                status=HTTPStatus.CREATED,
                body={"created": True},
            ),
        },
        websocket_enabled=True,
    )
    server = _make_server(state, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with urllib.request.urlopen(f"{base_url}/api/health?ignored=1") as response:
            assert response.status == HTTPStatus.OK
            assert json.load(response) == {"status": "ok", "name": "Campus"}

        request = urllib.request.Request(
            f"{base_url}/api/items",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request) as response:
            assert response.status == HTTPStatus.CREATED
            assert json.load(response) == {"created": True}

        try:
            urllib.request.urlopen(f"{base_url}/api/missing")
        except urllib.error.HTTPError as error:
            assert error.code == HTTPStatus.NOT_FOUND
            assert json.load(error) == {"detail": "No Campus response for GET /api/missing"}
        else:
            raise AssertionError("a missing response must return 404")

        websocket_key = base64.b64encode(b"campus-state-server").decode()
        with socket.create_connection(server.server_address, timeout=2) as connection:
            connection.sendall(
                (
                    "GET /ws/client HTTP/1.1\r\n"
                    f"Host: {server.server_address[0]}:{server.server_address[1]}\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Key: {websocket_key}\r\n"
                    "Sec-WebSocket-Version: 13\r\n\r\n"
                ).encode()
            )
            response_header = connection.recv(4096)
            assert b"101 Switching Protocols" in response_header
            assert b"Sec-WebSocket-Accept:" in response_header
            subscribe = b'{"frame":"subscribe","scope":"server"}'
            mask = b"\x01\x02\x03\x04"
            masked = bytes(value ^ mask[index % 4] for index, value in enumerate(subscribe))
            connection.sendall(bytes([0x81, 0x80 | len(subscribe)]) + mask + masked)
            header = connection.recv(2)
            assert header[0] == 0x81
            response_length = header[1] & 0x7F
            assert json.loads(connection.recv(response_length)) == {
                "frame": "sub_ack",
                "scope": {"server": True},
                "sub_id": "campus-server",
            }
            session_subscribe = b'{"frame":"subscribe","session_id":"session-1"}'
            masked = bytes(value ^ mask[index % 4] for index, value in enumerate(session_subscribe))
            connection.sendall(bytes([0x81, 0x80 | len(session_subscribe)]) + mask + masked)
            header = connection.recv(2)
            assert header[0] == 0x81
            response_length = header[1] & 0x7F
            assert json.loads(connection.recv(response_length)) == {
                "frame": "sub_ack",
                "scope": {"session_id": "session-1"},
                "sub_id": "campus-server",
            }
            connection.sendall(b"\x88\x80\x00\x00\x00\x00")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    print("Campus state server self-test passed")
    return SUCCESS_EXIT_CODE


def main(argv: Sequence[str] | None = None) -> int:
    """Run the requested command and return its process exit code."""
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "serve":
            return _serve(args.state, args.host, args.port)
        if args.command == "self-test":
            return _self_test()
        raise InputError(f"unsupported command: {args.command}")
    except (InputError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return INPUT_ERROR_EXIT_CODE


if __name__ == "__main__":
    raise SystemExit(main())
