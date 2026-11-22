"""启动失败后的一次新建 native 会话备用尝试（Issue #289）测试。

故障形态（Issue #289 定位）：agent 会话恢复阶段的响应超过传输层单行上限时
（或任何建立失败），baton 以 exit 4 / startup_timeout 收场，而任务从未开始
执行。行为：同一 turn / 同一步骤内，最多追加一次「同 provider + 新建 native
会话」的尝试——编排步骤作为运行时追加的候选（模板校验仍拒绝重复 provider），
简单 turn 作为一条 previous_job_id 关联的第二 job 行。原需求与附件随原提示词
重发，并附 Fresh Session Note 说明前一次什么都没执行。

覆盖：
- startup_failure_signature 判定矩阵（两种启动失败形态命中；取消 / 执行期
  错误 / 已启动不命中）；
- build_spawn_argv 的 --new-session=true 注入（缺省不注入，普通运行不变）；
- 编排步骤：启动失败 → 追加一次新会话尝试（同 provider、attempt_no 续接、
  previous_job_id 关联、提示词带 Fresh Session Note、首块仍是原任务）；
- 编排步骤：备用尝试再失败 → 不再追加（一次上限）；普通 error（带
  error_code）不触发备用尝试；
- 简单 turn：启动失败 → 第二 job 行（same step 槽位 / 同提示词 / 新会话
  标记），首行保留原错误，turn 以备用结果收尾；用户取消不触发。
"""

from __future__ import annotations

import json

import pytest
import pytest_asyncio
from test_engine import FakeRunner, make_providers_template, run_providers_turn

from baton.app import STARTUP_TIMEOUT_STDOUT_MARKER
from baton.providers.acp.rpc import RESPONSE_LINE_TOO_LARGE_MARKER
from baton.providers.codex.session import RESUME_PHASE_STDOUT_MARKER
from podium.bus import Bus
from podium.conductor.engine import Engine
from podium.conductor.jobs import ActiveTurn, JobOutcome, JobRunner, startup_failure_signature
from podium.conductor.renderer import (
    render_fresh_session_context,
    render_fresh_session_note,
)
from podium.db import Database
from podium.ids import new_turn_id, now_ts
from podium.store import Store
from podium.turn_manager import TurnManager

# 与 baton stdout 契约一致的对账行（reconcile_exit 采集 stdout 后的原样形态）
RESUME_LINE_FAILURE_MESSAGE = (
    f"agent session setup failed: {RESPONSE_LINE_TOO_LARGE_MARKER} the 16777216 byte"
    " stdio read limit: the line was dropped, so the pending requests can never"
    " receive their responses and the connection is closed"
)
SETUP_TIMEOUT_FAILURE_MESSAGE = (
    f"agent session setup failed: {STARTUP_TIMEOUT_STDOUT_MARKER} 120s, giving up"
    f" ({RESUME_PHASE_STDOUT_MARKER})"
)
# 同样的超时，但卡住的阶段不是会话恢复（初始化 / 其它）：不构成恢复失败
SETUP_TIMEOUT_OTHER_PHASE_MESSAGE = (
    f"agent session setup failed: {STARTUP_TIMEOUT_STDOUT_MARKER} 120s, giving up"
    " (phase: initialize)"
)
QUOTA_FAILURE_MESSAGE = "agent session setup failed: insufficient quota for provider kimi"


@pytest_asyncio.fixture
async def store(tmp_path):
    """Storage (closed at test end so the aiosqlite worker thread does not hold the process)."""
    db = Database(tmp_path / "fresh-fallback.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


# ---- startup_failure_signature 判定矩阵 ----


def test_signature_matches_baton_establish_failure_exit4() -> None:
    """baton 恢复失败退出（exit 4、无 error_code、session 未启动、有已存 binding、
    stdout 原因带报告确认的两类稳定标记之一）：命中。"""
    for message in (RESUME_LINE_FAILURE_MESSAGE, SETUP_TIMEOUT_FAILURE_MESSAGE):
        assert (
            startup_failure_signature(
                status="error",
                error_code=None,
                exit_code=4,
                session_started=False,
                resumed_native_session=True,
                failure_message=message,
            )
            is True
        )


def test_signature_rejects_podium_startup_guard() -> None:
    """podium 启动护栏（startup_timeout）：不算恢复失败。

    审查项（Issue #289）：护栏杀死的 baton 没有留下任何失败原因——卡住的可
    能是绑定查询或初始化，恢复请求是否发起过无从确认（报告第 6.1 节要求
    确认恢复失败后才尝试）；即使有已存 binding 也不触发新建会话尝试。
    """
    assert (
        startup_failure_signature(
            status="failed",
            error_code="startup_timeout",
            exit_code=None,
            session_started=False,
            resumed_native_session=True,
        )
        is False
    )


def test_signature_rejects_setup_failures_without_report_markers() -> None:
    """显式建立失败（quota / 登录等，stdout 无标记）：不命中。

    审查项（Issue #289）：报告第 6.1 节明确初始化、登录等错误不应一概按
    恢复响应问题处理；即使有已存 binding 也不触发新建会话尝试。
    """
    for message in (QUOTA_FAILURE_MESSAGE, "agent session setup failed: not logged in"):
        assert (
            startup_failure_signature(
                status="error",
                error_code=None,
                exit_code=4,
                session_started=False,
                resumed_native_session=True,
                failure_message=message,
            )
            is False
        )
    # 采集不到 stdout 原因（两路尾巴全空）时同样不命中
    assert (
        startup_failure_signature(
            status="error",
            error_code=None,
            exit_code=4,
            session_started=False,
            resumed_native_session=True,
            failure_message=None,
        )
        is False
    )


def test_signature_timeout_requires_resume_phase() -> None:
    """超时形态只有在失败阶段是会话恢复时才算恢复失败（审查项：120 秒护栏
    覆盖绑定查询 + 建立会话 + 等待 prompt 整段，光有超时证明不了恢复请求
    发起过；绑定查询失败时 baton 还会按新会话走，绑定存在也证明不了）。"""
    assert (
        startup_failure_signature(
            status="error",
            error_code=None,
            exit_code=4,
            session_started=False,
            resumed_native_session=True,
            failure_message=SETUP_TIMEOUT_FAILURE_MESSAGE,
        )
        is True
    )
    # 同样的超时，卡在初始化 / 未知阶段：不算恢复失败
    for message in (
        SETUP_TIMEOUT_OTHER_PHASE_MESSAGE,
        f"agent session setup failed: {STARTUP_TIMEOUT_STDOUT_MARKER} 120s, giving up",
    ):
        assert (
            startup_failure_signature(
                status="error",
                error_code=None,
                exit_code=4,
                session_started=False,
                resumed_native_session=True,
                failure_message=message,
            )
            is False
        )


def test_signature_rejects_first_ever_start_failure() -> None:
    """首次启动失败（无已存 binding，thread/start）：不命中（是否覆盖待人工确认）。"""
    assert (
        startup_failure_signature(
            status="error",
            error_code=None,
            exit_code=4,
            session_started=False,
            resumed_native_session=False,
            failure_message=RESUME_LINE_FAILURE_MESSAGE,
        )
        is False
    )
    assert (
        startup_failure_signature(
            status="failed",
            error_code="startup_timeout",
            exit_code=None,
            session_started=False,
            resumed_native_session=False,
        )
        is False
    )


def test_signature_rejects_session_already_started() -> None:
    """session 已启动（任务已执行）：一律不命中，哪怕是执行期错误。"""
    assert (
        startup_failure_signature(
            status="error",
            error_code=None,
            exit_code=4,
            session_started=True,
            resumed_native_session=True,
            failure_message=RESUME_LINE_FAILURE_MESSAGE,
        )
        is False
    )
    assert (
        startup_failure_signature(
            status="failed",
            error_code="startup_timeout",
            exit_code=None,
            session_started=True,
            resumed_native_session=True,
        )
        is False
    )


def test_signature_rejects_task_level_errors() -> None:
    """执行期错误（带 error_code / 非 exit4 / cancelled）：不命中。"""
    assert (
        startup_failure_signature(
            status="error",
            error_code="quota_exceeded",
            exit_code=4,
            session_started=False,
            resumed_native_session=True,
            failure_message=RESUME_LINE_FAILURE_MESSAGE,
        )
        is False
    )
    assert (
        startup_failure_signature(
            status="error",
            error_code=None,
            exit_code=None,
            session_started=False,
            resumed_native_session=True,
            failure_message=RESUME_LINE_FAILURE_MESSAGE,
        )
        is False
    )
    assert (
        startup_failure_signature(
            status="cancelled",
            error_code=None,
            exit_code=0,
            session_started=False,
            resumed_native_session=True,
            failure_message=RESUME_LINE_FAILURE_MESSAGE,
        )
        is False
    )
    assert (
        startup_failure_signature(
            status="failed",
            error_code="startup_check_failed",
            exit_code=2,
            session_started=False,
            resumed_native_session=True,
        )
        is False
    )


# ---- build_spawn_argv 的 --new-session 注入 ----


def _ctx(**overrides) -> ActiveTurn:
    base = dict(
        turn_id="tn_1",
        session_id="cs_1",
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "do it"}],
        token="tk",
        created_at=now_ts(),
    )
    base.update(overrides)
    return ActiveTurn(**base)


def test_spawn_argv_omits_new_session_by_default(store) -> None:
    """缺省不注入：普通运行的 argv 与旧版逐字一致。"""
    runner = JobRunner(store=store, bus=Bus(), baton_exec="baton")
    argv = runner.build_spawn_argv(_ctx())
    assert not any(arg.startswith("--new-session") for arg in argv)


def test_spawn_argv_carries_new_session_flag(store) -> None:
    """new_session=True：argv 带 --new-session=true（等号形态，无注入面）。"""
    runner = JobRunner(store=store, bus=Bus(), baton_exec="baton")
    argv = runner.build_spawn_argv(_ctx(new_session=True))
    assert "--new-session=true" in argv


# ---- render_fresh_session_note ----


def test_fresh_session_note_names_failed_job_and_history_entry() -> None:
    """说明前一次什么都没执行 + 给出只读查询入口；独立文本块。"""
    block = render_fresh_session_note(
        previous_job_id="jb_1",
        session_id="cs_1",
        turn_id="tn_1",
        server_base_url="http://127.0.0.1:4099",
    )
    assert block["type"] == "text"
    text = block["text"]
    assert "jb_1" in text
    assert "before anything executed" in text
    assert "/api/sessions/cs_1/turns/tn_1/jobs/jb_1" in text
    # 无进度时不产生 Saved Progress 段
    assert "Saved Progress" not in text


def test_fresh_session_note_carries_progress_section() -> None:
    """带进度节选时，Note 含 Saved Progress 段与原文。"""
    block = render_fresh_session_note(
        previous_job_id="jb_1",
        session_id="cs_1",
        turn_id="tn_1",
        server_base_url="",
        progress_text="partial output of an earlier attempt",
    )
    text = block["text"]
    assert "## Saved Progress So Far" in text
    assert "partial output of an earlier attempt" in text


def test_fresh_session_context_renders_previous_turn_sections() -> None:
    """简单 turn 的上下文块：上一轮输入与最近成功结果分节，无结果时给占位说明。"""
    text = render_fresh_session_context(
        prev_input="the requirement text",
        saved_result="the previous result",
        saved_result_turn_id="tn_12",
    )
    assert "## Task Input From The Previous Turn" in text
    assert "the requirement text" in text
    assert "## Most Recent Saved Result (from turn tn_12)" in text
    assert "the previous result" in text
    without_result = render_fresh_session_context(prev_input="x", saved_result=None)
    assert "(none of the earlier turns produced a result)" in without_result


# ---- 编排步骤：运行时追加一次新会话尝试 ----


@pytest.mark.asyncio
async def test_engine_appends_fresh_session_retry_after_startup_failure(store) -> None:
    """恢复失败（有已存 binding）→ 运行时插入同 provider 的新会话尝试并完成。"""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        # 第一轮：baton 恢复失败退出（exit 4、无 error_code、session 未启动）
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
        # 第二轮（新会话备用）：正常完成
        (["done in a fresh session"], "completed"),
    )
    # 已存 binding：baton 本轮尝试恢复旧 native 会话（Issue #289 的故障形态）
    await store.put_binding("cs_e", "kimi", "sess_old", now_ts(), conversation="a")
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # 只声明了一个候选，却有两行：第二行是运行时追加的同 provider 备用尝试
    assert [j["provider"] for j in jobs] == ["kimi", "kimi"]
    first, second = jobs
    assert first["status"] == "error" and first["attempt_no"] == 1
    assert second["status"] == "completed"
    assert second["attempt_no"] == 2 and second["previous_job_id"] == first["job_id"]
    assert first["step_id"] == second["step_id"] == "a"
    assert first["iteration"] == second["iteration"] == 1
    # 备用尝试的提示词：Fresh Session Note 在原任务之后，原任务仍是首块
    note = render_fresh_session_note(
        previous_job_id=first["job_id"],
        session_id="cs_e",
        turn_id=turn_id,
        server_base_url="",
    )
    first_blocks = json.loads(first["prompt_json"])
    second_blocks = json.loads(second["prompt_json"])
    assert all(block.get("text") != note["text"] for block in first_blocks)
    assert any(block.get("text") == note["text"] for block in second_blocks)
    assert second_blocks[0]["text"] == first_blocks[0]["text"]
    assert "做 A" in second_blocks[0]["text"]


@pytest.mark.asyncio
async def test_engine_no_fresh_session_retry_without_stored_binding(store) -> None:
    """首次启动失败（无已存 binding，thread/start）：不触发新会话尝试。

    审查项（Issue #289 第 4 项）：现有设计只确认了恢复原 thread 失败后的处理；
    首次启动是否也覆盖待人工确认，先按不覆盖实现。
    """
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
        (["never runs"], "completed"),
    )
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 1
    assert jobs[0]["status"] == "error"


@pytest.mark.asyncio
async def test_engine_fresh_session_retry_happens_only_once(store) -> None:
    """备用尝试再次失败：不再追加，步骤按普通失败收场。"""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
    )
    await store.put_binding("cs_e", "kimi", "sess_old", now_ts(), conversation="a")
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "failed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 2  # 一次原尝试 + 一次备用尝试，没有第三行
    assert all(j["provider"] == "kimi" for j in jobs)


@pytest.mark.asyncio
async def test_engine_no_fresh_session_retry_on_task_error(store) -> None:
    """执行期错误（带 error_code）：不触发新会话尝试，走既有候选切换。"""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {"texts": ["first gave up"], "status": "error", "error_code": "quota_exceeded"},
        (["second finished"], "completed"),
    )
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["provider"] for j in jobs] == ["kimi", "codex"]


@pytest.mark.asyncio
async def test_engine_fresh_session_retry_runs_before_other_candidates(store) -> None:
    """新会话尝试紧随失败的候选之后，排在其余 provider 前面。

    审查项（Issue #289）：约定流程是确认启动失败后对同一 provider 新建一次
    会话——若备用尝试排在候选列表末尾，codex 启动失败会先跑 kimi，kimi 成功
    则 codex 的新会话尝试根本不会发生。
    """
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        # 第一家 codex：恢复失败（已有 codex 的 binding）
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
        # 第二次尝试 = codex 的新会话备用：直接完成（kimi 不应再运行）
        (["done in the fresh codex session"], "completed"),
    )
    await store.put_binding("cs_e", "codex", "sess_old", now_ts(), conversation="a")
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "codex"}, {"provider": "kimi"}])
    )
    row = await store.get_turn(turn_id)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # 新会话尝试紧随 codex 之后；kimi 没有运行
    assert [j["provider"] for j in jobs] == ["codex", "codex"]
    assert jobs[1]["attempt_no"] == 2 and jobs[1]["previous_job_id"] == jobs[0]["job_id"]


@pytest.mark.asyncio
async def test_engine_fresh_session_note_carries_saved_progress(store) -> None:
    """新会话提示词带此前已完成工作的节选（审查项：不能只给查询入口）。

    候选顺序 kimi → codex：kimi 先执行并产出部分结果，随后执行期失败（不触发
    新会话尝试）；codex 启动失败触发新会话备用——备用提示词的 Fresh Session
    Note 带 kimi 输出的节选（Saved Progress），原任务仍是首块。
    """

    class OutputOnFailureRunner(FakeRunner):
        """失败尝试同样把 texts 落为 assistant 消息（模拟 agent 在失败前已产出结果）。"""

        async def _execute_once(self, ctx, key):
            rounds = self.scripts.get(key) or []
            spec = rounds[0] if rounds else ([], "completed")
            texts = spec.get("texts", []) if isinstance(spec, dict) else spec[0]
            outcome = await super()._execute_once(ctx, key)
            if outcome.status != "completed":
                for text in texts:
                    await self.store.insert_message(
                        turn_id=ctx.turn_id,
                        session_id=ctx.session_id,
                        message_id=f"m_fail_{ctx.job_id}_{id(text)}",
                        role="assistant",
                        origin="agent",
                        content_blocks=[{"type": "text", "text": text}],
                        content_text=text,
                        started_at=now_ts(),
                        ended_at=now_ts(),
                        job_id=ctx.job_id,
                    )
            return outcome

    runner = OutputOnFailureRunner(store)
    runner.script(
        "step",
        "a",
        # kimi：先产出部分结果，再以执行期错误收场（带 error_code，不触发备用）
        {"texts": ["partial work from kimi"], "status": "error", "error_code": "quota_exceeded"},
        # codex：恢复失败 → 触发一次新会话备用
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
        # codex 新会话备用：完成
        (["done by the fresh codex session"], "completed"),
    )
    await store.put_binding("cs_e", "codex", "sess_old", now_ts(), conversation="a")
    turn_id = await run_providers_turn(
        store, runner, make_providers_template([{"provider": "kimi"}, {"provider": "codex"}])
    )
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["provider"] for j in jobs] == ["kimi", "codex", "codex"]
    fallback_blocks = json.loads(jobs[2]["prompt_json"])
    note_blocks = [b.get("text", "") for b in fallback_blocks]
    joined = "\n".join(note_blocks)
    assert "## Saved Progress So Far" in joined
    assert "partial work from kimi" in joined
    # 原任务（做 A）仍是首块内容
    assert "做 A" in fallback_blocks[0]["text"]
    # 前两个尝试的提示词都不带 Saved Progress（只有新会话备用带）
    assert "## Saved Progress So Far" not in json.loads(jobs[0]["prompt_json"]).__str__()
    assert "## Saved Progress So Far" not in json.loads(jobs[1]["prompt_json"]).__str__()


@pytest.mark.asyncio
async def test_engine_fresh_session_prompt_appends_original_requirement(store) -> None:
    """步骤未声明原需求输入时，新会话备用提示词补入原需求文本与附件段。

    审查项（Issue #289）：新 thread 不继承原生 context，必须拿到原需求与附件，
    不能依赖自行查询。首个尝试的提示词不带该段（避免重复送达）。
    """
    runner = FakeRunner(store)
    runner.script(
        "step",
        "a",
        {
            "texts": [],
            "status": "error",
            "exit_code": 4,
            "error_message": RESUME_LINE_FAILURE_MESSAGE,
        },
        (["done in the fresh session"], "completed"),
    )
    turn_id = new_turn_id()
    session_id = "cs_req"
    requirement_blocks = [
        {"type": "text", "text": "the user's original requirement"},
        {"type": "resource_link", "uri": "file:///req/notes.md"},
    ]
    await store.insert_session(session_id=session_id, created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="kimi",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=requirement_blocks,
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        original_requirement_turn_id=turn_id,
    )
    await store.put_binding(session_id, "kimi", "sess_old", now_ts(), conversation="a")
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.on_submit = engine.resolve_output_submit
    if runner.submit_value is None:
        runner.submit_value = FakeRunner.AUTO_SUBMIT
    await engine.run_turn(
        turn_id=turn_id,
        session_id=session_id,
        template=make_providers_template([{"provider": "kimi"}]),
        workdir="/tmp/x",
        prompt_blocks=requirement_blocks,
        default_provider="kimi",
    )
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["provider"] for j in jobs] == ["kimi", "kimi"]
    first_text = "\n".join(b.get("text", "") for b in json.loads(jobs[0]["prompt_json"]))
    second_text = "\n".join(b.get("text", "") for b in json.loads(jobs[1]["prompt_json"]))
    # 首个尝试不带补入段；备用尝试带原需求文本与附件路径
    assert "# Additional Input: Original Requirement" not in first_text
    assert "# Additional Input: Original Requirement" in second_text
    assert "the user's original requirement" in second_text
    assert "file:///req/notes.md" in second_text


# ---- 简单 turn：第二 job 行的新会话尝试 ----


class RowWritingRunner:
    """Scripted runner: writes each round's terminal state into the job row (like
    the real reconcile does) and returns the matching outcome."""

    # TurnManager reads the spawn-injected server address off its runner
    server_base_url = "http://127.0.0.1:4099"

    def __init__(self, store: Store, rounds: list[dict]) -> None:
        self.store = store
        self.rounds = list(rounds)
        self.contexts: list[ActiveTurn] = []

    async def run_job(self, ctx, *, retry_decider=None) -> JobOutcome:
        self.contexts.append(ctx)
        spec = (
            self.rounds.pop(0)
            if self.rounds
            else {
                "status": "completed",
                "error_code": None,
                "exit_code": 0,
            }
        )
        if ctx.job_id is not None:
            await self.store.update_job(
                ctx.job_id,
                status=spec["status"],
                error_code=spec.get("error_code"),
                exit_code=spec.get("exit_code"),
                error_message=spec.get("error_message"),
                finished_at=now_ts(),
            )
        return JobOutcome(
            status=spec["status"],
            error_code=spec.get("error_code"),
            exit_code=spec.get("exit_code"),
        )


async def _make_simple_turn(store: Store) -> ActiveTurn:
    """一 条 pending 的简单 turn（session + turn + 隐式 _main job 行）及其执行上下文。"""
    session_id = "cs_fresh"
    turn_id = new_turn_id()
    job_id = "jb_main_1"
    await store.insert_session(session_id=session_id, created_at=now_ts())
    prompt_blocks = [{"type": "text", "text": "the original user task"}]
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=prompt_blocks,
        status="pending",
        created_at=now_ts(),
    )
    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind="step",
        step_id="_main",
        iteration=1,
        seq=1,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_json=json.dumps(prompt_blocks, ensure_ascii=False),
        status="pending",
        created_at=now_ts(),
    )
    return ActiveTurn(
        turn_id=turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=prompt_blocks,
        token="tk_1",
        created_at=now_ts(),
        job_id=job_id,
        job_provider="codex",
    )


@pytest.mark.asyncio
async def test_simple_turn_fresh_session_fallback_creates_linked_row(store) -> None:
    """恢复失败 → 第二 job 行（previous_job_id 关联、new_session），turn 以备用结果收尾。

    本会话没有前一轮 turn：备用提示词以本 turn 的用户输入为首块，并重新装配
    附件段与环境提示（job 行 = 送达全文）。已存 binding 表示本轮是恢复旧
    native 会话（Issue #289 确认的故障形态）。
    """
    ctx = await _make_simple_turn(store)
    await store.put_binding(ctx.session_id, "codex", "sess_old", now_ts())
    manager = TurnManager(store=store, bus=Bus(), baton_exec="baton")
    manager._runner = RowWritingRunner(  # noqa: SLF001 - unit wiring
        store,
        [
            {
                "status": "error",
                "error_code": None,
                "exit_code": 4,
                "error_message": RESUME_LINE_FAILURE_MESSAGE,
            },
            {"status": "completed", "error_code": None, "exit_code": 0},
        ],
    )
    manager._active.setdefault(ctx.session_id, set()).add(ctx)  # noqa: SLF001
    manager._tokens[ctx.token] = ctx  # noqa: SLF001
    await manager._run_turn(ctx)  # noqa: SLF001 - unit wiring

    jobs = await store.list_jobs_by_turn(ctx.turn_id)
    assert len(jobs) == 2
    first, second = jobs
    # 首行保留第一次失败的原样（含原提示词）
    assert first["job_id"] == ctx.job_id
    assert first["status"] == "error" and first["exit_code"] == 4
    # 第二行是关联的新会话尝试：同 step 槽位、attempt 续接
    assert second["previous_job_id"] == first["job_id"]
    assert second["attempt_no"] == 1  # (None or 0) + 1
    assert second["status"] == "completed"
    assert second["step_id"] == first["step_id"] == "_main"
    assert second["seq"] == first["seq"] == 1
    assert second["provider"] == "codex"
    # 备用提示词：用户输入仍是首块（技能分词读首块），重新装配了环境提示
    second_blocks = json.loads(second["prompt_json"])
    assert second_blocks[0]["text"] == "the original user task"
    assert "Extra Execution Environment Info" in second["prompt_json"]
    assert second["prompt_json"] != first["prompt_json"]
    # 执行上下文：第二次 run_job 携带 new_session，且以新 job_id 执行
    assert len(manager._runner.contexts) == 2  # noqa: SLF001
    assert manager._runner.contexts[0].new_session is False  # noqa: SLF001
    assert manager._runner.contexts[1].new_session is True  # noqa: SLF001
    assert manager._runner.contexts[1].job_id == second["job_id"]  # noqa: SLF001
    assert manager._runner.contexts[1].prompt_blocks[0]["text"] == "the original user task"  # noqa: SLF001
    # turn 终态取备用尝试的结果
    turn = await store.get_turn(ctx.turn_id)
    assert turn["status"] == "completed"
    # 活动注册表换到了备用上下文上（旧上下文已移除，无悬挂）
    assert manager._tokens.get(ctx.token) is None  # noqa: SLF001


@pytest.mark.asyncio
async def test_simple_turn_fallback_prompt_carries_previous_turn_context(store) -> None:
    """续接输入（again）启动失败 → 备用提示词补入上一轮的输入、结果与附件段。

    审查项（Issue #289）：新 thread 只收到 again 无法继续任务；上一轮的输入
    （原需求）与已保存进度必须随提示词送达，当前输入保持首块。
    """
    session_id = "cs_fresh2"
    turn_id = new_turn_id()
    job_id = "jb_main_2"
    prev_turn_id = new_turn_id()
    await store.insert_session(session_id=session_id, created_at=now_ts())
    # 上一轮：完整需求 + 附件占位块，且有已保存的结果
    prev_blocks = [
        {"type": "text", "text": "the full original requirement"},
        {"type": "resource_link", "uri": "file:///task/brief.md"},
    ]
    await store.insert_turn(
        turn_id=prev_turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=prev_blocks,
        status="completed",
        created_at=now_ts(),
    )
    # 上一轮的已保存结果（终态写入随 update_turn，finalize 同源）
    await store.update_turn(
        prev_turn_id, status="completed", response_text="the saved progress from the previous turn"
    )
    # 本轮：续接输入 again（启动失败）
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "again"}],
        status="pending",
        created_at=now_ts(),
    )
    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind="step",
        step_id="_main",
        iteration=1,
        seq=1,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_json=json.dumps([{"type": "text", "text": "again"}], ensure_ascii=False),
        status="pending",
        created_at=now_ts(),
    )
    ctx = ActiveTurn(
        turn_id=turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "again"}],
        token="tk_2",
        created_at=now_ts(),
        job_id=job_id,
        job_provider="codex",
    )
    # 已存 binding：本轮（again）尝试恢复上一轮的 codex 会话
    await store.put_binding(session_id, "codex", "sess_old", now_ts())
    manager = TurnManager(store=store, bus=Bus(), baton_exec="baton")
    manager._runner = RowWritingRunner(  # noqa: SLF001 - unit wiring
        store,
        [
            {
                "status": "error",
                "error_code": None,
                "exit_code": 4,
                "error_message": RESUME_LINE_FAILURE_MESSAGE,
            },
            {"status": "completed", "error_code": None, "exit_code": 0},
        ],
    )
    manager._active.setdefault(session_id, set()).add(ctx)  # noqa: SLF001
    manager._tokens[ctx.token] = ctx  # noqa: SLF001
    await manager._run_turn(ctx)  # noqa: SLF001 - unit wiring

    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 2
    second = jobs[1]
    second_blocks = json.loads(second["prompt_json"])
    texts = [b.get("text", "") for b in second_blocks]
    # 首块仍是本 turn 的续接输入（技能分词读首块）
    assert texts[0] == "again"
    joined = "\n".join(texts)
    # 上一轮的原需求输入、已保存结果、上下文说明与附件路径都随提示词送达
    assert "# Context From The Previous Turns" in joined
    assert "the full original requirement" in joined
    assert "the saved progress from the previous turn" in joined
    assert "file:///task/brief.md" in joined
    turn = await store.get_turn(turn_id)
    assert turn["status"] == "completed"


@pytest.mark.asyncio
async def test_simple_turn_fallback_result_skips_resultless_turn(store) -> None:
    """生产故障形态（Issue #289 截图）：12 完成 → 13 恢复失败（无结果）→ 14 again。

    紧邻的上一轮（13）自己就是恢复失败、拿不出结果；备用提示词的任务输入取
    自 13，最近成功结果必须向前跳过 13、取自 12（审查项：不能只读紧邻一轮）。
    """
    session_id = "cs_fresh3"
    turn_id = new_turn_id()  # 第 14 轮（本轮，again）
    job_id = "jb_main_3"
    failed_turn_id = new_turn_id()  # 第 13 轮（恢复失败，无结果）
    done_turn_id = new_turn_id()  # 第 12 轮（完成，有结果）
    await store.insert_session(session_id=session_id, created_at=now_ts())
    # 第 12 轮：完成，留下已保存结果
    await store.insert_turn(
        turn_id=done_turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "the task requirement with files"}],
        status="completed",
        created_at=now_ts(),
    )
    await store.update_turn(done_turn_id, status="completed", response_text="turn 12 saved result")
    # 第 13 轮：恢复失败（无任何结果）
    await store.insert_turn(
        turn_id=failed_turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "the full requirement from turn 13"}],
        status="error",
        created_at=now_ts(),
    )
    # 第 14 轮：again（本轮，恢复失败）
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "again"}],
        status="pending",
        created_at=now_ts(),
    )
    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind="step",
        step_id="_main",
        iteration=1,
        seq=1,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_json=json.dumps([{"type": "text", "text": "again"}], ensure_ascii=False),
        status="pending",
        created_at=now_ts(),
    )
    ctx = ActiveTurn(
        turn_id=turn_id,
        session_id=session_id,
        provider="codex",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "again"}],
        token="tk_3",
        created_at=now_ts(),
        job_id=job_id,
        job_provider="codex",
    )
    await store.put_binding(session_id, "codex", "sess_old", now_ts())
    manager = TurnManager(store=store, bus=Bus(), baton_exec="baton")
    manager._runner = RowWritingRunner(  # noqa: SLF001 - unit wiring
        store,
        [
            {
                "status": "error",
                "error_code": None,
                "exit_code": 4,
                "error_message": RESUME_LINE_FAILURE_MESSAGE,
            },
            {"status": "completed", "error_code": None, "exit_code": 0},
        ],
    )
    manager._active.setdefault(session_id, set()).add(ctx)  # noqa: SLF001
    manager._tokens[ctx.token] = ctx  # noqa: SLF001
    await manager._run_turn(ctx)  # noqa: SLF001 - unit wiring

    jobs = await store.list_jobs_by_turn(turn_id)
    assert len(jobs) == 2
    second_blocks = json.loads(jobs[1]["prompt_json"])
    joined = "\n".join(b.get("text", "") for b in second_blocks)
    # 任务输入取自紧邻的 13 轮；最近成功结果跳过 13、取自 12（带来源 turn id）
    assert "the full requirement from turn 13" in joined
    assert "turn 12 saved result" in joined
    assert f"(from turn {done_turn_id})" in joined
    assert "## Task Input From The Previous Turn" in joined
    turn = await store.get_turn(turn_id)
    assert turn["status"] == "completed"


@pytest.mark.asyncio
async def test_simple_turn_no_fallback_on_task_error(store) -> None:
    """执行期错误：不触发新会话尝试，turn 按失败收场（旧行为不变）。"""
    ctx = await _make_simple_turn(store)
    manager = TurnManager(store=store, bus=Bus(), baton_exec="baton")
    manager._runner = RowWritingRunner(  # noqa: SLF001 - unit wiring
        store,
        [{"status": "error", "error_code": "quota_exceeded", "exit_code": None}],
    )
    manager._active.setdefault(ctx.session_id, set()).add(ctx)  # noqa: SLF001
    manager._tokens[ctx.token] = ctx  # noqa: SLF001
    await manager._run_turn(ctx)  # noqa: SLF001 - unit wiring

    jobs = await store.list_jobs_by_turn(ctx.turn_id)
    assert len(jobs) == 1
    turn = await store.get_turn(ctx.turn_id)
    assert turn["status"] == "error"
    assert turn["error_code"] == "quota_exceeded"


@pytest.mark.asyncio
async def test_simple_turn_no_fallback_after_user_cancel(store) -> None:
    """用户取消（stop_requested）：不触发新会话尝试。"""
    ctx = await _make_simple_turn(store)
    manager = TurnManager(store=store, bus=Bus(), baton_exec="baton")
    runner = RowWritingRunner(
        store,
        [{"status": "error", "error_code": None, "exit_code": 4}],
    )
    manager._runner = runner  # noqa: SLF001 - unit wiring
    ctx.stop_requested = True
    manager._active.setdefault(ctx.session_id, set()).add(ctx)  # noqa: SLF001
    manager._tokens[ctx.token] = ctx  # noqa: SLF001
    await manager._run_turn(ctx)  # noqa: SLF001 - unit wiring

    jobs = await store.list_jobs_by_turn(ctx.turn_id)
    assert len(jobs) == 1
    assert len(runner.contexts) == 1
