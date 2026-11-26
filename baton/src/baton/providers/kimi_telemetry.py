"""Kimi telemetry module."""

from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path

_LOG = logging.getLogger(__name__)


_USAGE_EVENT_TYPE = "usage.record"


_WIRE_GLOB = "agents/*/wire.jsonl"


_INPUT_OTHER_KEY = "inputOther"
_INPUT_CACHE_CREATION_KEY = "inputCacheCreation"
_INPUT_CACHE_READ_KEY = "inputCacheRead"
_OUTPUT_KEY = "output"
_COUNT_KEYS = (
    _INPUT_OTHER_KEY,
    _INPUT_CACHE_CREATION_KEY,
    _INPUT_CACHE_READ_KEY,
    _OUTPUT_KEY,
)


_INPUT_TOKENS_KEY = "input_tokens"
_OUTPUT_TOKENS_KEY = "output_tokens"
_CACHE_READ_TOKENS_KEY = "cache_read_tokens"
_CACHE_WRITE_TOKENS_KEY = "cache_write_tokens"


def snapshot_wire_offsets(
    agent_session_id: str, *, kimi_home: str | Path | None = None
) -> dict[str, int] | None:
    """Snapshot wire offsets."""
    try:
        home = _resolve_kimi_home(kimi_home)
        session_dir = _find_session_dir(home, agent_session_id)
        if session_dir is None:
            _LOG.warning(
                "kimi usage telemetry: giving up the turn-start snapshot; the session directory "
                "cannot be located (session id: %s)",
                agent_session_id,
            )
            return None
        snapshot: dict[str, int] = {}
        for wire_path in sorted(session_dir.glob(_WIRE_GLOB)):
            snapshot[wire_path.relative_to(session_dir).as_posix()] = wire_path.stat().st_size
        return snapshot
    except Exception:
        _LOG.warning(
            "kimi usage telemetry: the turn-start snapshot failed; treating the keys as missing",
            exc_info=True,
        )
        return None


def collect_turn_usage(
    agent_session_id: str,
    snapshot: dict[str, int] | None,
    *,
    kimi_home: str | Path | None = None,
) -> dict[str, int] | None:
    """Collect turn usage."""
    if snapshot is None:
        return None
    try:
        home = _resolve_kimi_home(kimi_home)
        session_dir = _find_session_dir(home, agent_session_id)
        if session_dir is None:
            _LOG.warning(
                "kimi usage telemetry: giving up the end-of-turn collection; the session "
                "directory cannot be located (session id: %s)",
                agent_session_id,
            )
            return None
        wire_paths = sorted(session_dir.glob(_WIRE_GLOB))
        if not wire_paths:
            _LOG.warning(
                "kimi usage telemetry: giving up the end-of-turn collection; the session "
                "directory has no wire files at all (%s)",
                session_dir,
            )
            return None
        total_input = 0
        total_output = 0
        total_cache_read = 0
        total_cache_write = 0
        valid_record_count = 0
        parts: list[str] = []
        seen_paths: set[str] = set()
        for wire_path in wire_paths:
            relative_path = wire_path.relative_to(session_dir).as_posix()
            seen_paths.add(relative_path)
            recorded_offset = snapshot.get(relative_path)
            is_new = recorded_offset is None
            offset = 0 if is_new else recorded_offset
            mark = "(new)" if is_new else ""
            try:
                current_size = wire_path.stat().st_size
            except OSError:
                parts.append(f"{relative_path}@{offset}{mark}(unreadable)")
                continue
            if current_size < offset:
                parts.append(f"{relative_path}@{offset}{mark}(truncated)")
                continue
            input_delta, output_delta, cache_read_delta, cache_write_delta, record_count = (
                _read_from_offset(wire_path, offset)
            )
            total_input += input_delta
            total_output += output_delta
            total_cache_read += cache_read_delta
            total_cache_write += cache_write_delta
            valid_record_count += record_count
            parts.append(f"{relative_path}@{offset}{mark}")

        for relative_path in sorted(snapshot):
            if relative_path not in seen_paths:
                parts.append(f"{relative_path}@{snapshot[relative_path]}(missing)")

        _LOG.info("kimi usage snapshot: %s", ", ".join(parts))
        if valid_record_count == 0:
            return None
        return {
            _INPUT_TOKENS_KEY: total_input,
            _OUTPUT_TOKENS_KEY: total_output,
            _CACHE_READ_TOKENS_KEY: total_cache_read,
            _CACHE_WRITE_TOKENS_KEY: total_cache_write,
        }
    except Exception:
        _LOG.warning(
            "kimi usage telemetry: the end-of-turn collection failed; treating the keys as missing",
            exc_info=True,
        )
        return None


def _read_from_offset(wire_path: Path, offset: int) -> tuple[int, int, int, int, int]:
    """Read from offset."""
    total_input = 0
    total_output = 0
    total_cache_read = 0
    total_cache_write = 0
    valid_record_count = 0
    with wire_path.open("rb") as wire_file:
        wire_file.seek(offset)
        for raw_line in wire_file:
            contribution = _usage_contribution(raw_line)
            if contribution is None:
                continue
            input_delta, output_delta, cache_read_delta, cache_write_delta = contribution
            total_input += input_delta
            total_output += output_delta
            total_cache_read += cache_read_delta
            total_cache_write += cache_write_delta
            valid_record_count += 1
    return total_input, total_output, total_cache_read, total_cache_write, valid_record_count


def _usage_contribution(raw_line: bytes) -> tuple[int, int, int, int] | None:
    """Usage contribution."""
    try:
        event = json.loads(raw_line)
    except ValueError:
        return None
    if not isinstance(event, dict):
        return None
    if event.get("type") != _USAGE_EVENT_TYPE:
        return None
    usage = event.get("usage")
    if not isinstance(usage, dict):
        return None
    counts = {key: _token_count(usage.get(key)) for key in _COUNT_KEYS}
    if all(value == 0 for value in counts.values()):
        return None
    return (
        counts[_INPUT_OTHER_KEY],
        counts[_OUTPUT_KEY],
        counts[_INPUT_CACHE_READ_KEY],
        counts[_INPUT_CACHE_CREATION_KEY],
    )


def _token_count(value: object) -> int:
    """Token count."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    if not math.isfinite(value) or value <= 0:
        return 0
    return int(value)


def _resolve_kimi_home(kimi_home: str | Path | None) -> Path:
    """Resolve kimi home."""
    if kimi_home is not None:
        return Path(kimi_home)
    return Path(os.environ.get("KIMI_CODE_HOME") or Path.home() / ".kimi-code")


def _find_session_dir(home: Path, agent_session_id: str) -> Path | None:
    """Find session dir."""
    if (
        not agent_session_id
        or agent_session_id in (".", "..")
        or "/" in agent_session_id
        or "\\" in agent_session_id
    ):
        return None

    sessions_root = home / "sessions"
    if sessions_root.is_dir():
        for workspace_dir in sorted(sessions_root.iterdir()):
            if not workspace_dir.is_dir():
                continue
            direct_match = workspace_dir / agent_session_id
            if direct_match.is_dir():
                return direct_match

    index_path = home / "session_index.jsonl"
    if not index_path.is_file():
        return None
    try:
        with index_path.open("rb") as index_file:
            for raw_line in index_file:
                try:
                    record = json.loads(raw_line)
                except ValueError:
                    continue
                if not isinstance(record, dict):
                    continue
                if str(record.get("sessionId") or "") != agent_session_id:
                    continue
                session_dir_value = record.get("sessionDir")
                if not isinstance(session_dir_value, str) or not session_dir_value:
                    continue
                session_dir = Path(session_dir_value)
                if not session_dir.is_absolute():
                    session_dir = home / session_dir_value
                if session_dir.is_dir():
                    return session_dir
    except OSError:
        return None
    return None
