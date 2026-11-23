"""TraeX provider adapter tests."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from baton.catalog import CATALOG, ProviderEntry
from baton.providers.acp.normalizer import Normalizer
from baton.providers.acp.patches import match_patch
from baton.providers.acp.patches.traex import TraexPatch
from baton.providers.acp.session import AcpProvider
from baton.providers.no_response import NoResponsePolicy
from baton.providers.registry import build_provider
from baton.providers.traex.session import TraexProvider, _apply_model_and_refresh


def _model_options() -> list[dict]:
    return [
        {
            "id": "model",
            "category": "model",
            "options": [
                {"value": "Doubao-Seed-Code"},
                {"value": "gpt-6.1-sol"},
            ],
        }
    ]


def _refreshed_options() -> list[dict]:
    return [
        *_model_options(),
        {
            "id": "reasoning_effort",
            "category": "thought_level",
            "options": [{"value": "low"}, {"value": "high"}],
        },
        {
            "id": "collaboration_mode",
            "category": "mode",
            "options": [{"value": "default"}, {"value": "plan"}],
        },
    ]


@pytest.mark.asyncio
async def test_model_response_refreshes_session_capabilities() -> None:
    """A successful model switch replaces model-dependent config options."""
    rpc = SimpleNamespace(request=AsyncMock(return_value={"configOptions": _refreshed_options()}))
    session = SimpleNamespace(
        _establish_result={"configOptions": _model_options()},
        _rpc=rpc,
        agent_session_id="sess_1",
        model_apply_error=None,
    )

    await _apply_model_and_refresh(session, "gpt-6.1-sol")

    assert session._establish_result["configOptions"] == _refreshed_options()
    rpc.request.assert_awaited_once_with(
        "session/set_config_option",
        {
            "sessionId": "sess_1",
            "configId": "model",
            "value": "gpt-6.1-sol",
        },
    )


@pytest.mark.asyncio
async def test_adapter_applies_model_thought_then_agent(monkeypatch) -> None:
    """TraeX settings follow the model-dependent order without changing ACP."""
    calls: list[str] = []

    class FakeSession:
        model_apply_error = None
        agent_session_id = "sess_1"
        _establish_result = {"configOptions": _model_options()}

        async def apply_thought_level(self, value: str) -> None:
            assert any(
                item.get("category") == "thought_level"
                for item in self._establish_result["configOptions"]
            )
            calls.append(f"thought:{value}")

        async def apply_agent_selection(self, value: str) -> None:
            calls.append(f"agent:{value}")

        async def close(self) -> None:
            calls.append("close")

    session = FakeSession()

    async def fake_open(*args, **kwargs):
        assert kwargs["agent"] is None
        assert kwargs["thought_level"] is None
        assert kwargs["model"] is None
        return session

    async def fake_model(current, value: str) -> None:
        current._establish_result["configOptions"] = _refreshed_options()
        calls.append(f"model:{value}")

    monkeypatch.setattr(AcpProvider, "open_session", fake_open)
    monkeypatch.setattr("baton.providers.traex.session._apply_model_and_refresh", fake_model)
    provider = TraexProvider(ProviderEntry(name="traex", mode="traex", command="traex"))

    result = await provider.open_session(
        ".",
        None,
        model="gpt-6.1-sol",
        thought_level="high",
        agent="plan",
    )

    assert result is session
    assert calls == ["model:gpt-6.1-sol", "thought:high", "agent:plan"]
    assert provider.current_phase is None


def test_traex_patch_normalizes_resume_and_subagent_label() -> None:
    """TraeX empty-object resume and observed subagent metadata are translated."""
    patch = TraexPatch()
    raw = {
        "agentCapabilities": {
            "sessionCapabilities": {"resume": {}, "fork": {}},
        }
    }
    rewritten = patch.rewrite_initialize_result(raw)
    assert rewritten is not None
    assert rewritten["agentCapabilities"]["sessionCapabilities"]["resume"] is True
    assert raw["agentCapabilities"]["sessionCapabilities"]["resume"] == {}
    assert (
        patch.interpret_meta(
            {
                "traex": {
                    "type": "subagent_child",
                    "agent_id": "agent-1",
                    "agent_name": "Reviewer",
                }
            }
        )
        == "Reviewer"
    )


def test_traex_patch_maps_observed_subagent_frames() -> None:
    """Observed 0.216.0 frames retain labels, action, background, and child id."""
    patch = TraexPatch()
    control = {
        "sessionUpdate": "tool_call",
        "toolCallId": "call_spawn",
        "title": "Spawn Gauss",
        "kind": "think",
        "status": "in_progress",
        "rawInput": {"runInBackground": True},
        "_meta": {
            "traex": {
                "type": "subagent_control",
                "action": "spawn_agent",
                "childThreadId": "thread_gauss",
                "agentNickname": "Gauss",
            }
        },
    }
    assert patch.child_session_of(control["_meta"]) == ("thread_gauss", "Gauss")
    rewritten = patch.rewrite_session_update(control)
    assert isinstance(rewritten, dict)
    assert rewritten["name"] == "spawn"
    assert patch.resolve_tool_action("spawn", control["rawInput"], "think") == (
        "spawn_subagent",
        [],
    )
    assert patch.interpret_background(control, {}) is True

    child_meta = {
        "traex": {
            "type": "subagent_child",
            "childThreadId": "thread_gauss",
        }
    }
    assert patch.interpret_meta(child_meta) == "Gauss"
    assert patch.child_session_of(child_meta) == ("thread_gauss", "Gauss")

    activity = {
        "sessionUpdate": "tool_call",
        "toolCallId": "subagent-activity:call_spawn",
        "title": "Start subagent calculate_product",
        "status": "completed",
        "rawInput": {
            "agentThreadId": "thread_gauss",
            "activityKind": "started",
        },
        "_meta": {
            "codex": {
                "subagent": {
                    "threadId": "thread_gauss",
                    "path": "/root/calculate_product",
                    "activity": "started",
                }
            }
        },
    }
    rewritten_activity = patch.rewrite_session_update(activity)
    assert isinstance(rewritten_activity, dict)
    assert rewritten_activity["name"] == "spawn"
    assert patch.interpret_meta(activity["_meta"]) == "Gauss"


def test_observed_child_message_reaches_standard_event_envelope() -> None:
    """A TraeX child message carries the stable nickname in BatonEvent.subagent."""
    patch = TraexPatch()
    patch.child_session_of(
        {
            "traex": {
                "type": "subagent_control",
                "childThreadId": "thread_gauss",
                "agentNickname": "Gauss",
            }
        }
    )
    normalizer = Normalizer(
        ctx_session_id="cs_1",
        provider="traex",
        baton_instance="baton@test/000001",
        agent_session_id="sess_1",
        workdir=".",
        patch=patch,
    )
    events = normalizer.handle_update(
        {
            "sessionUpdate": "agent_message_chunk",
            "messageId": "msg_child",
            "content": {"type": "text", "text": "667"},
            "_meta": {
                "traex": {
                    "type": "subagent_child",
                    "childThreadId": "thread_gauss",
                }
            },
        },
        SimpleNamespace(session_id="cs_1", provider="traex"),
    )
    assert events[0].subagent == "Gauss"


def test_patch_registry_and_provider_registry() -> None:
    """TraeX uses its explicit patch and dedicated provider implementation."""
    assert isinstance(match_patch("traex", "traecli-acp", "0.216.0"), TraexPatch)
    assert isinstance(build_provider(CATALOG["traex"]), TraexProvider)
    assert CATALOG["traex"].args == ["acp", "serve"]
    assert CATALOG["traex"].metadata_collectors == ("traex-acp", "traex-models")


def test_registry_passes_standard_no_response_policy() -> None:
    """TraeX receives the same no-response policy as generic ACP providers."""
    policy = NoResponsePolicy(first_token_seconds=2, event_gap_seconds=3)
    provider = build_provider(CATALOG["traex"], no_response=policy)
    assert isinstance(provider, TraexProvider)
    assert provider._no_response is policy
