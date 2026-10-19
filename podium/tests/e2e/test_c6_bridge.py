"""C6：single 归一等价回归与编排切换桥接 e2e（设计文档 §4.11 / §10 C6）。

断言口径：prompt 一律经 fake baton 落盘的 prompt 块逐字断言。

- 糖化等价回归：同 provider 连续 single——prompt 块原样下发（逐字等价），
  无桥接段（硬红线）；
- 桥接触发矩阵：single(A)→single(B) 触发（prompt 为「用户输入 + 上一轮
  任务的结果 + 背景说明」权威格式，无 config 段）；single→编排 / 编排→
  single 触发（编排入口 prompt 含桥接段）；同模板连续 / 同 provider 连续
  single 不触发；
- 编排标识 = 模板名 + 版本 + entry provider：同模板 entry provider 不同
  触发桥接。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium
from e2e.test_orchestration_e2e import create_template, orch_config

E2E_DIR = Path(__file__).parent
FAKE_BATON_WS = E2E_DIR / "fake_baton_ws.py"


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        return resp.status, await resp.json()


async def publish_single(pod, session_id: str, workdir: Path, provider: str, text: str) -> dict:
    status, body = await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={"provider": provider, "text": text, "workdir": str(workdir)},
    )
    assert status == 202, body
    return body


async def publish_orchestrated(
    pod, session_id: str, workdir: Path, template: str, provider: str | None = None
) -> dict:
    payload: dict = {"conductor_template": template, "text": "编排输入", "workdir": str(workdir)}
    if provider is not None:
        payload["provider"] = provider
    status, body = await http_json(
        "POST", f"{pod.base_url}/api/sessions/{session_id}/turns", json=payload
    )
    assert status == 202, body
    return body["turn_id"]


async def wait_turn(store, turn_id: str) -> dict:
    for _ in range(300):
        row = await store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.1)
    raise AssertionError("turn 未在期限内进入终态")


def read_prompt(prompt_dir: Path, slot: str) -> list[dict]:
    path = prompt_dir / f"{slot}.prompt.json"
    assert path.exists(), f"prompt 未落盘：{path}"
    return json.loads(path.read_text(encoding="utf-8"))


SIMPLE_TWICE_SCRIPTS = {
    "main": [
        {"texts": ["第一轮输出"]},
        {"texts": ["第二轮输出"]},
    ],
}


@pytest.mark.asyncio
async def test_same_provider_single_prompt_verbatim_no_bridge(podium_config, tmp_path) -> None:
    """糖化等价回归（硬红线）：同 provider 连续 single——prompt 块原样下发
    （逐字等价，无桥接段）；跨 turn 仍走 main 槽轮次脚本。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    scripts = {
        "main": [
            {"texts": ["第一轮输出"]},
            {"texts": ["第二轮输出"]},
        ]
    }
    write_scripts_local(prompt_dir, scripts)
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        for text in ("第一轮输入", "第二轮输入"):
            status, _ = await http_json(
                "POST",
                f"{pod.base_url}/api/sessions/{session_id}/turns",
                json={"provider": "fake", "text": text, "workdir": str(tmp_path)},
            )
            assert status == 202
            await wait_turn(pod.store, await _latest_turn_id(pod, session_id))
        prompt = read_prompt(prompt_dir, "main")
        # 逐字等价：块原样透传（无四段拼接、无桥接段）
        assert prompt == [{"type": "text", "text": "第二轮输入"}]


def write_scripts_local(script_dir: Path, scripts: dict[str, dict]) -> None:
    script_dir.mkdir(parents=True, exist_ok=True)
    for slot, spec in scripts.items():
        (script_dir / f"{slot}.json").write_text(
            json.dumps({"rounds": spec}, ensure_ascii=False), encoding="utf-8"
        )


async def _latest_turn_id(pod, session_id: str) -> str:
    status, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/turns")
    assert status == 200
    return listing["items"][0]["turn_id"]


ORCH_SIMPLE = {
    "name": "orch-simple",
    "entry": "a",
    "steps": {"a": {"provider": "fake", "config": "做 A"}},
    "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
}


@pytest.mark.asyncio
async def test_single_to_single_provider_switch_bridges(podium_config, tmp_path) -> None:
    """single(A)→single(B)：编排标识不同 → 桥接（权威格式逐字断言，无 config 段）。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    scripts = {
        "main": [
            {"texts": ["A 的工作结果"], "message_id_prefix": "msga-"},
            {"texts": ["B 的工作结果"], "message_id_prefix": "msgb-"},
        ]
    }
    write_scripts_local(prompt_dir, scripts)
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        # single(A)：完成并产生 final response
        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"provider": "fake", "text": "换人前的输入", "workdir": str(tmp_path)},
        )
        assert status == 202
        await wait_turn(pod.store, await _latest_turn_id(pod, session_id))
        # single(B)：换 provider → 编排标识 __single__:fake → __single__:fake2
        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"provider": "fake2", "text": "换人后的输入", "workdir": str(tmp_path)},
        )
        assert status == 202
        await wait_turn(pod.store, await _latest_turn_id(pod, session_id))
        prompt = read_prompt(prompt_dir, "main")
        assert len(prompt) == 1 and prompt[0]["type"] == "text"
        text = prompt[0]["text"]
        # 权威格式逐字断言：用户输入 + 上一轮任务的结果 + 背景说明（无 config 段）
        assert text == (
            "# 用户输入\n换人后的输入\n"
            "\n# 上一轮任务的结果\nA 的工作结果\n"
            "\n# 背景说明\n本轮之前的对话由另一个不同的工作流处理，本轮按新的安排执行。\n"
            f"如需了解本轮之前的完整对话历史，可调用 GET {pod.base_url}"
            f"/api/sessions/{session_id}/messages（分页查询本会话的历史消息）。"
        )


@pytest.mark.asyncio
async def test_single_to_orchestration_bridges(podium_config, tmp_path) -> None:
    """single→编排：标识不同 → 入口 prompt 含上一轮结果与背景说明 + config。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    scripts = {
        "main": [{"texts": ["single 的交付"]}],
        "a": [{"texts": ["编排完成"]}],
    }
    write_scripts_local(prompt_dir, scripts)
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, ORCH_SIMPLE)
        session_id = await make_session(pod.store, default_provider="fake")
        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"provider": "fake", "text": "先行输入", "workdir": str(tmp_path)},
        )
        assert status == 202
        await wait_turn(pod.store, await _latest_turn_id(pod, session_id))
        turn_id = await publish_orchestrated(pod, session_id, tmp_path, "orch-simple")
        await wait_turn(pod.store, turn_id)
        prompt = read_prompt(prompt_dir, "a")
        assert prompt == [
            {
                "type": "text",
                "text": (
                    "# 用户输入\n编排输入\n"
                    "\n# 上一轮任务的结果\nsingle 的交付\n"
                    "\n# 背景说明\n本轮之前的对话由另一个不同的工作流处理，本轮按新的安排执行。\n"
                    f"如需了解本轮之前的完整对话历史，可调用 GET {pod.base_url}"
                    f"/api/sessions/{session_id}/messages（分页查询本会话的历史消息）。\n"
                    "\n# 你要做的事情\n做 A"
                ),
            }
        ]


@pytest.mark.asyncio
async def test_orchestration_to_single_bridges(podium_config, tmp_path) -> None:
    """编排→single：标识不同 → single 桥接（含编排 final response）。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    scripts = {
        "a": [{"texts": ["编排的最终交付"]}],
        "main": [{"texts": ["single 收尾"]}],
    }
    write_scripts_local(prompt_dir, scripts)
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, ORCH_SIMPLE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish_orchestrated(pod, session_id, tmp_path, "orch-simple")
        await wait_turn(pod.store, turn_id)
        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"provider": "fake", "text": "切回对话", "workdir": str(tmp_path)},
        )
        assert status == 202
        await wait_turn(pod.store, await _latest_turn_id(pod, session_id))
        prompt = read_prompt(prompt_dir, "main")
        assert prompt == [
            {
                "type": "text",
                "text": (
                    "# 用户输入\n切回对话\n"
                    "\n# 上一轮任务的结果\n编排的最终交付\n"
                    "\n# 背景说明\n本轮之前的对话由另一个不同的工作流处理，本轮按新的安排执行。\n"
                    f"如需了解本轮之前的完整对话历史，可调用 GET {pod.base_url}"
                    f"/api/sessions/{session_id}/messages（分页查询本会话的历史消息）。"
                ),
            }
        ]


ORCH_TWICE = {
    "name": "orch-twice",
    "entry": "a",
    "steps": {"a": {"provider": "fake", "config": "做 A"}},
    "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
}


@pytest.mark.asyncio
async def test_same_template_consecutive_no_bridge(podium_config, tmp_path) -> None:
    """同模板连续（同 entry provider）：标识相同 → 入口 prompt 不桥接。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    scripts = {"a": [{"texts": ["第一次"]}, {"texts": ["第二次"]}]}
    write_scripts_local(prompt_dir, scripts)
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, ORCH_TWICE)
        session_id = await make_session(pod.store, default_provider="fake")
        for _ in range(2):
            turn_id = await publish_orchestrated(pod, session_id, tmp_path, "orch-twice")
            await wait_turn(pod.store, turn_id)
        prompt = read_prompt(prompt_dir, "a")
        # 第二次入口 prompt：四段式入口形态（仅用户输入 + config，无桥接段）
        assert prompt == [{"type": "text", "text": "# 用户输入\n编排输入\n\n# 你要做的事情\n做 A"}]


ORCH_NO_PROVIDER = {
    "name": "orch-np",
    "entry": "a",
    "steps": {"a": {"config": "做 A"}},  # provider 省略 → 回退发布 provider
    "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
}


@pytest.mark.asyncio
async def test_same_template_entry_provider_change_bridges(podium_config, tmp_path) -> None:
    """同模板 entry provider 不同（per-turn provider 覆盖）：标识不同 → 桥接。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    scripts = {"a": [{"texts": ["fake 执行"]}, {"texts": ["fake2 执行"]}]}
    write_scripts_local(prompt_dir, scripts)
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, ORCH_NO_PROVIDER)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish_orchestrated(pod, session_id, tmp_path, "orch-np", provider="fake")
        await wait_turn(pod.store, turn_id)
        turn_id = await publish_orchestrated(pod, session_id, tmp_path, "orch-np", provider="fake2")
        await wait_turn(pod.store, turn_id)
        prompt = read_prompt(prompt_dir, "a")
        # entry provider fake → fake2：编排标识不同 → 桥接
        assert "# 上一轮任务的结果" in prompt[0]["text"]
        assert "# 背景说明" in prompt[0]["text"]
        # provider 列收敛：统一记 entry provider（第二次 = fake2）
        row = await pod.store.get_turn(turn_id)
        assert row["provider"] == "fake2"
