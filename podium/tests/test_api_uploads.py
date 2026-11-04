"""W11 upload endpoint API-layer tests (POST /api/uploads, cascade delete, staging cleanup).

Covers (plan §9 T12): multi-file upload (201 shape / storage location), duplicate-name suffixing,
path stripping from file names, over-50 MiB rejection (400 and half-products cleaned), empty request and
non-multipart rejection, same auth as the external API, DELETE session cascade-removes the upload directory,
expired staging entries cleaned at startup (an expired directory is constructed and asserted).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.uploads import STAGING_MAX_AGE_SECONDS

API = "http://127.0.0.1:{port}/api/uploads"


async def raw_upload(port: int, content_type: str, body: bytes) -> tuple[int, str]:
    """Send raw bytes without an HTTP client (to construct malformed requests a client would refuse to send)."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    head = (
        f"POST /api/uploads HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        f"Content-Type: {content_type}\r\nContent-Length: {len(body)}\r\n"
        f"Connection: close\r\n\r\n"
    ).encode()
    writer.write(head + body)
    await writer.drain()
    data = await reader.read()
    writer.close()
    status_line, _, payload = data.partition(b"\r\n\r\n")
    return int(status_line.split(b" ", 2)[1]), payload.decode(errors="replace")


def form(*fields: tuple[str, bytes, str]) -> aiohttp.FormData:
    """Build a multipart request body: [(field name, content, file name)]."""
    data = aiohttp.FormData()
    for name, content, filename in fields:
        data.add_field(name, content, filename=filename)
    return data


def staging_root(config) -> Path:
    return Path(config.home) / "uploads" / "staging"


@pytest.mark.asyncio
async def test_upload_multiple_files(podium_config) -> None:
    """Multiple files in one request -> 201; items carry name/size/uri and land in the same staging entry."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        data = form(("f1", b"hello", "notes.txt"), ("f2", "说明".encode(), "spec.pdf"))
        async with session.post(API.format(port=pod.port), data=data) as resp:
            assert resp.status == 201, await resp.text()
            body = await resp.json()
        assert [item["name"] for item in body["items"]] == ["notes.txt", "spec.pdf"]
        assert body["items"][0]["size"] == 5
        assert body["items"][1]["size"] == len("说明".encode())
        for item in body["items"]:
            assert item["uri"].startswith("file://")
            assert "/uploads/staging/up_" in item["uri"]
            assert item["uri"].endswith(f"/{item['name']}")
            assert Path(
                item["uri"].removeprefix("file://")
            ).read_bytes()  # the file is actually written
        # both files live in the same upload_id directory (one request = one staging entry)
        dirs = list(staging_root(podium_config).iterdir())
        assert len(dirs) == 1
        assert {p.name for p in dirs[0].iterdir()} == {"notes.txt", "spec.pdf"}


@pytest.mark.asyncio
async def test_upload_duplicate_names_get_suffix(podium_config) -> None:
    """Duplicate names in one request: the second gets a short random suffix and both files are written."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        data = form(("f", b"1", "notes.txt"), ("f", b"22", "notes.txt"))
        async with session.post(API.format(port=pod.port), data=data) as resp:
            assert resp.status == 201
            body = await resp.json()
        names = [item["name"] for item in body["items"]]
        assert names[0] == "notes.txt"
        assert names[1] != "notes.txt"
        assert names[1].startswith("notes-") and names[1].endswith(".txt")
        assert body["items"][1]["size"] == 2


@pytest.mark.asyncio
async def test_upload_strips_path_from_filename(podium_config) -> None:
    """Only the last path segment is kept as the file name (both forward and back slashes stripped)."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        data = form(
            ("f", b"x", "../../evil.txt"),
            ("f", b"y", "C:\\fakepath\\notes.txt"),
        )
        async with session.post(API.format(port=pod.port), data=data) as resp:
            assert resp.status == 201
            body = await resp.json()
        assert [item["name"] for item in body["items"]] == ["evil.txt", "notes.txt"]


@pytest.mark.asyncio
async def test_upload_over_limit_rejected(podium_config) -> None:
    """A single file over 50 MiB -> 400 bad_request (the message names the file); the half-product directory is cleaned."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        data = form(("small", b"ok", "ok.txt"), ("big", b"x" * (50 * 1024 * 1024 + 1), "big.bin"))
        async with session.post(API.format(port=pod.port), data=data) as resp:
            assert resp.status == 400
            body = await resp.json()
        assert body["error"]["code"] == "bad_request"
        assert "big.bin" in body["error"]["message"]
        assert "50 MiB" in body["error"]["message"]
        # the whole request is rejected: no half-products remain in the staging area (including the small file written earlier)
        assert not staging_root(podium_config).exists() or not list(
            staging_root(podium_config).iterdir()
        )


@pytest.mark.asyncio
async def test_upload_empty_and_non_multipart_rejected(podium_config) -> None:
    """A multipart request without files and a JSON request body -> 400."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        async with session.post(API.format(port=pod.port), data=aiohttp.FormData()) as resp:
            assert resp.status == 400
        async with session.post(API.format(port=pod.port), json={"x": 1}) as resp:
            assert resp.status == 400


@pytest.mark.asyncio
async def test_upload_requires_auth_when_configured(podium_config) -> None:
    """Auth matches the external API: with a token configured, no credentials answer 401 and a Bearer token passes."""
    config = replace(podium_config, api_token="tok-0123456789abcdef")
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        data = form(("f", b"hello", "notes.txt"))
        async with session.post(API.format(port=pod.port), data=data) as resp:
            assert resp.status == 401
        async with session.post(
            API.format(port=pod.port),
            data=form(("f", b"hello", "notes.txt")),
            headers={"Authorization": "Bearer tok-0123456789abcdef"},
        ) as resp:
            assert resp.status == 201


@pytest.mark.asyncio
async def test_delete_session_cascades_upload_dir(podium_config) -> None:
    """DELETE /api/sessions/{sid} cascade-removes uploads/sessions/<sid>/."""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        sid = await make_session(pod.store)
        session_dir = Path(podium_config.home) / "uploads" / "sessions" / sid
        session_dir.mkdir(parents=True)
        (session_dir / "notes.txt").write_bytes("附件".encode())
        async with session.delete(f"{pod.base_url}/api/sessions/{sid}") as resp:
            assert resp.status == 204
        assert not session_dir.exists()
        # deleting when the directory does not exist is still 204 (idempotency semantics unchanged)
        sid2 = await make_session(pod.store)
        async with session.delete(f"{pod.base_url}/api/sessions/{sid2}") as resp:
            assert resp.status == 204


@pytest.mark.asyncio
async def test_malformed_multipart_rejected_400(podium_config) -> None:
    """Malformed multipart (boundary mismatch / truncated body) -> 400 bad_request,
    with no half-products left in staging (parse-time exceptions uniformly become 400, never a 500)."""
    boundary = "testboundary"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="f"; filename="a.txt"\r\n\r\n'
        f"hi\r\n--{boundary}--\r\n"
    ).encode()
    async with running_podium(podium_config) as pod:
        # boundary does not match the actual body
        status, payload = await raw_upload(pod.port, "multipart/form-data; boundary=other", body)
        assert status == 400
        assert '"bad_request"' in payload
        # truncated body (boundary not closed)
        status, _ = await raw_upload(
            pod.port, f"multipart/form-data; boundary={boundary}", body[:-10]
        )
        assert status == 400
        # neither failure leaves half-products in staging
        assert not staging_root(podium_config).exists() or not list(
            staging_root(podium_config).iterdir()
        )


@pytest.mark.asyncio
async def test_startup_cleanup_removes_expired_staging(podium_config) -> None:
    """Staging cleanup at startup: an expired entry is constructed (mtime > 24h) -> deleted at startup;
    fresh entries are kept."""
    expired = staging_root(podium_config) / "up_expired"
    expired.mkdir(parents=True)
    (expired / "old.txt").write_bytes(b"old")
    old = time.time() - (STAGING_MAX_AGE_SECONDS + 3600)
    import os

    os.utime(expired, (old, old))
    fresh = staging_root(podium_config) / "up_fresh"
    fresh.mkdir(parents=True)
    (fresh / "new.txt").write_bytes(b"new")
    async with running_podium(podium_config):
        assert not expired.exists()
        assert (fresh / "new.txt").exists()


@pytest.mark.asyncio
async def test_get_attachment_serves_session_bytes(podium_config) -> None:
    """GET /api/sessions/{sid}/attachments/{name}（2026-11-04 用户反馈配套）：
    发布归属目录里的附件字节按扩展名 Content-Type 回给网页端（消息区图片
    缩略图与抽屉预览的数据源）。不存在的名字 / 带路径分隔符的名字一律 404，
    不做目录内解析（防穿越）；越界符号链接同样 404。"""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        sid = await make_session(pod.store)
        session_dir = Path(podium_config.home) / "uploads" / "sessions" / sid
        session_dir.mkdir(parents=True)
        (session_dir / "shot.png").write_bytes(b"\x89PNG fake bytes")
        (session_dir / "notes.txt").write_bytes("附件文本".encode())
        # 图片：字节原样 + 扩展名 Content-Type（img src 直接可用）
        async with session.get(f"{pod.base_url}/api/sessions/{sid}/attachments/shot.png") as resp:
            assert resp.status == 200
            assert resp.headers["Content-Type"].startswith("image/png")
            assert await resp.read() == b"\x89PNG fake bytes"
        # 文本附件：text/plain
        async with session.get(f"{pod.base_url}/api/sessions/{sid}/attachments/notes.txt") as resp:
            assert resp.status == 200
            assert resp.headers["Content-Type"].startswith("text/plain")
        # 不存在的名字：404
        async with session.get(
            f"{pod.base_url}/api/sessions/{sid}/attachments/missing.png"
        ) as resp:
            assert resp.status == 404
        # 路径形态的名字（穿越 / 子目录）：一律 404，不做目录内解析
        for bad in (".", "..", "a/b", "..%2Fstaging%2Fx"):
            async with session.get(f"{pod.base_url}/api/sessions/{sid}/attachments/{bad}") as resp:
                assert resp.status == 404
        # 越界符号链接：resolve 后不在会话归属目录内 → 404
        outside = Path(podium_config.home) / "outside-secret.txt"
        outside.write_bytes(b"secret")
        link = session_dir / "escape.png"
        link.symlink_to(outside)
        async with session.get(f"{pod.base_url}/api/sessions/{sid}/attachments/escape.png") as resp:
            assert resp.status == 404
