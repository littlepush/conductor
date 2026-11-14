"""kimi 本地遥测读取（kimi_telemetry）单元测试与 catalog 字段声明测试。

全部用例用临时目录构造 wire 文件，测试数据自造、字段形态抄本机实测键形
（顶层 agentId / model / time / type / usage / usageScope；usage 内
inputOther / inputCacheCreation / inputCacheRead / output）。不碰真实
~/.kimi-code：每个用例要么显式传 kimi_home 参数，要么用 monkeypatch 把
KIMI_CODE_HOME 指向临时目录。

用例编号对应实施方案 §八 阶段 V1 的 9 个用例表。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from baton.catalog import CATALOG, ProviderEntry
from baton.providers.kimi_telemetry import (
    collect_turn_usage,
    snapshot_wire_offsets,
)

SESSION_ID = "session_5fcc834d-0000-4dc4-ba19-test00000000"
OTHER_ID = "session_11111111-2222-4dc4-ba19-333333333333"


# ---- 测试数据构造 ----


def _usage_line(
    *,
    input_other: float = 0,
    cache_creation: float = 0,
    cache_read: float = 0,
    output: float = 0,
    scope: str = "turn",
    agent_id: str = "main",
) -> str:
    """造一条 usage.record 事件（键形抄本机实测：2026-11-05）。"""
    return json.dumps(
        {
            "agentId": agent_id,
            "model": "kimi-k2-testing",
            "time": "2026-11-05T00:00:00.000Z",
            "type": "usage.record",
            "usage": {
                "inputOther": input_other,
                "inputCacheCreation": cache_creation,
                "inputCacheRead": cache_read,
                "output": output,
            },
            "usageScope": scope,
        }
    )


def _make_home(tmp_path: Path, name: str = "kimi-home") -> Path:
    home = tmp_path / name
    home.mkdir()
    return home


def _make_session_dir(
    home: Path, session_id: str = SESSION_ID, agents: tuple[str, ...] = ("main",)
) -> Path:
    """造出 sessions/wd_demo_ab12cd34/<session_id>/agents/<agentId>/ 目录。"""
    session_dir = home / "sessions" / "wd_demo_ab12cd34" / session_id
    for agent_id in agents:
        (session_dir / "agents" / agent_id).mkdir(parents=True)
    return session_dir


def _wire(session_dir: Path, agent_id: str = "main") -> Path:
    return session_dir / "agents" / agent_id / "wire.jsonl"


class _ListHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextmanager
def _capture_telemetry_logs() -> Iterator[list[logging.LogRecord]]:
    """直接往模块 logger 挂一个收集 handler，不依赖全局日志配置。"""
    logger = logging.getLogger("baton.providers.kimi_telemetry")
    handler = _ListHandler()
    old_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        yield handler.records
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)


# ---- 用例 1：常规累加（scope 混合 turn / session）----


def test_accumulates_mixed_scopes(tmp_path: Path) -> None:
    """多条 usage.record 混合两种 scope：input = 各条 inputOther 之和（缓存写入
    不计入），output 同理；缓存读取（inputCacheRead）累加进 cache_read_tokens、
    缓存写入（inputCacheCreation）累加进 cache_write_tokens，各自单独出键。"""
    home = _make_home(tmp_path)
    session_dir = _make_session_dir(home)
    _wire(session_dir).write_text("", encoding="utf-8")  # 快照时空文件
    snapshot = snapshot_wire_offsets(SESSION_ID, kimi_home=home)
    assert snapshot == {"agents/main/wire.jsonl": 0}

    lines = [
        _usage_line(input_other=100, output=10, scope="turn"),
        _usage_line(
            input_other=200, cache_creation=30, cache_read=1000, output=20, scope="session"
        ),
        _usage_line(input_other=1, output=2, scope="turn"),
    ]
    with _wire(session_dir).open("a", encoding="utf-8") as wire_file:
        wire_file.write("\n".join(lines) + "\n")

    result = collect_turn_usage(SESSION_ID, snapshot, kimi_home=home)
    assert result == {
        "input_tokens": 100 + 200 + 1,
        "output_tokens": 10 + 20 + 2,
        "cache_read_tokens": 1000,
        "cache_write_tokens": 30,
    }


# ---- 用例 2：偏移归属（快照前的历史记录不计入）----


def test_offset_excludes_history_records(tmp_path: Path) -> None:
    """快照前文件里已有的记录不计入本 turn，只累加快照偏移之后的新增记录。"""
    home = _make_home(tmp_path)
    session_dir = _make_session_dir(home)
    history = [_usage_line(input_other=9000, output=900, scope="session")]
    _wire(session_dir).write_text("\n".join(history) + "\n", encoding="utf-8")

    snapshot = snapshot_wire_offsets(SESSION_ID, kimi_home=home)
    assert snapshot is not None and snapshot["agents/main/wire.jsonl"] > 0

    with _wire(session_dir).open("a", encoding="utf-8") as wire_file:
        wire_file.write(_usage_line(input_other=50, output=5) + "\n")

    result = collect_turn_usage(SESSION_ID, snapshot, kimi_home=home)
    assert result == {
        "input_tokens": 50,
        "output_tokens": 5,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
    }


# ---- 用例 3：子 agent 文件中途新建（整份计入）----


def test_subagent_file_created_mid_turn_counts_fully(tmp_path: Path) -> None:
    """快照时不存在的子 agent 文件（不在快照里）按 0 计：turn 中途新建后，
    里面的记录全部计入。"""
    home = _make_home(tmp_path)
    session_dir = _make_session_dir(home)  # 只有 main 的目录
    _wire(session_dir).write_text("", encoding="utf-8")
    snapshot = snapshot_wire_offsets(SESSION_ID, kimi_home=home)
    assert snapshot == {"agents/main/wire.jsonl": 0}

    # turn 中途：子 agent 的遥测文件出现了
    sub_wire = _wire(session_dir, "agent-0")
    sub_wire.parent.mkdir(parents=True, exist_ok=True)
    sub_wire.write_text(
        "\n".join(
            [
                _usage_line(input_other=11, output=1, agent_id="agent-0"),
                _usage_line(input_other=22, output=2, agent_id="agent-0"),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    with _wire(session_dir).open("a", encoding="utf-8") as wire_file:
        wire_file.write(_usage_line(input_other=7, output=3) + "\n")

    result = collect_turn_usage(SESSION_ID, snapshot, kimi_home=home)
    assert result == {
        "input_tokens": 11 + 22 + 7,
        "output_tokens": 1 + 2 + 3,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
    }


# ---- 用例 4：子 agent 文件快照时已存在（只计新增）----


def test_subagent_file_existing_at_snapshot_counts_only_new(tmp_path: Path) -> None:
    """快照时已存在的子 agent 文件按当时的偏移计，只累加新增部分。"""
    home = _make_home(tmp_path)
    session_dir = _make_session_dir(home, agents=("main", "agent-0"))
    _wire(session_dir).write_text("", encoding="utf-8")
    sub_wire = _wire(session_dir, "agent-0")
    sub_wire.write_text(_usage_line(input_other=999, output=999, agent_id="agent-0") + "\n")

    snapshot = snapshot_wire_offsets(SESSION_ID, kimi_home=home)
    assert snapshot is not None
    assert snapshot["agents/agent-0/wire.jsonl"] > 0

    with sub_wire.open("a", encoding="utf-8") as wire_file:
        wire_file.write(_usage_line(input_other=8, output=2, agent_id="agent-0") + "\n")

    result = collect_turn_usage(SESSION_ID, snapshot, kimi_home=home)
    assert result == {
        "input_tokens": 8,
        "output_tokens": 2,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
    }


# ---- 用例 5：损坏行 / 全零记录 / 非数值字段（跳过不炸、不计入）----


def test_skips_corrupt_zero_and_non_numeric_records(tmp_path: Path) -> None:
    """损坏行、四项全零、非数值字段（字符串/布尔/负数/inf/nan）各自被跳过，
    不中断整个读取；合格记录正常累加（小数按整数截断）。"""
    home = _make_home(tmp_path)
    session_dir = _make_session_dir(home)
    _wire(session_dir).write_text("", encoding="utf-8")
    snapshot = snapshot_wire_offsets(SESSION_ID, kimi_home=home)

    weird_lines = [
        "garbage line { not json",  # 损坏行
        "[]",  # JSON 合法但不是对象
        _usage_line(),  # 四项全零：整条跳过
        json.dumps(  # 非数值字段（字符串）按 0 → 全零 → 跳过
            {
                "agentId": "main",
                "model": "kimi-k2-testing",
                "time": "2026-11-05T00:00:00.000Z",
                "type": "usage.record",
                "usage": {
                    "inputOther": "abc",
                    "inputCacheCreation": 0,
                    "inputCacheRead": 0,
                    "output": 0,
                },
                "usageScope": "turn",
            }
        ),
        json.dumps(  # 负数按 0；output 2.5 是有限正数 → 计 2（整数截断）
            {
                "agentId": "main",
                "model": "kimi-k2-testing",
                "time": "2026-11-05T00:00:00.000Z",
                "type": "usage.record",
                "usage": {
                    "inputOther": -5,
                    "inputCacheCreation": 0,
                    "inputCacheRead": 0,
                    "output": 2.5,
                },
                "usageScope": "turn",
            }
        ),
        json.dumps(  # nan 按 0 → 全零 → 跳过
            {
                "agentId": "main",
                "model": "kimi-k2-testing",
                "time": "2026-11-05T00:00:00.000Z",
                "type": "usage.record",
                "usage": {
                    "inputOther": 0,
                    "inputCacheCreation": 0,
                    "inputCacheRead": 0,
                    "output": float("nan"),
                },
                "usageScope": "turn",
            }
        ),
    ]
    with _wire(session_dir).open("a", encoding="utf-8") as wire_file:
        wire_file.write("\n".join(weird_lines) + "\n")
        wire_file.write(_usage_line(input_other=50, output=5) + "\n")

    result = collect_turn_usage(SESSION_ID, snapshot, kimi_home=home)
    assert result == {
        "input_tokens": 50,
        "output_tokens": 5 + 2,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
    }


# ---- 用例 6：会话目录定位（目录名直配 / 索引反查 / 都不中）----


def test_locate_by_directory_name(tmp_path: Path) -> None:
    """目录名直配：目录名本身就是会话 id，没有索引文件也能定位。"""
    home = _make_home(tmp_path)
    session_dir = _make_session_dir(home)
    _wire(session_dir).write_text(_usage_line(input_other=3, output=1), encoding="utf-8")

    snapshot = snapshot_wire_offsets(SESSION_ID, kimi_home=home)
    assert snapshot == {"agents/main/wire.jsonl": _wire(session_dir).stat().st_size}


def test_locate_via_session_index(tmp_path: Path) -> None:
    """索引反查：sessions 下没有与 id 同名的目录，session_index.jsonl 里
    按 sessionId 反查 sessionDir（本机实测是绝对路径）命中。"""
    home = _make_home(tmp_path)
    # 会话目录名与 id 不一致（模拟目录被改名 / 索引指向别处的情形）
    session_dir = home / "sessions" / "wd_demo_ab12cd34" / OTHER_ID
    (session_dir / "agents" / "main").mkdir(parents=True)
    _wire(session_dir).write_text(_usage_line(input_other=6, output=2), encoding="utf-8")
    (home / "session_index.jsonl").write_text(
        json.dumps({"sessionId": SESSION_ID, "sessionDir": str(session_dir), "workDir": "/demo"})
        + "\n",
        encoding="utf-8",
    )

    snapshot = snapshot_wire_offsets(SESSION_ID, kimi_home=home)
    assert snapshot == {"agents/main/wire.jsonl": _wire(session_dir).stat().st_size}


def test_locate_failure_returns_none(tmp_path: Path) -> None:
    """两级定位都失败：快照与收集都返回 None，不抛异常。"""
    home = _make_home(tmp_path)
    (home / "sessions" / "wd_other").mkdir(parents=True)  # 只有别的会话

    assert snapshot_wire_offsets(SESSION_ID, kimi_home=home) is None
    assert collect_turn_usage(SESSION_ID, {}, kimi_home=home) is None


# ---- 用例 7：KIMI_CODE_HOME 指向临时目录（环境变量缺省解析）----


def test_env_kimi_code_home_used_when_param_absent(
    tmp_path: Path, monkeypatch: __import__("pytest").MonkeyPatch
) -> None:
    """不传 kimi_home 时按环境变量解析：KIMI_CODE_HOME 指向临时目录，
    读到的是临时目录里的文件。"""
    home = _make_home(tmp_path)
    monkeypatch.setenv("KIMI_CODE_HOME", str(home))
    session_dir = _make_session_dir(home)
    _wire(session_dir).write_text("", encoding="utf-8")
    snapshot = snapshot_wire_offsets(SESSION_ID)
    assert snapshot is not None

    with _wire(session_dir).open("a", encoding="utf-8") as wire_file:
        wire_file.write(_usage_line(input_other=9, output=4) + "\n")

    result = collect_turn_usage(SESSION_ID, snapshot)
    assert result == {
        "input_tokens": 9,
        "output_tokens": 4,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
    }


# ---- 用例 8：文件被截断（当前大小 < 快照偏移）----


def test_truncated_file_skipped_not_reread(tmp_path: Path) -> None:
    """文件被截断：该文件按读不到处理（整 turn 缺键），绝不从 0 重读——
    截断后残留的一条合格记录若被重读会混入结果，返回 None 恰好证明没重读。"""
    home = _make_home(tmp_path)
    session_dir = _make_session_dir(home)
    history = [
        _usage_line(input_other=100, output=10),
        _usage_line(input_other=200, output=20),
        _usage_line(input_other=300, output=30),
    ]
    _wire(session_dir).write_text("\n".join(history) + "\n", encoding="utf-8")

    snapshot = snapshot_wire_offsets(SESSION_ID, kimi_home=home)
    assert snapshot is not None and snapshot["agents/main/wire.jsonl"] > 0

    # 截断：重写成一份更短的文件（残留一条合格记录）
    _wire(session_dir).write_text(_usage_line(input_other=7, output=7) + "\n")

    with _capture_telemetry_logs() as records:
        result = collect_turn_usage(SESSION_ID, snapshot, kimi_home=home)
    assert result is None
    assert any("(truncated)" in record.getMessage() for record in records)


# ---- 用例 9：文件 / 目录不存在（返回空，不抛异常）----


def test_missing_dir_or_home_returns_none(tmp_path: Path) -> None:
    """各种缺失情形都返回 None：根目录不存在、sessions 不存在、
    快照成功后会话目录被删、快照本身为 None。"""
    missing_home = _make_home(tmp_path)  # 空目录：无 sessions、无索引
    assert snapshot_wire_offsets(SESSION_ID, kimi_home=missing_home) is None
    assert collect_turn_usage(SESSION_ID, {}, kimi_home=missing_home) is None
    # 快照阶段就没成功：没有归属依据，收集直接放弃
    assert collect_turn_usage(SESSION_ID, None, kimi_home=missing_home) is None

    # 快照成功后会话目录被删（turn 中途目录消失）
    home = _make_home(tmp_path, name="kimi-home-later")
    session_dir = _make_session_dir(home)
    _wire(session_dir).write_text("", encoding="utf-8")
    snapshot = snapshot_wire_offsets(SESSION_ID, kimi_home=home)
    assert snapshot == {"agents/main/wire.jsonl": 0}
    import shutil

    shutil.rmtree(home / "sessions")
    assert collect_turn_usage(SESSION_ID, snapshot, kimi_home=home) is None


def test_empty_snapshot_means_all_files_new(tmp_path: Path) -> None:
    """空字典快照是合法状态（目录存在但没有 wire 文件）：之后出现的文件
    全部按 0 计、整份计入，与 None（快照失败）含义不同。"""
    home = _make_home(tmp_path)
    session_dir = _make_session_dir(home)  # agents/main 目录在，但 wire 文件还没有
    snapshot = snapshot_wire_offsets(SESSION_ID, kimi_home=home)
    assert snapshot == {}

    _wire(session_dir).write_text(_usage_line(input_other=5, output=6) + "\n")

    result = collect_turn_usage(SESSION_ID, snapshot, kimi_home=home)
    assert result == {
        "input_tokens": 5,
        "output_tokens": 6,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
    }


# ---- D7：日志行为（成功记 info 快照清单；失败记 warning）----


def test_collect_success_logs_snapshot_offsets_info(tmp_path: Path) -> None:
    """收集完成时以 info 级别记下文件清单与字节偏移，形如
    kimi usage snapshot: agents/main/wire.jsonl@123, agents/agent-0/wire.jsonl@0(new)"""
    home = _make_home(tmp_path)
    session_dir = _make_session_dir(home)
    _wire(session_dir).write_text("", encoding="utf-8")
    snapshot = snapshot_wire_offsets(SESSION_ID, kimi_home=home)

    with _wire(session_dir).open("a", encoding="utf-8") as wire_file:
        wire_file.write(_usage_line(input_other=1, output=1) + "\n")
    sub_wire = _wire(session_dir, "agent-0")
    sub_wire.parent.mkdir(parents=True, exist_ok=True)
    sub_wire.write_text(_usage_line(input_other=2, output=2, agent_id="agent-0") + "\n")

    with _capture_telemetry_logs() as records:
        result = collect_turn_usage(SESSION_ID, snapshot, kimi_home=home)
    assert result == {
        "input_tokens": 3,
        "output_tokens": 3,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
    }
    messages = [record.getMessage() for record in records if record.levelno == logging.INFO]
    assert any(
        message.startswith("kimi usage snapshot:")
        and "agents/main/wire.jsonl@0" in message
        and "agents/agent-0/wire.jsonl@0(new)" in message
        for message in messages
    )


def test_collect_failure_logs_warning(tmp_path: Path) -> None:
    """会话目录定位失败：记 warning，返回 None，不抛异常。"""
    home = _make_home(tmp_path)
    with _capture_telemetry_logs() as records:
        result = collect_turn_usage(SESSION_ID, {}, kimi_home=home)
    assert result is None
    warnings = [record.getMessage() for record in records if record.levelno == logging.WARNING]
    assert any("the session directory cannot be located" in message for message in warnings)


# ---- 定位守卫：会话 id 为 "." / ".." 形式时显式拒绝（拼进路径的值从严）----


def test_session_id_dot_forms_rejected(tmp_path: Path) -> None:
    """会话 id 为 "." / ".." 时直接拒绝定位：快照与收集都返回 None，
    不抛异常。特意造出一个真实存在的会话目录，证明「拒绝」来自守卫本身
    而不是目录不存在。"""
    home = _make_home(tmp_path)
    session_dir = _make_session_dir(home)
    _wire(session_dir).write_text(_usage_line(input_other=1, output=1), encoding="utf-8")

    assert snapshot_wire_offsets(".", kimi_home=home) is None
    assert snapshot_wire_offsets("..", kimi_home=home) is None
    assert collect_turn_usage(".", {}, kimi_home=home) is None
    assert collect_turn_usage("..", {}, kimi_home=home) is None


# ---- 快照里有、收集时已消失的文件补 (missing) 标记 ----


def test_snapshot_path_missing_at_collect_marked_in_log(tmp_path: Path) -> None:
    """快照里有、收集时已不存在（部分消失）的路径补 (missing) 标记进 info
    快照日志；其余文件照常收集，数值不受影响。"""
    home = _make_home(tmp_path)
    session_dir = _make_session_dir(home, agents=("main", "agent-0"))
    _wire(session_dir).write_text("", encoding="utf-8")
    _wire(session_dir, "agent-0").write_text("", encoding="utf-8")
    snapshot = snapshot_wire_offsets(SESSION_ID, kimi_home=home)
    assert snapshot is not None

    # turn 期间：main 写了新记录；agent-0 的遥测文件整个消失
    with _wire(session_dir).open("a", encoding="utf-8") as wire_file:
        wire_file.write(_usage_line(input_other=7, output=3) + "\n")
    _wire(session_dir, "agent-0").unlink()

    with _capture_telemetry_logs() as records:
        result = collect_turn_usage(SESSION_ID, snapshot, kimi_home=home)
    assert result == {
        "input_tokens": 7,
        "output_tokens": 3,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
    }
    messages = [record.getMessage() for record in records if record.levelno == logging.INFO]
    assert any(
        message.startswith("kimi usage snapshot:")
        and "agents/agent-0/wire.jsonl@0(missing)" in message
        and "agents/main/wire.jsonl@0" in message
        for message in messages
    )


# ---- catalog 字段声明（D5：与 default_mode / auth_probe 同构）----


def test_usage_telemetry_defaults_to_none() -> None:
    """缺省 None：行为与没有这个字段完全一致。"""
    entry = ProviderEntry(name="demo", mode="acp", command="demo")
    assert entry.usage_telemetry is None


def test_kimi_entry_declares_wire_telemetry() -> None:
    """kimi 条目声明 "kimi-wire"。"""
    assert CATALOG["kimi"].usage_telemetry == "kimi-wire"


def test_other_entries_do_not_declare_telemetry() -> None:
    """其余 provider 不声明：opencode / zcode 的 usage 只来自协议通道。"""
    for name in ("opencode", "zcode"):
        assert CATALOG[name].usage_telemetry is None
