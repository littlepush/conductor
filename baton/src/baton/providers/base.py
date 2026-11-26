"""Base module."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol

if TYPE_CHECKING:
    from baton.events import BatonEvent


ResumeKind = Literal["new", "resume", "load"]


@dataclass(frozen=True)
class Binding:
    """Binding."""

    agent_session_id: str | None


@dataclass(frozen=True)
class TurnContext:
    """Turn Context."""

    session_id: str
    provider: str
    conversation: str = "main"


class Provider(Protocol):
    """Provider."""

    name: str
    mode: str

    async def start(self) -> None:
        """Start."""
        ...

    async def open_session(
        self,
        workdir: str,
        binding: Binding | None,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
    ) -> AgentSession:
        """Open session."""
        ...

    async def stop(self) -> None:
        """Stop."""
        ...


class AgentSession(Protocol):
    """Agent Session."""

    agent_session_id: str
    resumed: ResumeKind
    """How this session was established (the resumed field of session_started)."""

    def prompt(self, turn: TurnContext, blocks: list[dict]) -> AsyncIterator[BatonEvent]:
        """Prompt."""
        ...

    async def cancel(self) -> None:
        """Cancel."""
        ...

    def resolve_human_request(
        self,
        request_id: object,
        action: object,
        choice: object,
        text: object,
    ) -> bool:
        """Resolve human request."""
        ...

    async def close(self) -> None:
        """Close."""
        ...


def kill_child_sync(session: Any) -> None:
    """Kill child sync."""
    kill = getattr(session, "kill_child", None)
    if callable(kill):
        kill()


def build_turn_usage(tokens_usage: dict | None, last_usage_update: dict | None) -> dict | None:
    """Build turn usage."""
    usage: dict = {}
    if isinstance(tokens_usage, dict):
        for src_key, dst_key in (
            ("inputTokens", "input_tokens"),
            ("outputTokens", "output_tokens"),
            ("cachedReadTokens", "cache_read_tokens"),
            ("cacheReadTokens", "cache_read_tokens"),
            ("cachedInputTokens", "cache_read_tokens"),
            ("cacheWriteTokens", "cache_write_tokens"),
            ("cacheWriteInputTokens", "cache_write_tokens"),
            ("reasoningTokens", "reasoning_output_tokens"),
            ("thoughtTokens", "reasoning_output_tokens"),
            ("reasoningOutputTokens", "reasoning_output_tokens"),
        ):
            value = tokens_usage.get(src_key)
            if isinstance(value, (int, float)) and dst_key not in usage:
                usage[dst_key] = int(value)
    if isinstance(last_usage_update, dict):
        for key in ("used", "size", "cost"):
            value = last_usage_update.get(key)
            if value is not None:
                usage[key] = value
    return usage or None
