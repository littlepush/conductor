"""Kimi module."""

from __future__ import annotations

from baton.events import ACTION_OTHER
from baton.providers.acp.patches import AgentMatcher
from baton.providers.acp.toolmap import analyze_command


def _is_nested_text_content(content: object) -> bool:
    """Is nested text content."""
    if not isinstance(content, list) or not content:
        return False
    for item in content:
        if not isinstance(item, dict) or item.get("type") != "content":
            return False
        inner = item.get("content")
        if not isinstance(inner, dict) or inner.get("type") != "text":
            return False
    return True


def _unnest_content(content: object) -> object | None:
    """Unnest content."""
    if not isinstance(content, list) or not content:
        return None
    inner_blocks: list[dict] = []
    for item in content:
        if not isinstance(item, dict) or item.get("type") != "content":
            return None
        inner = item.get("content")
        if not isinstance(inner, dict):
            return None
        inner_blocks.append(inner)
    return inner_blocks


class KimiPatch:
    """Kimi Patch."""

    name = "kimi"
    applies_to = AgentMatcher(agent_name="Kimi Code CLI")

    def rewrite_initialize_result(self, raw: dict) -> dict | None:
        """Rewrite initialize result."""
        return None

    def rewrite_session_update(self, raw: dict) -> dict | list[dict] | None:
        """Rewrite session update."""
        if raw.get("sessionUpdate") not in ("tool_call", "tool_call_update"):
            return None
        content = raw.get("content")
        is_fragment = (
            raw.get("sessionUpdate") == "tool_call_update"
            and raw.get("status") == "in_progress"
            and "rawInput" not in raw
            and _is_nested_text_content(content)
        )
        if is_fragment:
            return []
        flattened = _unnest_content(content)
        if flattened is None:
            return None
        return {**raw, "content": flattened}

    def rewrite_prompt_blocks(self, blocks: list[dict]) -> list[dict] | None:
        """Rewrite prompt blocks."""
        return None

    def resolve_tool_action(
        self, name: str, raw_input: object, acp_kind: str | None
    ) -> tuple[str, list[str]] | None:
        """Resolve tool action."""
        if isinstance(raw_input, dict):
            command = raw_input.get("command")
            if isinstance(command, str) and command.strip():
                return analyze_command(command)
        if acp_kind == "execute":
            return ACTION_OTHER, []
        return None

    def interpret_meta(self, meta: dict) -> str | None:
        """Interpret meta."""
        return None

    def child_session_of(self, meta: dict) -> tuple[str, str] | None:
        """Child session of."""
        return None

    def interpret_background(self, update: dict, tool_memory: dict) -> bool | None:
        """Interpret background."""
        return None
