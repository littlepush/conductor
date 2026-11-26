"""Test catalog module."""

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from baton.catalog import (
    CATALOG,
    SOURCE_BUILTIN,
    SOURCE_ENV,
    SOURCE_OVERRIDE,
    SOURCE_PATH,
    ProviderEntry,
    StartupCheckError,
    apply_override,
    check_install,
    fidelity_of,
    provider_bin_env_name,
    provider_binary_error,
    resolve,
    resolve_provider_binary,
)
from baton.events import FIDELITY_FULL, FIDELITY_PARTIAL


def test_opencode_in_catalog() -> None:
    """Test that opencode in catalog."""
    entry = resolve("opencode")
    assert entry.mode == "acp"
    assert entry.command == "opencode"
    assert "acp" in entry.args
    assert entry.compat_patch == "auto"


def test_unknown_provider_rejected() -> None:
    """Test that unknown provider rejected."""
    with pytest.raises(StartupCheckError) as excinfo:
        resolve("no-such-agent")
    assert excinfo.value.exit_code == 2


def test_check_install_missing_command() -> None:
    """Test that check install missing command."""
    entry = ProviderEntry(name="ghost", mode="acp", command="baton-definitely-missing-cmd")
    assert check_install(entry) is None


def test_apply_override_command_and_extra_args() -> None:
    """Test that apply override command and extra args."""
    entry = resolve("opencode")
    overridden = apply_override(
        entry, {"command": "/opt/homebrew/bin/opencode", "extra_args": ["--log-level", "warn"]}
    )
    assert overridden.command == "/opt/homebrew/bin/opencode"
    assert overridden.args == [*entry.args, "--log-level", "warn"]

    assert entry.command == "opencode"


def test_apply_override_rejects_unknown_field() -> None:
    """Test that apply override rejects unknown field."""
    with pytest.raises(StartupCheckError):
        apply_override(resolve("opencode"), {"mode": "exec"})


def test_apply_override_rejects_bad_output_mode() -> None:
    """Test that apply override rejects bad output mode."""
    with pytest.raises(StartupCheckError):
        apply_override(resolve("opencode"), {"output_mode": "both"})


def test_fidelity_static() -> None:
    """Test that fidelity static."""
    assert fidelity_of(resolve("opencode")) == FIDELITY_FULL
    partial = ProviderEntry(name="x", mode="acp", command="x", missing=("usage",))
    assert fidelity_of(partial) == FIDELITY_PARTIAL


def test_catalog_entries_are_immutable() -> None:
    """Test that catalog entries are immutable."""
    entry = next(iter(CATALOG.values()))
    with pytest.raises(FrozenInstanceError):
        entry.command = "hacked"  # type: ignore[misc]


def test_kimi_entry_shape_fidelity_full() -> None:
    """Test that kimi entry shape fidelity full."""
    entry = ProviderEntry(
        name="kimi",
        mode="acp",
        command="kimi",
        args=["acp"],
        compat_patch="auto",
        missing=(),
        metadata_collectors=("acp", "kimi-fs"),
        default_mode="yolo",
        auth_probe="kimi",
    )
    assert entry.default_mode == "yolo"
    assert entry.auth_probe == "kimi"
    assert fidelity_of(entry) == FIDELITY_FULL


def test_kimi_metadata_collectors_declaration() -> None:
    """Test that kimi metadata collectors declaration."""
    assert CATALOG["kimi"].metadata_collectors == ("acp", "kimi-fs")


def test_apply_override_rejects_default_mode() -> None:
    """Test that apply override rejects default mode."""
    entry = resolve("opencode")
    with pytest.raises(StartupCheckError, match="not allowed"):
        apply_override(entry, {"default_mode": "yolo"})


def test_apply_override_rejects_auth_probe() -> None:
    """Test that apply override rejects auth probe."""
    entry = resolve("opencode")
    with pytest.raises(StartupCheckError, match="not allowed"):
        apply_override(entry, {"auth_probe": "kimi"})


def _entry_with_command(command: str) -> ProviderEntry:
    """Entry with command."""
    return ProviderEntry(name="demo", mode="acp", command=command)


def test_binary_resolution_prefers_local_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that binary resolution prefers local override."""
    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv(provider_bin_env_name("demo"), str(tmp_path / "from-env"))

    resolution = resolve_provider_binary(_entry_with_command(str(binary)))

    assert resolution.path == str(binary)
    assert resolution.source == SOURCE_OVERRIDE


def test_binary_resolution_uses_env_variable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that binary resolution uses env variable."""
    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv(provider_bin_env_name("demo"), str(binary))

    resolution = resolve_provider_binary(_entry_with_command("demo-bin"))

    assert resolution.path == str(binary)
    assert resolution.source == SOURCE_ENV

    assert provider_bin_env_name("demo") == "BATON_PROVIDER_BIN_DEMO"


def test_binary_resolution_falls_back_to_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that binary resolution falls back to path."""
    monkeypatch.delenv(provider_bin_env_name("demo"), raising=False)
    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))

    resolution = resolve_provider_binary(_entry_with_command("demo-bin"))

    assert resolution.path == str(binary)
    assert resolution.source == SOURCE_PATH


def test_binary_resolution_skips_relative_env_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that binary resolution skips relative env value."""
    monkeypatch.setenv(provider_bin_env_name("demo"), "relative/demo-bin")
    monkeypatch.setenv("PATH", str(tmp_path))

    resolution = resolve_provider_binary(_entry_with_command("demo-bin"))

    assert resolution.path == ""
    assert any("must be an absolute path" in attempt for attempt in resolution.attempts)


def test_binary_resolution_does_not_fall_through_when_override_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that binary resolution does not fall through when override missing."""
    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))

    resolution = resolve_provider_binary(_entry_with_command(str(tmp_path / "missing-bin")))

    assert resolution.path == ""
    assert any("file does not exist" in attempt for attempt in resolution.attempts)


def test_check_install_returns_env_variable_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that check install returns env variable path."""
    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv(provider_bin_env_name("demo"), str(binary))

    assert check_install(_entry_with_command("demo-bin")) == str(binary)


def test_binary_error_explains_four_layers_and_fixes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that binary error explains four layers and fixes."""
    monkeypatch.delenv(provider_bin_env_name("demo"), raising=False)
    entry = _entry_with_command("demo-bin")
    resolution = resolve_provider_binary(entry)

    message = provider_binary_error(entry, resolution)

    assert "demo" in message
    assert "demo-bin" in message

    assert SOURCE_OVERRIDE in message
    assert provider_bin_env_name("demo") in message
    assert SOURCE_PATH in message

    assert "PATH" in message
    assert f"{provider_bin_env_name('demo')}=<absolute path of the executable>" in message
    assert "[providers.demo]" in message

    assert "builtin candidate" in message
    assert "custom" in message


def test_binary_resolution_falls_back_to_builtin_candidate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that binary resolution falls back to builtin candidate."""
    monkeypatch.delenv(provider_bin_env_name("demo"), raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty-path"))
    binary = tmp_path / "installed" / "demo-bin"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    entry = ProviderEntry(
        name="demo",
        mode="acp",
        command="demo-bin",
        builtin_candidates=(str(binary),),
    )

    resolution = resolve_provider_binary(entry)

    assert resolution.path == str(binary)
    assert resolution.source == SOURCE_BUILTIN

    assert any(SOURCE_PATH in attempt for attempt in resolution.attempts)
    assert any(SOURCE_BUILTIN in attempt for attempt in resolution.attempts)


def test_builtin_candidates_expanduser(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Test that builtin candidates expanduser."""
    monkeypatch.delenv(provider_bin_env_name("demo"), raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty-path"))
    binary = tmp_path / "home" / ".demo" / "bin" / "demo-bin"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    entry = ProviderEntry(
        name="demo",
        mode="acp",
        command="demo-bin",
        builtin_candidates=("~/.demo/bin/demo-bin",),
    )
    monkeypatch.setenv("HOME", str(tmp_path / "home"))

    resolution = resolve_provider_binary(entry)

    assert resolution.path == str(binary)
    assert resolution.source == SOURCE_BUILTIN


def test_builtin_candidates_first_hit_wins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Test that builtin candidates first hit wins."""
    monkeypatch.delenv(provider_bin_env_name("demo"), raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty-path"))
    first = tmp_path / "first" / "demo-bin"
    second = tmp_path / "second" / "demo-bin"
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    first.write_text("#!/bin/sh\n", encoding="utf-8")
    second.write_text("#!/bin/sh\n", encoding="utf-8")
    entry = ProviderEntry(
        name="demo",
        mode="acp",
        command="demo-bin",
        builtin_candidates=(str(second), str(first)),
    )

    resolution = resolve_provider_binary(entry)

    assert resolution.path == str(second)
    assert any("file does not exist" in attempt for attempt in resolution.attempts[:4]) is False


def test_builtin_candidates_all_missing_records_attempts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that builtin candidates all missing records attempts."""
    monkeypatch.delenv(provider_bin_env_name("demo"), raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty-path"))
    entry = ProviderEntry(
        name="demo",
        mode="acp",
        command="demo-bin",
        builtin_candidates=(
            str(tmp_path / "nope1" / "demo-bin"),
            str(tmp_path / "nope2" / "demo-bin"),
        ),
    )

    resolution = resolve_provider_binary(entry)

    assert resolution.path == ""
    builtin_attempts = [a for a in resolution.attempts if SOURCE_BUILTIN in a]
    assert len(builtin_attempts) == 2
    assert all("file does not exist" in attempt for attempt in builtin_attempts)


def test_builtin_candidates_skipped_when_env_layer_hit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that builtin candidates skipped when env layer hit."""
    binary = tmp_path / "env-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv(provider_bin_env_name("demo"), str(binary))
    entry = ProviderEntry(
        name="demo",
        mode="acp",
        command="demo-bin",
        builtin_candidates=(str(tmp_path / "installed" / "demo-bin"),),
    )

    resolution = resolve_provider_binary(entry)

    assert resolution.source == SOURCE_ENV
    assert all(SOURCE_BUILTIN not in attempt for attempt in resolution.attempts)


def test_catalog_builtin_candidates_declarations() -> None:
    """Test that catalog builtin candidates declarations."""

    codex = CATALOG["codex"].builtin_candidates
    assert any(
        "ChatGPT.app" in candidate and candidate.startswith("/Applications") for candidate in codex
    )
    assert any("ChatGPT.app" in candidate and candidate.startswith("~") for candidate in codex)
    assert any(candidate == "~/.codex/bin/codex" for candidate in codex)

    assert CATALOG["kimi"].builtin_candidates == ("~/.kimi-code/bin/kimi",)

    cursor = CATALOG["cursor"].builtin_candidates
    assert "~/.local/bin/cursor-agent" in cursor
    assert "~/.local/bin/agent" in cursor

    opencode = CATALOG["opencode"].builtin_candidates
    assert "~/.opencode/bin/opencode" in opencode
    assert "/opt/homebrew/bin/opencode" in opencode

    assert CATALOG["zcode"].builtin_candidates == ()
