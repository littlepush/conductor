"""id 生成（设计文档 D11）。

session id = `cs_` + 小写 ULID；turn id = `tn_` + 小写 ULID；
命令 id = `cmd_` + 小写 ULID。

ULID 与 baton（baton/src/baton/events.py）同规格的独立实现：
48 位毫秒时间戳 + 80 位随机数，Crockford Base32 编码 26 字符，
进程内同一毫秒对随机部分单调递增保证唯一。podium 不 import baton 包
（进程隔离，只靠冻结协议交互），故此处独立实现同一算法。

用法示例：
    session_id = new_session_id()   # "cs_01jbj0q4wfhp4s8f6pz87jmvy3"
    ts = now_ts()                   # "2026-10-16T08:30:12.345Z"
"""

from __future__ import annotations

import os
import threading
import time
from datetime import UTC, datetime

_CROCKFORD_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_LOCK = threading.Lock()
_ULID_LAST_TIME = 0
_ULID_LAST_RAND = 0


def new_ulid() -> str:
    """生成一个全局唯一的 ULID（26 字符大写），进程内单调递增。"""
    global _ULID_LAST_TIME, _ULID_LAST_RAND
    with _ULID_LOCK:
        ts = int(time.time() * 1000)
        if ts == _ULID_LAST_TIME:
            _ULID_LAST_RAND = (_ULID_LAST_RAND + 1) & ((1 << 80) - 1)
        else:
            _ULID_LAST_TIME = ts
            _ULID_LAST_RAND = int.from_bytes(os.urandom(10), "big")
        value = (_ULID_LAST_TIME << 80) | _ULID_LAST_RAND
    chars = []
    for shift in range(125, -1, -5):  # 128 位 → 26 组 5 位（最高组只占 3 位）
        chars.append(_CROCKFORD_ALPHABET[(value >> shift) & 0x1F])
    return "".join(chars)


def new_session_id() -> str:
    """生成会话 id（cs_ + 小写 ULID）。"""
    return "cs_" + new_ulid().lower()


def new_turn_id() -> str:
    """生成 turn id（tn_ + 小写 ULID）。"""
    return "tn_" + new_ulid().lower()


def new_command_id() -> str:
    """生成下行命令 id（cmd_ + 小写 ULID）。"""
    return "cmd_" + new_ulid().lower()


def new_subscription_id() -> str:
    """生成订阅 id（sub_ + 小写 ULID）。"""
    return "sub_" + new_ulid().lower()


def new_job_id() -> str:
    """生成 job id（jb_ + 小写 ULID；编排步骤执行行主键，设计 §7）。"""
    return "jb_" + new_ulid().lower()


def new_queue_id() -> str:
    """生成排队任务 id（qu_ + 小写 ULID；queued_tasks 表主键，设计 §4.2）。"""
    return "qu_" + new_ulid().lower()


def new_upload_id() -> str:
    """生成上传暂存批次 id（up_ + 小写 ULID；一次上传请求一个，staging 目录名）。"""
    return "up_" + new_ulid().lower()


def now_ts() -> str:
    """当前时刻，ISO 8601 UTC 毫秒（与协议 ts 字段同格式）。"""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
