"""多 provider 候选的端到端测试（真实 spawn + 真实 /ws/baton 通道 + 受控 baton）。

场景对应设计文档的端到端验收：第一家 provider 报告额度不足并留下部分工作
（工作目录半成品文件），第二家按接续说明回查 podium 记录、核对工作目录后
完成同一步骤；下游步骤与最终回复走完，成功 job 的正文才进产物。同时覆盖：
- 编排 turn 的 provider（跨编排身份）= 第一候选，切换不改写；
- jobs 的 attempt_no / previous_job_id 尝试链（HTTP API 透传）；
- 失败尝试的正文不进产物；接续说明块随接手 job 的提示词保存。
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import make_session, running_podium

E2E_DIR = Path(__file__).parent
FAKE_BATON_WS = E2E_DIR / "fake_baton_ws.py"
TURN_TIMEOUT = 60.0

PROVIDERS_PIPELINE = {
    "name": "providers-pipeline",
    "entry": "work",
    "final_response": {"artifact": "done.step_response"},
    "steps": {
        "work": {
            "providers": [{"provider": "kimi", "agent": "plan"}, {"provider": "codex"}],
            "config": "完成这项工作",
            "routing": [{"when": True, "to": "done"}],
        },
        "done": {
            "provider": "fake",
            "config": "收尾汇总",
        },
    },
}


@pytest.fixture
def orch_config(podium_config):
    return replace(podium_config, baton_exec=str(FAKE_BATON_WS))


def write_scripts(script_dir: Path, scripts: dict[str, list[dict]]) -> None:
    script_dir.mkdir(parents=True, exist_ok=True)
    for slot, rounds in scripts.items():
        (script_dir / f"{slot}.json").write_text(
            json.dumps({"rounds": rounds}, ensure_ascii=False), encoding="utf-8"
        )


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    import aiohttp

    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        return resp.status, await resp.json()


async def wait_turn_terminal(
    pod, session_id: str, turn_id: str, timeout: float = TURN_TIMEOUT
) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        status, detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"
        )
        assert status == 200
        if detail["status"] not in ("pending", "running"):
            return detail
        await asyncio.sleep(0.1)
    raise AssertionError(f"turn {turn_id} 未在 {timeout}s 内进入终态")


@pytest.mark.asyncio
async def test_provider_switch_quota_error_then_continuation(orch_config, tmp_path) -> None:
    """第一家额度不足（exit 4）留下半成品文件 → 切第二家：接手尝试按接续说明
    回查 podium（turn 详情 + 前任 job 详情）、核对工作目录后半成品文件仍在，
    然后完成原目标；下游步骤与最终回复走通，成功正文才进产物。"""
    script_dir = tmp_path / "providers-scripts"
    workdir = tmp_path / "providers-workdir"
    workdir.mkdir(parents=True, exist_ok=True)
    write_scripts(
        script_dir,
        {
            "work": [
                # 第一次尝试：往工作目录写半成品，然后以 exit 4（error）退场，
                # stdout 带额度不足的原始错误信息（对账矩阵的消息来源）
                {
                    "write_file": "partial.txt",
                    "file_text": "半成品：方案写了一半",
                    "exit_code": 4,
                    "stdout": "agent session setup failed: insufficient quota for provider kimi",
                },
                # 接手尝试：先按接续说明回查 podium、核对工作目录，再继续完成
                {
                    "verify_continuation": {"report_file": "continuation-report.json"},
                    "texts": ["已核对前任记录与工作目录，工作完成"],
                },
            ],
            "done": [{"texts": ["收尾汇总完成"]}],
        },
    )

    async with running_podium(orch_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        status, resp = await http_json(
            "POST", f"{pod.base_url}/api/templates", json=PROVIDERS_PIPELINE
        )
        assert status == 201, resp
        session_id = await make_session(pod.store, session_id="cs_providers")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "providers-pipeline",
                "text": "请推进本次任务",
                "workdir": str(workdir),
            },
        )
        assert status == 202, body
        turn_id = body["turn_id"]

        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed", detail.get("error_message")
        # 入口身份 = 第一候选；切换不改写
        assert detail["provider"] == "kimi"
        # 最终回复 = 下游步骤的产物
        assert detail["response"] == "收尾汇总完成"

        jobs = (
            await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs")
        )[1]["items"]
        assert [job["step_id"] for job in jobs] == ["work", "work", "done"]
        first, second, done_job = jobs
        # 尝试链：attempt_no / previous_job_id 经 HTTP API 透传
        assert first["provider"] == "kimi" and first["status"] == "error"
        assert first["attempt_no"] == 1 and first["previous_job_id"] is None
        assert "insufficient quota" in (first["error_message"] or "")
        assert second["provider"] == "codex" and second["status"] == "completed"
        assert second["attempt_no"] == 2 and second["previous_job_id"] == first["job_id"]
        assert done_job["status"] == "completed"
        # 失败尝试的正文不进产物：work.step_response 只有接手尝试的正文
        status, arts = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts"
        )
        by_name = {item["name"]: item["content"] for item in arts["items"]}
        assert by_name["work.step_response"] == "已核对前任记录与工作目录，工作完成"
        assert "半成品" not in by_name["work.step_response"]

        # 接手尝试的提示词保存了接续说明块（job 行 = 下发全文，走库内排障）
        stored = await pod.store.get_job(second["job_id"])
        prompt_json = stored["prompt_json"]
        assert "# Continuation Note" in prompt_json
        assert f"Its job ID is {first['job_id']}" in prompt_json
        assert f"/api/sessions/{session_id}/turns/{turn_id}/jobs/{first['job_id']}" in prompt_json
        # 第一次尝试的提示词没有接续说明
        stored_first = await pod.store.get_job(first["job_id"])
        assert "# Continuation Note" not in stored_first["prompt_json"]

        # 接手 provider 的核查报告：按说明回查 podium 成功，工作目录里前任半成品仍在
        report = json.loads((workdir / "continuation-report.json").read_text(encoding="utf-8"))
        assert report["found_note"] is True
        assert report["previous_job_id"] == first["job_id"]
        assert len(report["checks"]) == 2
        # 地址是绝对形态（提示词带真实 server 地址）；按路径后缀匹配核查结果
        turn_path = f"/api/sessions/{session_id}/turns/{turn_id}"
        job_path = f"{turn_path}/jobs/{first['job_id']}"
        turn_check = next(item for item in report["checks"] if item["path"].endswith(turn_path))
        job_check = next(item for item in report["checks"] if item["path"].endswith(job_path))
        assert turn_check["http_status"] == 200
        assert job_check["http_status"] == 200
        assert job_check["provider"] == "kimi"
        assert job_check["job_status"] == "error"
        assert job_check["attempt_no"] == 1
        assert "partial.txt" in report["workdir_files"]
        # 半成品文件仍在（接手方只核对不清除）
        assert (workdir / "partial.txt").read_text(encoding="utf-8") == "半成品：方案写了一半"
