#!/usr/bin/env python3
"""Select and run the Python tests affected by repository changes.

Example:
    uv run python tools/run_python_tests.py
    uv run python tools/run_python_tests.py --base-ref origin/main -- -x

The default comparison includes committed branch changes, staged and unstaged
changes, and untracked files. CI should pass its merge request diff base with
``--base-ref``. Use ``uv run pytest`` directly when a full run is required
regardless of the changed files.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE_REFS = ("origin/main", "main")
TEST_ORDER = (
    "tests",
    "baton/tests",
    "podium/tests",
    "podium/tests/remote",
    "musical/tests",
    "conductor/tests",
)
PUBLIC_LANGUAGE_TEST = "tests/test_public_language.py"
PROTOCOL_DOCUMENTATION_TESTS = (
    "podium/tests/test_documented_api_skill.py",
    "podium/tests/test_documented_templates.py",
)
DOCUMENTATION_INPUTS = {
    "musical/README.md",
    "musical/frontend/public/conductor-api/SKILL.md",
    "musical/frontend/public/conductor-template/SKILL.md",
    "podium/docs/api.md",
    "podium/docs/templates.md",
}
FULL_TEST_FILES = {
    ".python-version",
    "conftest.py",
    "pyproject.toml",
    "uv.lock",
    "VERSION.md",
    "baton.spec",
    "podium.spec",
}
NO_PYTHON_TEST_FILES = {
    "AGENTS.md",
    "README.md",
    "musical/frontend/package-lock.json",
    "musical/frontend/package.json",
}
NO_PYTHON_TEST_PREFIXES = (
    "c_major/",
    "designs/",
    "stand/",
    "musical/frontend/",
)
FULL_TEST_PREFIXES = (
    "installer/",
    "tools/",
)
SHARED_REMOTE_PROTOCOL_FILES = {
    "conductor/src/conductor_service/proxy/protocol.py",
    "podium/src/podium/remote/protocol.py",
}
MARKDOWN_SUFFIXES = (".md", ".mdx")


@dataclass(frozen=True)
class TestSelection:
    """The selected pytest paths and the reasons for the decision."""

    paths: tuple[str, ...]
    reasons: tuple[str, ...]
    run_all: bool = False


class ChangeDetectionError(RuntimeError):
    """Raised when repository changes cannot be determined safely."""


def _ordered_paths(paths: set[str]) -> tuple[str, ...]:
    """Return selected test paths in a stable order."""
    if "tests" in paths:
        paths.discard(PUBLIC_LANGUAGE_TEST)
    if "podium/tests" in paths:
        paths.difference_update({"podium/tests/remote", *PROTOCOL_DOCUMENTATION_TESTS})
    return tuple(path for path in TEST_ORDER if path in paths) + tuple(
        path for path in (PUBLIC_LANGUAGE_TEST, *PROTOCOL_DOCUMENTATION_TESTS) if path in paths
    )


def _normalize_path(path: str) -> str:
    """Normalize a Git path for matching against repository-relative rules."""
    return path.removeprefix("./").replace("\\", "/")


def select_tests(changed_paths: Sequence[str]) -> TestSelection:
    """Select Python tests for repository-relative changed paths."""
    selected: set[str] = set()
    reasons: list[str] = []

    for raw_path in sorted(set(changed_paths)):
        path = _normalize_path(raw_path)
        is_documentation = path.lower().endswith(MARKDOWN_SUFFIXES)

        if path in FULL_TEST_FILES or path.startswith(FULL_TEST_PREFIXES):
            reasons.append(f"{path}: shared test, dependency, version, or packaging configuration")
            return TestSelection((), tuple(reasons), run_all=True)

        if path in DOCUMENTATION_INPUTS:
            selected.update((PUBLIC_LANGUAGE_TEST, *PROTOCOL_DOCUMENTATION_TESTS))
            reasons.append(f"{path}: language, documented API, and template checks")
            continue

        if path in SHARED_REMOTE_PROTOCOL_FILES:
            selected.update(("conductor/tests", "podium/tests/remote"))
            reasons.append(f"{path}: shared remote protocol checks")
            continue

        if path.startswith(("baton/src/", "baton/tests/")) or path == "baton/pyproject.toml":
            selected.update(("baton/tests", "podium/tests"))
            reasons.append(f"{path}: Baton and dependent Podium checks")
            continue

        if path.startswith(("podium/src/", "podium/tests/")) or path == "podium/pyproject.toml":
            selected.add("podium/tests")
            reasons.append(f"{path}: Podium checks")
            continue

        if path.startswith(("conductor/src/", "conductor/tests/")) or path == (
            "conductor/pyproject.toml"
        ):
            selected.add("conductor/tests")
            reasons.append(f"{path}: conductor service checks")
            continue

        if path.startswith(("musical/src/", "musical/tests/")) or path == (
            "musical/pyproject.toml"
        ):
            selected.add("musical/tests")
            reasons.append(f"{path}: Musical Python checks")
            continue

        if path.startswith(("src/conductor/", "tests/")):
            selected.add("tests")
            reasons.append(f"{path}: root package and repository checks")
            continue

        if is_documentation:
            selected.add(PUBLIC_LANGUAGE_TEST)
            reasons.append(f"{path}: repository documentation language check")
            continue

        if path in NO_PYTHON_TEST_FILES or path.startswith(NO_PYTHON_TEST_PREFIXES):
            reasons.append(f"{path}: no related Python tests")
            continue

        reasons.append(f"{path}: no test selection rule")
        return TestSelection((), tuple(reasons), run_all=True)

    return TestSelection(_ordered_paths(selected), tuple(reasons))


def _run_git(arguments: Sequence[str]) -> bytes:
    """Run Git in the repository and return stdout bytes."""
    result = subprocess.run(
        ["git", *arguments],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        message = result.stderr.decode(errors="replace").strip()
        raise ChangeDetectionError(message or f"git {' '.join(arguments)} failed")
    return result.stdout


def _resolve_base_ref(requested_base_ref: str | None) -> str:
    """Resolve the requested or default comparison reference."""
    candidates = (requested_base_ref,) if requested_base_ref else DEFAULT_BASE_REFS
    for candidate in candidates:
        if candidate is None:
            continue
        result = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}"],
            cwd=REPOSITORY_ROOT,
            capture_output=True,
            check=False,
        )
        if result.returncode == 0:
            return candidate
    if requested_base_ref:
        raise ChangeDetectionError(f"comparison reference does not exist: {requested_base_ref}")
    raise ChangeDetectionError("neither origin/main nor main is available for comparison")


def _decode_paths(output: bytes) -> set[str]:
    """Decode a NUL-separated Git path list."""
    return {item.decode(errors="surrogateescape") for item in output.split(b"\0") if item}


def collect_changed_paths(base_ref: str | None = None) -> tuple[tuple[str, ...], str]:
    """Collect committed, working tree, and untracked changes."""
    resolved_base = _resolve_base_ref(base_ref)
    merge_base = _run_git(["merge-base", resolved_base, "HEAD"]).decode().strip()
    if not merge_base:
        raise ChangeDetectionError(f"no merge base found for {resolved_base} and HEAD")

    committed = _decode_paths(
        _run_git(
            [
                "diff",
                "--name-only",
                "-z",
                "--no-renames",
                f"{merge_base}...HEAD",
            ]
        )
    )
    working_tree = _decode_paths(_run_git(["diff", "--name-only", "-z", "--no-renames", "HEAD"]))
    untracked = _decode_paths(_run_git(["ls-files", "--others", "--exclude-standard", "-z"]))
    paths = tuple(sorted(committed | working_tree | untracked))
    return paths, resolved_base


def _print_selection(selection: TestSelection, changed_paths: Sequence[str]) -> None:
    """Explain the selected test scope in plain text."""
    print("Changed files:")
    if changed_paths:
        for path in changed_paths:
            print(f"  - {path}")
    else:
        print("  - none")

    print("Selection reasons:")
    if selection.reasons:
        for reason in selection.reasons:
            print(f"  - {reason}")
    else:
        print("  - no repository changes")

    if selection.run_all:
        print("Selected Python tests: all")
    elif selection.paths:
        print(f"Selected Python tests: {' '.join(selection.paths)}")
    else:
        print("Selected Python tests: none")


def _parse_arguments(arguments: Sequence[str]) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-ref",
        help="Git reference used to find committed branch changes",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="show the selected tests without running pytest",
    )
    parser.add_argument(
        "pytest_arguments",
        nargs=argparse.REMAINDER,
        help="arguments passed to pytest after --",
    )
    return parser.parse_args(arguments)


def main(arguments: Sequence[str] | None = None) -> int:
    """Select affected Python tests, run pytest, and return its exit code."""
    options = _parse_arguments(arguments if arguments is not None else sys.argv[1:])
    try:
        changed_paths, resolved_base = collect_changed_paths(options.base_ref)
        selection = select_tests(changed_paths)
        print(f"Comparison reference: {resolved_base}")
    except ChangeDetectionError as error:
        changed_paths = ()
        selection = TestSelection(
            (),
            (f"Git changes could not be determined: {error}",),
            run_all=True,
        )
        print("Comparison reference: unavailable")

    _print_selection(selection, changed_paths)
    if options.dry_run or (not selection.run_all and not selection.paths):
        return 0

    pytest_arguments = list(options.pytest_arguments)
    if pytest_arguments[:1] == ["--"]:
        pytest_arguments.pop(0)
    command = [sys.executable, "-m", "pytest", *pytest_arguments]
    if not selection.run_all:
        command.extend(selection.paths)
    return subprocess.run(command, cwd=REPOSITORY_ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
