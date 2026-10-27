"""配置读取与优先级合并（设计文档 D4 / D5 / §6.7）。

优先级：命令行参数 > 环境变量 > 默认值。

- 环境变量：PODIUM_HOME / PODIUM_HOST / PODIUM_PORT / PODIUM_AUTH_USER /
  PODIUM_AUTH_PASSWORD / PODIUM_API_TOKEN / PODIUM_BATON_EXEC /
  PODIUM_WEBROOT / PODIUM_CORS_ORIGIN；
- 默认值：监听 0.0.0.0:4099，数据根目录 $HOME/.conductor/podium，
  baton 可执行文件从 PATH 查找；webroot 未配置时自动推导
  （$PODIUM_HOME/share/web，缺目录则扫描 sys.path 探测 musical
  的 conductor/musical 产物目录），cors_origin 缺省关闭。

用法示例：
    config = load_config(cli_host=None, cli_port=None, cli_home=None)
    config.ensure_dirs()  # 建数据目录与日志目录
    config.db_path        # <home>/podium.db
    config.log_file       # <home>/logs/podium.log
    config.effective_webroot  # 静态资源实际使用的目录
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

ENV_HOME = "PODIUM_HOME"
ENV_HOST = "PODIUM_HOST"
ENV_PORT = "PODIUM_PORT"
ENV_AUTH_USER = "PODIUM_AUTH_USER"
ENV_AUTH_PASSWORD = "PODIUM_AUTH_PASSWORD"
ENV_API_TOKEN = "PODIUM_API_TOKEN"
ENV_BATON_EXEC = "PODIUM_BATON_EXEC"
ENV_WEBROOT = "PODIUM_WEBROOT"
ENV_CORS_ORIGIN = "PODIUM_CORS_ORIGIN"

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 4099
DEFAULT_BATON_EXEC = "baton"


def default_home() -> Path:
    """默认数据根目录：$HOME/.conductor/podium（macOS 沙盒下 $HOME 即容器目录）。"""
    return Path.home() / ".conductor" / "podium"


def musical_webroot() -> Path | None:
    """扫描 sys.path 找 musical 的静态产物目录（第一个含 index.html 的 <入口>/conductor/musical）。

    这一种探测同时覆盖全部运行形态：workspace 可编辑安装（musical/src 在
    sys.path 上）、musical wheel 安装（site-packages 在 sys.path 上）、
    PyInstaller 单一二进制（_MEIPASS 在 sys.path 上）。命中条件是
    「目录存在且含 index.html」，避免被同名空目录误命中；sys.path 里的
    zip 条目（如 PyInstaller 的 base_library.zip）拼接后不是目录，
    判定自然失败，无需特判。
    """
    for entry in sys.path:
        candidate = Path(entry) / "conductor" / "musical"
        if candidate.is_dir() and (candidate / "index.html").is_file():
            return candidate
    return None


@dataclass(frozen=True)
class Config:
    """podium 运行配置（已按优先级合并后的最终值）。

    webroot 为 None 表示未显式配置，由 effective_webroot 按
    「$home/share/web（存在）→ musical 探测」顺序自动推导；
    cors_origin 为 None 表示关闭开发跨域。
    """

    host: str
    port: int
    home: Path
    auth_user: str | None
    auth_password: str | None
    api_token: str | None
    baton_exec: str
    webroot: Path | None = None
    cors_origin: str | None = None

    @property
    def effective_webroot(self) -> Path:
        """静态资源实际使用的目录：显式配置 > $home/share/web（存在）> musical 探测。

        三个来源都不存在时返回 $home/share/web（缺省路径），由挂载方按 is_dir()
        判定后不挂载并打日志说明。
        """
        if self.webroot is not None:
            return self.webroot
        home_web = self.home / "share" / "web"
        if home_web.is_dir():
            return home_web
        discovered = musical_webroot()
        return discovered if discovered is not None else home_web

    @property
    def db_path(self) -> Path:
        """SQLite 数据库路径（WAL 模式）。"""
        return self.home / "podium.db"

    @property
    def log_dir(self) -> Path:
        """日志目录。"""
        return self.home / "logs"

    @property
    def log_file(self) -> Path:
        """当前日志文件路径。"""
        return self.log_dir / "podium.log"

    @property
    def basic_ready(self) -> bool:
        """Basic 鉴权是否配置完整（账号与密码都在才算）。"""
        return bool(self.auth_user) and bool(self.auth_password)

    def has_auth(self) -> bool:
        """是否配置了任一凭证（Basic 或 API Token）。"""
        return self.basic_ready or bool(self.api_token)

    def auth_summary(self) -> str:
        """鉴权模式的一句话描述（控制台启动信息用）。"""
        if self.basic_ready and self.api_token:
            return "Basic + API Token"
        if self.basic_ready:
            return "Basic（账号密码）"
        if self.api_token:
            return "API Token"
        return "无鉴权（未配置凭证，放行所有请求）"

    def ensure_dirs(self) -> None:
        """确保数据目录与日志目录存在（幂等，启动时调用）。"""
        self.home.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)


def _env(name: str) -> str | None:
    """读环境变量，空串视为未设置，两侧去空白。"""
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def load_config(
    *,
    cli_host: str | None = None,
    cli_port: int | None = None,
    cli_home: str | None = None,
    cli_auth_user: str | None = None,
    cli_auth_password: str | None = None,
    cli_api_token: str | None = None,
    cli_baton_exec: str | None = None,
    cli_webroot: str | None = None,
    cli_cors_origin: str | None = None,
) -> Config:
    """按「参数 > 环境变量 > 默认值」合并出最终配置。

    cli_* 传 None 表示命令行未提供。环境变量端口不合法时抛 ValueError
    （消息里带环境变量名，cli 层转为人类可读的报错退出）。
    """
    host = cli_host or _env(ENV_HOST) or DEFAULT_HOST

    port: int | None = cli_port
    if port is None:
        env_port = _env(ENV_PORT)
        if env_port is not None:
            try:
                port = int(env_port)
            except ValueError:
                raise ValueError(f"环境变量 {ENV_PORT} 不是合法端口：{env_port!r}") from None
    port = port if port is not None else DEFAULT_PORT

    if cli_home:
        home = Path(cli_home).expanduser()
    else:
        env_home = _env(ENV_HOME)
        home = Path(env_home).expanduser() if env_home else default_home()

    auth_user = cli_auth_user or _env(ENV_AUTH_USER)
    auth_password = cli_auth_password or _env(ENV_AUTH_PASSWORD)
    api_token = cli_api_token or _env(ENV_API_TOKEN)
    baton_exec = cli_baton_exec or _env(ENV_BATON_EXEC) or DEFAULT_BATON_EXEC

    webroot_raw = cli_webroot or _env(ENV_WEBROOT)
    webroot = Path(webroot_raw).expanduser() if webroot_raw else None
    cors_origin = cli_cors_origin or _env(ENV_CORS_ORIGIN)

    return Config(
        host=host,
        port=port,
        home=home,
        auth_user=auth_user,
        auth_password=auth_password,
        api_token=api_token,
        baton_exec=baton_exec,
        webroot=webroot,
        cors_origin=cors_origin,
    )
