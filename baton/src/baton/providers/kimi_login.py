"""kimi 登录态离线探测（auth_probe="kimi" 的实现）。

只看「有没有」、不读凭据内容（安全红线）：过期与否不在探测阶段判断，
到期后由 turn 阶段的 agent 认证错误走既有错误上报。

登录判据（任一满足即可用）：
1. `$KIMI_CODE_HOME`（缺省 `~/.kimi-code`，与 spawn kimi 时继承的环境
   一致）下 `credentials/` 内任一 `*.json` → 已登录（OAuth 凭据）；
2. `config.toml` 内任一 `[providers.*]` 条目的 `api_key` 非空 → 可用
   （自带密钥的自定义服务）。注意：kimi 出厂即含
   `[providers."managed:kimi-code"]`（api_key 为空、走 OAuth），空密钥
   不算可用，否则全新未登录安装会被误判。
3. 都没有 → 未登录。config.toml 不存在、解析失败一律按未登录，不抛异常。
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path


def probe_login() -> tuple[bool, str]:
    """探测 kimi 登录态：返回（是否可用，原因说明）。"""
    home = Path(os.environ.get("KIMI_CODE_HOME") or Path.home() / ".kimi-code")

    credentials = home / "credentials"
    if credentials.is_dir() and any(p.is_file() for p in credentials.glob("*.json")):
        return True, f"login credentials found: {credentials}/*.json"

    config_path = home / "config.toml"
    if config_path.is_file():
        try:
            with open(config_path, "rb") as fh:
                config = tomllib.load(fh)
        except (tomllib.TOMLDecodeError, OSError):
            return False, "config.toml failed to parse; treating the provider as not logged in"
        providers = config.get("providers")
        if isinstance(providers, dict):
            for name, item in providers.items():
                if isinstance(item, dict) and str(item.get("api_key") or "").strip():
                    return True, f"config.toml configures a provider with its own API key: {name}"

    return False, (
        f"no login credentials under {home}, and no provider in config.toml has a non-empty api_key"
    )
