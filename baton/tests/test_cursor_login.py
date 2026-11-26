"""Test cursor login module."""

from unittest import mock

from baton.providers import cursor_login


def test_macos_entry_present_is_logged_in() -> None:
    """Test that macos entry present is logged in."""
    completed = mock.Mock(returncode=0, stdout='"svce"<blob>="cursor-access-token"\n')
    with (
        mock.patch.object(cursor_login.sys, "platform", "darwin"),
        mock.patch.object(cursor_login.subprocess, "run", return_value=completed) as run,
    ):
        ok, reason = cursor_login.probe_login()
    assert ok
    assert "cursor-access-token" in reason

    argv = run.call_args.args[0]
    assert argv[:3] == ["security", "find-generic-password", "-s"]
    assert "-w" not in argv


def test_macos_entry_missing_is_logged_out() -> None:
    """Test that macos entry missing is logged out."""
    completed = mock.Mock(returncode=44, stdout="", stderr="could not be found")
    with (
        mock.patch.object(cursor_login.sys, "platform", "darwin"),
        mock.patch.object(cursor_login.subprocess, "run", return_value=completed),
    ):
        ok, reason = cursor_login.probe_login()
    assert not ok
    assert "44" in reason


def test_macos_security_failure_is_logged_out() -> None:
    """Test that macos security failure is logged out."""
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
    """Test that non macos reports unverified."""
    with mock.patch.object(cursor_login.sys, "platform", "linux"):
        ok, reason = cursor_login.probe_login()
    assert ok
    assert "no login probe is done" in reason
