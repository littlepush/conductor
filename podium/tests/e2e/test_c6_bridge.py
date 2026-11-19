"""C6: single normalization-equivalence regression and orchestration-switch bridging e2e (design doc §4.11 / §10 C6).

Assertion style: every prompt is asserted verbatim against the prompt blocks the fake baton wrote to disk.

- Sugared-equivalence regression: consecutive singles with the same provider — the prompt blocks are delivered
  as-is (verbatim equivalence), with no bridging section (a hard red line);
- The bridging trigger matrix (all seven cases covered):
  case 1 (not triggered): consecutive singles with the same provider — the prompt blocks are delivered as-is
  (verbatim equivalence, hard red line);
  case 2 (triggered): single(A)->single(B) — the prompt is the authoritative format of "user input + the previous
  turn's result + background note" (no config section);
  case 3 (triggered): single -> orchestrated — the entry prompt contains the bridging sections + config;
  case 4 (triggered): orchestrated -> single — the single prompt contains the orchestrated final response;
  case 5 (triggered): orchestrated T -> orchestrated U (different template names, taking the
  name:version:provider branch of turn_identity);
  case 6 (not triggered): consecutive runs of the same template (same entry provider);
  case 7 (triggered): same template with a different entry provider (per-turn override);
- Result-section omission: a failed / interrupted terminal state on the previous turn (response is null) -> when
  switching to an orchestrated turn the bridged prompt has no "previous turn's result" section (the background note
  remains);
- Convergence assertion: an orchestrated turn's provider column = the entry provider (no NULL).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium, update_template_for_test
from e2e.test_orchestration_e2e import create_template, orch_config, wait_turn_terminal
from podium.conductor.renderer import async_work_rule_block, environment_hint_block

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


def env_hint(
    pod,
    session_id: str,
    turn_id: str,
    *,
    provider: str = "fake",
    step_id: str | None = None,
    turn_number: int | None = None,
    job_number: int | None = None,
    previous_job_step_id: str | None = None,
) -> dict:
    """The expected environment hint block for this pod instance (verbatim-assertion helper).

    The in-test pod's base_url equals the server-side server_base_url, so the
    block built here is byte-identical with the injected one.
    """
    return environment_hint_block(
        session_id=session_id,
        turn_id=turn_id,
        provider=provider,
        server_base_url=pod.base_url,
        step_id=step_id,
        turn_number=turn_number,
        job_number=job_number,
        previous_job_step_id=previous_job_step_id,
    )


SIMPLE_TWICE_SCRIPTS = {
    "main": [
        {"texts": ["第一轮输出"]},
        {"texts": ["第二轮输出"]},
    ],
}


@pytest.mark.asyncio
async def test_same_provider_single_prompt_verbatim_no_bridge(podium_config, tmp_path) -> None:
    """The sugared-equivalence regression (hard red line): consecutive singles with the same provider — the prompt
    blocks are delivered as-is (verbatim equivalence, no bridging section); across turns the main slot's round
    script is still used."""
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
        # Verbatim equivalence: the user blocks pass through as-is (no four-section
        # assembly, no bridging section); the environment hint is appended at the end
        assert prompt == [
            {"type": "text", "text": "第二轮输入"},
            async_work_rule_block(),
            env_hint(pod, session_id, await _latest_turn_id(pod, session_id)),
        ]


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
}


@pytest.mark.asyncio
async def test_single_to_single_provider_switch_bridges(podium_config, tmp_path) -> None:
    """single(A)->single(B): the orchestration identities differ -> bridging (the authoritative format asserted verbatim, no config section)."""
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
        # single(A): completes and produces a final response
        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"provider": "fake", "text": "换人前的输入", "workdir": str(tmp_path)},
        )
        assert status == 202
        await wait_turn(pod.store, await _latest_turn_id(pod, session_id))
        # single(B): switching the provider -> the orchestration identity __single__:fake -> __single__:fake2
        status, _ = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"provider": "fake2", "text": "换人后的输入", "workdir": str(tmp_path)},
        )
        assert status == 202
        turn_id = await _latest_turn_id(pod, session_id)
        await wait_turn(pod.store, turn_id)
        prompt = read_prompt(prompt_dir, "main")
        assert len(prompt) == 3 and prompt[0]["type"] == "text"
        assert prompt[1] == async_work_rule_block()
        assert prompt[2] == env_hint(pod, session_id, turn_id, provider="fake2")
        text = prompt[0]["text"]
        # The authoritative format asserted verbatim: user input + the previous turn's result + background note (no config section)
        assert text == (
            "# User Input\n换人后的输入\n"
            "\n# Result Of The Previous Turn\nA 的工作结果\n"
            "\n# Background Note\nThe conversation before this turn ran under a different workflow; this turn follows the new arrangement.\n"
            f"To see the full conversation history before this turn, call GET {pod.base_url}"
            f"/api/sessions/{session_id}/messages (paginated history messages of this session)."
        )
        # The history-message recording definition (C6): user messages record the user's original words (not the full
        # bridged text) — the history API and the delivered prompt are decoupled
        status, msgs = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
        )
        assert status == 200
        user_messages = [
            m for m in msgs["items"] if m["role"] == "user" and m["origin"] == "podium"
        ]
        assert user_messages, "缺少 user 消息"
        assert user_messages[-1]["text"] == "换人后的输入"


@pytest.mark.asyncio
async def test_single_to_orchestration_bridges(podium_config, tmp_path) -> None:
    """single -> orchestrated: the identities differ -> the entry prompt contains the previous result and the background note + config."""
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
                    "# Current Turn Input\n编排输入\n"
                    "\n# Result Of The Previous Turn\nsingle 的交付\n"
                    "\n# Background Note\nThe conversation before this turn ran under a different workflow; this turn follows the new arrangement.\n"
                    f"To see the full conversation history before this turn, call GET {pod.base_url}"
                    f"/api/sessions/{session_id}/messages (paginated history messages of this session).\n"
                    "\n# What You Are To Do\n做 A"
                ),
            },
            async_work_rule_block(),
            env_hint(pod, session_id, turn_id, step_id="a", turn_number=2, job_number=1),
        ]


@pytest.mark.asyncio
async def test_orchestration_to_single_bridges(podium_config, tmp_path) -> None:
    """orchestrated -> single: the identities differ -> single bridging (containing the orchestrated final response)."""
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
        turn_id = await _latest_turn_id(pod, session_id)
        await wait_turn(pod.store, turn_id)
        prompt = read_prompt(prompt_dir, "main")
        assert prompt == [
            {
                "type": "text",
                "text": (
                    "# User Input\n切回对话\n"
                    "\n# Result Of The Previous Turn\n编排的最终交付\n"
                    "\n# Background Note\nThe conversation before this turn ran under a different workflow; this turn follows the new arrangement.\n"
                    f"To see the full conversation history before this turn, call GET {pod.base_url}"
                    f"/api/sessions/{session_id}/messages (paginated history messages of this session)."
                ),
            },
            async_work_rule_block(),
            env_hint(pod, session_id, turn_id),
        ]


ORCH_TWICE = {
    "name": "orch-twice",
    "entry": "a",
    "steps": {"a": {"provider": "fake", "config": "做 A"}},
}


@pytest.mark.asyncio
async def test_same_template_consecutive_no_bridge(podium_config, tmp_path) -> None:
    """Consecutive runs of the same template (same entry provider): the identities match -> the entry prompt is not bridged."""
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
        # The second entry prompt: the four-section entry form (only user input + config, no
        # bridging section) + the environment hint (the turn id of the second run)
        assert prompt == [
            {
                "type": "text",
                "text": "# Current Turn Input\n编排输入\n\n# What You Are To Do\n做 A",
            },
            async_work_rule_block(),
            env_hint(pod, session_id, turn_id, step_id="a", turn_number=2, job_number=1),
        ]


ORCH_ENTRY_FAKE = {
    "name": "orch-np",
    "entry": "a",
    "steps": {"a": {"provider": "fake", "config": "做 A"}},
}
# The same template overwritten with a different step provider: the entry provider changes fake -> fake2
ORCH_ENTRY_FAKE2 = {
    "name": "orch-np",
    "entry": "a",
    "steps": {"a": {"provider": "fake2", "config": "做 A"}},
}


@pytest.mark.asyncio
async def test_same_template_entry_provider_change_bridges(podium_config, tmp_path) -> None:
    """The same template name overwritten with a different step provider between turns: the entry
    provider changes, the identities differ -> bridging. (The per-turn provider override no longer
    feeds the entry provider — agent step providers are declared in the template and required at
    write time, Issue #201.)"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    scripts = {"a": [{"texts": ["fake 执行"]}, {"texts": ["fake2 执行"]}]}
    write_scripts_local(prompt_dir, scripts)
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, ORCH_ENTRY_FAKE)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish_orchestrated(pod, session_id, tmp_path, "orch-np")
        await wait_turn(pod.store, turn_id)
        # Overwrite the template's step provider: the next turn snapshots the new body
        status, _ = await update_template_for_test(pod, "orch-np", ORCH_ENTRY_FAKE2)
        assert status == 200
        turn_id = await publish_orchestrated(pod, session_id, tmp_path, "orch-np")
        await wait_turn(pod.store, turn_id)
        prompt = read_prompt(prompt_dir, "a")
        # The entry provider changes fake -> fake2: the orchestration identities differ -> bridging
        assert "# Result Of The Previous Turn" in prompt[0]["text"]
        assert "# Background Note" in prompt[0]["text"]
        # The provider column converges: recorded uniformly as the entry provider (the second run = fake2)
        row = await pod.store.get_turn(turn_id)
        assert row["provider"] == "fake2"


# ---- Case 5: orchestrated T -> orchestrated U (different template names) ----

ORCH_T = {
    "name": "orch-t",
    "entry": "a",
    "steps": {"a": {"provider": "fake", "config": "T 的工作"}},
}
ORCH_U = {
    "name": "orch-u",
    "entry": "b",
    "steps": {"b": {"provider": "fake", "config": "U 的工作"}},
}


@pytest.mark.asyncio
async def test_orchestration_t_to_u_bridges(podium_config, tmp_path) -> None:
    """Orchestrated T -> orchestrated U (different template names): takes the name:version:provider branch of
    turn_identity — U's entry prompt bridges T's final response."""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(
        prompt_dir,
        {
            "a": [{"texts": ["T 的交付"]}],
            "b": [{"texts": ["U 的交付"]}],
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, ORCH_T)
        await create_template(pod, ORCH_U)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id_t = await publish_orchestrated(pod, session_id, tmp_path, "orch-t")
        await wait_turn(pod.store, turn_id_t)
        turn_id_u = await publish_orchestrated(pod, session_id, tmp_path, "orch-u")
        detail = await wait_turn_terminal(pod, session_id, turn_id_u)
        assert detail["status"] == "completed"
        prompt = read_prompt(prompt_dir, "b")
        assert prompt == [
            {
                "type": "text",
                "text": (
                    "# Current Turn Input\n编排输入\n"
                    "\n# Result Of The Previous Turn\nT 的交付\n"
                    "\n# Background Note\nThe conversation before this turn ran under a different workflow; this turn follows the new arrangement.\n"
                    f"To see the full conversation history before this turn, call GET {pod.base_url}"
                    f"/api/sessions/{session_id}/messages (paginated history messages of this session).\n"
                    "\n# What You Are To Do\nU 的工作"
                ),
            },
            async_work_rule_block(),
            env_hint(pod, session_id, turn_id_u, step_id="b", turn_number=2, job_number=1),
        ]


# ---- A failed / interrupted terminal state on the previous turn -> the result section is omitted ----

FAIL_PIPELINE = {
    "name": "fail-pipeline",
    "entry": "a",
    "steps": {
        "a": {
            "provider": "fake",
            "config": "做 A",
            "routing": [{"when": True, "to": "verify"}],
        },
        # verify is a terminal step whose job fails for real (exit_code 2): the turn
        # closes failed mechanically with a null response (v3 three-case model)
        "verify": {
            "provider": "fake",
            "config": "最终校验",
        },
    },
}


@pytest.mark.asyncio
async def test_failed_prev_turn_omits_result_segment(podium_config, tmp_path) -> None:
    """A failed terminal state on the previous turn (response is null) -> when switching to an orchestrated turn the
    bridged prompt has no result section (the background note remains); the previous turn's response is asserted to
    be null."""
    prompt_dir = tmp_path / "prompts"
    script_dir = tmp_path / "orch-scripts"
    podium_config = orch_config(podium_config)
    write_scripts_local(
        script_dir,
        {
            "a": [{"texts": ["构建完成"]}],
            "verify": [{"exit_code": 2, "stderr": "boom"}],
            "b": [{"texts": ["U 的交付"]}],
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(script_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, FAIL_PIPELINE)
        await create_template(pod, ORCH_U)
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id_f = await publish_orchestrated(pod, session_id, tmp_path, "fail-pipeline")
        row_f = await wait_turn(pod.store, turn_id_f)
        assert row_f["status"] == "failed"
        # The failed terminal state: response is null
        status, detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id_f}"
        )
        assert detail["response"] is None
        # Switching to orchestrated U: the bridged prompt has no "previous turn's result" section (the result is omitted), and the background note remains
        turn_id_u = await publish_orchestrated(pod, session_id, tmp_path, "orch-u")
        detail_u = await wait_turn_terminal(pod, session_id, turn_id_u)
        assert detail_u["status"] == "completed"
        prompt = read_prompt(prompt_dir, "b")
        assert "# Result Of The Previous Turn" not in prompt[0]["text"]
        assert "# Background Note" in prompt[0]["text"]
        assert "# Current Turn Input\n编排输入" in prompt[0]["text"]
