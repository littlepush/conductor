"""产物读写与 format 校验（设计文档 §4.4）。

- 产物 = 编排内各 step 产出的 response（可选先经 formatter 格式化），
  以 key 标识、turn 级生命周期；与文件系统无关（不读写任何磁盘文件）；
- 写入：overwrite 覆盖 / append 以权威分隔符累积；内容（含 append 累计）
  超 2 MiB → ArtifactOverflow（turn 终态 failed(artifact_overflow)）；
- format 声明的运行期校验：formatter 输出的解析值逐项对照 schema
  （类型 / 枚举 / 边界），失败原因作为纠正提示与 format_failed 错误信息；
- 接续链内的读取与累积：接续链是同一逻辑流程的分段执行，产物跨 turn
  继承（仅限接续链内），append 的累积范围是「本接续链内」。

用法示例：
    await write_artifact(store, turn_id=..., session_id=..., name="plan",
                         job_id=..., content=response_text,
                         formatted=False, format_spec=None, update_mode="overwrite")
    content = await read_artifact(store, turn_id, "plan")
    content = await read_artifact_chain(store, ["t2", "t1"], "plan")
"""

from __future__ import annotations

import json
from typing import Any

from podium.store import Store

# 写入产物的内容上限（§4.4.4：含 append 累计；截断会静默破坏数据，严格失败）
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024
# append 模式的权威分隔符（templates.md 保存原文）
APPEND_SEPARATOR = "\n\n---\n\n"


class ArtifactOverflow(Exception):
    """产物内容超过 2 MiB（error_code=artifact_overflow）。"""


def merge_append(existing: str | None, new_content: str) -> str:
    """append 累积：权威分隔符拼接（existing 为空即首次写入）。"""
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
    created_at: str,
    chain_turn_ids: list[str] | None = None,
) -> None:
    """写入产物（§4.4.1 / §4.4.6）。

    update_mode=overwrite 覆盖写；append 读现值按分隔符累积后整体写回。
    超过 2 MiB 抛 ArtifactOverflow（调用方转 turn failed(artifact_overflow)，
    错误信息含 key 与体积）。

    chain_turn_ids：接续链上的 turn 标识（新的在前）。append 的累积范围
    是「本接续链内」——接续链是同一逻辑流程的分段执行，append 产物在
    链上连续累积。缺省（普通 turn）只有本 turn，累积范围即本 turn 内。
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
    )


async def read_artifact(store: Store, turn_id: str, name: str) -> str | None:
    """读取产物当前值（§4.4.6 读取时机：overwrite 最新一次 / append 全部累积）。"""
    row = await store.get_artifact(turn_id, name)
    return row["content"] if row is not None else None


async def read_artifact_chain(store: Store, chain_turn_ids: list[str], name: str) -> str | None:
    """读取产物在接续链上的当前值（新的在前，最近一次写入的算数）。

    普通 turn 的链只有它自己，行为与 `read_artifact` 一致；接续链上的
    读取跨 turn 生效（产物跨 turn 继承，仅限接续链内）。
    """
    for turn_id in chain_turn_ids:
        row = await store.get_artifact(turn_id, name)
        if row is not None:
            return row["content"]
    return None


def _check_scalar(spec: dict[str, Any], value: Any, where: str) -> str | None:
    """标量类型校验（number / boolean / enum / string），返回错误说明或 None。"""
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
    """格式化结果对照 format schema 逐项校验（§4.4.2）。

    返回错误说明（None = 通过）；错误说明进入纠正提示与 format_failed
    错误信息（含具体校验错误）。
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
