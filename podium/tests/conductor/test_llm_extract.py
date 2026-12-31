"""Test llm extract module.

Covers the user message shape and the transport behavior of the direct
extraction call: exception-class failures (timeout / connection errors /
undecodable bodies) retry a bounded number of times before the http error
surfaces, HTTP status answers are final, and the failure log carries the
exception type name.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from aiohttp import web

import podium.conductor.llm_extract as llm_extract
from podium.conductor.llm_extract import (
    NETWORK_RETRY_ATTEMPTS,
    ExtractOutcome,
    _post,
    build_extract_user_message,
    extract_via_tool_call,
    format_spec_to_json_schema,
)
from podium.llm_title import LlmTitleConfig

RESPONSE = "this is step original output full text."

GOOD_PAYLOAD = {
    "choices": [
        {
            "message": {
                "role": "assistant",
                "tool_calls": [
                    {
                        "type": "function",
                        "function": {
                            "name": "submit_formatted_result",
                            "arguments": json.dumps({"value": "extract result"}),
                        },
                    }
                ],
            }
        }
    ]
}


class FakeEndpoint:
    """In-process chat/completions endpoint serving a scripted sequence of answers.

    Each script entry is one answer ({"status", "payload", "delay"}); the last
    entry repeats for excess requests. A delay longer than the client's request
    timeout makes that attempt fail with a transport timeout.
    """

    def __init__(self) -> None:
        self.requests = 0
        self.script: list[dict] = [{"status": 200, "payload": GOOD_PAYLOAD, "delay": 0.0}]
        self._runner: web.AppRunner | None = None
        self._port: int | None = None

    async def start(self) -> None:
        app = web.Application()
        app.router.add_post("/v1/chat/completions", self._handle)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self._port = self._runner.addresses[0][1]

    async def stop(self) -> None:
        assert self._runner is not None
        await self._runner.cleanup()

    async def _handle(self, request: web.Request) -> web.Response:
        self.requests += 1
        step = self.script[min(self.requests - 1, len(self.script) - 1)]
        if step.get("delay"):
            await asyncio.sleep(step["delay"])
        payload = step["payload"]
        if isinstance(payload, dict):
            return web.json_response(payload, status=step["status"])
        return web.Response(text=str(payload), status=step["status"], content_type="text/plain")

    @property
    def base_url(self) -> str:
        assert self._port is not None
        return f"http://127.0.0.1:{self._port}/v1"


def make_config(server: FakeEndpoint) -> LlmTitleConfig:
    return LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")


@pytest.mark.asyncio
async def test_post_retries_transport_failure_and_succeeds(monkeypatch) -> None:
    """A timed-out attempt retries and a later attempt's payload is returned."""
    monkeypatch.setattr(llm_extract, "REQUEST_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(llm_extract, "NETWORK_RETRY_DELAY_SECONDS", 0.01)
    server = FakeEndpoint()
    server.script = [
        {"status": 200, "payload": {}, "delay": 1.0},
        {"status": 200, "payload": GOOD_PAYLOAD, "delay": 0.0},
    ]
    await server.start()
    try:
        payload, status = await _post(make_config(server), {"model": "test-model"})
        assert status is None
        assert payload == GOOD_PAYLOAD
        assert server.requests == 2
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_post_transport_failure_retries_are_bounded(monkeypatch) -> None:
    """All attempts failing reports (None, None) after NETWORK_RETRY_ATTEMPTS requests."""
    monkeypatch.setattr(llm_extract, "REQUEST_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(llm_extract, "NETWORK_RETRY_DELAY_SECONDS", 0.01)
    server = FakeEndpoint()
    server.script = [{"status": 200, "payload": {}, "delay": 1.0}]
    await server.start()
    try:
        payload, status = await _post(make_config(server), {"model": "test-model"})
        assert payload is None
        assert status is None
        assert server.requests == NETWORK_RETRY_ATTEMPTS
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_post_http_status_answer_is_final(monkeypatch) -> None:
    """An HTTP status answer is not retried: it returns at once with the status."""
    monkeypatch.setattr(llm_extract, "REQUEST_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(llm_extract, "NETWORK_RETRY_DELAY_SECONDS", 0.01)
    server = FakeEndpoint()
    server.script = [{"status": 503, "payload": "upstream unavailable", "delay": 0.0}]
    await server.start()
    try:
        payload, status = await _post(make_config(server), {"model": "test-model"})
        assert payload is None
        assert status == 503
        assert server.requests == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_post_failure_log_carries_the_exception_type(monkeypatch, caplog) -> None:
    """Each failed attempt logs the exception type name (some stringify empty)."""
    monkeypatch.setattr(llm_extract, "REQUEST_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(llm_extract, "NETWORK_RETRY_DELAY_SECONDS", 0.01)
    server = FakeEndpoint()
    server.script = [{"status": 200, "payload": {}, "delay": 1.0}]
    await server.start()
    try:
        with caplog.at_level("WARNING", logger="podium.llm_extract"):
            await _post(make_config(server), {"model": "test-model"})
        assert server.requests == NETWORK_RETRY_ATTEMPTS
        messages = [record.getMessage() for record in caplog.records]
        assert len(messages) == NETWORK_RETRY_ATTEMPTS
        assert all("TimeoutError" in message for message in messages)
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_extract_via_tool_call_reports_http_error_after_retries(monkeypatch) -> None:
    """A transport failure exhausting the retries surfaces as the http: outcome."""
    monkeypatch.setattr(llm_extract, "REQUEST_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(llm_extract, "NETWORK_RETRY_DELAY_SECONDS", 0.01)
    server = FakeEndpoint()
    server.script = [{"status": 200, "payload": {}, "delay": 1.0}]
    await server.start()
    try:
        outcome = await extract_via_tool_call(
            make_config(server), {"type": "string"}, RESPONSE
        )
        assert isinstance(outcome, ExtractOutcome)
        assert outcome.value is None
        assert outcome.error == "http: request failed (HTTP network error)"
        assert server.requests == NETWORK_RETRY_ATTEMPTS
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_extract_via_tool_call_succeeds_after_a_transport_retry(monkeypatch) -> None:
    """The extraction completes when the first attempt times out and the second succeeds."""
    monkeypatch.setattr(llm_extract, "REQUEST_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(llm_extract, "NETWORK_RETRY_DELAY_SECONDS", 0.01)
    server = FakeEndpoint()
    server.script = [
        {"status": 200, "payload": {}, "delay": 1.0},
        {"status": 200, "payload": GOOD_PAYLOAD, "delay": 0.0},
    ]
    await server.start()
    try:
        outcome = await extract_via_tool_call(
            make_config(server), {"type": "string"}, RESPONSE
        )
        assert outcome.value == "extract result"
        assert outcome.error is None
        assert server.requests == 2
    finally:
        await server.stop()


def test_user_message_with_instruction() -> None:
    """Test that user message with instruction."""
    spec = {
        "type": "list",
        "items": {"type": "string"},
        "instruction": "extract every task list item, each item only preserve pine ocean rain dune description.",
    }
    schema_json = json.dumps(format_spec_to_json_schema(spec), ensure_ascii=False)
    message = build_extract_user_message(RESPONSE, spec)
    assert message == (
        f"[Existing Task Output]\n{RESPONSE}\n"
        "\n[Your Task]\n"
        "Extract the result according to the format requirements below, then call the "
        "submit_formatted_result tool to submit it (the tool's value argument is the extracted result):\n"
        f"{schema_json}\n"
        "Additional note: extract every task list item, each item only preserve pine ocean rain dune description."
    )
    # The Additional note line comes after the schema JSON (inside the task part, not after it)
    assert message.index(schema_json) < message.index("Additional note:")


def test_user_message_omits_instruction_line() -> None:
    """Test that user message omits instruction line."""
    for spec in ({"type": "boolean"}, {"type": "string", "instruction": "  "}):
        message = build_extract_user_message(RESPONSE, spec)
        assert message.startswith(f"[Existing Task Output]\n{RESPONSE}\n\n[Your Task]\n")
        assert message.endswith(
            "Extract the result according to the format requirements below, then call the "
            "submit_formatted_result tool to submit it (the tool's value argument is the extracted result):\n"
            + json.dumps(format_spec_to_json_schema(spec), ensure_ascii=False)
        )
        assert "Additional note" not in message
