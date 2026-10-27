"""W4 验证用例（Web 静态托管 + 开发跨域，规划 §5.4 / §9 T4 行）。

覆盖：

- 配置矩阵：--webroot / PODIUM_WEBROOT、--cors-origin / PODIUM_CORS_ORIGIN
  的参数 > 环境变量 > 默认值（缺省 webroot 推导为 $home/share/web，跨域缺省关闭）；
- webroot 存在：GET / 返回 index.html、子路径文件、目录内 index.html、
  未命中 404、符号链接穿越 webroot 404；
- webroot 缺失：不挂载（启动日志有说明）、GET / 404、API 照常可用；
- 顺序约束：静态通配路由注册在全部 API / WS 路由之后（注册表断言）；
- 双保险：webroot 里放与 api / ws 同名的文件不影响接口；仅有静态路由时
  /api、/ws 前缀显式返回 404 而不取文件；
- 既有端点可达：静态挂载后 API 与 WS（/ws/client 握手）全部仍可用；
- 鉴权：静态资源（含未命中 404）不鉴权，API 照旧鉴权；
- 跨域：缺省无跨域头、简单请求带 Access-Control-Allow-Origin、
  预检 204（配置了凭证预检也不会被鉴权拒绝）、只作用于 /api/*；
- CLI 子进程：--webroot 启动后 GET / 返回 index.html，启动信息含 Web 界面行。

运行：uv run pytest podium/tests/test_web_static.py
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from conftest import PODIUM_ENV_VARS, running_podium
from podium.appkeys import KEY_CONFIG
from podium.config import load_config
from podium.logging_setup import configure_logging
from podium.server import _register_static_routes, create_app

WEB_INDEX = "<!doctype html><title>conductor</title><body>W4-INDEX-MARKER</body>"


def make_webroot(tmp_path: Path, *, with_decoys: bool = False) -> Path:
    """造一个含 index.html 与静态文件的 webroot；with_decoys 额外放与接口同名的文件。"""
    webroot = tmp_path / "web-dist"
    (webroot / "assets").mkdir(parents=True)
    (webroot / "index.html").write_text(WEB_INDEX, encoding="utf-8")
    (webroot / "assets" / "app.js").write_text("console.log('w4');", encoding="utf-8")
    (webroot / "sub").mkdir()
    (webroot / "sub" / "index.html").write_text("<title>sub</title>", encoding="utf-8")
    if with_decoys:
        (webroot / "api").mkdir(exist_ok=True)
        (webroot / "ws").mkdir(exist_ok=True)
        (webroot / "api" / "health").write_text("FAKE-API-FILE", encoding="utf-8")
        (webroot / "ws" / "client").write_text("FAKE-WS-FILE", encoding="utf-8")
    return webroot


@asynccontextmanager
async def bare_server(app: web.Application) -> AsyncIterator[TestClient]:
    """把一个手工组装的裸 Application 起在测试客户端里（无生命周期、无中间件）。"""
    async with TestClient(TestServer(app)) as client:
        yield client


def _flush_log_handlers() -> None:
    """把日志 handler 的缓冲刷进文件（断言日志内容前调用）。"""
    for handler in logging.getLogger("podium").handlers:
        handler.flush()


# ---- 配置矩阵 ----


def test_config_webroot_and_cors_priority(podium_config, monkeypatch, tmp_path) -> None:
    """webroot / cors_origin 合并：默认值 < 环境变量 < 命令行参数。"""
    # 1) 缺省：webroot 未配置（effective 推导为 $home/share/web），跨域关闭
    assert podium_config.webroot is None
    assert podium_config.cors_origin is None
    assert podium_config.effective_webroot == podium_config.home / "share" / "web"

    # 2) 环境变量覆盖默认值
    monkeypatch.setenv("PODIUM_WEBROOT", str(tmp_path / "env-web"))
    monkeypatch.setenv("PODIUM_CORS_ORIGIN", "http://localhost:5173")
    config = load_config(cli_home=str(tmp_path / "podium"))
    assert config.webroot == tmp_path / "env-web"
    assert config.cors_origin == "http://localhost:5173"

    # 3) 命令行参数覆盖环境变量
    config = load_config(
        cli_home=str(tmp_path / "podium"),
        cli_webroot=str(tmp_path / "cli-web"),
        cli_cors_origin="http://example.com:9999",
    )
    assert config.webroot == tmp_path / "cli-web"
    assert config.cors_origin == "http://example.com:9999"


def test_effective_webroot_fallback_chain(podium_config, monkeypatch, tmp_path) -> None:
    """webroot 推导链：显式配置 > $home/share/web（存在）> 打包内置 web（_MEIPASS/web）。"""
    bundled = tmp_path / "meipass" / "web"
    bundled.mkdir(parents=True)
    (bundled / "index.html").write_text("BUNDLED", encoding="utf-8")
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "meipass"), raising=False)

    # $home/share/web 存在：优先于打包内置
    home_web = podium_config.home / "share" / "web"
    home_web.mkdir(parents=True)
    (home_web / "index.html").write_text("HOME-WEB", encoding="utf-8")
    assert podium_config.effective_webroot == home_web

    # $home/share/web 不存在：回落到打包内置
    (home_web / "index.html").unlink()
    home_web.rmdir()
    assert podium_config.effective_webroot == bundled

    # 显式配置永远优先
    explicit = tmp_path / "explicit-web"
    explicit.mkdir()
    config = replace(podium_config, webroot=explicit)
    assert config.effective_webroot == explicit


# ---- webroot 存在：静态服务 ----


@pytest.mark.asyncio
async def test_static_serves_index_and_files(podium_config, tmp_path) -> None:
    """GET / 返回 index.html；子路径文件按路径返回；目录自动找 index.html。"""
    webroot = make_webroot(tmp_path)
    config = replace(podium_config, webroot=webroot)
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        async with session.get(f"{pod.base_url}/") as resp:
            assert resp.status == 200
            assert resp.headers["Content-Type"].startswith("text/html")
            assert await resp.text() == WEB_INDEX

        async with session.get(f"{pod.base_url}/assets/app.js") as resp:
            assert resp.status == 200
            assert "console.log" in (await resp.text())

        async with session.get(f"{pod.base_url}/sub/") as resp:
            assert resp.status == 200
            assert await resp.text() == "<title>sub</title>"

        # 未命中路径：统一 404 错误形态，不做单页应用路径回退
        async with session.get(f"{pod.base_url}/no-such-page") as resp:
            assert resp.status == 404
            body = await resp.json()
            assert body["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_static_symlink_escape_rejected(podium_config, tmp_path) -> None:
    """webroot 内的符号链接指向 webroot 之外：解析后越界，拒绝（404）。"""
    webroot = make_webroot(tmp_path)
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET", encoding="utf-8")
    (webroot / "link.txt").symlink_to(secret)
    config = replace(podium_config, webroot=webroot)
    async with (
        running_podium(config) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/link.txt") as resp,
    ):
        assert resp.status == 404


# ---- webroot 缺失：不挂载 ----


@pytest.mark.asyncio
async def test_webroot_missing_not_mounted(podium_config) -> None:
    """缺省 $home/share/web 不存在：不挂载静态资源（日志有说明），API 不受影响。"""
    assert not podium_config.effective_webroot.is_dir()
    configure_logging(podium_config)
    async with (
        running_podium(podium_config) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/") as resp,
    ):
        assert resp.status == 404
    async with (
        running_podium(podium_config) as pod,
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/health") as resp,
    ):
        assert resp.status == 200
    _flush_log_handlers()
    content = podium_config.log_file.read_text(encoding="utf-8")
    assert "不挂载" in content


# ---- 顺序约束与双保险 ----


def test_static_route_registered_after_all_api_and_ws_routes(podium_config, tmp_path) -> None:
    """静态通配路由是路由表里最后一个资源（注册在全部 API / WS 之后）。"""
    webroot = make_webroot(tmp_path)
    config = replace(podium_config, webroot=webroot)
    app = create_app(config)
    resources = list(app.router.resources())
    # DynamicResource.canonical 只保留字段名（"/{tail:.*}" → "/{tail}"）
    tail_index = next(i for i, r in enumerate(resources) if r.canonical == "/{tail}")
    # 全部 /api、/ws 资源都在静态通配路由之前
    for i, resource in enumerate(resources):
        canonical = resource.canonical
        if canonical.startswith("/api") or canonical.startswith("/ws"):
            assert i < tail_index, f"{canonical} 注册在静态通配路由之后"
    assert tail_index == len(resources) - 1  # 静态通配路由是最后一个


@pytest.mark.asyncio
async def test_static_does_not_shadow_api_and_ws(podium_config, tmp_path) -> None:
    """双保险之一（注册顺序正常时）：webroot 里的 api/ws 同名文件不影响接口。"""
    webroot = make_webroot(tmp_path, with_decoys=True)
    config = replace(podium_config, webroot=webroot)
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        # /api/health 走 API（JSON 健康信息），不是 webroot 里的同名文件
        async with session.get(f"{pod.base_url}/api/health") as resp:
            assert resp.status == 200
            body = await resp.json()
            assert body["status"] == "ok"
        # 未知 /api 路径仍返回统一 404 错误形态
        async with session.get(f"{pod.base_url}/api/no-such-endpoint") as resp:
            assert resp.status == 404
            body = await resp.json()
            assert body["error"]["code"] == "not_found"
        # /ws/client 走 WS 握手（hello 帧），不是同名文件
        async with session.ws_connect(f"{pod.base_url}/ws/client") as ws:
            hello = await ws.receive_json(timeout=5)
            assert hello["frame"] == "hello"


@pytest.mark.asyncio
async def test_static_handler_excludes_api_ws_prefix(podium_config, tmp_path) -> None:
    """双保险之二（注册顺序被误改时）：只有静态路由时 /api、/ws 前缀显式 404 而不取文件。"""
    webroot = make_webroot(tmp_path, with_decoys=True)
    config = replace(podium_config, webroot=webroot)
    app = web.Application()
    app[KEY_CONFIG] = config
    _register_static_routes(app, config)
    async with bare_server(app) as client:
        # 同名文件存在但前缀被显式排除：404 统一错误形态
        async with client.get("/api/health") as resp:
            assert resp.status == 404
            body = await resp.json()
            assert body["error"]["code"] == "not_found"
        async with client.get("/ws/client") as resp:
            assert resp.status == 404
        # 非前缀路径照常服务静态文件
        async with client.get("/") as resp:
            assert resp.status == 200
            assert await resp.text() == WEB_INDEX
        async with client.get("/api/health", params={"x": "1"}) as resp:
            assert resp.status == 404


# ---- 鉴权：静态不鉴权，API 照旧 ----


@pytest.mark.asyncio
async def test_static_no_auth_but_api_auth(podium_config, tmp_path) -> None:
    """配置了凭证：静态资源（含未命中 404）不需要凭证，API 无凭证 401。"""
    webroot = make_webroot(tmp_path)
    config = replace(podium_config, webroot=webroot, api_token="tok-w4")
    headers = {"Authorization": "Bearer tok-w4"}
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        async with session.get(f"{pod.base_url}/") as resp:
            assert resp.status == 200  # 静态不鉴权
        async with session.get(f"{pod.base_url}/no-such-page") as resp:
            assert resp.status == 404  # 未命中也不是 401
        async with session.get(f"{pod.base_url}/api/sessions") as resp:
            assert resp.status == 401  # API 照旧鉴权
        async with session.get(f"{pod.base_url}/api/sessions", headers=headers) as resp:
            assert resp.status == 200


# ---- 开发跨域 ----


@pytest.mark.asyncio
async def test_cors_disabled_by_default(podium_config, tmp_path) -> None:
    """缺省关闭：带 Origin 请求 /api/* 也不返回跨域头。"""
    async with (
        running_podium(podium_config) as pod,
        aiohttp.ClientSession() as session,
        session.get(
            f"{pod.base_url}/api/health", headers={"Origin": "http://localhost:5173"}
        ) as resp,
    ):
        assert resp.status == 200
        assert "Access-Control-Allow-Origin" not in resp.headers


@pytest.mark.asyncio
async def test_cors_simple_request_header(podium_config, tmp_path) -> None:
    """配置 cors_origin 后：/api/* 简单请求带 Access-Control-Allow-Origin；静态不带。"""
    webroot = make_webroot(tmp_path)
    config = replace(podium_config, webroot=webroot, cors_origin="http://localhost:5173")
    async with running_podium(config) as pod, aiohttp.ClientSession() as session:
        async with session.get(
            f"{pod.base_url}/api/health", headers={"Origin": "http://localhost:5173"}
        ) as resp:
            assert resp.status == 200
            assert resp.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
        # 静态资源与界面同源：不加跨域头
        async with session.get(f"{pod.base_url}/") as resp:
            assert resp.status == 200
            assert "Access-Control-Allow-Origin" not in resp.headers


@pytest.mark.asyncio
async def test_cors_preflight(podium_config, tmp_path) -> None:
    """预检 OPTIONS /api/* → 204：允许来源 / 方法 / 回显请求头。"""
    config = replace(podium_config, cors_origin="http://localhost:5173")
    async with (
        running_podium(config) as pod,
        aiohttp.ClientSession() as session,
        session.options(
            f"{pod.base_url}/api/sessions",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type, authorization",
            },
        ) as resp,
    ):
        assert resp.status == 204
        assert resp.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
        assert "POST" in resp.headers["Access-Control-Allow-Methods"]
        assert "content-type" in resp.headers["Access-Control-Allow-Headers"]


@pytest.mark.asyncio
async def test_cors_preflight_not_blocked_by_auth(podium_config) -> None:
    """配置了凭证时预检也不会被鉴权拒绝（预检不带用户凭证，在中间件最外层应答）。"""
    config = replace(podium_config, cors_origin="http://localhost:5173", api_token="tok-w4")
    async with (
        running_podium(config) as pod,
        aiohttp.ClientSession() as session,
        session.options(
            f"{pod.base_url}/api/sessions",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
            },
        ) as resp,
    ):
        assert resp.status == 204


@pytest.mark.asyncio
async def test_cors_header_on_api_error_responses(podium_config) -> None:
    """跨域头也落在 API 错误响应上（如 401），前端才能读到失败原因。"""
    config = replace(podium_config, cors_origin="http://localhost:5173", api_token="tok-w4")
    async with (
        running_podium(config) as pod,
        aiohttp.ClientSession() as session,
        session.get(
            f"{pod.base_url}/api/sessions", headers={"Origin": "http://localhost:5173"}
        ) as resp,
    ):
        assert resp.status == 401
        assert resp.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"


# ---- CLI 子进程：--webroot 启动形态 ----


def _free_port() -> int:
    """向系统要一个空闲端口（子进程测试用）。"""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_url(url: str, timeout: float = 15.0) -> str:
    """轮询 URL 直到返回 200（子进程测试用，不走 async 客户端）。"""
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as resp:
                return resp.read().decode("utf-8")
        except OSError as exc:  # 服务未就绪时连接被拒
            last_error = exc
            time.sleep(0.1)
    raise AssertionError(f"{url} 未在 {timeout}s 内就绪：{last_error}")


def test_cli_serve_with_webroot(podium_config, tmp_path) -> None:
    """子进程形态：--webroot 启动后 GET / 返回 index.html，启动信息含 Web 界面行。"""
    webroot = make_webroot(tmp_path)
    home = tmp_path / "podium-home"
    port = _free_port()
    env = dict(os.environ)
    for name in PODIUM_ENV_VARS:
        env.pop(name, None)
    env["HOME"] = str(tmp_path / "home")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "podium",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--home",
            str(home),
            "--webroot",
            str(webroot),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    try:
        body = _wait_url(f"http://127.0.0.1:{port}/")
    except BaseException:
        proc.kill()
        proc.communicate()
        raise
    assert WEB_INDEX in body
    # 未命中路径 404（HTTPError 携带状态码）
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/no-such-page", timeout=5)
        raise AssertionError("未命中路径应返回 404")
    except urllib.error.HTTPError as exc:
        assert exc.code == 404
    proc.send_signal(signal.SIGTERM)
    output, _ = proc.communicate(timeout=15)
    assert proc.returncode == 0
    assert "Web 界面" in output


def test_cli_serve_without_webroot_still_works(podium_config, tmp_path) -> None:
    """子进程形态：未配置 webroot（缺省目录不存在）既有行为不变。"""
    home = tmp_path / "podium-home"
    port = _free_port()
    env = dict(os.environ)
    for name in PODIUM_ENV_VARS:
        env.pop(name, None)
    env["HOME"] = str(tmp_path / "home")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "podium",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--home",
            str(home),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    try:
        body = _wait_url(f"http://127.0.0.1:{port}/api/health")
    except BaseException:
        proc.kill()
        proc.communicate()
        raise
    assert '"status": "ok"' in body
    proc.send_signal(signal.SIGTERM)
    output, _ = proc.communicate(timeout=15)
    assert proc.returncode == 0
    assert "Web 界面" not in output
