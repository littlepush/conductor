"""CLI 骨架测试：P0 阶段确认命令框架可用。"""

import pytest

from baton.cli import COMMANDS, main


def test_help_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    """--help 必须能正常退出，且列出全部四个命令。"""
    with pytest.raises(SystemExit) as excinfo:
        main(["--help"])
    assert excinfo.value.code == 0
    output = capsys.readouterr().out
    for name, _ in COMMANDS:
        assert name in output


def test_version_exits_zero() -> None:
    """--version 必须能正常退出。"""
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0


def test_subcommands_are_placeholder() -> None:
    """P0 阶段子命令均为占位：解析成功但返回非零退出码。"""
    for name, _ in COMMANDS:
        assert main([name]) == 1


def test_unknown_command_rejected() -> None:
    """未知命令必须报错退出。"""
    with pytest.raises(SystemExit) as excinfo:
        main(["nope"])
    assert excinfo.value.code != 0
