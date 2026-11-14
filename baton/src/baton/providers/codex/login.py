"""codex 登录态离线探测（auth_probe="codex" 的实现）。

只看「有没有」、不读凭据内容（安全红线）：token 过期与否不在探测阶段判断，
到期后由 turn 阶段的 agent 认证错误走既有错误上报。

登录判据（真机核实，codex-cli 0.167.0-alpha.4.1，macOS，2026-11-13）：
- `$CODEX_HOME`（环境变量，缺省 `~/.codex`）下存在 `auth.json`。`codex login`
  （浏览器流程）登录后写入；退出登录（`codex logout`）会清掉该文件。
- 环境变量未设或为空串时按未设置处理（用缺省目录）；`auth.json` 读取遇到的
  任意异常（权限等）一律按未登录处理，不抛异常——探测失败误报可用比误报
  未登录更糟。
"""

from __future__ import annotations

import os
from pathlib import Path

AUTH_FILE_NAME = "auth.json"
CODEX_HOME_ENV = "CODEX_HOME"
DEFAULT_CODEX_HOME = "~/.codex"


def codex_home() -> Path:
    """CODEX_HOME 环境变量 → codex 数据目录（缺省 ~/.codex）。

    环境变量未设 / 空串时按未设置处理；相对路径按原样返回（与 CLI 自己的
    行为一致——它按 cwd 解释相对 CODEX_HOME）。
    """
    value = os.environ.get(CODEX_HOME_ENV, "").strip()
    if value:
        return Path(value).expanduser()
    return Path(DEFAULT_CODEX_HOME).expanduser()


def probe_login() -> tuple[bool, str]:
    """探测 codex 登录态：返回（是否可用，原因说明）。"""
    home = codex_home()
    auth_file = home / AUTH_FILE_NAME
    try:
        exists = auth_file.is_file()
    except OSError as exc:
        return False, f"login probe failed (cannot access {auth_file}: {exc})"
    if exists:
        return True, f"login credential file exists: {auth_file}"
    return False, f"no login credential file found at {auth_file} (CODEX_HOME={home})"
