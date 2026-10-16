"""配置读取与优先级合并。

优先级：命令行参数 > 环境变量 > 本地覆盖文件（设计文档 §3.1）。

- 环境变量：BATON_SERVER_URL（server 地址，run 模式用，P2 接入）；
- 本地覆盖：~/.config/baton/baton.toml，仅允许对 catalog 条目覆盖 command
  （路径）与追加 extra_args、设置 output_mode（校验在 catalog.apply_override）。

用法示例（本地覆盖文件）：
    [providers.opencode]
    command = "/opt/homebrew/bin/opencode"
    extra_args = ["--log-level", "warn"]
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

CONFIG_FILE = Path.home() / ".config" / "baton" / "baton.toml"

ENV_SERVER_URL = "BATON_SERVER_URL"
ENV_AUTH_TOKEN = "BATON_AUTH_TOKEN"


def server_url(cli_value: str | None) -> str | None:
    """按优先级解析 server 地址：参数 > 环境变量（本地覆盖不涉及 server 地址）。"""
    if cli_value:
        return cli_value
    return os.environ.get(ENV_SERVER_URL)


def auth_token() -> str | None:
    """读取传输层鉴权令牌（环境变量 BATON_AUTH_TOKEN，D16）。

    可选：仅当 server（podium）以 turn 级令牌保护内部端点时由 spawn 注入；
    独立调试（probe / 自建 mock server）场景通常没有，缺省 None = 不带头。
    """
    value = os.environ.get(ENV_AUTH_TOKEN)
    value = value.strip() if value else None
    return value or None


def load_provider_overrides() -> dict[str, dict]:
    """读取本地覆盖文件，返回 {provider 名: 覆盖字段 dict}。

    文件不存在或解析失败都按「无覆盖」处理（排障工具不对用户配置炸裂）。
    """
    if not CONFIG_FILE.is_file():
        return {}
    try:
        raw = tomllib.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    providers = raw.get("providers")
    if not isinstance(providers, dict):
        return {}
    return {str(k): dict(v) for k, v in providers.items() if isinstance(v, dict)}
