"""CLI 骨架测试：命令注册、占位命令、probe 参数契约、providers list。"""

import json
from pathlib import Path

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
    """四个命令均已实现（P5）：doctor 可运行（退出码 0 / 1 取决于检查结果）。"""
    assert main(["doctor"]) in (0, 1)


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
    assert "startup check failed" in capsys.readouterr().out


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


def test_model_flag_parsed_on_run_and_probe() -> None:
    """--model 在 run / probe 两个入口都注册且解析到同名属性（Issue #21）。"""
    from baton.cli import build_parser

    parser = build_parser()
    run_args = parser.parse_args(
        [
            "run",
            "--provider",
            "opencode",
            "--session",
            "cs_1",
            "--workdir",
            ".",
            "--model",
            "acme/big-one",
        ]
    )
    assert run_args.model == "acme/big-one"
    probe_args = parser.parse_args(
        [
            "probe",
            "--provider",
            "opencode",
            "--session",
            "cs_1",
            "--workdir",
            ".",
            "--prompt",
            "hi",
            "--model",
            "acme/big-one",
        ]
    )
    assert probe_args.model == "acme/big-one"


def test_metadata_unknown_provider_exits_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """metadata 单 provider 形态：catalog 未命中 → 人类可读错误 + 退出码 2。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))  # 测试卫生：sandbox 建到临时目录
    code = main(["metadata", "no-such-agent"])
    assert code == 2
    assert "startup check failed" in capsys.readouterr().out


def test_metadata_unknown_provider_json_envelope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """metadata 单 provider 形态配 --json：退出码 2 + 完整信封（单个 ok=false 条目）。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))  # 测试卫生：sandbox 建到临时目录
    code = main(["metadata", "no-such-agent", "--json"])
    assert code == 2
    envelope = json.loads(capsys.readouterr().out)
    (block,) = envelope["providers"]
    assert block["provider"] == "no-such-agent"
    assert block["ok"] is False
    assert block["error"]["code"] == "startup_check_failed"


def test_metadata_command_registered() -> None:
    """metadata 命令已注册且 --json / --workdir / 位置参数可解析（不触发真实采集）。"""
    from baton.cli import build_parser

    args = build_parser().parse_args(["metadata", "opencode", "--workdir", ".", "--json"])
    assert args.provider == "opencode"
    assert args.workdir == "."
    assert args.json is True
    args_default = build_parser().parse_args(["metadata"])
    assert args_default.provider is None  # 缺省 = 全量形态
    assert args_default.workdir is None
    assert args_default.json is False


def test_providers_list(capsys: pytest.CaptureFixture[str]) -> None:
    """providers list：catalog 与安装状态可用（P1 交付物）。"""
    assert main(["providers", "list"]) == 0
    output = capsys.readouterr().out
    assert "opencode" in output
    assert "acp" in output
    # 裸调 providers 默认等价 list
    assert main(["providers"]) == 0
