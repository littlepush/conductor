"""cursor 登录态探测测试（auth_probe="cursor"）：macOS Keychain 存在性。

subprocess 全部 mock——不依赖本机登录态、不触发真实 Keychain 访问。
"""

from unittest import mock

from baton.providers import cursor_login


def test_macos_entry_present_is_logged_in() -> None:
    """macOS：security 返回 0 且输出含条目名 → 已登录。"""
    completed = mock.Mock(returncode=0, stdout='"svce"<blob>="cursor-access-token"\n')
    with (
        mock.patch.object(cursor_login.sys, "platform", "darwin"),
        mock.patch.object(cursor_login.subprocess, "run", return_value=completed) as run,
    ):
        ok, reason = cursor_login.probe_login()
    assert ok
    assert "cursor-access-token" in reason
    # 只查元数据：绝不带 -w（不读密码值）
    argv = run.call_args.args[0]
    assert argv[:3] == ["security", "find-generic-password", "-s"]
    assert "-w" not in argv


def test_macos_entry_missing_is_logged_out() -> None:
    """macOS：security 非零退出（条目不存在）→ 未登录，原因可读。"""
    completed = mock.Mock(returncode=44, stdout="", stderr="could not be found")
    with (
        mock.patch.object(cursor_login.sys, "platform", "darwin"),
        mock.patch.object(cursor_login.subprocess, "run", return_value=completed),
    ):
        ok, reason = cursor_login.probe_login()
    assert not ok
    assert "44" in reason


def test_macos_security_failure_is_logged_out() -> None:
    """macOS：security 命令本身不可用 / 超时 → 按未登录，不抛异常。"""
    with (
        mock.patch.object(cursor_login.sys, "platform", "darwin"),
        mock.patch.object(
            cursor_login.subprocess,
            "run",
            side_effect=cursor_login.subprocess.TimeoutExpired(cmd="security", timeout=5),
        ),
    ):
        ok, reason = cursor_login.probe_login()
    assert not ok
    assert "failed" in reason


def test_non_macos_reports_unverified() -> None:
    """非 macOS：不做探测（可用但未验证），登录状态由 turn 阶段如实上报。"""
    with mock.patch.object(cursor_login.sys, "platform", "linux"):
        ok, reason = cursor_login.probe_login()
    assert ok
    assert "no login probe is done" in reason
