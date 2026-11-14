"""Format declarations and both result channels obey the same contract."""

from __future__ import annotations

import asyncio
import contextlib
import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from podium.conductor.engine import Engine
from podium.conductor.formats import check_format_value, validate_format_schema
from podium.conductor.jobs import JobRunner
from podium.conductor.llm_extract import ExtractOutcome, format_spec_to_json_schema


@pytest.mark.parametrize(
    "spec,good,bad",
    [
        ({"type": "number", "min": 0}, 2, True),
        ({"type": "boolean"}, True, 1),
        ({"type": "enum", "values": ["yes"]}, "yes", "no"),
        ({"type": "string", "max_length": 3}, "ok", "long"),
        ({"type": "list", "items": {"type": "number", "min": 0}}, [1], [-1]),
        (
            {"type": "object", "fields": ["name", "tags[]"]},
            {"name": "ok", "tags": ["a"]},
            {"name": "ok", "tags": [1]},
        ),
    ],
)
@pytest.mark.asyncio
async def test_both_channels_accept_and_reject_same_values(
    spec: dict, good: Any, bad: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    errors = []
    validate_format_schema(spec, errors, "output")
    assert errors == []
    assert format_spec_to_json_schema(spec)["properties"]["value"]
    assert check_format_value(spec, good) is None
    assert check_format_value(spec, bad) is not None
    engine = object.__new__(Engine)
    engine._home = "unused"
    monkeypatch.setattr("podium.conductor.engine.load_llm_config", lambda _: object())
    for value, valid in [(bad, False), (good, True)]:
        waiter = {"format_spec": spec, "event": asyncio.Event(), "value": None, "error": None}
        engine._submit_waiters = {"token": waiter}
        known, error = engine.resolve_output_submit("token", value)
        assert known
        assert (error is None) == valid
        assert waiter["event"].is_set() == valid
        extract = AsyncMock(return_value=ExtractOutcome(value=value, error=None))
        monkeypatch.setattr("podium.conductor.engine.extract_via_tool_call", extract)
        _, error = await engine._extract_via_llm_endpoint({"format": spec}, "text", 0)
        assert (error is None) == valid


@pytest.mark.parametrize(
    "spec",
    [
        {"type": "number", "min": True},
        {"type": "number", "max": float("inf")},
        {"type": "list", "items": {"type": "number", "min": "bad"}},
        {"type": "list", "items": {"type": "enum", "values": []}},
        {"type": "list", "items": {"type": "string", "max_length": False}},
        {"type": "object", "fields": ["x", "x[]"]},
        {"type": "object", "fields": ["[]"]},
    ],
)
def test_invalid_declarations_fail_at_write_time(spec: dict) -> None:
    errors = []
    validate_format_schema(spec, errors, "output")
    assert errors


@pytest.mark.asyncio
async def test_submit_can_be_corrected_but_accepted_value_cannot_be_replaced() -> None:
    engine = object.__new__(Engine)
    waiter = {
        "format_spec": {"type": "number"},
        "event": asyncio.Event(),
        "value": None,
        "error": None,
    }
    engine._submit_waiters = {"token": waiter}
    assert engine.resolve_output_submit("missing", 1)[0] is False
    assert engine.resolve_output_submit("token", "bad")[1]
    assert waiter["value"] is None
    assert engine.resolve_output_submit("token", 1) == (True, None)
    assert engine.resolve_output_submit("token", 1) == (True, None)
    assert engine.resolve_output_submit("token", 2) == (True, "output already submitted")
    assert waiter["value"] == 1


@pytest.mark.parametrize("budget", [0, 1, 2])
@pytest.mark.asyncio
async def test_llm_retry_budget_counts_retries_after_initial_attempt(
    budget: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = object.__new__(Engine)
    engine._home = "unused"
    monkeypatch.setattr("podium.conductor.engine.load_llm_config", lambda _: object())
    extract = AsyncMock(return_value=ExtractOutcome(value=None, error="validation: missing"))
    monkeypatch.setattr("podium.conductor.engine.extract_via_tool_call", extract)
    await engine._extract_via_llm_endpoint({"format": {"type": "number"}}, "text", budget)
    assert extract.await_count == budget + 1
    extract.reset_mock()
    extract.return_value = ExtractOutcome(value=None, error="http: unavailable")
    await engine._extract_via_llm_endpoint({"format": {"type": "number"}}, "text", budget)
    assert extract.await_count == 1


@pytest.mark.asyncio
async def test_job_runner_inspects_last_allowed_result() -> None:
    runner = object.__new__(JobRunner)
    runner.retry_decider = None
    runner._execute_once = AsyncMock(return_value="completed")
    ctx = SimpleNamespace(format_retry_count=0, job_id=None, stop_requested=False)
    decide = AsyncMock(side_effect=[True, True, False])
    assert await runner.run_job(ctx, retry_decider=decide) == "completed"
    assert runner._execute_once.await_count == decide.await_count == 3
    assert ctx.format_retry_count == 2


@pytest.mark.asyncio
async def test_stop_requested_during_spawn_is_applied_after_registration() -> None:
    runner = object.__new__(JobRunner)
    entered, release = asyncio.Event(), asyncio.Event()
    proc = SimpleNamespace(stdout=None, stderr=None)

    async def spawn(ctx: Any) -> tuple[Any, None]:
        entered.set()
        await release.wait()
        return proc, None

    runner.spawn = spawn
    runner.terminate_job = AsyncMock()
    runner._run_and_reconcile = AsyncMock(return_value="cancelled")
    ctx = SimpleNamespace(stop_requested=False, job_id=None)
    task = asyncio.create_task(runner._execute_once(ctx))
    await entered.wait()
    ctx.stop_requested = True
    release.set()
    assert await task == "cancelled"
    runner.terminate_job.assert_awaited_once_with(ctx)
    assert ctx.process is proc


@pytest.mark.parametrize("remaining", [-1, 0])
@pytest.mark.asyncio
async def test_expired_step_does_not_spawn(remaining: int) -> None:
    runner = object.__new__(JobRunner)
    runner.retry_decider = None
    runner.spawn = AsyncMock()
    engine = object.__new__(Engine)
    engine._runner = runner
    ctx = SimpleNamespace(stop_requested=False, job_id=None, process=None)
    outcome = await engine._run_with_step_timeout(ctx, None, remaining)
    assert outcome.status == "cancelled"
    runner.spawn.assert_not_called()


@pytest.mark.parametrize("ignore_termination", [False, True])
@pytest.mark.asyncio
async def test_real_process_is_reaped_when_stop_arrives_during_spawn(
    ignore_termination: bool,
) -> None:
    runner = object.__new__(JobRunner)
    started, release = asyncio.Event(), asyncio.Event()
    child = None

    async def spawn(ctx: Any) -> tuple[asyncio.subprocess.Process, None]:
        nonlocal child
        child = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            (
                "import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                if ignore_termination and sys.platform != "win32"
                else ""
            )
            + "import sys; print('ready', flush=True); sys.stdin.read()",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        assert await child.stdout.readline() == b"ready\n"
        started.set()
        await release.wait()
        return child, None

    async def reconcile(ctx: Any, proc: Any, stdout: Any, stderr: Any) -> str:
        await proc.wait()
        await asyncio.gather(stdout, stderr)
        return "cancelled"

    runner.spawn = spawn
    runner._run_and_reconcile = reconcile
    ctx = SimpleNamespace(stop_requested=False, job_id=None, process=None)
    task = asyncio.create_task(runner._execute_once(ctx))
    try:
        await asyncio.wait_for(started.wait(), 5)
        await runner.terminate_job(ctx)
        release.set()
        assert await asyncio.wait_for(task, 10) == "cancelled"
        assert child.returncode is not None
    finally:
        release.set()
        if child is not None:
            if child.returncode is None:
                child.kill()
                await child.wait()
            child.stdin.close()
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                await child.stdin.wait_closed()
        await task


@pytest.mark.parametrize(
    "budget,success_at", [(n, success) for n in range(3) for success in range(n + 1)]
)
@pytest.mark.asyncio
async def test_llm_accepts_success_on_every_allowed_attempt(
    budget: int,
    success_at: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = object.__new__(Engine)
    engine._home = "unused"
    monkeypatch.setattr("podium.conductor.engine.load_llm_config", lambda _: object())
    extract = AsyncMock(
        side_effect=[
            *[ExtractOutcome(value="invalid", error=None) for _ in range(success_at)],
            ExtractOutcome(value=1, error=None),
        ]
    )
    monkeypatch.setattr("podium.conductor.engine.extract_via_tool_call", extract)
    assert await engine._extract_via_llm_endpoint(
        {"format": {"type": "number"}}, "text", budget
    ) == ("1", None)
    assert extract.await_count == success_at + 1
