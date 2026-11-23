"""Frame codec, path rules, method rules and the header whitelists (design doc §7.2)."""

from __future__ import annotations

import pytest

from podium.remote.protocol import (
    HEADER_MAX_BYTES,
    ProtocolError,
    decode_frame,
    encode_frame,
    filter_request_headers,
    filter_response_headers,
    strip_token_query,
    validate_forwarded_method,
    validate_forwarded_path,
)


def _header(**overrides) -> dict:
    header = {"v": 1, "id": "req-1", "type": "request_data"}
    header.update(overrides)
    return header


class TestFrameCodec:
    def test_roundtrip_with_data(self):
        payload = encode_frame(_header(), b"payload-bytes")
        header, data = decode_frame(payload)
        assert header == _header()
        assert data == b"payload-bytes"

    def test_roundtrip_empty_data(self):
        header, data = decode_frame(encode_frame(_header(type="request_end"), b""))
        assert header["type"] == "request_end"
        assert data == b""

    def test_header_length_prefix_is_four_bytes_big_endian(self):
        raw_header = b'{"v":1,"id":"x","type":"request_end"}'
        payload = bytes([0, 0, 0, len(raw_header)]) + raw_header
        header, _data = decode_frame(payload)
        assert header["id"] == "x"

    def test_rejects_short_message(self):
        with pytest.raises(ProtocolError):
            decode_frame(b"\x00\x00")

    def test_rejects_oversized_header_length(self):
        with pytest.raises(ProtocolError, match="16 KiB"):
            decode_frame(b"\xff\xff\xff\xff" + b"x" * 10)

    def test_rejects_wrong_version(self):
        with pytest.raises(ProtocolError, match="version"):
            decode_frame(encode_frame(_header(v=2)))

    def test_rejects_missing_id_and_type(self):
        with pytest.raises(ProtocolError):
            decode_frame(encode_frame({"v": 1, "type": "x"}))
        with pytest.raises(ProtocolError):
            decode_frame(encode_frame({"v": 1, "id": "x"}))

    def test_rejects_non_object_header(self):
        raw = b'{"v": 1}'[:0]  # placeholder to keep the literal visible
        del raw
        header_bytes = b"[1,2,3]"
        payload = bytes([0, 0, 0, len(header_bytes)]) + header_bytes
        with pytest.raises(ProtocolError):
            decode_frame(payload)

    def test_encode_rejects_oversized_header(self):
        big = {"v": 1, "id": "x", "type": "y", "pad": "a" * (HEADER_MAX_BYTES + 1)}
        with pytest.raises(ProtocolError):
            encode_frame(big)


class TestPathRules:
    @pytest.mark.parametrize(
        "path",
        ["/api/health", "/api/sessions", "/web/", "/web/app.js", "/web"],
    )
    def test_accepts_public_paths(self, path):
        assert validate_forwarded_path(path, websocket=False) == path

    @pytest.mark.parametrize(
        "path",
        [
            "/api/internal/ingest",
            "/api/conductor/account",
            "/ws/baton",
            "/ws/client",  # websocket-only paths are not HTTP targets
            "/sessions/x/providers/p/binding",
            "/other",
            "api/health",
        ],
    )
    def test_rejects_disallowed_http_paths(self, path):
        with pytest.raises(ProtocolError):
            validate_forwarded_path(path, websocket=False)

    @pytest.mark.parametrize("path", ["/api//x", "/web//file", "/api/a/../b", "/api/.", "/web/.."])
    def test_rejects_traversal_shapes(self, path):
        with pytest.raises(ProtocolError):
            validate_forwarded_path(path, websocket=False)

    def test_rejects_backslash(self):
        with pytest.raises(ProtocolError):
            validate_forwarded_path("/web/a\\b", websocket=False)

    def test_rejects_non_string_and_relative(self):
        with pytest.raises(ProtocolError):
            validate_forwarded_path(None, websocket=False)
        with pytest.raises(ProtocolError):
            validate_forwarded_path("relative/path", websocket=False)

    def test_ws_paths_are_exact(self):
        assert validate_forwarded_path("/ws/client", websocket=True) == "/ws/client"
        assert validate_forwarded_path("/ws/terminal", websocket=True) == "/ws/terminal"
        with pytest.raises(ProtocolError):
            validate_forwarded_path("/ws/other", websocket=True)
        with pytest.raises(ProtocolError):
            validate_forwarded_path("/ws/client/extra", websocket=True)


class TestMethodRules:
    def test_api_methods_pass(self):
        for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"):
            assert validate_forwarded_method(method, "/api/sessions") == method

    def test_static_files_accept_get_head_only(self):
        assert validate_forwarded_method("GET", "/web/app.js") == "GET"
        assert validate_forwarded_method("HEAD", "/web/app.js") == "HEAD"
        with pytest.raises(ProtocolError):
            validate_forwarded_method("POST", "/web/app.js")

    def test_unknown_methods_rejected(self):
        for method in ("OPTIONS", "TRACE", "CONNECT", "get-but-wrong"):
            with pytest.raises(ProtocolError):
                validate_forwarded_method(method, "/api/sessions")
        with pytest.raises(ProtocolError):
            validate_forwarded_method(None, "/api/sessions")


class TestHeaderWhitelists:
    def test_request_whitelist_keeps_allowed_names_case_insensitively(self):
        headers = {
            "Accept": "application/json",
            "content-type": "application/json",
            "Range": "bytes=0-99",
            "X-Forwarded-For": "1.2.3.4",
            "Host": "evil.example",
            "Cookie": "session=x",
            "Authorization": "Bearer stolen",
            "Connection": "close",
        }
        pairs = filter_request_headers(headers)
        names = {name.lower() for name, _value in pairs}
        assert names == {"accept", "content-type", "range"}

    def test_request_repeated_headers_keep_order(self):
        headers = {"Accept": ["text/html", "application/json"]}
        pairs = filter_request_headers(headers)
        assert pairs == [("Accept", "text/html"), ("Accept", "application/json")]

    def test_request_headers_shapes_are_validated(self):
        with pytest.raises(ProtocolError):
            filter_request_headers(["not", "an", "object"])
        with pytest.raises(ProtocolError):
            filter_request_headers({"Accept": 42})
        assert filter_request_headers(None) == []

    def test_response_whitelist(self):
        headers = {
            "Content-Type": "text/html",
            "Set-Cookie": "tracked=1",
            "Content-Length": "10",
            "X-Custom": "dropped",
            "X-Podium-Cache": "hit",
            "Location": "/web/",
        }
        filtered = filter_response_headers(headers)
        assert filtered == {
            "Content-Type": "text/html",
            "X-Podium-Cache": "hit",
            "Location": "/web/",
        }

    def test_response_repeated_headers_become_lists(self):
        filtered = filter_response_headers({"Set-Cookie": "a=1", "Content-Type": ["a", "b"]})
        assert filtered == {"Content-Type": ["a", "b"]}

    def test_response_none_and_invalid(self):
        assert filter_response_headers(None) == {}
        with pytest.raises(ProtocolError):
            filter_response_headers("nope")


class TestStripTokenQuery:
    """§7.2: every forwarded query string drops the `token` parameter."""

    def test_removes_token_and_keeps_order(self):
        assert strip_token_query("b=2&token=secret&a=1") == "b=2&a=1"

    def test_removes_repeated_tokens(self):
        assert strip_token_query("token=a&x=1&token=b") == "x=1"

    def test_removes_bare_token(self):
        assert strip_token_query("x=1&token") == "x=1"

    def test_removes_percent_encoded_token_key(self):
        assert strip_token_query("x=1&%74oken=y") == "x=1"

    def test_keeps_similar_names(self):
        assert strip_token_query("tokenize=1&access_token=2&tokens=3") == (
            "tokenize=1&access_token=2&tokens=3"
        )

    def test_empty_and_all_tokens(self):
        assert strip_token_query("") == ""
        assert strip_token_query("token=only") == ""
