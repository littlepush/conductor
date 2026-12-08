"""Test codex session module."""

import json
import sys
from pathlib import Path

import pytest

from baton.catalog import ProviderEntry, StartupCheckError
from baton.events import (
    EVENT_ERROR,
    EVENT_HUMAN_REQUEST,
    EVENT_HUMAN_REQUEST_CLOSED,
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    EVENT_USAGE,
)
from baton.metadata.codex_rpc import CodexRpcCollector
from baton.providers.base import Binding, TurnContext
from baton.providers.codex.session import CodexProvider
from baton.providers.human_request import (
    DECLINE_TEXT,
    KIND_QUESTION,
    normalize_codex_async_questions,
)

TESTS_DIR = Path(__file__).parent
FAKE_APP = TESTS_DIR / "fake_agent" / "codex_app.py"
SCENARIOS = TESTS_DIR / "fixtures" / "codex_scenarios"
PROMPT = [{"type": "text", "text": "test prompt"}]


@pytest.fixture(scope="module")
def codex_shim(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Codex shim."""
    shim_dir = tmp_path_factory.mktemp("codex_shim")
    shim = shim_dir / "codex"
    shim.write_text(
        "#!/usr/bin/env python3\n"
        "import runpy\n"
        f"runpy.run_path({str(FAKE_APP)!r}, run_name='__main__')\n",
        encoding="utf-8",
    )
    shim.chmod(0o755)
    return shim


def make_provider(scenario: str, shim: Path) -> CodexProvider:
    """Make provider."""
    entry = ProviderEntry(
        name="codex",
        mode="codex",
        command=str(shim),
        args=["app-server", "--script", str(SCENARIOS / scenario)],
        compat_patch="none",
        metadata_collectors=("codex-rpc",),
        auth_probe="codex",
    )
    return CodexProvider(entry)


async def run_turn(
    provider: CodexProvider,
    workdir: str,
    binding: Binding | None,
    blocks: list[dict] | None = None,
) -> tuple[object, list]:
    """Run turn."""
    session = await provider.open_session(workdir, binding)
    turn = TurnContext(session_id="cs_1", provider="codex")
    events: list = []
    async for event in session.prompt(turn, blocks or PROMPT):
        events.append(event)
    await session.close()
    return session, events


def read_markers(workdir: str) -> list[str]:
    path = Path(workdir) / "codex_markers.txt"
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8").splitlines()


@pytest.fixture
def workdir(tmp_path: Path) -> str:
    """Workdir."""
    return str(tmp_path)


@pytest.mark.asyncio
async def test_new_flow_end_to_end(workdir: str, codex_shim: Path) -> None:
    """Test that new flow end to end."""
    provider = make_provider("codex_basic_turn.jsonl", codex_shim)
    await provider.start()
    session, events = await run_turn(provider, workdir, Binding(None))

    assert session.resumed == "new"
    assert session.agent_session_id == "thread_fake_1"
    assert session.agent_info.agent_name == "codex"
    assert session.agent_info.agent_version == "0.167.0-test"
    assert events[0].event == EVENT_TURN_STARTED
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    usage = events[-1].data["usage"]
    assert usage == {
        "usage_schema_version": 2,
        "input_tokens": 46,
        "output_tokens": 8,
        "cache_read_tokens": 50,
        "cache_write_tokens": 4,
        "reasoning_output_tokens": 2,
        "total_tokens": 110,
        "usage_status": "complete",
        "usage_error": None,
        "used": 110,
        "size": 272000,
    }

    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assistant_texts = [
        (e.data["role"], e.data["content"]["text"]) for e in chunks if e.data["role"] == "assistant"
    ]
    assert ("assistant", "hello") in assistant_texts

    assert assistant_texts.count(("assistant", "hello")) == 1
    reasoning = [e for e in chunks if e.data["role"] == "reasoning"]
    assert reasoning and reasoning[0].data["content"]["text"] == "think"

    tools = [e for e in events if e.event == EVENT_TOOL_CALL]

    assert tools[0].data["title"] == "Bash"
    final_tool = [t for t in tools if t.data["tool_call_id"] == "c1"][-1]
    assert final_tool.data["status"] == "completed"
    assert final_tool.data["action"] == "read_file"

    usage_events = [e for e in events if e.event == EVENT_USAGE]
    assert usage_events and usage_events[-1].data["used"] == 110


@pytest.mark.asyncio
async def test_managed_token_rejection_has_public_error_code(
    workdir: str, codex_shim: Path, monkeypatch
) -> None:
    monkeypatch.setenv("CONDUCTOR_MANAGED_AUTH_MODE", "token")
    provider = make_provider("codex_auth_rejected.jsonl", codex_shim)
    await provider.start()
    _session, events = await run_turn(provider, workdir, Binding(None))

    error = next(event for event in events if event.event == EVENT_ERROR)
    assert error.data == {
        "code": "provider_auth_failed",
        "message": "the provider rejected the managed API token",
        "recoverable": False,
    }
    assert events[-1].data["stop_reason"] == "error"


@pytest.mark.asyncio
async def test_resume_flow_binding(workdir: str, codex_shim: Path) -> None:
    """Test that resume flow binding."""
    provider = make_provider("codex_resume_interrupt.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding("thread_prev_1"))
    assert session.resumed == "resume"
    assert session.agent_session_id == "thread_prev_1"
    await session.close()


@pytest.mark.asyncio
async def test_delayed_resume_usage_precedes_current_turn_usage(
    workdir: str, codex_shim: Path
) -> None:
    """Queue order separates a delayed resume snapshot from current-turn usage."""

    provider = make_provider("codex_resume_usage.jsonl", codex_shim)
    await provider.start()
    session, events = await run_turn(provider, workdir, Binding("thread_prev_1"))
    assert session.resumed == "resume"
    usage = events[-1].data["usage"]
    assert usage["usage_status"] == "complete"
    assert usage["total_tokens"] == 130
    assert usage["input_tokens"] == 20
    assert usage["cache_read_tokens"] == 80
    assert usage["output_tokens"] == 20
    assert usage["reasoning_output_tokens"] == 10


@pytest.mark.asyncio
async def test_cancel_via_interrupt(workdir: str, codex_shim: Path) -> None:
    """Test that cancel via interrupt."""
    provider = make_provider("codex_resume_interrupt.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding("thread_prev_1"))
    turn = TurnContext(session_id="cs_1", provider="codex")

    async def cancel_soon() -> None:
        import asyncio

        await asyncio.sleep(0.2)
        await session.cancel()

    import asyncio

    task = asyncio.create_task(cancel_soon())
    events = [event async for event in session.prompt(turn, PROMPT)]
    await task
    await session.close()

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "cancelled"
    assert "turn/interrupt" in read_markers(workdir)


@pytest.mark.asyncio
async def test_human_request_answer_roundtrip(workdir: str, codex_shim: Path) -> None:
    """Test that human request answer roundtrip."""
    provider = make_provider("codex_question.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="codex")

    async def decide_soon() -> None:
        import asyncio

        for _ in range(100):
            await asyncio.sleep(0.05)
            pending = session._human_gate.pending_questions()
            if pending:
                resolved = session.resolve_human_request(
                    pending[0].request_id, "answer", "private network", "", None
                )
                assert resolved
                return
        pytest.fail(
            "3 snow blue orchid elm with cliff birch frost gold during linden birch marsh wood"
        )

    import asyncio

    task = asyncio.create_task(decide_soon())
    events = [event async for event in session.prompt(turn, PROMPT)]
    await task
    await session.close()

    requests = [e for e in events if e.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    payload = requests[0].data
    assert payload["kind"] == KIND_QUESTION
    assert payload["tool_call_id"] == "qi_1"
    assert payload["options"] == ["private network", "public network"]

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK and e.data["role"] == "assistant"]
    assert any(e.data["content"]["text"] == "grove stone rose meadow continue" for e in chunks)

    captured = [line for line in read_markers(workdir) if line.startswith("__captured__question:")]
    assert captured, "fake app stone ridge rain snow"
    answers = json.loads(captured[0].split(":", 1)[1])
    assert answers == {"answers": {"q0": {"answers": ["private network"]}}}


@pytest.mark.asyncio
async def test_question_self_resolved_by_item_terminal(workdir: str, codex_shim: Path) -> None:
    """Test that question self resolved by item terminal."""
    provider = make_provider("codex_question_self_resolved.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    requests = [e for e in events if e.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    closed = [e for e in events if e.event == EVENT_HUMAN_REQUEST_CLOSED]
    assert len(closed) == 1
    assert closed[0].data["reason"] == "agent_self_resolved"
    assert closed[0].data["request_id"] == requests[0].data["request_id"]

    assert events[-1].event == EVENT_TURN_FINISHED

    captured = [line for line in read_markers(workdir) if line.startswith("__captured__question2:")]
    assert captured
    answers = json.loads(captured[0].split(":", 1)[1])
    assert answers == {"answers": {"q0": {"answers": []}}}


@pytest.mark.asyncio
async def test_turn_start_ladder_degrades_effort(workdir: str, codex_shim: Path) -> None:
    """Test that turn start ladder degrades effort."""
    provider = make_provider("codex_reject_then_ok.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(
        workdir, Binding(None), thought_level="ultra", model="gpt-6.1-sol"
    )
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    assert events[-1].event == EVENT_TURN_FINISHED
    assert session.thought_level_apply_error is not None
    assert "thought_level_apply_failed" in session.thought_level_apply_error
    assert session.model_apply_error is None

    attempts = [line for line in read_markers(workdir) if line.startswith("turn/start:")]
    assert len(attempts) == 1
    assert "effort=None" in attempts[0]
    assert "model=gpt-6.1-sol" in attempts[0]


@pytest.mark.asyncio
async def test_turn_start_strips_provider_prefix_from_model(workdir: str, codex_shim: Path) -> None:
    """Test that turn start strips provider prefix from model."""
    provider = make_provider("codex_basic_turn.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None), model="openai/gpt-5.6-sol")
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] != "error"
    attempts = [line for line in read_markers(workdir) if line.startswith("turn/start:")]
    assert len(attempts) == 1

    assert "model=gpt-5.6-sol" in attempts[0]


def test_native_model_id_variants() -> None:
    """Test that native model id variants."""
    from baton.providers.codex.session import _native_model_id

    assert _native_model_id("openai/gpt-5.6-sol") == "gpt-5.6-sol"
    assert _native_model_id("gpt-5.6-sol") == "gpt-5.6-sol"

    assert _native_model_id("account:plan/gpt-x") == "gpt-x"


def test_managed_codex_args_pin_token_endpoint() -> None:
    """Managed Codex receives explicit endpoint and token-source overrides."""

    from baton.providers.codex.session import managed_codex_args

    args = managed_codex_args(
        {
            "CONDUCTOR_MANAGED_AUTH_MODE": "token",
            "CONDUCTOR_MANAGED_PROVIDER": "codex",
            "CONDUCTOR_MANAGED_BASE_URL": "https://llm.example.test/v1",
            "CONDUCTOR_MANAGED_MODEL": "gpt-enterprise",
            "CONDUCTOR_MANAGED_PROTOCOL": "openai_responses",
        }
    )

    values = [args[index + 1] for index, value in enumerate(args[:-1]) if value == "-c"]
    assert 'model_provider="enterprise"' in values
    assert 'model="gpt-enterprise"' in values
    assert 'model_providers.enterprise.base_url="https://llm.example.test/v1"' in values
    assert 'model_providers.enterprise.env_key="CONDUCTOR_LLM_API_KEY"' in values
    assert "model_providers.enterprise.requires_openai_auth=false" in values


@pytest.mark.asyncio
async def test_turn_start_sends_sandbox_policy(workdir: str, codex_shim: Path) -> None:
    """Test that turn start sends sandbox policy."""
    provider = make_provider("codex_basic_turn.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    assert events[-1].event == EVENT_TURN_FINISHED
    assert session.sandbox_apply_error is None
    attempts = [line for line in read_markers(workdir) if line.startswith("turn/start:")]
    assert len(attempts) == 1
    assert "sandbox=dangerFullAccess" in attempts[0]


@pytest.mark.asyncio
async def test_turn_start_ladder_degrades_sandbox_policy(workdir: str, codex_shim: Path) -> None:
    """Test that turn start ladder degrades sandbox policy."""
    provider = make_provider("codex_reject_sandbox.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(
        workdir, Binding(None), thought_level="ultra", model="gpt-6.1-sol"
    )
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    assert events[-1].event == EVENT_TURN_FINISHED
    assert session.sandbox_apply_error is not None
    assert "sandbox_apply_failed" in session.sandbox_apply_error
    assert session.thought_level_apply_error is None
    assert session.model_apply_error is None

    attempts = [line for line in read_markers(workdir) if line.startswith("turn/start:")]
    assert len(attempts) == 1
    assert "sandbox=absent" in attempts[0]
    assert "model=gpt-6.1-sol" in attempts[0]
    assert "effort=ultra" in attempts[0]


@pytest.mark.asyncio
async def test_turn_start_all_rejected_errors_out(workdir: str, codex_shim: Path) -> None:
    """Test that turn start all rejected errors out."""
    provider = make_provider("codex_reject_turn_start.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    errors = [e for e in events if e.event == EVENT_ERROR]
    assert errors and "gpt-bad" in errors[0].data["message"]
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "error"


@pytest.mark.asyncio
async def test_process_crash_reports_connection_lost(workdir: str, codex_shim: Path) -> None:
    """Test that process crash reports connection lost."""
    provider = make_provider("codex_crash.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="codex")
    events = [event async for event in session.prompt(turn, PROMPT)]
    await session.close()

    errors = [e for e in events if e.event == EVENT_ERROR]
    assert errors and errors[0].data["code"] == "agent_connection_lost"
    assert events[-1].data["stop_reason"] == "error"


@pytest.mark.asyncio
async def test_agent_param_rejected(workdir: str, codex_shim: Path) -> None:
    """Test that agent param rejected."""
    provider = make_provider("codex_basic_turn.jsonl", codex_shim)
    await provider.start()
    with pytest.raises(StartupCheckError):
        await provider.open_session(workdir, Binding(None), agent="yolo")
    await provider.stop()


@pytest.mark.asyncio
async def test_spawn_args_force_blocking_question(workdir: str, codex_shim: Path) -> None:
    """Test that spawn args force blocking question."""
    provider = make_provider("codex_basic_turn.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    await session.close()
    argv_lines = [m for m in read_markers(workdir) if m.startswith("argv:")]
    assert argv_lines, "fake app ocean wave jade coral"
    argv = json.loads(argv_lines[0][len("argv:") :])
    assert "-c" in argv
    flag_index = argv.index("features.default_mode_request_user_input=true")
    assert argv[flag_index - 1] == "-c"
    assert flag_index < argv.index("--script")


async def _drive_prompt_with_resolve(
    session: object,
    turn: TurnContext,
    action: str,
    choice: str = "",
    text: str = "",
    answers: list | None = None,
) -> list:
    """Drive prompt with resolve."""
    import asyncio

    async def decide_soon() -> None:
        for _ in range(200):
            await asyncio.sleep(0.05)
            pending = session._human_gate.pending_questions()
            if pending:
                resolved = session.resolve_human_request(
                    pending[0].request_id, action, choice, text, answers
                )
                assert resolved
                return
        pytest.fail(
            "10 snow blue orchid elm with cliff birch frost gold during linden birch marsh wood"
        )

    task = asyncio.create_task(decide_soon())
    events = [event async for event in session.prompt(turn, PROMPT)]
    await task
    return events


def _chunk_texts(events: list, role: str) -> list[str]:
    return [
        e.data["content"]["text"]
        for e in events
        if e.event == EVENT_MESSAGE_CHUNK
        and e.data["role"] == role
        and isinstance(e.data.get("content"), dict)
    ]


@pytest.mark.asyncio
async def test_async_question_answer_roundtrip(workdir: str, codex_shim: Path) -> None:
    """Test that async question answer roundtrip."""
    provider = make_provider("codex_async_question.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    events = await _drive_prompt_with_resolve(
        session, TurnContext(session_id="cs_1", provider="codex"), "answer", "A"
    )
    await session.close()

    requests = [e for e in events if e.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    payload = requests[0].data
    assert payload["kind"] == KIND_QUESTION
    assert payload["tool_call_id"] == "call_aq1"
    assert payload["questions"][0]["question"] == "select A or B?"
    assert payload["questions"][0]["options"] == ["A", "B"]

    assert not any("select A or B" in t for t in _chunk_texts(events, "assistant"))

    markers = read_markers(workdir)
    assert "turn/interrupt" in markers
    assert len([m for m in markers if m.startswith("turn/start:")]) == 2
    assert any(m.startswith("turn_input:turn_fake_2:A") for m in markers)

    assert _chunk_texts(events, "user") == ["A"]
    finishes = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert len(finishes) == 1
    assert finishes[0].data["stop_reason"] == "end_turn"

    assert "wind willow wave vale continue" in "".join(_chunk_texts(events, "assistant"))
    # Usage merge: each native round contributes only its cumulative snapshot delta.
    usage = finishes[0].data["usage"]
    assert usage["input_tokens"] == 150
    assert usage["output_tokens"] == 15
    assert usage["total_tokens"] == 165
    assert usage["usage_schema_version"] == 2
    assert usage["usage_status"] == "complete"


@pytest.mark.asyncio
async def test_async_question_decline_uses_fixed_text(workdir: str, codex_shim: Path) -> None:
    """Test that async question decline uses fixed text."""
    provider = make_provider("codex_async_question.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    events = await _drive_prompt_with_resolve(
        session, TurnContext(session_id="cs_1", provider="codex"), "decline"
    )
    await session.close()

    assert _chunk_texts(events, "user") == [DECLINE_TEXT]
    assert any(
        m.startswith(f"turn_input:turn_fake_2:{DECLINE_TEXT}") for m in read_markers(workdir)
    )
    finishes = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert finishes[0].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_async_question_terminates_as_cancelled(workdir: str, codex_shim: Path) -> None:
    """Test that async question terminates as cancelled."""
    provider = make_provider("codex_async_question.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    events = await _drive_prompt_with_resolve(
        session, TurnContext(session_id="cs_1", provider="codex"), "terminate"
    )
    await session.close()

    assert _chunk_texts(events, "user") == []
    markers = read_markers(workdir)
    assert len([m for m in markers if m.startswith("turn/start:")]) == 1
    assert not any(m.startswith("turn_input:turn_fake_2") for m in markers)
    finishes = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert len(finishes) == 1
    assert finishes[0].data["stop_reason"] == "cancelled"


@pytest.mark.asyncio
async def test_async_question_natural_completion_skips_interrupt(
    workdir: str, codex_shim: Path
) -> None:
    """Test that async question natural completion skips interrupt."""
    provider = make_provider("codex_async_question_natural.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    events = await _drive_prompt_with_resolve(
        session, TurnContext(session_id="cs_1", provider="codex"), "answer", "continue"
    )
    await session.close()

    markers = read_markers(workdir)
    assert len([m for m in markers if m.startswith("turn/start:")]) == 2
    assert _chunk_texts(events, "user") == ["continue"]
    finishes = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert len(finishes) == 1
    assert finishes[0].data["stop_reason"] == "end_turn"
    assert "cliff sun vale iris after resume" in "".join(_chunk_texts(events, "assistant"))


@pytest.mark.asyncio
async def test_async_question_double_items_merge(workdir: str, codex_shim: Path) -> None:
    """Test that async question double items merge."""
    provider = make_provider("codex_async_question_double.jsonl", codex_shim)
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    events = await _drive_prompt_with_resolve(
        session,
        TurnContext(session_id="cs_1", provider="codex"),
        "answer",
        answers=[{"choice": "First"}, {"choice": "No"}],
    )
    await session.close()

    requests = [e for e in events if e.event == EVENT_HUMAN_REQUEST]
    assert len(requests) == 1
    questions = requests[0].data["questions"]
    assert [q["question"] for q in questions] == [
        "Which task should run first?",
        "Should the result be archived?",
    ]
    assert _chunk_texts(events, "user") == [
        "Which task should run fi: First\nShould the result be arc: No"
    ]
    finishes = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert finishes[0].data["stop_reason"] == "end_turn"
    assert "Both answers were received" in "".join(_chunk_texts(events, "assistant"))


def test_normalize_async_questions_edges() -> None:
    """Test that normalize async questions edges."""
    request = normalize_codex_async_questions(
        [
            {
                "item_id": "call_x",
                "questions": [
                    {
                        "title": "",
                        "options": ["with title reed orchid maple fog with sand sky cedar elm"],
                    },
                    {
                        "title": "Choose a deployment mode",
                        "options": ["Local", "", "Remote"],
                    },
                ],
            }
        ],
        "hr_1",
    )
    assert [q.question for q in request.questions] == ["Choose a deployment mode"]
    assert request.questions[0].options == ("Local", "Remote")
    assert request.title == "Choose a deployment mode"
    assert request.tool_call_id == "call_x"
    empty = normalize_codex_async_questions([], "hr_2")
    assert empty.questions == ()
    assert empty.title == "codex question"


def test_parse_model_entry_with_efforts() -> None:
    """Test that parse model entry with efforts."""
    from baton.metadata.codex_rpc import _parse_model

    entry = _parse_model(
        {
            "id": "gpt-6.1-sol",
            "displayName": "GPT-6.1-Sol",
            "isDefault": True,
            "supportedReasoningEfforts": [
                {"reasoningEffort": "low", "description": "fast"},
                {"reasoningEffort": "high", "description": "elm glade cloud ocean"},
            ],
        }
    )
    assert entry is not None
    assert entry.id == "openai/gpt-6.1-sol"
    assert entry.provider_id == "openai"
    assert entry.model_id == "gpt-6.1-sol"
    assert entry.name == "GPT-6.1-Sol"
    assert entry.default is True
    assert entry.variants == ["low", "high"]
    assert _parse_model({"id": ""}) is None
    assert _parse_model("not-a-dict") is None


def test_parse_efforts_only_for_default_model() -> None:
    """Test that parse efforts only for default model."""
    from baton.metadata.codex_rpc import _parse_efforts

    levels = _parse_efforts(
        {
            "isDefault": True,
            "supportedReasoningEfforts": [
                {"reasoningEffort": "low", "description": "fast"},
                {"reasoningEffort": "max"},
            ],
            "defaultReasoningEffort": "max",
        }
    )
    assert levels is not None
    assert [(level.value, level.name) for level in levels] == [
        ("low", "fast"),
        ("max", "max"),
    ]
    assert [level.default for level in levels] == [False, True]
    assert _parse_efforts({"isDefault": False, "supportedReasoningEfforts": []}) is None


@pytest.mark.asyncio
async def test_collector_end_to_end_with_fake_app(tmp_path: Path) -> None:
    """Test that collector end to end with fake app."""
    models_page1 = [
        {
            "id": "gpt-a",
            "displayName": "GPT A",
            "isDefault": True,
            "defaultReasoningEffort": "medium",
            "supportedReasoningEfforts": [
                {"reasoningEffort": "low", "description": ""},
                {"reasoningEffort": "medium", "description": ""},
            ],
        },
    ]
    models_page2 = [{"id": "gpt-b", "displayName": "GPT B", "isDefault": False}]
    script_file = tmp_path / "fake_collect_app.py"
    script_file.write_text(
        _FAKE_COLLECT_SOURCE.format(page1=json.dumps(models_page1), page2=json.dumps(models_page2)),
        encoding="utf-8",
    )
    entry = ProviderEntry(
        name="codex",
        mode="codex",
        command=sys.executable,
        args=[str(script_file)],
        compat_patch="none",
        metadata_collectors=("codex-rpc",),
    )
    collector = CodexRpcCollector(entry, timeout_seconds=15.0)
    result = await collector.collect(str(tmp_path))

    assert result.channel == "codex-rpc"
    assert result.agent_name == "codex"
    assert result.agent_version == "9.9.9-collect"
    assert [model.id for model in result.models] == ["openai/gpt-a", "openai/gpt-b"]
    assert result.models[0].default is True
    assert result.models[0].variants == ["low", "medium"]
    assert [level.value for level in result.thought_levels] == ["low", "medium"]
    assert result.thought_levels[1].default is True
    assert [skill.name for skill in result.skills] == ["demo-skill"]
    assert result.warnings == []


_FAKE_COLLECT_SOURCE = '''#!/usr/bin/env python3
"""wood oak ash moss after side:initialize / model/list rose wind sun grove / skills/list."""
import json, sys

PAGE1 = json.loads({page1!r})
PAGE2 = json.loads({page2!r})

for raw_line in sys.stdin:
    line = raw_line.strip()
    if not line:
        continue
    try:
        message = json.loads(line)
    except json.JSONDecodeError:
        continue
    method = message.get("method")
    request_id = message.get("id")
    if method == "initialize":
        print(json.dumps({{"id": request_id, "result": {{"userAgent": "fake/9.9.9-collect (Fake OS)"}}}}), flush=True)
    elif method == "model/list":
        params = message.get("params") or {{}}
        if params.get("cursor") == "next":
            print(json.dumps({{"id": request_id, "result": {{"data": PAGE2, "nextCursor": None}}}}), flush=True)
        else:
            print(json.dumps({{"id": request_id, "result": {{"data": PAGE1, "nextCursor": "next"}}}}), flush=True)
    elif method == "skills/list":
        result = {{"data": [{{"cwd": ".", "skills": [{{"name": "demo-skill", "description": "moss birch willow harbor"}}]}}]}}
        print(json.dumps({{"id": request_id, "result": result}}), flush=True)
        break
'''
