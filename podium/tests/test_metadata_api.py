"""provider metadata 接口测试（设计文档 §6.6 / §8.3 / §10 S5）。

覆盖：采集落缓存（miss）→ 命中（hit，不重复 spawn）→ TTL 过期重采 →
refresh=true 强制 → 并发相同 key 只 spawn 一次 → 退出码非 0 有信封透传 →
无信封且非 0 → 502 metadata_failed → 超时硬杀 → 502 metadata_timeout →
baton 不可用 → 502 metadata_unavailable → 清单接口 / 单 provider 404 /
cache_key 归一。
"""

import asyncio
import json
from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest

from conftest import running_podium
from podium.ids import now_ts
from podium.metadata_service import cache_key as meta_cache_key

FAKE_BATON = Path(__file__).parent / "fake_baton.py"

ENVELOPE = {
    "baton_version": "1.0.0",
    "generated_at": "2026-10-16T08:30:00.000Z",
    "providers": [
        {
            "provider": "opencode",
            "ok": True,
            "models": [{"id": "m", "name": "m"}],
            "agents": [{"id": "build", "name": "Build", "default": True}],
        }
    ],
}

FAKE_VARS = (
    "FAKE_EXIT_CODE",
    "FAKE_SLEEP",
    "FAKE_STDERR",
    "FAKE_STDOUT",
    "FAKE_OBSERVE_FILE",
    "FAKE_APPEND_OBSERVE_FILE",
)


def fake_config(podium_config):
    return replace(podium_config, baton_exec=str(FAKE_BATON))


def spawn_count(observe_path: Path) -> int:
    if not observe_path.exists():
        return 0
    return len(observe_path.read_text(encoding="utf-8").splitlines())


async def get_json(url: str, **kwargs) -> tuple[int, dict, dict]:
    """GET 一个 URL，返回 (status, body, headers)。统一出口避免嵌套 with。"""
    async with aiohttp.ClientSession() as session, session.get(url, **kwargs) as resp:
        return resp.status, await resp.json(), dict(resp.headers)


# ---- 采集 / 缓存 / 合并 ----


@pytest.mark.asyncio
async def test_collect_miss_then_hit(podium_config, monkeypatch, tmp_path) -> None:
    """首采 miss 并落缓存（条目行；单形态不写全量行）；二采 hit 不重复 spawn。"""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    observe = tmp_path / "observe.jsonl"
    monkeypatch.setenv("FAKE_STDOUT", json.dumps(ENVELOPE))
    monkeypatch.setenv("FAKE_APPEND_OBSERVE_FILE", str(observe))
    async with running_podium(fake_config(podium_config)) as pod:
        url = f"{pod.base_url}/api/providers/opencode/metadata"
        status, entry, headers = await get_json(url)
        assert status == 200
        assert headers["X-Podium-Cache"] == "miss"
        assert entry["provider"] == "opencode"
        assert entry["ok"] is True
        assert entry["models"][0]["id"] == "m"
        # 落库：条目行已写；单 provider 形态不写全量行（残缺信封防护）
        entry_payload = await pod.store.get_fresh_metadata_snapshot(
            meta_cache_key("opencode", None), ttl=300, now=now_ts()
        )
        assert entry_payload is not None and entry_payload["provider"] == "opencode"
        assert (
            await pod.store.get_fresh_metadata_snapshot(
                meta_cache_key(None, None), ttl=300, now=now_ts()
            )
            is None
        )
        # 二采：hit 且 spawn 计数不变
        status, entry, headers = await get_json(url)
        assert status == 200
        assert headers["X-Podium-Cache"] == "hit"
        assert entry["provider"] == "opencode"
        assert spawn_count(observe) == 1


@pytest.mark.asyncio
async def test_metadata_ttl_expiry_forces_recollect(podium_config, monkeypatch, tmp_path) -> None:
    """TTL 过期重采：ttl 调小 → 首采 hit 后等过期 → 再采 miss（spawn 计数 +1）。"""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    observe = tmp_path / "observe.jsonl"
    monkeypatch.setenv("FAKE_STDOUT", json.dumps(ENVELOPE))
    monkeypatch.setenv("FAKE_APPEND_OBSERVE_FILE", str(observe))
    async with running_podium(fake_config(podium_config)) as pod:
        from podium.appkeys import KEY_METADATA

        pod.app[KEY_METADATA].ttl = 1
        url = f"{pod.base_url}/api/providers/opencode/metadata"
        status, _body, headers = await get_json(url)
        assert headers["X-Podium-Cache"] == "miss"
        status, _body, headers = await get_json(url)
        assert headers["X-Podium-Cache"] == "hit"
        await asyncio.sleep(1.2)  # 越过 TTL=1s
        status, _body, headers = await get_json(url)
        assert headers["X-Podium-Cache"] == "miss"
        assert spawn_count(observe) == 2


@pytest.mark.asyncio
async def test_metadata_refresh_forces_recollect(podium_config, monkeypatch, tmp_path) -> None:
    """refresh=true 强制重采（跳过缓存读，spawn 计数 +1）。"""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    observe = tmp_path / "observe.jsonl"
    monkeypatch.setenv("FAKE_STDOUT", json.dumps(ENVELOPE))
    monkeypatch.setenv("FAKE_APPEND_OBSERVE_FILE", str(observe))
    async with running_podium(fake_config(podium_config)) as pod:
        url = f"{pod.base_url}/api/providers/opencode/metadata"
        status, _body, headers = await get_json(url)
        assert headers["X-Podium-Cache"] == "miss"
        status, _body, headers = await get_json(url, params={"refresh": "true"})
        assert headers["X-Podium-Cache"] == "miss"
        assert spawn_count(observe) == 2


@pytest.mark.asyncio
async def test_concurrent_same_key_spawns_once(podium_config, monkeypatch, tmp_path) -> None:
    """并发相同 cache_key：只 spawn 一次（in-flight 合并，D10）。"""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    observe = tmp_path / "observe.jsonl"
    monkeypatch.setenv("FAKE_STDOUT", json.dumps(ENVELOPE))
    monkeypatch.setenv("FAKE_APPEND_OBSERVE_FILE", str(observe))
    async with running_podium(fake_config(podium_config)) as pod:
        url = f"{pod.base_url}/api/providers/opencode/metadata?refresh=true"

        async def one_request():
            async with aiohttp.ClientSession() as session, session.get(url) as resp:
                assert resp.status == 200
                assert resp.headers["X-Podium-Cache"] == "miss"

        await asyncio.gather(*[one_request() for _ in range(4)])
        assert spawn_count(observe) == 1


# ---- 兜底优先级（§6.6） ----


@pytest.mark.asyncio
async def test_envelope_with_nonzero_exit_passes_through(podium_config, monkeypatch) -> None:
    """退出码非 0 但 stdout 有合法信封 → 按信封透传（退出码仅记日志）。"""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FAKE_EXIT_CODE", "2")
    monkeypatch.setenv("FAKE_STDOUT", json.dumps(ENVELOPE))
    async with running_podium(fake_config(podium_config)) as pod:
        status, entry, _headers = await get_json(f"{pod.base_url}/api/providers/opencode/metadata")
        assert status == 200
        assert entry["provider"] == "opencode"


@pytest.mark.asyncio
async def test_no_envelope_nonzero_exit_502_failed(podium_config, monkeypatch) -> None:
    """stdout 无信封且退出码非 0 → 502 metadata_failed（附 stderr 尾巴）。"""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FAKE_EXIT_CODE", "2")
    monkeypatch.setenv("FAKE_STDERR", "启动自检失败：provider 未安装")
    async with running_podium(fake_config(podium_config)) as pod:
        status, error, _headers = await get_json(f"{pod.base_url}/api/providers/opencode/metadata")
        assert status == 502
        assert error["error"]["code"] == "metadata_failed"
        assert "未安装" in error["error"]["message"]


@pytest.mark.asyncio
async def test_timeout_hard_kill_502(podium_config, monkeypatch) -> None:
    """采集超时 → 硬杀 → 502 metadata_timeout（timeout 经实例属性调小）。"""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FAKE_SLEEP", "10")
    async with running_podium(fake_config(podium_config)) as pod:
        from podium.appkeys import KEY_METADATA

        pod.app[KEY_METADATA].single_timeout = 0.5
        status, error, _headers = await get_json(f"{pod.base_url}/api/providers/opencode/metadata")
        assert status == 502
        assert error["error"]["code"] == "metadata_timeout"


@pytest.mark.asyncio
async def test_baton_unavailable_502(podium_config) -> None:
    """baton 不可用（可执行文件缺失）→ 502 metadata_unavailable。"""
    config = replace(podium_config, baton_exec="/nonexistent/baton")
    async with running_podium(config) as pod:
        status, error, _headers = await get_json(f"{pod.base_url}/api/providers/opencode/metadata")
        assert status == 502
        assert error["error"]["code"] == "metadata_unavailable"


# ---- 清单 / 404 / cache_key 归一 ----


@pytest.mark.asyncio
async def test_provider_list_empty_then_filled(podium_config, monkeypatch) -> None:
    """清单接口：无缓存空列表；采集后含 provider / ok / collected_at。"""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FAKE_STDOUT", json.dumps(ENVELOPE))
    async with running_podium(fake_config(podium_config)) as pod:
        status, body, _headers = await get_json(f"{pod.base_url}/api/providers")
        assert status == 200
        assert body["items"] == []
        await get_json(f"{pod.base_url}/api/providers/opencode/metadata")
        status, body, _headers = await get_json(f"{pod.base_url}/api/providers")
        items = body["items"]
        assert len(items) == 1
        assert items[0]["provider"] == "opencode"
        assert items[0]["ok"] is True
        assert items[0]["collected_at"]


@pytest.mark.asyncio
async def test_single_provider_missing_entry_404(podium_config, monkeypatch) -> None:
    """单 provider 采集：信封中无该条目 → 404。"""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    other = dict(ENVELOPE, providers=[{"provider": "someone-else", "ok": True}])
    monkeypatch.setenv("FAKE_STDOUT", json.dumps(other))
    async with running_podium(fake_config(podium_config)) as pod:
        status, error, _headers = await get_json(f"{pod.base_url}/api/providers/opencode/metadata")
        assert status == 404
        assert error["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_cache_key_normalizes_workdir(podium_config, monkeypatch, tmp_path) -> None:
    """cache_key 归一：workdir 相对 / 绝对 / 冗余形态命中同一条缓存。"""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    observe = tmp_path / "observe.jsonl"
    monkeypatch.setenv("FAKE_STDOUT", json.dumps(ENVELOPE))
    monkeypatch.setenv("FAKE_APPEND_OBSERVE_FILE", str(observe))
    async with running_podium(fake_config(podium_config)) as pod:
        url = f"{pod.base_url}/api/providers/opencode/metadata"
        status, _body, headers = await get_json(url, params={"workdir": str(tmp_path)})
        assert headers["X-Podium-Cache"] == "miss"
        # 同目录的冗余形态（尾斜杠 + /./）归一后命中同一缓存
        redundant = str(tmp_path) + "/./"
        status, _body, headers = await get_json(url, params={"workdir": redundant})
        assert headers["X-Podium-Cache"] == "hit"
        assert spawn_count(observe) == 1
