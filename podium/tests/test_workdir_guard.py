"""resolve_workdir 的临时目录拒绝逻辑（GitLab Issue #40 的入口侧拦截）。

conftest 的 autouse 放宽会把临时根清空，这里的用例自行把临时根设回来，
按真实生产语义验证。
"""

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
    # .opencode 下但不在 tmp 里的目录（比如 .opencode/plan）不受影响
    assert not is_temp_path("/Users/example/project/.opencode/plan")


def test_default_temp_roots_cover_var_tmp(monkeypatch) -> None:
    # /var/tmp 与系统临时目录默认都在守卫范围内（绕开 conftest 的放宽，用原实现）
    monkeypatch.setattr("podium.api.serializers.tempfile.gettempdir", lambda: "/fake-tmp")
    monkeypatch.setattr("podium.api.serializers._temp_roots", _temp_roots)
    roots = _temp_roots()
    # /var/tmp 在 macOS 上是符号链接（/private/var/tmp），守卫实现里存的是
    # realpath 后的值，断言同样用 realpath，跨平台成立
    assert os.path.realpath("/var/tmp") in roots
    assert "/fake-tmp" in roots
    assert os.path.realpath(os.path.expanduser("~/.agents/tmp")) in roots
    assert is_temp_path("/var/tmp/x")
    assert not is_temp_path("/Users/someone/projects/conductor")
