"""TraeX login status probe tests."""

from __future__ import annotations

import subprocess

from baton.providers.traex.login import probe_login


def test_login_status_exit_zero_is_logged_in(monkeypatch) -> None:
    """The official status command's zero exit code means logged in."""
    calls: list[list[str]] = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="Logged in using Trae\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    ok, reason = probe_login("/opt/traex")
    assert ok is True
    assert reason == "Logged in using Trae"
    assert calls == [["/opt/traex", "login", "status"]]


def test_login_status_nonzero_is_not_logged_in(monkeypatch) -> None:
    """A nonzero status exit remains unavailable without starting login."""

    def fake_run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 1, stdout="Not logged in\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    ok, reason = probe_login("traex")
    assert ok is False
    assert reason == "Not logged in"
