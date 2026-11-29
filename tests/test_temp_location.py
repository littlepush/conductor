"""Tests for the repository pytest temporary directory policy."""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_tmp_path_uses_agents_tmp(tmp_path: Path) -> None:
    """pytest temporary files stay under the current user's agent directory."""
    expected = (Path.home() / ".agents" / "tmp").resolve()
    assert expected in tmp_path.resolve().parents
    assert Path(os.environ["BATON_HOME"]).resolve().is_relative_to(expected)


def _child_environment(home: Path) -> dict[str, str]:
    """Return an isolated environment that can import the root conftest plugin."""
    environment = os.environ.copy()
    environment["HOME"] = str(home)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    python_path = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = os.pathsep.join(
        item for item in (str(REPO_ROOT), python_path) if item
    )
    environment.pop("BATON_HOME", None)
    return environment


def _run_child_pytest(
    case_directory: Path,
    home: Path,
    test_source: str,
    *extra_arguments: str,
    plugins: tuple[str, ...] = ("conftest",),
) -> subprocess.CompletedProcess[str]:
    """Run a small pytest process with the repository configuration loaded."""
    case_directory.mkdir()
    test_path = case_directory / "test_sample.py"
    test_path.write_text(textwrap.dedent(test_source), encoding="utf-8")
    command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider"]
    for plugin in plugins:
        command.extend(("-p", plugin))
    command.extend((*extra_arguments, str(test_path)))
    return subprocess.run(
        command,
        cwd=case_directory,
        env=_child_environment(home),
        capture_output=True,
        text=True,
        check=False,
    )


def _automatic_run_directories(home: Path) -> list[Path]:
    """Return automatic pytest run directories left under an isolated home."""
    agents_tmp = home / ".agents" / "tmp"
    if not agents_tmp.exists():
        return []
    return list(agents_tmp.glob("conductor-pytest-*"))


@pytest.mark.parametrize(
    ("test_source", "expected_return_code"),
    (
        (
            """
            def test_success(tmp_path):
                tmp_path.joinpath("marker").write_text("ok", encoding="utf-8")
            """,
            0,
        ),
        (
            """
            def test_failure(tmp_path):
                tmp_path.joinpath("marker").write_text("failed", encoding="utf-8")
                assert False
            """,
            1,
        ),
        (
            """
            def test_interrupt(tmp_path):
                tmp_path.joinpath("marker").write_text("interrupted", encoding="utf-8")
                raise KeyboardInterrupt
            """,
            2,
        ),
    ),
)
def test_automatic_run_directory_is_removed_after_pytest_exit(
    tmp_path: Path,
    test_source: str,
    expected_return_code: int,
) -> None:
    """Handled pytest exits remove the whole automatically created run directory."""
    home = tmp_path / "home"
    result = _run_child_pytest(tmp_path / "case", home, test_source)

    assert result.returncode == expected_return_code, result.stdout + result.stderr
    assert _automatic_run_directories(home) == []


def test_automatic_run_directory_is_removed_after_configuration_error(tmp_path: Path) -> None:
    """A configuration error after root setup still runs the registered cleanup."""
    home = tmp_path / "home"
    case_directory = tmp_path / "case"
    case_directory.mkdir()
    (case_directory / "failing_plugin.py").write_text(
        "def pytest_configure(config):\n    raise RuntimeError('configuration failed')\n",
        encoding="utf-8",
    )
    result = _run_child_pytest(
        case_directory / "run",
        home,
        "def test_unused():\n    pass\n",
        plugins=("failing_plugin", "conftest"),
    )

    assert result.returncode != 0
    assert _automatic_run_directories(home) == []


def test_explicit_basetemp_is_not_removed(tmp_path: Path) -> None:
    """A caller-provided basetemp remains owned by the caller after pytest exits."""
    home = tmp_path / "home"
    explicit_base = tmp_path / "explicit-base"
    result = _run_child_pytest(
        tmp_path / "case",
        home,
        """
        import os
        from pathlib import Path

        def test_explicit_directory(tmp_path):
            tmp_path.joinpath("marker").write_text("ok", encoding="utf-8")
            baton_home = Path(os.environ["BATON_HOME"])
            baton_home.mkdir(parents=True)
            baton_home.joinpath("marker").write_text("ok", encoding="utf-8")
        """,
        f"--basetemp={explicit_base}",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert explicit_base.is_dir()
    assert (explicit_base / "baton-home" / "marker").read_text(encoding="utf-8") == "ok"
    assert _automatic_run_directories(home) == []


def test_concurrent_pytest_runs_use_and_remove_separate_directories(tmp_path: Path) -> None:
    """Concurrent runs do not share a directory and both clean up after exit."""
    home = tmp_path / "home"
    processes: list[subprocess.Popen[str]] = []
    run_root_outputs: list[Path] = []
    for index in range(2):
        case_directory = tmp_path / f"case-{index}"
        case_directory.mkdir()
        test_path = case_directory / "test_sample.py"
        run_root_output = case_directory / "run-root.txt"
        run_root_outputs.append(run_root_output)
        test_path.write_text(
            textwrap.dedent(
                """
                import os
                import time
                from pathlib import Path

                def test_wait(tmp_path):
                    tmp_path.joinpath("marker").write_text("ok", encoding="utf-8")
                    Path(os.environ["RUN_ROOT_OUTPUT"]).write_text(
                        str(tmp_path.parents[1]), encoding="utf-8"
                    )
                    time.sleep(0.2)
                """
            ),
            encoding="utf-8",
        )
        environment = _child_environment(home)
        environment["RUN_ROOT_OUTPUT"] = str(run_root_output)
        processes.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-p",
                    "no:cacheprovider",
                    "-p",
                    "conftest",
                    str(test_path),
                ],
                cwd=case_directory,
                env=environment,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
        )

    outputs = [process.communicate(timeout=30) for process in processes]
    for process, (output, _) in zip(processes, outputs, strict=True):
        assert process.returncode == 0, output
    run_roots = {path.read_text(encoding="utf-8") for path in run_root_outputs}
    assert len(run_roots) == 2
    assert _automatic_run_directories(home) == []
