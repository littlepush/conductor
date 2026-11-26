"""Tests for the root command-line entry point."""

from __future__ import annotations

import subprocess
import sys

from conductor import __version__


def _run_cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    """Run the root module with the provided arguments."""
    return subprocess.run(
        [sys.executable, "-m", "conductor", *arguments],
        capture_output=True,
        check=False,
        text=True,
    )


def test_no_arguments_prints_help() -> None:
    """The command without arguments describes the available option."""
    result = _run_cli()

    assert result.returncode == 0
    assert "usage: conductor" in result.stdout
    assert "--version" in result.stdout


def test_help_prints_help() -> None:
    """The explicit help option uses the same parser help."""
    result = _run_cli("--help")

    assert result.returncode == 0
    assert "usage: conductor" in result.stdout


def test_version_prints_installed_version() -> None:
    """The version option reads the root package version."""
    result = _run_cli("--version")

    assert result.returncode == 0
    assert result.stdout.strip() == f"conductor {__version__}"


def test_invalid_argument_returns_parser_error() -> None:
    """Unknown options return argparse's standard error status."""
    result = _run_cli("--unknown")

    assert result.returncode == 2
    assert "unrecognized arguments: --unknown" in result.stderr
