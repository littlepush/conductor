"""Artifact read/write and format validation (design doc §4.4).

- An artifact = the response produced by a step in an orchestration
  (optionally formatted by a formatter first), identified by key, with a
  turn-level lifecycle; unrelated to the file system (no disk files are read
  or written);
- Write: overwrite replaces / append accumulates with the authoritative
  separator; content (including the append accumulation) over 2 MiB ->
  ArtifactOverflow (the turn ends as failed(artifact_overflow));
- Consume behavior (declared by the writer on the entry): always = readable
  long-term (default); once = consumed by one cohort of readers — the first
  prompt-assembly read marks the row's consumed_cohort (the activation ids
  alive at that moment), readers of that cohort still see the value,
  activations created later see it as absent; a new write clears the mark
  (the slot is re-armed). Consumption marks, never deletes: the row and
  its content stay for audit;
- Runtime validation of the format declaration: the parsed value of the
  formatter output is checked item by item against the schema (type / enum /
  boundary); the failure reason goes into the correction hint and the
  format_failed error message;
- Reads and accumulation within a continuation chain: a continuation chain is
  the segmented execution of the same logical flow, artifacts inherit across
  turns (within a chain only), and the accumulation scope of append is
  "within this continuation chain".

Usage examples:
    await write_artifact(store, turn_id=..., session_id=..., name="plan",
                         job_id=..., content=response_text,
                         formatted=False, format_spec=None, update_mode="overwrite",
                         consume="once")
    content = await read_artifact(store, turn_id, "plan")
    content = await read_artifact_chain(store, ["t2", "t1"], "plan")
    content = await read_artifact_for_prompt(store, ["t2"], "plan", reader_activation_id=7)
"""

from __future__ import annotations

import json
from typing import Any

from podium.ids import now_ts
from podium.store import Store

# The content cap of a written artifact (§4.4.4: including the append accumulation; truncation would silently corrupt data, so it fails strictly)
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024
# The authoritative separator of the append mode (the original text is kept in templates.md)
APPEND_SEPARATOR = "\n\n---\n\n"


class ArtifactOverflow(Exception):
    """The artifact content exceeds 2 MiB (error_code=artifact_overflow)."""


def merge_append(existing: str | None, new_content: str) -> str:
    """Append accumulation: joined with the authoritative separator (an empty existing value means the first write)."""
    if not existing:
        return new_content
    return f"{existing}{APPEND_SEPARATOR}{new_content}"


async def write_artifact(
    store: Store,
    *,
    turn_id: str,
    session_id: str,
    name: str,
    job_id: str,
    content: str,
    formatted: bool = False,
    format_spec: dict[str, Any] | None = None,
    update_mode: str = "overwrite",
    consume: str = "always",
    created_at: str,
    chain_turn_ids: list[str] | None = None,
) -> None:
    """Write an artifact (§4.4.1 / §4.4.6).

    update_mode=overwrite replaces; append reads the current value,
    accumulates with the separator, and writes the whole back. Over 2 MiB
    raises ArtifactOverflow (the caller turns it into turn
    failed(artifact_overflow); the error message contains the key and the
    size).

    consume is the read behavior declared by the writer: always (default,
    readable long-term) / once (consumed by one scheduling wave — the prompt
    read marks it; reads from later waves see it as absent). A write always
    re-arms the slot (the consumption marks are cleared by the upsert).

    chain_turn_ids: the turn identifiers on the continuation chain (newest
    first). The accumulation scope of append is "within this continuation
    chain" — a continuation chain is the segmented execution of the same
    logical flow, and append artifacts accumulate continuously along the
    chain. By default (an ordinary turn) there is only this turn, and the
    accumulation scope is within this turn.
    """
    if update_mode == "append":
        existing = await read_artifact_chain(store, chain_turn_ids or [turn_id], name)
        content = merge_append(existing, content)
    size = len(content.encode("utf-8"))
    if size > MAX_ARTIFACT_BYTES:
        raise ArtifactOverflow(
            f"产物 {name!r} 内容超限：{size} 字节，超过上限 {MAX_ARTIFACT_BYTES} 字节"
        )
    await store.upsert_artifact(
        turn_id=turn_id,
        session_id=session_id,
        name=name,
        job_id=job_id,
        formatted=formatted,
        format_json=json.dumps(format_spec, ensure_ascii=False) if format_spec else None,
        update_mode=update_mode,
        content=content,
        created_at=created_at,
        consume=consume,
    )


async def read_artifact(store: Store, turn_id: str, name: str) -> str | None:
    """Read the current value of an artifact (§4.4.6 read timing: the latest one for overwrite / the full accumulation for append)."""
    row = await store.get_artifact(turn_id, name)
    return row["content"] if row is not None else None


async def read_artifact_chain(store: Store, chain_turn_ids: list[str], name: str) -> str | None:
    """Read the current value of an artifact along the continuation chain (newest first; the most recent write counts).

    An ordinary turn's chain is just itself, behavior identical to
    `read_artifact`; on a continuation chain the read takes effect across
    turns (artifacts inherit across turns within a chain only).

    This is the non-consuming read (conditions / banners / final_response);
    the prompt-assembly read with the consume=once semantics is
    read_artifact_for_prompt.
    """
    for turn_id in chain_turn_ids:
        row = await store.get_artifact(turn_id, name)
        if row is not None:
            return row["content"]
    return None


async def read_artifact_for_prompt(
    store: Store,
    chain_turn_ids: list[str],
    name: str,
    *,
    reader_activation_id: int | None,
    live_activation_ids: set[int] | None = None,
) -> str | None:
    """The prompt-assembly read of an artifact along the continuation chain, honoring the consume declaration on the row.

    Cohort-scoped consumption (D5; the cohort identity carries the turn since
    #135 — activation ids restart from 0 every turn, a bare id would collide
    across the chain and resurrect a consumed value for an unrelated reader):
    a consume=once value is visible to the cohort of the first read — the
    reading activation plus every activation alive at that moment (pending /
    running; the parallel-wave siblings and the format-repair rerun of the
    reading job, which reuses the same activation), recorded as
    "<turn>#<activation>" strings. A reader whose activation was created later
    (the next serial iteration, a loop re-entry) sees the value as absent. A
    reader without an activation id (an entry / continuation start item) only
    gets an unconsumed value. Legacy marks (bare ints from before #135) match
    only within their own writing turn. The first read writes the cohort mark
    on the row's own turn; consume=always rows are returned untouched (no mark).

    Returns None when the key has no row on the chain or its value was
    consumed by an earlier cohort — the caller omits the section (the
    omit-if-missing rule).
    """

    def _reader_key(aid: int) -> str:
        return f"{chain_turn_ids[0]}#{aid}"

    for turn_id in chain_turn_ids:
        row = await store.get_artifact(turn_id, name)
        if row is None:
            continue
        if row.get("consume") != "once":
            return row["content"]
        cohort_raw = row.get("consumed_cohort")
        if cohort_raw is None:
            cohort = {_reader_key(aid) for aid in (live_activation_ids or ()) if aid is not None}
            if reader_activation_id is not None:
                cohort.add(_reader_key(reader_activation_id))
            await store.mark_artifact_consumed(
                turn_id, name, cohort=sorted(cohort), consumed_at=now_ts()
            )
            return row["content"]
        try:
            cohort = set(json.loads(cohort_raw))
        except (json.JSONDecodeError, TypeError):
            cohort = set()
        if reader_activation_id is None:
            return None
        if _reader_key(reader_activation_id) in cohort:
            return row["content"]
        # Legacy bare-id marks (pre-#135 rows): match only within their own writing turn
        if turn_id == chain_turn_ids[0] and reader_activation_id in {
            entry for entry in cohort if isinstance(entry, int)
        }:
            return row["content"]
        return None
    return None


def _check_scalar(spec: dict[str, Any], value: Any, where: str) -> str | None:
    """The scalar type validation (number / boolean / enum / string); returns an error description or None."""
    ftype = spec.get("type")
    if ftype == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"{where}: 不是数字"
        vmin = spec.get("min")
        vmax = spec.get("max")
        if vmin is not None and value < vmin:
            return f"{where}: {value} 小于下界 {vmin}"
        if vmax is not None and value > vmax:
            return f"{where}: {value} 超过上界 {vmax}"
        return None
    if ftype == "boolean":
        if not isinstance(value, bool):
            return f"{where}: 不是布尔值"
        return None
    if ftype == "enum":
        values = spec.get("values", [])
        if value not in values:
            return f"{where}: {value!r} 不在枚举 {values} 内"
        return None
    if ftype == "string":
        if not isinstance(value, str):
            return f"{where}: 不是字符串"
        max_length = spec.get("max_length")
        if max_length is not None and len(value) > max_length:
            return f"{where}: 长度 {len(value)} 超过上限 {max_length}"
        return None
    return f"{where}: 未知类型 {ftype!r}"


def check_format_value(format_spec: dict[str, Any], value: Any) -> str | None:
    """Validate the formatted result item by item against the format schema (§4.4.2).

    Returns an error description (None = passed); the error description goes
    into the correction hint and the format_failed error message (containing
    the concrete validation error).
    """
    ftype = format_spec.get("type")
    if ftype == "list":
        if not isinstance(value, list):
            return "结果不是 JSON 数组"
        items = format_spec.get("items", {})
        low = format_spec.get("min_items")
        high = format_spec.get("max_items")
        if low is not None and len(value) < low:
            return f"数组项数 {len(value)} 少于下界 {low}"
        if high is not None and len(value) > high:
            return f"数组项数 {len(value)} 超过上界 {high}"
        for index, item in enumerate(value):
            error = _check_scalar(items, item, f"第 {index} 项")
            if error is not None:
                return error
        return None
    return _check_scalar(format_spec, value, "结果")
