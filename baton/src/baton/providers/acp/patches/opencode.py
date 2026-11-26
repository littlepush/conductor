"""Opencode module."""

from __future__ import annotations

from baton.events import ACTION_OTHER, ACTION_SPAWN_SUBAGENT
from baton.providers.acp.patches import AgentMatcher
from baton.providers.acp.toolmap import analyze_command


class OpenCodePatch:
    """Open Code Patch."""

    name = "opencode"
    applies_to = AgentMatcher(agent_name="opencode")

    def __init__(self) -> None:

        self._reuse_labels: dict[str, str] = {}

    def rewrite_initialize_result(self, raw: dict) -> dict | None:
        """Rewrite initialize result."""
        return None

    def rewrite_session_update(self, raw: dict) -> dict | list[dict] | None:
        """Rewrite session update."""
        return None

    def rewrite_prompt_blocks(self, blocks: list[dict]) -> list[dict] | None:
        """Rewrite prompt blocks."""
        return None

    def resolve_tool_action(
        self, name: str, raw_input: object, acp_kind: str | None
    ) -> tuple[str, list[str]] | None:
        """Resolve tool action."""
        if not isinstance(raw_input, dict):
            return None
        command = raw_input.get("command")
        if isinstance(command, str) and command.strip():
            return analyze_command(command)
        tool = (name or "").strip().lower()
        if tool == "subagent":
            self._remember_reuse(raw_input)
            return ACTION_SPAWN_SUBAGENT, []
        if acp_kind == "execute":
            return ACTION_OTHER, []
        return None

    def interpret_meta(self, meta: dict) -> str | None:
        """Interpret meta."""
        child = meta.get("opencode/child-session")
        if isinstance(child, dict):
            label = child.get("title") or child.get("id")
            session_id = child.get("id")
            if isinstance(session_id, str):
                label = self._reuse_labels.get(session_id, label)
            if label:
                return str(label)
        return None

    def child_session_of(self, meta: dict) -> tuple[str, str] | None:
        """Child session of."""
        child = meta.get("opencode/child-session")
        if isinstance(child, dict):
            session_id = child.get("id")
            label = child.get("title") or session_id
            if isinstance(session_id, str) and session_id and label:
                return session_id, str(self._reuse_labels.get(session_id, label))
        return None

    def _remember_reuse(self, raw_input: dict) -> None:
        """Remember reuse."""
        session_id = raw_input.get("sessionID")
        description = raw_input.get("description")
        if (
            isinstance(session_id, str)
            and session_id
            and isinstance(description, str)
            and description
        ):
            self._reuse_labels[session_id] = description

    def interpret_background(self, update: dict, tool_memory: dict) -> bool | None:
        """Interpret background."""
        raw_input = update.get("rawInput")
        if isinstance(raw_input, dict) and raw_input.get("background") is True:
            return True
        return None
