from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTAINER_DIR = REPO_ROOT / "container"
CONTRACT_SCRIPT = CONTAINER_DIR / "runtime-contract.py"


def _load_contract_module():
    spec = importlib.util.spec_from_file_location("container_runtime_contract", CONTRACT_SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_executable(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\nset -eu\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


def _runtime_root(tmp_path: Path) -> Path:
    root = tmp_path / "opt-conductor"
    _write_executable(root / "podium/podium", 'echo "podium 0.9.8"')
    _write_executable(root / "baton/baton", 'echo "baton 0.9.8"')
    _write_executable(root / "providers/codex", 'echo "codex-cli 1.2.3"')
    _write_executable(root / "providers/opencode", 'echo "1.4.5"')
    _write_executable(
        root / "auth/token-auth",
        "printf '%s\\n' "
        '\'{"auth_modes":["token"],"managed_database":"postgres",'
        '"provider_checkpoint_version":1,"provider_protocols":{'
        '"codex":["openai_responses"],"opencode":["openai_chat",'
        '"openai_responses"]},"runtime_contract_version":1}\'',
    )
    (root / "auth/codex").symlink_to("token-auth")
    (root / "auth/opencode").symlink_to("token-auth")
    _write_executable(root / "bin/runtime-start", "exit 0")
    (root / "bin").mkdir(parents=True, exist_ok=True)
    (root / "bin/runtime-contract.py").write_text("# verifier\n", encoding="utf-8")
    return root


def test_contract_generation_and_verification(tmp_path: Path) -> None:
    module = _load_contract_module()
    root = _runtime_root(tmp_path)
    data_root = tmp_path / "data"
    runtime_root = tmp_path / "run"
    data_root.mkdir()
    runtime_root.mkdir()

    contract = module.generate_contract(
        root,
        podium_version="0.9.8",
        baton_version="0.9.8",
        codex_version="1.2.3",
        opencode_version="1.4.5",
    )

    assert contract["schema_version"] == 1
    assert contract["auth_modes"] == ["token"]
    assert contract["entrypoint"] == ["/opt/conductor/bin/runtime-start"]
    assert contract["protected_root"] == "/opt/conductor"
    assert contract["provider_versions"] == {"codex": "1.2.3", "opencode": "1.4.5"}
    paths = {entry["path"] for entry in contract["files"]}
    assert "/opt/conductor/podium/podium" in paths
    assert "/opt/conductor/auth/token-auth" in paths
    assert "/opt/conductor/auth/codex" in paths
    assert "/opt/conductor/auth/opencode" in paths
    assert all(len(entry["sha256"]) == 64 for entry in contract["files"])

    module.verify_contract(root, data_root=data_root, runtime_root=runtime_root)


def test_contract_rejects_tampered_core_file(tmp_path: Path) -> None:
    module = _load_contract_module()
    root = _runtime_root(tmp_path)
    module.generate_contract(
        root,
        podium_version="0.9.8",
        baton_version="0.9.8",
        codex_version="1.2.3",
        opencode_version="1.4.5",
    )
    with (root / "providers/codex").open("a", encoding="utf-8") as stream:
        stream.write("# modified\n")

    with pytest.raises(module.ContractError, match="file hash does not match"):
        module.verify_contract(root, data_root=None, runtime_root=None)


def test_contract_rejects_unlisted_protected_file(tmp_path: Path) -> None:
    module = _load_contract_module()
    root = _runtime_root(tmp_path)
    module.generate_contract(
        root,
        podium_version="0.9.8",
        baton_version="0.9.8",
        codex_version="1.2.3",
        opencode_version="1.4.5",
    )
    (root / "unexpected").write_text("replacement", encoding="utf-8")

    with pytest.raises(module.ContractError, match="installed files do not match"):
        module.verify_contract(root, data_root=None, runtime_root=None)


def test_contract_rejects_file_link_outside_protected_root(tmp_path: Path) -> None:
    module = _load_contract_module()
    root = _runtime_root(tmp_path)
    module.generate_contract(
        root,
        podium_version="0.9.8",
        baton_version="0.9.8",
        codex_version="1.2.3",
        opencode_version="1.4.5",
    )
    outside = tmp_path / "outside"
    outside.write_text((root / "providers/codex").read_text(encoding="utf-8"), encoding="utf-8")
    (root / "providers/codex").unlink()
    (root / "providers/codex").symlink_to(outside)

    with pytest.raises(module.ContractError, match="path resolves outside"):
        module.verify_contract(root, data_root=None, runtime_root=None)


def test_contract_command_reports_public_error_code(tmp_path: Path) -> None:
    root = _runtime_root(tmp_path)
    completed = subprocess.run(
        [sys.executable, str(CONTRACT_SCRIPT), "verify", "--root", str(root)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 1
    assert completed.stderr.startswith("image_contract_invalid:")


def test_official_entrypoint_enforces_managed_runtime_settings() -> None:
    entrypoint = (CONTAINER_DIR / "runtime-start").read_text(encoding="utf-8")

    assert "PODIUM_BATON_EXEC=/opt/conductor/baton/baton" in entrypoint
    assert "BATON_PROVIDER_BIN_CODEX=/opt/conductor/auth/codex" in entrypoint
    assert "BATON_PROVIDER_BIN_OPENCODE=/opt/conductor/auth/opencode" in entrypoint
    assert "PODIUM_PROVIDER_AUTH_EXEC=/opt/conductor/auth/token-auth" in entrypoint
    assert "PODIUM_AUTO_CONTINUE=0" in entrypoint
    assert "PODIUM_DATABASE_BACKEND=postgres" in entrypoint
    assert "PODIUM_MANAGED_MODE=1" in entrypoint
    assert "PODIUM_PROVIDER_AUTH_MODE=token" in entrypoint
    assert "runtime-contract.py verify" in entrypoint
    assert 'exec /opt/conductor/podium/podium serve "$@"' in entrypoint


def test_dockerfile_installs_prebuilt_runtime_without_runtime_download() -> None:
    dockerfile = (CONTAINER_DIR / "Dockerfile").read_text(encoding="utf-8")

    assert "COPY dist/podium/ /opt/conductor/podium/" in dockerfile
    assert "COPY dist/baton/ /opt/conductor/baton/" in dockerfile
    assert "COPY dist/providers/codex /opt/conductor/providers/codex" in dockerfile
    assert "COPY dist/providers/opencode /opt/conductor/providers/opencode" in dockerfile
    assert "USER 10001:10001" in dockerfile
    assert 'ENTRYPOINT ["/opt/conductor/bin/runtime-start"]' in dockerfile
    assert "ln -s token-auth /opt/conductor/auth/codex" in dockerfile
    assert "ln -s token-auth /opt/conductor/auth/opencode" in dockerfile
    entrypoint = (CONTAINER_DIR / "runtime-start").read_text(encoding="utf-8")
    assert "curl" not in entrypoint
    assert "wget" not in entrypoint
    assert "pip install" not in entrypoint


def test_authentication_component_prepares_and_starts_official_providers() -> None:
    component = (CONTAINER_DIR / "token-auth").read_text(encoding="utf-8")

    assert "check|prepare)" in component
    assert 'managed-provider-auth "$1"' in component
    assert 'managed-provider-auth exec "$program"' in component
    assert "codex|opencode)" in component


def test_contract_contains_no_environment_secret(tmp_path: Path) -> None:
    module = _load_contract_module()
    root = _runtime_root(tmp_path)
    original = os.environ.get("CONDUCTOR_LLM_API_KEY")
    os.environ["CONDUCTOR_LLM_API_KEY"] = "must-not-appear"
    try:
        module.generate_contract(
            root,
            podium_version="0.9.8",
            baton_version="0.9.8",
            codex_version="1.2.3",
            opencode_version="1.4.5",
        )
    finally:
        if original is None:
            os.environ.pop("CONDUCTOR_LLM_API_KEY", None)
        else:
            os.environ["CONDUCTOR_LLM_API_KEY"] = original

    serialized = json.dumps(json.loads((root / "runtime-contract.json").read_text()))
    assert "must-not-appear" not in serialized
