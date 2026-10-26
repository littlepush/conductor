"""W11 上传接口 API 层测试（POST /api/uploads 与级联删除、暂存清理）。

覆盖（计划 §9 T12）：多文件上传（201 形态 / 保存位置）、重名加后缀、
文件名去路径、超 50 MiB 拒绝（400 且清理半成品）、空请求与非 multipart
拒绝、鉴权同对外 API、DELETE 会话级联删除上传目录、启动时清理过期暂存
条目（构造过期目录断言）。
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
    """不走 HTTP 客户端，直接发原始字节（构造客户端不肯发的畸形请求）。"""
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
    """构造 multipart 请求体：[(字段名, 内容, 文件名)]。"""
    data = aiohttp.FormData()
    for name, content, filename in fields:
        data.add_field(name, content, filename=filename)
    return data


def staging_root(config) -> Path:
    return Path(config.home) / "uploads" / "staging"


@pytest.mark.asyncio
async def test_upload_multiple_files(podium_config) -> None:
    """一次传多个文件 → 201；items 带 name/size/uri，落在同一暂存条目里。"""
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
            assert Path(item["uri"].removeprefix("file://")).read_bytes()  # 文件真实写入
        # 两个文件在同一个 upload_id 目录（同一次请求一个暂存条目）
        dirs = list(staging_root(podium_config).iterdir())
        assert len(dirs) == 1
        assert {p.name for p in dirs[0].iterdir()} == {"notes.txt", "spec.pdf"}


@pytest.mark.asyncio
async def test_upload_duplicate_names_get_suffix(podium_config) -> None:
    """同请求重名：第二个追加短随机后缀，两个文件都写入。"""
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
    """文件名只保留最后一段（正斜杠 / 反斜杠都剥掉）。"""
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
    """单文件超 50 MiB → 400 bad_request（消息指名文件），半成品目录被清理。"""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        data = form(("small", b"ok", "ok.txt"), ("big", b"x" * (50 * 1024 * 1024 + 1), "big.bin"))
        async with session.post(API.format(port=pod.port), data=data) as resp:
            assert resp.status == 400
            body = await resp.json()
        assert body["error"]["code"] == "bad_request"
        assert "big.bin" in body["error"]["message"]
        assert "50 MiB" in body["error"]["message"]
        # 整个请求被拒绝：暂存区不留任何半成品（含先写入的小文件）
        assert not staging_root(podium_config).exists() or not list(
            staging_root(podium_config).iterdir()
        )


@pytest.mark.asyncio
async def test_upload_empty_and_non_multipart_rejected(podium_config) -> None:
    """无文件的 multipart 与 JSON 请求体 → 400。"""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        async with session.post(API.format(port=pod.port), data=aiohttp.FormData()) as resp:
            assert resp.status == 400
        async with session.post(API.format(port=pod.port), json={"x": 1}) as resp:
            assert resp.status == 400


@pytest.mark.asyncio
async def test_upload_requires_auth_when_configured(podium_config) -> None:
    """鉴权同对外 API：配置 token 后无凭证 401，带 Bearer 放行。"""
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
    """DELETE /api/sessions/{sid} 级联移除 uploads/sessions/<sid>/。"""
    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as session:
        sid = await make_session(pod.store)
        session_dir = Path(podium_config.home) / "uploads" / "sessions" / sid
        session_dir.mkdir(parents=True)
        (session_dir / "notes.txt").write_bytes("附件".encode())
        async with session.delete(f"{pod.base_url}/api/sessions/{sid}") as resp:
            assert resp.status == 204
        assert not session_dir.exists()
        # 目录不存在时删除也是 204（幂等语义不变）
        sid2 = await make_session(pod.store)
        async with session.delete(f"{pod.base_url}/api/sessions/{sid2}") as resp:
            assert resp.status == 204


@pytest.mark.asyncio
async def test_malformed_multipart_rejected_400(podium_config) -> None:
    """畸形 multipart（boundary 不符 / 截断包体）→ 400 bad_request，
    不留暂存半成品（解析期异常统一转 400，不冒 500）。"""
    boundary = "testboundary"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="f"; filename="a.txt"\r\n\r\n'
        f"hi\r\n--{boundary}--\r\n"
    ).encode()
    async with running_podium(podium_config) as pod:
        # boundary 与实际不符
        status, payload = await raw_upload(pod.port, "multipart/form-data; boundary=other", body)
        assert status == 400
        assert '"bad_request"' in payload
        # 截断的包体（boundary 未闭合）
        status, _ = await raw_upload(
            pod.port, f"multipart/form-data; boundary={boundary}", body[:-10]
        )
        assert status == 400
        # 两种失败都不留暂存半成品
        assert not staging_root(podium_config).exists() or not list(
            staging_root(podium_config).iterdir()
        )


@pytest.mark.asyncio
async def test_startup_cleanup_removes_expired_staging(podium_config) -> None:
    """启动时的暂存清理：构造一个过期条目（mtime > 24h）→ 启动即被删除；
    新鲜条目保留。"""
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
