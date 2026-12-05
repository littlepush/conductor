"""Test cli module."""

import json
from pathlib import Path

import pytest

from baton import app
from baton.cli import COMMANDS, main
from baton.providers.registry import InstallProbe


def test_help_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    """Test that help exits zero."""
    with pytest.raises(SystemExit) as excinfo:
        main(["--help"])
    assert excinfo.value.code == 0
    output = capsys.readouterr().out
    for name, _ in COMMANDS:
        assert name in output


def test_version_exits_zero() -> None:
    """Test that version exits zero."""
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0


def test_unimplemented_commands_are_placeholder(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that unimplemented commands are placeholder."""
    # doctor probes every provider on the real machine; the zcode credential
    # probe reads the system credential store interactively, so stub it out.
    monkeypatch.setattr(app, "probe_install", lambda entry: InstallProbe(ok=True, detail="test"))
    assert main(["doctor"]) in (0, 1)


def test_run_arg_contract_registered() -> None:
    """Test that run arg contract registered."""
    with pytest.raises(SystemExit):
        main(["run", "--provider", "opencode"])


def test_unknown_command_rejected() -> None:
    """Test that unknown command rejected."""
    with pytest.raises(SystemExit) as excinfo:
        main(["nope"])
    assert excinfo.value.code != 0


def test_probe_requires_session_and_workdir() -> None:
    """Test that probe requires session and workdir."""
    with pytest.raises(SystemExit) as excinfo:
        main(["probe", "--provider", "opencode", "--prompt", "x"])
    assert excinfo.value.code != 0
    with pytest.raises(SystemExit):
        main(["probe", "--provider", "opencode", "--session", "cs_1", "--prompt", "x"])


def test_probe_unknown_provider_exits_two(capsys: pytest.CaptureFixture[str]) -> None:
    """Test that probe unknown provider exits two."""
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
    """Test that probe fresh flag accepted."""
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
    """Test that model flag parsed on run and probe."""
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
    """Test that metadata unknown provider exits two."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    code = main(["metadata", "no-such-agent"])
    assert code == 2
    assert "startup check failed" in capsys.readouterr().out


def test_metadata_unknown_provider_json_envelope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Test that metadata unknown provider json envelope."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    code = main(["metadata", "no-such-agent", "--json"])
    assert code == 2
    envelope = json.loads(capsys.readouterr().out)
    (block,) = envelope["providers"]
    assert block["provider"] == "no-such-agent"
    assert block["ok"] is False
    assert block["error"]["code"] == "startup_check_failed"


def test_metadata_command_registered() -> None:
    """Test that metadata command registered."""
    from baton.cli import build_parser

    args = build_parser().parse_args(["metadata", "opencode", "--workdir", ".", "--json"])
    assert args.provider == "opencode"
    assert args.workdir == "."
    assert args.json is True
    args_default = build_parser().parse_args(["metadata"])
    assert args_default.provider is None
    assert args_default.workdir is None
    assert args_default.json is False


def test_providers_list(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Test that providers list."""
    # The providers command probes every provider on the real machine; the
    # zcode credential probe reads the system credential store interactively,
    # so stub it out.
    monkeypatch.setattr(app, "probe_install", lambda entry: InstallProbe(ok=True, detail="test"))
    assert main(["providers", "list"]) == 0
    output = capsys.readouterr().out
    assert "opencode" in output
    assert "acp" in output

    assert main(["providers"]) == 0
