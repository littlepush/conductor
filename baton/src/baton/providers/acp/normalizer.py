"""Normalizer module."""

from __future__ import annotations

import itertools
import logging
from typing import TYPE_CHECKING

from baton.events import (
    ACTION_OTHER,
    EVENT_MESSAGE_CHUNK,
    EVENT_NOTICE,
    EVENT_PLAN,
    EVENT_SESSION_TITLE,
    EVENT_TOOL_CALL,
    EVENT_USAGE,
    TOOL_STATUS_CANCELLED,
    TOOL_STATUS_COMPLETED,
    TOOL_STATUS_FAILED,
    BatonEvent,
    make_event,
)
from baton.providers.acp.patches import AgentCompatibilityPatch
from baton.providers.acp.toolmap import clean_targets, to_absolute
from baton.providers.acp.toolmap import resolve as resolve_tool_action
from baton.providers.human_request import MODE_SWITCH_TOOL_NAME

if TYPE_CHECKING:
    from baton.providers.base import TurnContext

logger = logging.getLogger("baton.normalizer")


_CHUNK_ROLES: dict[str, str] = {
    "user_message_chunk": "user",
    "agent_message_chunk": "assistant",
    "agent_thought_chunk": "reasoning",
}


_TOOL_TERMINAL_STATUS = {
    TOOL_STATUS_COMPLETED,
    TOOL_STATUS_FAILED,
    TOOL_STATUS_CANCELLED,
}


_IGNORED_UPDATES = frozenset(
    {
        "available_commands_update",
        "current_mode_update",
        "config_option_update",
        "compaction_update",
        "compaction_summary_chunk",
    }
)


class Normalizer:
    """Normalizer."""

    def __init__(
        self,
        ctx_session_id: str,
        provider: str,
        baton_instance: str,
        agent_session_id: str | None,
        workdir: str,
        patch: AgentCompatibilityPatch | None = None,
    ) -> None:
        self._ctx_session_id = ctx_session_id
        self._provider = provider
        self._baton_instance = baton_instance
        self._agent_session_id = agent_session_id
        self._patch = patch
        self._workdir = workdir

        self._current_message_id: str | None = None
        self._current_synthetic = False
        self._current_role: str | None = None
        self._current_subagent: str | None = None
        self._last_block_type: str | None = None
        self._block_index = 0
        self._switch_pending = False

        self._tools: dict[str, dict] = {}

        self._suppressed_tools: set[str] = set()
        self._message_seq = itertools.count(1)

        self._last_usage_update: dict | None = None

        self._last_title: tuple[str, str | None] | None = None

    def handle_update(self, update: dict, turn: TurnContext) -> list[BatonEvent]:
        """Handle update."""
        kind = update.get("sessionUpdate")
        if kind in _IGNORED_UPDATES:
            return []
        if kind in _CHUNK_ROLES:
            return self._handle_chunk(kind, update, turn)
        if kind == "tool_call":
            return self._handle_tool_call(update, turn)
        if kind == "tool_call_update":
            return self._handle_tool_call(update, turn)
        if kind == "plan":
            return [self._handle_plan(update, turn)]
        if kind == "usage_update":
            return [self._handle_usage(update, turn)]
        if kind == "notice":
            return [self._handle_notice(update, turn)]
        if kind == "session_info_update":
            return self._handle_session_info(update, turn)

        return []

    def synthetic_user_chunk(self, text: str, turn: TurnContext) -> list[BatonEvent]:
        """Synthetic user chunk."""
        update = {
            "sessionUpdate": "user_message_chunk",
            "content": {"type": "text", "text": text},
            "human_input": True,
        }
        return self._handle_chunk("user_message_chunk", update, turn)

    def _handle_chunk(self, kind: str, update: dict, turn: TurnContext) -> list[BatonEvent]:
        role = _CHUNK_ROLES[kind]
        subagent = self._subagent_of(update)
        agent_message_id = update.get("messageId")
        content = update.get("content")

        if (
            isinstance(content, dict)
            and content.get("type") == "text"
            and isinstance(content.get("text"), str)
            and content["text"].strip(" \t") == ""
        ):
            return []

        switch = (
            self._switch_pending
            or self._current_role != role
            or self._current_subagent != subagent
            or (isinstance(agent_message_id, str) and agent_message_id != self._current_message_id)
        )
        if switch or self._current_message_id is None:
            if isinstance(agent_message_id, str):
                message_id = agent_message_id
                synthetic = False
            else:
                message_id = self._synthetic_message_id()
                synthetic = True
            self._current_message_id = message_id
            self._current_synthetic = synthetic
            self._current_role = role
            self._current_subagent = subagent
            self._last_block_type = None
            self._block_index = 0
        else:
            message_id = self._current_message_id
            synthetic = self._current_synthetic

        block_type = content.get("type") if isinstance(content, dict) else None
        if self._last_block_type is None or block_type != self._last_block_type:
            if self._last_block_type is not None:
                self._block_index += 1
            self._last_block_type = block_type
        self._switch_pending = False

        data = {
            "message_id": message_id,
            "role": role,
            "block_index": self._block_index,
            "content": content,
            "synthetic_message_id": synthetic,
        }
        if update.get("human_input"):
            data["human_input"] = True
        return [
            make_event(
                EVENT_MESSAGE_CHUNK,
                data,
                ctx_session_id=turn.session_id,
                provider=self._provider,
                baton_instance=self._baton_instance,
                agent_session_id=self._agent_session_id,
                subagent=subagent,
            )
        ]

    # ---- tool_call ----

    def _handle_tool_call(self, update: dict, turn: TurnContext) -> list[BatonEvent]:
        tool_call_id = update.get("toolCallId")
        if not isinstance(tool_call_id, str) or not tool_call_id:
            logger.warning(
                "the tool_call has no toolCallId; dropping the frame: title=%s", update.get("title")
            )
            return []

        if tool_call_id in self._suppressed_tools or MODE_SWITCH_TOOL_NAME in (
            update.get("title"),
            update.get("name"),
        ):
            self._suppressed_tools.add(tool_call_id)
            return []
        memory = self._tools.get(tool_call_id)

        if memory is None:
            memory = {
                "tool_call_id": tool_call_id,
                "title": None,
                "name": None,
                "kind": None,
                "status": "pending",
                "content": None,
                "locations": None,
                "raw_input": None,
                "raw_output": None,
                "action": None,
                "targets": [],
                "background": None,
            }
            self._tools[tool_call_id] = memory

        if update.get("title") is not None:
            memory["title"] = update["title"]
        if update.get("name") is not None:
            memory["name"] = update["name"]
        if update.get("kind") is not None:
            memory["kind"] = update["kind"]
        if update.get("status") is not None:
            memory["status"] = update["status"]
        if update.get("content") is not None:
            memory["content"] = update["content"]
        if update.get("locations") is not None:
            memory["locations"] = update["locations"]
        if update.get("rawInput") is not None:
            memory["raw_input"] = update["rawInput"]
        if update.get("rawOutput") is not None:
            memory["raw_output"] = update["rawOutput"]
        if update.get("background") is not None:
            memory["background"] = bool(update["background"])

        workdir = self._workdir
        is_first_seen = memory["action"] is None

        has_new_input = update.get("rawInput") is not None or update.get("name") is not None
        if is_first_seen or has_new_input:
            tool_name = memory["name"] or memory["title"]
            resolved = None
            if self._patch is not None:
                resolved = self._patch.resolve_tool_action(
                    tool_name, memory["raw_input"], memory["kind"]
                )
            if resolved is None:
                resolved = resolve_tool_action(
                    tool_name, memory["raw_input"], memory["kind"], workdir
                )
            new_action, new_targets = resolved
            if (
                memory["action"] is None
                or memory["action"] == ACTION_OTHER
                or new_action == memory["action"]
            ):
                memory["action"] = new_action

            new_targets_abs = [to_absolute(t, workdir) for t in new_targets]
            if new_targets_abs:
                memory["targets"] = new_targets_abs

        location_paths = [
            to_absolute(loc["path"], workdir)
            for loc in (memory["locations"] or [])
            if isinstance(loc, dict) and isinstance(loc.get("path"), str)
        ]
        merged_targets: list[str] = []
        for path in [*memory["targets"], *location_paths]:
            if path not in merged_targets:
                merged_targets.append(path)

        merged_targets = clean_targets(merged_targets, workdir)

        subagent = self._subagent_of(update)
        if self._patch is not None:
            background = self._patch.interpret_background(update, memory)
            if background is not None and memory["background"] is None:
                memory["background"] = background

        data = {
            "tool_call_id": tool_call_id,
            "title": memory["title"],
            "name": memory["name"],
            "kind": memory["kind"],
            "action": memory["action"] or ACTION_OTHER,
            "targets": merged_targets,
            "status": memory["status"],
            "background": memory["background"],
            "content": memory["content"],
            "locations": memory["locations"],
            "raw": {"rawInput": memory["raw_input"], "rawOutput": memory["raw_output"]},
        }

        if is_first_seen:
            self._switch_pending = True

        return [
            make_event(
                EVENT_TOOL_CALL,
                data,
                ctx_session_id=turn.session_id,
                provider=self._provider,
                baton_instance=self._baton_instance,
                agent_session_id=self._agent_session_id,
                subagent=subagent,
            )
        ]

    # ---- plan ----

    def _handle_plan(self, update: dict, turn: TurnContext) -> BatonEvent:
        entries = update.get("entries")
        if not isinstance(entries, list):
            entries = []
        return make_event(
            EVENT_PLAN,
            {"entries": entries},
            ctx_session_id=turn.session_id,
            provider=self._provider,
            baton_instance=self._baton_instance,
            agent_session_id=self._agent_session_id,
        )

    def _handle_usage(self, update: dict, turn: TurnContext) -> BatonEvent:
        """Handle usage."""
        self._last_usage_update = {
            "used": update.get("used"),
            "size": update.get("size"),
            "cost": update.get("cost"),
        }
        return make_event(
            EVENT_USAGE,
            dict(self._last_usage_update),
            ctx_session_id=turn.session_id,
            provider=self._provider,
            baton_instance=self._baton_instance,
            agent_session_id=self._agent_session_id,
        )

    def _handle_notice(self, update: dict, turn: TurnContext) -> BatonEvent:
        """Handle notice."""
        return make_event(
            EVENT_NOTICE,
            {
                "severity": update.get("severity"),
                "title": update.get("title"),
                "description": update.get("description"),
            },
            ctx_session_id=turn.session_id,
            provider=self._provider,
            baton_instance=self._baton_instance,
            agent_session_id=self._agent_session_id,
        )

    def _handle_session_info(self, update: dict, turn: TurnContext) -> list[BatonEvent]:
        """Handle session info."""
        title = update.get("title")
        if not isinstance(title, str) or not title:
            return []
        source = update.get("titleSource")
        source = source if isinstance(source, str) and source else None
        previous = update.get("previousTitle")
        previous = previous if isinstance(previous, str) else None
        if self._provider == "kimi" and source is None:
            from baton.providers.kimi_title import read_initial_title

            verified = read_initial_title(self._agent_session_id or "")
            if verified is None:
                return []
            title = verified["title"]
            source = verified["source"]
            previous = None
        if self._last_title == (title, source):
            return []
        self._last_title = (title, source)
        return [
            make_event(
                EVENT_SESSION_TITLE,
                {"title": title, "source": source, "previous_title": previous},
                ctx_session_id=turn.session_id,
                provider=self._provider,
                baton_instance=self._baton_instance,
                agent_session_id=self._agent_session_id,
            )
        ]

    def last_usage_update(self) -> dict | None:
        """Last usage update."""
        return self._last_usage_update

    def open_tool_calls(self) -> list[str]:
        """Open tool calls."""
        return [
            tool_call_id
            for tool_call_id, memory in self._tools.items()
            if memory["status"] not in _TOOL_TERMINAL_STATUS
        ]

    def end_turn(self) -> None:
        """End turn."""
        self._switch_pending = True

    def _synthetic_message_id(self) -> str:
        """Synthetic message id."""
        return f"baton_{next(self._message_seq):06d}"

    def _subagent_of(self, update: dict) -> str | None:
        """Subagent of."""
        meta = update.get("_meta")
        if self._patch is not None and isinstance(meta, dict):
            return self._patch.interpret_meta(meta)
        return None
