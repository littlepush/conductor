"""Regression guard for issue #14: podium's command-line surface stays English.

Issue #14 was "the help output mixed Chinese and English". The fix made every
piece of text that podium prints to the command line (help, the startup banner,
error messages) English. These tests pin that down so Chinese text cannot flow
back in:

- the CLI-surface source files must not contain any CJK character;
- the rendered `podium -h` and `podium serve -h` help must not contain any CJK
  character (argparse's own framework words are English already).
"""

from __future__ import annotations

import io
from contextlib import redirect_stdout
from pathlib import Path

import pytest

import podium


def _cjk_chars(text: str) -> str:
    """Return the distinct CJK characters found in text (empty when none)."""
    return "".join(
        sorted(
            {
                c
                for c in text
                if "\u4e00" <= c <= "\u9fff"
                or "\u3000" <= c <= "\u303f"
                or "\uff00" <= c <= "\uffef"
            }
        )
    )


def _assert_no_cjk(text: str, where: str) -> None:
    bad = _cjk_chars(text)
    assert not bad, f"{where} contains CJK characters: {bad}"


def test_cli_surface_sources_have_no_chinese() -> None:
    """cli.py / logging_setup.py / config.py carry everything podium prints to the terminal; none of it may be Chinese."""
    src_dir = Path(podium.__file__).parent
    for name in ("__main__.py", "cli.py", "logging_setup.py", "config.py"):
        _assert_no_cjk((src_dir / name).read_text(encoding="utf-8"), name)


def _help_text(argv: list[str]) -> str:
    from podium.cli import build_parser

    buffer = io.StringIO()
    with pytest.raises(SystemExit) as exc_info, redirect_stdout(buffer):
        build_parser().parse_args(argv)
    assert exc_info.value.code == 0
    return buffer.getvalue()


def test_top_level_help_has_no_chinese() -> None:
    """podium -h must be fully English (custom text included, argparse's framework words already are)."""
    _assert_no_cjk(_help_text(["-h"]), "podium -h")


def test_serve_help_has_no_chinese() -> None:
    """podium serve -h must be fully English."""
    _assert_no_cjk(_help_text(["serve", "-h"]), "podium serve -h")
