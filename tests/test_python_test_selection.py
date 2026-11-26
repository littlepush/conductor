"""Tests for the shared Python test selection entrypoint."""

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "tools" / "run_python_tests.py"
SPEC = importlib.util.spec_from_file_location("run_python_tests", SCRIPT_PATH)
assert SPEC is not None
assert SPEC.loader is not None
run_python_tests = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = run_python_tests
SPEC.loader.exec_module(run_python_tests)


@pytest.mark.parametrize(
    ("changed_paths", "expected_paths", "run_all"),
    (
        (("README.md",), ("tests/test_public_language.py",), False),
        (("musical/frontend/src/App.tsx",), (), False),
        (
            ("podium/docs/api.md",),
            (
                "tests/test_public_language.py",
                "podium/tests/test_documented_api_skill.py",
                "podium/tests/test_documented_templates.py",
            ),
            False,
        ),
        (
            ("musical/frontend/public/conductor-api/SKILL.md",),
            (
                "tests/test_public_language.py",
                "podium/tests/test_documented_api_skill.py",
                "podium/tests/test_documented_templates.py",
            ),
            False,
        ),
        (("baton/src/baton/runtime.py",), ("baton/tests", "podium/tests"), False),
        (("podium/src/podium/server.py",), ("podium/tests",), False),
        (("conductor/src/conductor_service/server.py",), ("conductor/tests",), False),
        (("musical/src/conductor/musical/__init__.py",), ("musical/tests",), False),
        (("tests/test_version.py",), ("tests",), False),
        (
            ("podium/src/podium/remote/protocol.py",),
            ("podium/tests/remote", "conductor/tests"),
            False,
        ),
        (("conftest.py",), (), True),
        (("unknown/file.txt",), (), True),
    ),
)
def test_select_tests(
    changed_paths: tuple[str, ...],
    expected_paths: tuple[str, ...],
    run_all: bool,
) -> None:
    """Known paths select their dependent tests and uncertain paths select all."""
    selection = run_python_tests.select_tests(changed_paths)

    assert selection.paths == expected_paths
    assert selection.run_all is run_all


def test_select_tests_combines_independent_package_changes() -> None:
    """Mixed package changes select the union in stable order."""
    selection = run_python_tests.select_tests(
        ("conductor/src/conductor_service/server.py", "baton/tests/test_cli.py")
    )

    assert selection.paths == ("baton/tests", "podium/tests", "conductor/tests")
    assert selection.run_all is False


def test_select_tests_does_not_repeat_tests_inside_selected_directory() -> None:
    """A whole test directory replaces narrower paths inside that directory."""
    selection = run_python_tests.select_tests(("podium/src/podium/server.py", "podium/docs/api.md"))

    assert selection.paths == ("podium/tests", "tests/test_public_language.py")
    assert selection.run_all is False


@pytest.mark.parametrize(
    "path",
    (
        "baton/docs/architecture.md",
        "conductor/docs/api.md",
        "musical/docs/guide.md",
        "musical/frontend/visual/calibration/README.md",
        "musical/frontend/visual/notes.mdx",
        "podium/docs/architecture.md",
    ),
)
def test_repository_documentation_runs_the_language_test(path: str) -> None:
    """Every repository Markdown path selects the public language test."""
    selection = run_python_tests.select_tests((path,))

    assert selection.paths == ("tests/test_public_language.py",)
    assert selection.run_all is False


def test_root_tests_replace_the_narrow_language_test() -> None:
    """Selecting the root test directory does not repeat its language test."""
    selection = run_python_tests.select_tests(("README.md", "tests/test_version.py"))

    assert selection.paths == ("tests",)
    assert selection.run_all is False


def test_select_tests_checks_old_and_new_rename_paths() -> None:
    """A renamed file is classified from both paths when Git reports both."""
    selection = run_python_tests.select_tests(
        ("musical/frontend/src/old.ts", "podium/src/podium/new.py")
    )

    assert selection.paths == ("podium/tests",)
    assert selection.run_all is False


def test_main_runs_all_tests_when_change_detection_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """An unavailable comparison base chooses all tests instead of skipping checks."""
    commands: list[list[str]] = []

    def fail_collection(base_ref: str | None = None) -> tuple[tuple[str, ...], str]:
        raise run_python_tests.ChangeDetectionError("missing comparison reference")

    class Result:
        returncode = 7

    def record_run(command: list[str], **kwargs: object) -> Result:
        commands.append(command)
        return Result()

    monkeypatch.setattr(run_python_tests, "collect_changed_paths", fail_collection)
    monkeypatch.setattr(run_python_tests.subprocess, "run", record_run)

    assert run_python_tests.main([]) == 7
    assert commands == [[sys.executable, "-m", "pytest"]]


def test_main_preserves_pytest_exit_code_and_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shared entrypoint returns pytest's code and forwards requested options."""
    commands: list[list[str]] = []

    class Result:
        returncode = 5

    def record_run(command: list[str], **kwargs: object) -> Result:
        commands.append(command)
        return Result()

    monkeypatch.setattr(
        run_python_tests,
        "collect_changed_paths",
        lambda base_ref=None: (("podium/src/podium/server.py",), "origin/main"),
    )
    monkeypatch.setattr(run_python_tests.subprocess, "run", record_run)

    assert run_python_tests.main(["--", "-x"]) == 5
    assert commands == [[sys.executable, "-m", "pytest", "-x", "podium/tests"]]


def test_collect_changed_paths_combines_all_local_git_states(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Committed, working tree, and untracked paths all take part in selection."""
    commands: list[list[str]] = []
    outputs = iter(
        (
            b"base-sha\n",
            b"baton/src/baton/runtime.py\0",
            b"podium/src/podium/server.py\0",
            b"new-file.txt\0",
        )
    )

    def record_git(arguments: list[str]) -> bytes:
        commands.append(list(arguments))
        return next(outputs)

    monkeypatch.setattr(run_python_tests, "_resolve_base_ref", lambda base_ref: "origin/main")
    monkeypatch.setattr(run_python_tests, "_run_git", record_git)

    paths, base_ref = run_python_tests.collect_changed_paths()

    assert paths == (
        "baton/src/baton/runtime.py",
        "new-file.txt",
        "podium/src/podium/server.py",
    )
    assert base_ref == "origin/main"
    assert commands[0] == ["merge-base", "origin/main", "HEAD"]
    assert "--no-renames" in commands[1]
    assert commands[2] == ["diff", "--name-only", "-z", "--no-renames", "HEAD"]
    assert commands[3] == ["ls-files", "--others", "--exclude-standard", "-z"]


def test_tool_changes_run_all_python_tests() -> None:
    """Changes to shared repository tools run the complete Python suite."""
    selection = run_python_tests.select_tests(("tools/sync-versions.sh",))

    assert selection.run_all is True
