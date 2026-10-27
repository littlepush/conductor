"""podium 日志设施（设计文档 D4 / §8.1 通用约定 P8）。

- 文件：<home>/logs/podium.log，单文件 5 MiB，保留 3 个备份（与 baton 同规格）；
- 控制台：只输出人类可读的启动信息与状态（print），不混日志格式；
- 访问日志：自定义格式，只记方法、路径（不含查询串）、状态码、耗时——
  `?token=` 永不落日志文件。

用法示例：
    config = load_config()
    path = configure_logging(config)   # 返回日志文件路径
    logging.getLogger("podium").info("启动完成")
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from aiohttp.web_log import AbstractAccessLogger

from podium import __version__
from podium.config import Config

LOG_FILE_NAME = "podium.log"
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 3


def configure_logging(config: Config, level: int = logging.INFO) -> Path:
    """给 podium 根 logger 挂轮转文件 handler，返回日志文件路径。

    幂等：同一文件路径已挂接则直接返回；路径变化（如 --home 改变）时重挂。
    访问日志用的 podium.access 是 podium 的子 logger，自动落进同一文件。
    """
    path = config.log_file
    root = logging.getLogger("podium")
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


class AccessLogger(AbstractAccessLogger):
    """访问日志：不含查询串（设计文档 §8.1 P8，`?token=` 不落日志）。

    一行格式：`GET /api/health 200 3ms`——方法、路径、状态码、耗时。
    只取 request.path（不含查询串），绝不用 request.query_string / raw_path。
    """

    def log(self, request, response, time: float) -> None:
        duration_ms = time * 1000
        self.logger.info(
            "%s %s %s %.0fms",
            request.method,
            request.path,  # 只取路径，查询串（如 ?token=）不落日志
            response.status,
            duration_ms,
        )


def print_startup_info(config: Config, *, log_path: Path, baton_version: str | None) -> None:
    """控制台启动信息（人类可读，设计文档 §2.4：不打印裸 JSON）。"""
    lines = [
        f"podium v{__version__} 已启动",
        f"  监听地址：http://{config.host}:{config.port}",
        f"  存储：{config.db_path}",
        f"  日志：{log_path}",
        f"  鉴权：{config.auth_summary()}",
    ]
    if baton_version:
        lines.append(f"  baton：{baton_version}")
    else:
        lines.append("  baton：未探测到（不影响启动；发布任务时需要，可经 --baton-exec 指定路径）")
    if config.effective_webroot.is_dir():
        lines.append(
            f"  Web 界面：http://{config.host}:{config.port}/web/（静态目录 {config.effective_webroot}）"
        )
    print("\n".join(lines), flush=True)


def print_shutdown_info() -> None:
    """控制台关停信息。"""
    print("podium 已停止", flush=True)
