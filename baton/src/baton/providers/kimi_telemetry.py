"""kimi 本地遥测读取：从 wire.jsonl 补齐 turn 的计费 token（usage_telemetry="kimi-wire"）。

背景：kimi 不经 ACP 提供计费 token——session/prompt 应答只有 stopReason，
usage_update 通知只有上下文占用（used / size）。计费数据只写进 kimi 自己的
本地遥测文件 wire.jsonl，不经 ACP 外传。本模块从这些文件读出 usage.record
事件的四个数量字段，映射成协议键 input_tokens / output_tokens /
cache_read_tokens / cache_write_tokens，供 turn 结束时补进
turn_finished.usage 的缺失键。

归属方式（按字节偏移）：baton 每个 turn 一个进程、独占一条 ACP 会话，所以
「turn 开始时的文件字节偏移」就能把 wire.jsonl 新增的记录精确归属到本 turn：

1. turn 开始（下发 session/prompt 前）调用 snapshot_wire_offsets()：记录会话
   目录下每个 agents/*/wire.jsonl 当时的字节大小；快照时不存在的文件（比如
   turn 中途才创建的子 agent 遥测）在收集时按 0 计；
2. turn 结束后调用 collect_turn_usage()：从各文件的快照偏移处读到文件末尾，
   累加全部 usage.record 事件（usageScope 为 turn 与 session 的都计入，两者
   都是真实模型调用的按条增量）。

映射公式：input_tokens = inputOther（不含缓存读也不含缓存写）；
output_tokens = output；cache_read_tokens = inputCacheRead；
cache_write_tokens = inputCacheCreation（缓存写入单独出键——五类 token
互斥，与 opencode 的 cachedReadTokens、zcode 的 cacheReadTokens /
cacheWriteTokens 对齐，2026-11-06 统一口径，参照 kimi-builders/usage
本地快照 v1 的五分类模型）。

失败语义：全程异常保护，任何一步失败都返回 None（消费方按缺键处理，
不虚构 0），warning 记入 baton 文件日志（~/.conductor/baton/logs/baton.log）；
收集完成时把本次读到的文件清单与字节偏移以 info 级别记入同一日志——快照
偏移只存在于进程内存，事后不可知，记下它人工复核才有依据。只解析数量
字段，不读取、不保存、不上报对话内容。

使用示例（形态示意）::

    snapshot = snapshot_wire_offsets(agent_session_id)
    # ... 下发 prompt，等到 turn 终态 ...
    supplement = collect_turn_usage(agent_session_id, snapshot)
    if supplement is not None:
        # supplement 含 input_tokens / output_tokens / cache_read_tokens /
        # cache_write_tokens 四个键，按调用方规则合并进 turn_finished.usage
        # 的缺失键

会话目录定位（两级，都失败返回 None）：

1. 目录名直配：sessions/<工作目录目录>/<会话 id>/，目录名本身就是会话 id
   （2026-11-05 本机实测）；
2. 反查索引：读 session_index.jsonl，按 sessionId 等于会话 id 找 sessionDir
   （本机实测是绝对路径；遇到相对路径按根目录拼接）；
3. KIMI_CODE_HOME 解析（环境变量优先，缺省 ~/.kimi-code）与
   providers/kimi_login.py 的既有行为一致，保证和被 spawn 的 kimi 进程
   看到同一份目录。
"""

from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path

_LOG = logging.getLogger(__name__)

# kimi 遥测里记录 token 用量的事件类型名（2026-11-05 本机实测键形）
_USAGE_EVENT_TYPE = "usage.record"

# 会话目录下遥测文件的固定形态：<会话目录>/agents/<agentId>/wire.jsonl，
# agentId 有 main（主 agent）与 agent-0 之类（子 agent），各自一份文件
_WIRE_GLOB = "agents/*/wire.jsonl"

# usage 对象里的四个数量字段（2026-11-05 本机实测键形）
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

# turn_finished.usage 的协议键（报告协议 v1：键形不变、只加不删）
_INPUT_TOKENS_KEY = "input_tokens"
_OUTPUT_TOKENS_KEY = "output_tokens"
_CACHE_READ_TOKENS_KEY = "cache_read_tokens"
_CACHE_WRITE_TOKENS_KEY = "cache_write_tokens"


def snapshot_wire_offsets(
    agent_session_id: str, *, kimi_home: str | Path | None = None
) -> dict[str, int] | None:
    """turn 开始时记录快照：会话目录下每个 agents/*/wire.jsonl 当时的字节大小。

    返回 {相对路径: 字节大小}，相对路径以会话目录为基准（形如
    "agents/main/wire.jsonl"）。会话目录定位不到或任何一步出错时返回 None
    （消费方按缺键处理）。快照时目录存在、但还没有任何 wire 文件时返回
    空字典——这不是失败，收集时所有文件按 0 计（对应 turn 中途新建的
    子 agent 遥测文件）。

    kimi_home 是 kimi 数据根目录，仅供测试注入临时目录；缺省按模块注释的
    规则解析（环境变量 KIMI_CODE_HOME 优先，缺省 ~/.kimi-code）。
    """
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
    """turn 结束后从快照偏移处读到文件末尾，累加 usage.record，映射协议键。

    返回 {"input_tokens": ..., "output_tokens": ..., "cache_read_tokens": ...,
    "cache_write_tokens": ...}；读不到、或者窗口内没有一条合格记录时返回
    None（消费方按缺键处理，不虚构 0）。窗口内没有合格记录也可能说明
    上游格式变了，此时如实缺键比报 0 安全。

    snapshot 传 None 表示快照阶段就没成功（当时已记 warning），没有归属
    依据，直接放弃。kimi_home 的含义与 snapshot_wire_offsets 相同。

    防御规则：文件当前大小小于快照偏移（文件被截断或轮转）时，该文件按
    读不到处理，绝不从 0 重读——否则历史记录会被重复计入本 turn。
    """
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
                # 连文件大小都取不到：按读不到处理，这一份不参与本 turn，
                # 也绝不从 0 重读（避免把历史记录重复计入）
                parts.append(f"{relative_path}@{offset}{mark}(unreadable)")
                continue
            if current_size < offset:
                # 文件被截断或轮转：按读不到处理，不从 0 重读
                # （避免把历史记录重复计入本 turn）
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
        # 快照里有、收集时已不存在的文件：补 (missing) 标记（快照里有多个文件、
        # 部分消失时没有其他日志可查，这里补上才能让人工复核在任意情形下都有
        # 完整依据；全部消失的情形由前面「一个 wire 文件都没有」的 warning
        # 异常保护覆盖）
        for relative_path in sorted(snapshot):
            if relative_path not in seen_paths:
                parts.append(f"{relative_path}@{snapshot[relative_path]}(missing)")
        # 快照偏移只存在于进程内存，事后不可知，必须记进日志，
        # 事后人工复核（按日志里的偏移重算）才有依据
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
    """从偏移处读到文件末尾，累加合格的 usage.record。

    返回（input 增量合计，output 增量合计，cache_read 增量合计，cache_write
    增量合计，合格记录条数）。损坏行跳过，不让单行问题中断整个读取。
    """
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
    """一行字节 → 本行的（input 增量，output 增量，cache_read 增量，cache_write 增量）；不是合格的 usage.record 返回 None。

    合格标准（解析语义移植自开源项目 kimi-builders/usage 的解析器）：

    - JSON 能解析、顶层是对象、type == "usage.record"；
    - usage 是对象，四个数量字段中至少一个是有限正数（四个全 0 整条跳过）；
    - usageScope 不过滤：turn（正常 step）与 session（重试、压缩等其他真实
      模型调用）都是按条增量，都计入；
    - time 字段不校验：本模块按字节偏移归属，不需要时间分桶（与开源解析器
      的刻意差异——它校验时间是为了按时间分桶）。
    """
    try:
        event = json.loads(raw_line)
    except ValueError:
        # 损坏行（JSON 解析失败，含字节编码不完整）：跳过，
        # 不让单行问题中断整个读取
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
    """数量字段取值：不是有限正数一律按 0（字符串、布尔、负数、inf/nan 都不算）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    if not math.isfinite(value) or value <= 0:
        return 0
    return int(value)


def _resolve_kimi_home(kimi_home: str | Path | None) -> Path:
    """kimi 数据根目录：显式参数（测试注入用）优先，其次环境变量
    KIMI_CODE_HOME，缺省 ~/.kimi-code——与 providers/kimi_login.py 的既有
    解析行为一致。"""
    if kimi_home is not None:
        return Path(kimi_home)
    return Path(os.environ.get("KIMI_CODE_HOME") or Path.home() / ".kimi-code")


def _find_session_dir(home: Path, agent_session_id: str) -> Path | None:
    """两级定位 kimi 会话目录，都失败返回 None（定位规则见模块注释）。"""
    if (
        not agent_session_id
        or agent_session_id in (".", "..")
        or "/" in agent_session_id
        or "\\" in agent_session_id
    ):
        # 会话 id 要拼进路径：空值、路径分隔符与 "." / ".." 形式的值直接不认
        # （拼进路径的值从严，异常保护）
        return None
    # 第一级：目录名直配——sessions/<工作目录目录>/<会话 id>/
    sessions_root = home / "sessions"
    if sessions_root.is_dir():
        for workspace_dir in sorted(sessions_root.iterdir()):
            if not workspace_dir.is_dir():
                continue
            direct_match = workspace_dir / agent_session_id
            if direct_match.is_dir():
                return direct_match
    # 第二级：反查索引——session_index.jsonl 每行一条记录，
    # 按 sessionId 等于会话 id 找 sessionDir
    index_path = home / "session_index.jsonl"
    if not index_path.is_file():
        return None
    try:
        with index_path.open("rb") as index_file:
            for raw_line in index_file:
                try:
                    record = json.loads(raw_line)
                except ValueError:
                    continue  # 损坏行跳过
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
