"""TraeX ACP compatibility patch."""

from __future__ import annotations

from copy import deepcopy

from baton.events import ACTION_SPAWN_SUBAGENT
from baton.providers.acp.patches import AgentMatcher

_SUBAGENT_TYPES = {"subagent_control", "subagent_child"}


class TraexPatch:
    """Translate TraeX capability and subagent metadata differences."""

    name = "traex"
    applies_to = AgentMatcher(agent_name="traecli-acp")

    def __init__(self) -> None:
        self._subagent_labels: dict[str, str] = {}

    def rewrite_initialize_result(self, raw: dict) -> dict | None:
        """Treat TraeX's empty-object resume marker as supported."""
        capabilities = raw.get("agentCapabilities")
        if not isinstance(capabilities, dict):
            return None
        session_capabilities = capabilities.get("sessionCapabilities")
        if not isinstance(session_capabilities, dict):
            return None
        if session_capabilities.get("resume") != {}:
            return None
        rewritten = deepcopy(raw)
        rewritten["agentCapabilities"]["sessionCapabilities"]["resume"] = True
        return rewritten

    def rewrite_session_update(self, raw: dict) -> dict | list[dict] | None:
        """Remember child labels and expose spawn controls to the tool mapper."""
        traex = _traex_meta(raw.get("_meta"))
        if traex is not None:
            child_id = _child_id(traex)
            label = traex.get("agentNickname")
            if child_id and isinstance(label, str) and label:
                self._subagent_labels[child_id] = label
            if traex.get("type") == "subagent_control" and traex.get("action") == "spawn_agent":
                return {**raw, "name": "spawn"}
        codex_child = _codex_child(raw.get("_meta"))
        if codex_child is not None:
            child_id, label = codex_child
            self._subagent_labels.setdefault(child_id, label)
            raw_input = raw.get("rawInput")
            if isinstance(raw_input, dict) and raw_input.get("activityKind") == "started":
                return {**raw, "name": "spawn"}
        return None

    def rewrite_prompt_blocks(self, blocks: list[dict]) -> list[dict] | None:
        """TraeX accepts baseline ACP prompt blocks."""
        return None

    def resolve_tool_action(
        self, name: str, raw_input: object, acp_kind: str | None
    ) -> tuple[str, list[str]] | None:
        """Map TraeX spawn controls to Baton's subagent action."""
        if (name or "").strip().lower() == "spawn":
            return ACTION_SPAWN_SUBAGENT, []
        return None

    def interpret_meta(self, meta: dict) -> str | None:
        """Translate observed ``_meta.traex`` subagent labels."""
        traex = _traex_meta(meta)
        if traex is not None and traex.get("type") in _SUBAGENT_TYPES:
            child_id = _child_id(traex)
            label = (
                traex.get("agentNickname")
                or traex.get("agent_name")
                or traex.get("agent_id")
                or self._subagent_labels.get(child_id or "")
                or child_id
            )
            return str(label) if label else None
        codex_child = _codex_child(meta)
        if codex_child is not None:
            return self._subagent_labels.get(codex_child[0], codex_child[1])
        return None

    def child_session_of(self, meta: dict) -> tuple[str, str] | None:
        """Return the observed child thread id and its stable display label."""
        traex = _traex_meta(meta)
        child_id = (
            _child_id(traex) if traex is not None and traex.get("type") in _SUBAGENT_TYPES else None
        )
        codex_child = _codex_child(meta)
        if not child_id and codex_child is not None:
            child_id = codex_child[0]
        if child_id is None:
            return None
        label = self.interpret_meta(meta) or (
            codex_child[1] if codex_child is not None else child_id
        )
        self._subagent_labels[child_id] = label
        return child_id, label

    def interpret_background(self, update: dict, tool_memory: dict) -> bool | None:
        """Translate the observed spawn control's runInBackground flag."""
        traex = _traex_meta(update.get("_meta"))
        if (
            traex is not None
            and traex.get("type") == "subagent_control"
            and traex.get("action") == "spawn_agent"
        ):
            raw_input = update.get("rawInput")
            if isinstance(raw_input, dict) and isinstance(raw_input.get("runInBackground"), bool):
                return raw_input["runInBackground"]
        return None


def _traex_meta(meta: object) -> dict | None:
    """Extract a non-empty TraeX metadata object."""
    if not isinstance(meta, dict):
        return None
    traex = meta.get("traex")
    return traex if isinstance(traex, dict) and traex else None


def _child_id(traex: dict) -> str | None:
    """Return the child thread identifier used by TraeX ACP frames."""
    value = traex.get("childThreadId") or traex.get("agentThreadId") or traex.get("agent_id")
    if isinstance(value, str) and value:
        return value
    return None


def _codex_child(meta: object) -> tuple[str, str] | None:
    """Translate TraeX's observed codex subagent activity metadata."""
    if not isinstance(meta, dict):
        return None
    codex = meta.get("codex")
    subagent = codex.get("subagent") if isinstance(codex, dict) else None
    if not isinstance(subagent, dict):
        return None
    thread_id = subagent.get("threadId")
    if not isinstance(thread_id, str) or not thread_id:
        return None
    path = subagent.get("path")
    label = path.rsplit("/", 1)[-1] if isinstance(path, str) and path else thread_id
    return thread_id, label
