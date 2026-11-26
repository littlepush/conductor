"""Provider metadata endpoint tests (design doc §6.6 / §8.3 / §10 S5).

Covers: collect lands in cache (miss) -> hit (no respawn) -> TTL expiry re-collect ->
refresh=true forces -> concurrent identical keys spawn only once -> nonzero exit code with an envelope
passes through -> no envelope and nonzero -> 502 metadata_failed -> timeout hard-kill -> 502 metadata_timeout ->
baton unavailable -> 502 metadata_unavailable -> list endpoint / single-provider 404 /
cache_key normalization.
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
    "FAKE_STDOUT_BY_PROVIDER",
    "FAKE_OBSERVE_FILE",
    "FAKE_APPEND_OBSERVE_FILE",
)


def single_envelope(provider: str) -> dict:
    """Single envelope."""
    return {
        "baton_version": "1.0.0",
        "generated_at": "2026-10-16T08:30:00.000Z",
        "providers": [{"provider": provider, "ok": True, "models": [{"id": "m", "name": "m"}]}],
    }


def fake_config(podium_config):
    return replace(podium_config, baton_exec=str(FAKE_BATON))


def spawn_count(observe_path: Path) -> int:
    if not observe_path.exists():
        return 0
    return len(observe_path.read_text(encoding="utf-8").splitlines())


async def get_json(url: str, **kwargs) -> tuple[int, dict, dict]:
    """GET a URL and return (status, body, headers). A single exit point to avoid nested with blocks."""
    async with aiohttp.ClientSession() as session, session.get(url, **kwargs) as resp:
        return resp.status, await resp.json(), dict(resp.headers)


# ---- collection / cache / merge ----


@pytest.mark.asyncio
async def test_collect_miss_then_hit(podium_config, monkeypatch, tmp_path) -> None:
    """First collect answers miss and lands in cache (the entries row; the single-provider shape writes no full row); the second collect hits without respawning."""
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
        # persistence: the entries row is written; the single-provider shape writes no full row (incomplete-envelope protection)
        entry_payload = await pod.store.get_fresh_metadata_snapshot(
            meta_cache_key("opencode"), ttl=300, now=now_ts()
        )
        assert entry_payload is not None and entry_payload["provider"] == "opencode"
        assert (
            await pod.store.get_fresh_metadata_snapshot(meta_cache_key(None), ttl=300, now=now_ts())
            is None
        )
        # second collect: hit and the spawn count is unchanged
        status, entry, headers = await get_json(url)
        assert status == 200
        assert headers["X-Podium-Cache"] == "hit"
        assert entry["provider"] == "opencode"
        assert spawn_count(observe) == 1


@pytest.mark.asyncio
async def test_metadata_ttl_expiry_forces_recollect(podium_config, monkeypatch, tmp_path) -> None:
    """TTL expiry re-collect: shrink ttl -> hit on the first collect, wait for expiry -> miss on the next (spawn count +1)."""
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
        await asyncio.sleep(1.2)  # pass TTL=1s
        status, _body, headers = await get_json(url)
        assert headers["X-Podium-Cache"] == "miss"
        assert spawn_count(observe) == 2


@pytest.mark.asyncio
async def test_metadata_refresh_forces_recollect(podium_config, monkeypatch, tmp_path) -> None:
    """refresh=true forces a re-collect (skips the cache read, spawn count +1)."""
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
    """Concurrent identical cache_key: spawned only once (in-flight merging, D10)."""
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


# ---- fallback priorities (§6.6) ----


@pytest.mark.asyncio
async def test_envelope_with_nonzero_exit_passes_through(podium_config, monkeypatch) -> None:
    """Nonzero exit code but a valid envelope on stdout -> passed through per the envelope (the exit code is only logged)."""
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
    """No envelope on stdout and a nonzero exit code -> 502 metadata_failed (with a stderr tail attached)."""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FAKE_EXIT_CODE", "2")
    monkeypatch.setenv("FAKE_STDERR", "dawn teal moss teal failure:provider not installed")
    async with running_podium(fake_config(podium_config)) as pod:
        status, error, _headers = await get_json(f"{pod.base_url}/api/providers/opencode/metadata")
        assert status == 502
        assert error["error"]["code"] == "metadata_failed"
        assert "not installed" in error["error"]["message"]


@pytest.mark.asyncio
async def test_timeout_hard_kill_502(podium_config, monkeypatch) -> None:
    """Collection timeout -> hard kill -> 502 metadata_timeout (timeout shrunk via an instance attribute)."""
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
    """baton unavailable (the executable is missing) -> 502 metadata_unavailable."""
    config = replace(podium_config, baton_exec="/nonexistent/baton")
    async with running_podium(config) as pod:
        status, error, _headers = await get_json(f"{pod.base_url}/api/providers/opencode/metadata")
        assert status == 502
        assert error["error"]["code"] == "metadata_unavailable"


# ---- assembled full-volume endpoint (Issue #184: never spawns, stale-while-revalidate) ----


@pytest.mark.asyncio
async def test_full_endpoint_empty_then_stale(podium_config, monkeypatch, tmp_path) -> None:
    """Test that full endpoint empty then stale."""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FAKE_STDOUT_BY_PROVIDER", json.dumps({"codex": single_envelope("codex")}))
    async with running_podium(fake_config(podium_config)) as pod:
        url = f"{pod.base_url}/api/providers/metadata"

        status, body, headers = await get_json(url)
        assert status == 200
        assert headers["X-Podium-Cache"] == "empty"
        assert body["providers"] == []
        assert body["collecting"] == []

        status, entry, _h = await get_json(f"{pod.base_url}/api/providers/codex/metadata")
        assert status == 200, entry
        status, body, headers = await get_json(url)
        assert headers["X-Podium-Cache"] == "hit"
        assert [entry["provider"] for entry in body["providers"]] == ["codex"]
        assert body["baton_version"] == "1.0.0"
        assert "generated_at" in body

        from podium.appkeys import KEY_METADATA

        pod.app[KEY_METADATA].ttl = 0
        status, body, headers = await get_json(url)
        assert headers["X-Podium-Cache"] == "stale"
        assert [entry["provider"] for entry in body["providers"]] == ["codex"]


@pytest.mark.asyncio
async def test_full_endpoint_refresh_returns_immediately_and_queues(
    podium_config, monkeypatch, tmp_path
) -> None:
    """Test that full endpoint refresh returns immediately and queues."""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    observe = tmp_path / "observe.jsonl"
    monkeypatch.setenv("FAKE_STDOUT_BY_PROVIDER", json.dumps({"codex": single_envelope("codex")}))
    monkeypatch.setenv("FAKE_APPEND_OBSERVE_FILE", str(observe))
    async with running_podium(fake_config(podium_config)) as pod:
        from podium.appkeys import KEY_METADATA_REFRESHER

        url = f"{pod.base_url}/api/providers/metadata"

        await pod.store.upsert_metadata_snapshots(
            [
                {
                    "cache_key": "codex",
                    "provider": "codex",
                    "workdir": None,
                    "payload": {"provider": "codex", "ok": True},
                    "collected_at": now_ts(),
                }
            ]
        )
        refresher = pod.app[KEY_METADATA_REFRESHER]

        status, body, headers = await get_json(url, params={"refresh": "true"})
        assert status == 200
        assert headers["X-Podium-Cache"] == "hit"
        assert [entry["provider"] for entry in body["providers"]] == ["codex"]
        assert body["collecting"] == ["codex"]

        deadline = asyncio.get_running_loop().time() + 5.0
        while asyncio.get_running_loop().time() < deadline:
            if refresher.collecting() == []:
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("hill vale stone thorn 5 bay shore flint marsh completed")
        status, body, headers = await get_json(url)
        assert body["collecting"] == []


# ---- list / 404 / cache_key normalization ----


@pytest.mark.asyncio
async def test_provider_list_empty_then_filled(podium_config, monkeypatch) -> None:
    """List endpoint: an empty list when nothing is cached; after collection it contains provider / ok / collected_at."""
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
    """Single-provider collect: no such entry in the envelope -> 404."""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    other = dict(ENVELOPE, providers=[{"provider": "someone-else", "ok": True}])
    monkeypatch.setenv("FAKE_STDOUT", json.dumps(other))
    async with running_podium(fake_config(podium_config)) as pod:
        status, error, _headers = await get_json(f"{pod.base_url}/api/providers/opencode/metadata")
        assert status == 404
        assert error["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_workdir_param_is_validation_only(podium_config, monkeypatch, tmp_path) -> None:
    """Test that workdir param is validation only."""
    for name in FAKE_VARS:
        monkeypatch.delenv(name, raising=False)
    observe = tmp_path / "observe.jsonl"
    monkeypatch.setenv("FAKE_STDOUT", json.dumps(ENVELOPE))
    monkeypatch.setenv("FAKE_APPEND_OBSERVE_FILE", str(observe))
    real_dir = tmp_path / "proj"
    real_dir.mkdir()
    async with running_podium(fake_config(podium_config)) as pod:
        url = f"{pod.base_url}/api/providers/opencode/metadata"
        status, _body, headers = await get_json(url, params={"workdir": str(real_dir)})
        assert status == 200
        assert headers["X-Podium-Cache"] == "miss"

        for params in ({}, {"workdir": str(tmp_path)}, {"workdir": str(real_dir) + "/./"}):
            status, _body, headers = await get_json(url, params=params)
            assert headers["X-Podium-Cache"] == "hit"
        assert spawn_count(observe) == 1

        status, error, _headers = await get_json(
            url, params={"workdir": str(tmp_path / "no-such-dir")}
        )
        assert status == 400
        assert error["error"]["code"] == "bad_request"
        assert spawn_count(observe) == 1
