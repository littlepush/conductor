"""baton 日志设施（决策 20：日志与本地数据归 ~/.conductor/baton/，日志轮转）。

configure_logging() 给 `baton` 根 logger 挂 RotatingFileHandler：
- 文件：~/.conductor/baton/logs/baton.log；
- 轮转：单文件 5 MiB，保留 3 个备份（baton.log.1 … baton.log.3）；
- 控制台行为不变（probe / run 的人类可读输出走 print，不混日志格式）。
"""

from __future__ import annotations

import logging
import uuid
from logging.handlers import RotatingFileHandler
from pathlib import Path

from baton.debugcache import default_root

LOG_FILE_NAME = "baton.log"
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 3


def log_dir() -> Path:
    """日志目录（~/.conductor/baton/logs/，BATON_HOME 可挪根）。"""
    return default_root() / "logs"


def log_file() -> Path:
    """当前日志文件路径（doctor 展示用）。"""
    return log_dir() / LOG_FILE_NAME


def configure_logging(level: int = logging.INFO) -> Path:
    """初始化 baton 文件日志（轮转），返回日志文件路径。

    幂等：同一文件路径已挂接则直接返回；路径变化（如 BATON_HOME 改变）时重挂。
    """
    path = log_file()
    root = logging.getLogger("baton")
    for handler in root.handlers:
        if isinstance(handler, RotatingFileHandler) and Path(handler.baseFilename) == path:
            return path
    for handler in list(root.handlers):
        root.removeHandler(handler)
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root.setLevel(level)
    root.addHandler(handler)
    root.propagate = False
    return path


def log_dir_writable() -> tuple[bool, str]:
    """日志目录可写性检查（doctor 用）：建目录 + 试写探针文件。"""
    directory = log_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / f".doctor-probe-{uuid.uuid4().hex}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True, str(directory)
    except OSError as exc:
        return False, f"{directory} (not writable: {exc})"
