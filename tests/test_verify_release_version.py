"""Test the release version consistency check that release pipelines run."""

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

_TOOL = Path(__file__).resolve().parents[1] / "tools" / "verify_release_version.py"


def _load_tool() -> Any:
    """Load the check module by path and return it."""
    spec = importlib.util.spec_from_file_location("verify_release_version", _TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _prepare_tree(root: Path, versions: dict[str, str]) -> None:
    """Write version definition points under root with the given versions."""
    module = _load_tool()
    for relative in module.INIT_FILES:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            f'"""Package marker."""\n\n__version__ = "{versions[relative]}"\n',
            encoding="utf-8",
        )
    package_target = root / module.PACKAGE_JSON
    package_target.parent.mkdir(parents=True, exist_ok=True)
    package_target.write_text(
        json.dumps({"name": "conductor", "version": versions[module.PACKAGE_JSON]}),
        encoding="utf-8",
    )
    lock_target = root / module.PACKAGE_LOCK_JSON
    lock_target.write_text(
        json.dumps(
            {
                "version": versions[module.PACKAGE_LOCK_JSON],
                "packages": {"": {"version": versions[module.PACKAGE_LOCK_JSON]}},
            }
        ),
        encoding="utf-8",
    )


def _uniform_versions(version: str) -> dict[str, str]:
    """Return one version for every definition point."""
    module = _load_tool()
    return {
        relative: version
        for relative in (*module.INIT_FILES, module.PACKAGE_JSON, module.PACKAGE_LOCK_JSON)
    }


def test_repository_tree_is_consistent(capsys: pytest.CaptureFixture[str]) -> None:
    """The checked-in tree passes the check that release pipelines run."""
    module = _load_tool()
    module.main()
    assert "All version definition points declare" in capsys.readouterr().out


def test_uniform_tree_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A tree whose definition points all agree passes the check."""
    module = _load_tool()
    _prepare_tree(tmp_path, _uniform_versions("1.2.3"))
    module.main(tmp_path)
    assert "declare 1.2.3" in capsys.readouterr().out


def test_init_mismatch_fails(tmp_path: Path) -> None:
    """One package that keeps another version fails the check."""
    module = _load_tool()
    versions = _uniform_versions("1.2.3")
    versions[module.INIT_FILES[2]] = "1.2.2"
    _prepare_tree(tmp_path, versions)
    with pytest.raises(SystemExit):
        module.main(tmp_path)


def test_package_lock_mismatch_fails(tmp_path: Path) -> None:
    """A stale root entry in package-lock.json fails the check."""
    module = _load_tool()
    versions = _uniform_versions("1.2.3")
    versions[module.PACKAGE_LOCK_JSON] = "1.2.2"
    _prepare_tree(tmp_path, versions)
    with pytest.raises(SystemExit):
        module.main(tmp_path)
