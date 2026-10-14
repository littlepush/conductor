"""CLI 骨架测试：命令注册、占位命令、probe 参数契约、providers list。"""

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


def test_unimplemented_commands_are_placeholder() -> None:
    """P1 阶段 run / doctor 仍为占位：解析成功但返回非零退出码。"""
    # run 的参数契约已注册（必传字段），需带全参数才会走到占位处理
    assert main(["run", "--provider", "x", "--session", "s", "--workdir", "."]) == 1
    assert main(["doctor"]) == 1


def test_run_arg_contract_registered() -> None:
    """run 的启动参数契约：--provider / --session / --workdir 必传，--server-url 可选。"""
    with pytest.raises(SystemExit):
        main(["run", "--provider", "opencode"])


def test_unknown_command_rejected() -> None:
    """未知命令必须报错退出。"""
    with pytest.raises(SystemExit) as excinfo:
        main(["nope"])
    assert excinfo.value.code != 0


def test_probe_requires_session_and_workdir() -> None:
    """probe 参数契约：--session 与 --workdir 必传（决策 18 / §3.4）。"""
    with pytest.raises(SystemExit) as excinfo:
        main(["probe", "--provider", "opencode", "--prompt", "x"])
    assert excinfo.value.code != 0
    with pytest.raises(SystemExit):
        main(["probe", "--provider", "opencode", "--session", "cs_1", "--prompt", "x"])


def test_probe_unknown_provider_exits_two(capsys: pytest.CaptureFixture[str]) -> None:
    """catalog 未命中 → 退出码 2（不连 server）。"""
    code = main(
        [
            "probe",
            "--provider",
            "no-such-agent",
            "--session",
            "cs_1",
            "--workdir",
            ".",
            "--prompt",
            "hi",
        ]
    )
    assert code == 2
    assert "启动自检失败" in capsys.readouterr().out


def test_probe_fresh_flag_accepted() -> None:
    """--fresh 被接受并走到 catalog 校验（此处只验参数解析不炸）。"""
    code = main(
        [
            "probe",
            "--provider",
            "no-such-agent",
            "--session",
            "cs_1",
            "--workdir",
            ".",
            "--prompt",
            "hi",
            "--fresh",
        ]
    )
    assert code == 2


def test_providers_list(capsys: pytest.CaptureFixture[str]) -> None:
    """providers list：catalog 与安装状态可用（P1 交付物）。"""
    assert main(["providers", "list"]) == 0
    output = capsys.readouterr().out
    assert "opencode" in output
    assert "acp" in output
    # 裸调 providers 默认等价 list
    assert main(["providers"]) == 0
