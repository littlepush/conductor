"""cursor 登录态离线探测（auth_probe="cursor" 的实现）。

只看「有没有」、不读凭据内容（安全红线）：过期与否不在探测阶段判断，
到期后由 turn 阶段的 agent 认证错误走既有错误上报。

登录判据（真机核实，cursor-agent 2026.11.05-86047df，macOS）：
- macOS：Keychain 里存在 `cursor-access-token` 条目（`agent login` 浏览器
  登录后写入）。用 `security find-generic-password -s cursor-access-token`
  不带 `-w` 只查条目元数据——不读密码值、不触发授权弹窗、不打印任何
  凭据内容；命令不存在 / 条目缺失 / 任意失败一律按未登录处理。
- 非 macOS：不做探测（返回（True, 说明）——探测结果为「可用但未验证」，
  登录与否留给 turn 阶段的 agent 认证错误如实上报；Linux 的凭据存储形态
  未调研，判错的代价是可用机器被误标未登录，比误标已登录更糟）。
"""

from __future__ import annotations

import subprocess
import sys

# Keychain 服务名（真机核实：agent login 写入 cursor-access-token 条目）
_KEYCHAIN_SERVICE = "cursor-access-token"

# security 命令输出里表示条目存在的固定行（只查元数据时打印的键名）
_PRESENCE_MARKER = "cursor-access-token"


def probe_login() -> tuple[bool, str]:
    """探测 cursor 登录态：返回（是否可用，原因说明）。"""
    if sys.platform != "darwin":
        return True, (
            f"a non-macOS platform ({sys.platform}); no login probe is done, and the "
            "turn stage reports the login state as it is"
        )
    try:
        completed = subprocess.run(
            ["security", "find-generic-password", "-s", _KEYCHAIN_SERVICE],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        # 探测工具本身不可用：按未登录处理并说明原因（不抛异常）
        return False, f"the Keychain probe command failed ({exc})"
    if completed.returncode == 0 and _PRESENCE_MARKER in completed.stdout:
        return True, f"a Keychain login entry exists: {_KEYCHAIN_SERVICE}"
    return (
        False,
        f"no Keychain login entry found for {_KEYCHAIN_SERVICE} "
        f"(security exit code {completed.returncode})",
    )
