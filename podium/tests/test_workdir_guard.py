"""Test workdir guard module."""

import json
import os
from pathlib import Path

from podium.api.serializers import _temp_roots, is_temp_path, resolve_workdir


def _set_temp_roots(monkeypatch, roots: list[str]) -> None:
    monkeypatch.setattr("podium.api.serializers._temp_roots", lambda: roots)


def test_accepts_stable_project_dir(tmp_path: Path, monkeypatch) -> None:
    _set_temp_roots(monkeypatch, [str(tmp_path / "fake-tmp")])
    project = "/Users/example/projects/conductor"
    monkeypatch.setattr("podium.api.serializers.os.path.isdir", lambda _path: True)
    workdir, err = resolve_workdir(project, None)
    assert err is None
    assert workdir == project


def test_rejects_tmpdir_subdirectory(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "fake-tmp"
    root.mkdir()
    _set_temp_roots(monkeypatch, [str(root)])
    inside = root / "conductor-turn-workdir-test"
    inside.mkdir()
    workdir, err = resolve_workdir(str(inside), None)
    assert workdir is None
    assert err is not None
    assert "temporary directory" in json.loads(err.text)["error"]["message"]


def test_rejects_agents_tmp_subdirectory(tmp_path: Path, monkeypatch) -> None:
    inside = tmp_path / "home" / ".agents" / "tmp" / "stand-turn-workdir"
    inside.mkdir(parents=True)
    _set_temp_roots(monkeypatch, [str(tmp_path / "home" / ".agents" / "tmp")])
    workdir, err = resolve_workdir(str(inside), None)
    assert workdir is None
    assert err is not None
    assert "temporary directory" in json.loads(err.text)["error"]["message"]


def test_rejects_legacy_opencode_tmp_subdirectory(tmp_path: Path, monkeypatch) -> None:
    _set_temp_roots(monkeypatch, [str(tmp_path / "fake-tmp")])
    inside = tmp_path / "project" / ".opencode" / "tmp" / "old-workdir"
    inside.mkdir(parents=True)
    assert is_temp_path(str(inside))


def test_opencode_outside_tmp_is_fine(tmp_path: Path, monkeypatch) -> None:
    _set_temp_roots(monkeypatch, [str(tmp_path / "fake-tmp")])

    assert not is_temp_path("/Users/example/project/.opencode/plan")


def test_default_temp_roots_cover_var_tmp(monkeypatch) -> None:

    monkeypatch.setattr("podium.api.serializers.tempfile.gettempdir", lambda: "/fake-tmp")
    monkeypatch.setattr("podium.api.serializers._temp_roots", _temp_roots)
    roots = _temp_roots()

    assert os.path.realpath("/var/tmp") in roots
    assert "/fake-tmp" in roots
    assert os.path.realpath(os.path.expanduser("~/.agents/tmp")) in roots
    assert is_temp_path("/var/tmp/x")
    assert not is_temp_path("/Users/someone/projects/conductor")
