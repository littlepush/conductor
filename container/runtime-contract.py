#!/usr/bin/env python3
"""Generate and verify the official managed runtime image contract."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

CONTRACT_ROOT = PurePosixPath("/opt/conductor")
CONTRACT_PATH = CONTRACT_ROOT / "runtime-contract.json"
ENTRYPOINT_PATH = CONTRACT_ROOT / "bin/runtime-start"
PODIUM_PATH = CONTRACT_ROOT / "podium/podium"
BATON_PATH = CONTRACT_ROOT / "baton/baton"
CODEX_PATH = CONTRACT_ROOT / "providers/codex"
OPENCODE_PATH = CONTRACT_ROOT / "providers/opencode"
AUTH_PATH = CONTRACT_ROOT / "auth/token-auth"
CODEX_AUTH_PATH = CONTRACT_ROOT / "auth/codex"
OPENCODE_AUTH_PATH = CONTRACT_ROOT / "auth/opencode"
REQUIRED_PATHS = frozenset(
    {
        str(ENTRYPOINT_PATH),
        str(PODIUM_PATH),
        str(BATON_PATH),
        str(CODEX_PATH),
        str(OPENCODE_PATH),
        str(AUTH_PATH),
        str(CODEX_AUTH_PATH),
        str(OPENCODE_AUTH_PATH),
        str(CONTRACT_ROOT / "bin/runtime-contract.py"),
    }
)
EXPECTED_CAPABILITY = {
    "auth_modes": ["token"],
    "managed_database": "postgres",
    "provider_checkpoint_version": 1,
    "provider_protocols": {
        "codex": ["openai_responses"],
        "opencode": ["openai_chat", "openai_responses"],
    },
    "runtime_contract_version": 1,
}
VERSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+\-]{0,99}$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class ContractError(RuntimeError):
    """The installed image does not satisfy its runtime contract."""


def _host_path(root: Path, contract_path: str | PurePosixPath) -> Path:
    candidate = PurePosixPath(contract_path)
    try:
        relative = candidate.relative_to(CONTRACT_ROOT)
    except ValueError as exc:
        raise ContractError(f"path is outside {CONTRACT_ROOT}: {candidate}") from exc
    if ".." in relative.parts:
        raise ContractError(f"path contains a parent segment: {candidate}")
    return root.joinpath(*relative.parts)


def _validated_installed_path(root: Path, contract_path: str) -> Path:
    path = _host_path(root, contract_path)
    try:
        path.resolve(strict=True).relative_to(root.resolve(strict=True))
    except (OSError, ValueError) as exc:
        raise ContractError(f"path resolves outside {CONTRACT_ROOT}: {contract_path}") from exc
    if not path.is_file():
        raise ContractError(f"runtime file is missing: {contract_path}")
    return path


def _contract_path(root: Path, host_path: Path) -> str:
    relative = host_path.relative_to(root)
    return str(CONTRACT_ROOT.joinpath(*relative.parts))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _installed_files(root: Path) -> list[Path]:
    contract_file = _host_path(root, CONTRACT_PATH)
    files = [path for path in root.rglob("*") if path.is_file() and path != contract_file]
    return sorted(files, key=lambda path: _contract_path(root, path))


def _run(command: list[str]) -> str:
    try:
        completed = subprocess.run(
            command,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise ContractError(f"command failed: {command[0]}") from exc
    return completed.stdout.strip()


def _validate_version(label: str, value: object) -> str:
    if not isinstance(value, str) or VERSION_PATTERN.fullmatch(value) is None:
        raise ContractError(f"{label} is not a valid version")
    return value


def _check_reported_version(path: Path, label: str, expected: str) -> None:
    output = _run([str(path), "--version"])
    token_pattern = re.compile(rf"(?<![A-Za-z0-9._+\-]){re.escape(expected)}(?![A-Za-z0-9._+\-])")
    if token_pattern.search(output) is None:
        raise ContractError(f"{label} reported an unexpected version")


def _check_versions(root: Path, contract: dict[str, object]) -> None:
    podium_version = _validate_version("podium_version", contract.get("podium_version"))
    baton_version = _validate_version("baton_version", contract.get("baton_version"))
    provider_versions = contract.get("provider_versions")
    if not isinstance(provider_versions, dict) or set(provider_versions) != {"codex", "opencode"}:
        raise ContractError("provider_versions must contain codex and opencode")
    codex_version = _validate_version("provider_versions.codex", provider_versions.get("codex"))
    opencode_version = _validate_version(
        "provider_versions.opencode", provider_versions.get("opencode")
    )
    for contract_path, label, expected in (
        (PODIUM_PATH, "Podium", podium_version),
        (BATON_PATH, "Baton", baton_version),
        (CODEX_PATH, "Codex", codex_version),
        (OPENCODE_PATH, "OpenCode", opencode_version),
    ):
        _check_reported_version(_host_path(root, contract_path), label, expected)


def _check_capability(root: Path) -> None:
    output = _run([str(_host_path(root, AUTH_PATH)), "check"])
    try:
        capability = json.loads(output)
    except json.JSONDecodeError as exc:
        raise ContractError("the token authentication component returned invalid JSON") from exc
    if capability != EXPECTED_CAPABILITY:
        raise ContractError("the managed runtime capability does not match contract version 1")


def _validate_contract_shape(contract: object) -> dict[str, object]:
    if not isinstance(contract, dict):
        raise ContractError("the contract must be a JSON object")
    expected_keys = {
        "auth_modes",
        "baton_version",
        "entrypoint",
        "files",
        "podium_version",
        "protected_root",
        "provider_versions",
        "schema_version",
    }
    if set(contract) != expected_keys:
        raise ContractError("the contract fields do not match schema version 1")
    if contract.get("schema_version") != 1:
        raise ContractError("schema_version must be 1")
    if contract.get("auth_modes") != ["token"]:
        raise ContractError("auth_modes must contain only token")
    if contract.get("entrypoint") != [str(ENTRYPOINT_PATH)]:
        raise ContractError("entrypoint does not match the official runtime entrypoint")
    if contract.get("protected_root") != str(CONTRACT_ROOT):
        raise ContractError("protected_root does not match the official runtime root")
    _validate_version("podium_version", contract.get("podium_version"))
    _validate_version("baton_version", contract.get("baton_version"))
    provider_versions = contract.get("provider_versions")
    if not isinstance(provider_versions, dict) or set(provider_versions) != {"codex", "opencode"}:
        raise ContractError("provider_versions must contain codex and opencode")
    _validate_version("provider_versions.codex", provider_versions.get("codex"))
    _validate_version("provider_versions.opencode", provider_versions.get("opencode"))
    return contract


def _validate_files(root: Path, contract: dict[str, object]) -> None:
    entries = contract.get("files")
    if not isinstance(entries, list) or not entries:
        raise ContractError("files must be a non-empty array")
    declared: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"path", "sha256"}:
            raise ContractError("each files entry must contain path and sha256")
        path = entry.get("path")
        sha256 = entry.get("sha256")
        if not isinstance(path, str) or str(PurePosixPath(path)) != path:
            raise ContractError("a files path is invalid")
        _validated_installed_path(root, path)
        if path in declared:
            raise ContractError(f"duplicate files path: {path}")
        if not isinstance(sha256, str) or SHA256_PATTERN.fullmatch(sha256) is None:
            raise ContractError(f"invalid SHA-256 for {path}")
        declared[path] = sha256
    if not REQUIRED_PATHS.issubset(declared):
        raise ContractError("the contract is missing a required runtime file")
    installed = {_contract_path(root, path): path for path in _installed_files(root)}
    if set(installed) != set(declared):
        raise ContractError("the installed files do not match the contract")
    for path, expected in declared.items():
        if _sha256(installed[path]) != expected:
            raise ContractError(f"file hash does not match: {path}")


def _check_writable_directory(path: Path, label: str) -> None:
    if not path.is_dir():
        raise ContractError(f"{label} is not a directory")
    if not os.access(path, os.R_OK | os.W_OK | os.X_OK):
        raise ContractError(f"{label} is not writable")


def generate_contract(
    root: Path,
    *,
    podium_version: str,
    baton_version: str,
    codex_version: str,
    opencode_version: str,
) -> dict[str, object]:
    """Generate a contract after checking every packaged executable."""

    contract: dict[str, object] = {
        "schema_version": 1,
        "podium_version": _validate_version("podium_version", podium_version),
        "baton_version": _validate_version("baton_version", baton_version),
        "provider_versions": {
            "codex": _validate_version("provider_versions.codex", codex_version),
            "opencode": _validate_version("provider_versions.opencode", opencode_version),
        },
        "auth_modes": ["token"],
        "entrypoint": [str(ENTRYPOINT_PATH)],
        "protected_root": str(CONTRACT_ROOT),
        "files": [],
    }
    _check_versions(root, contract)
    _check_capability(root)
    files = [
        {"path": _contract_path(root, path), "sha256": _sha256(path)}
        for path in _installed_files(root)
    ]
    contract["files"] = files
    _validate_files(root, contract)
    contract_path = _host_path(root, CONTRACT_PATH)
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return contract


def verify_contract(root: Path, *, data_root: Path | None, runtime_root: Path | None) -> None:
    """Verify the installed contract, executable versions, and writable storage."""

    contract_path = _host_path(root, CONTRACT_PATH)
    try:
        contract = _validate_contract_shape(json.loads(contract_path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError("runtime-contract.json cannot be read") from exc
    _validate_files(root, contract)
    _check_versions(root, contract)
    _check_capability(root)
    if data_root is not None:
        _check_writable_directory(data_root, "shared data directory")
    if runtime_root is not None:
        _check_writable_directory(runtime_root, "runtime directory")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("generate", "verify"))
    parser.add_argument("--root", type=Path, default=Path(CONTRACT_ROOT))
    parser.add_argument("--podium-version")
    parser.add_argument("--baton-version")
    parser.add_argument("--codex-version")
    parser.add_argument("--opencode-version")
    parser.add_argument("--data-root", type=Path)
    parser.add_argument("--runtime-root", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run contract generation or verification."""

    args = _parser().parse_args(argv)
    try:
        if args.command == "generate":
            versions = (
                args.podium_version,
                args.baton_version,
                args.codex_version,
                args.opencode_version,
            )
            if any(version is None for version in versions):
                raise ContractError("all four version arguments are required for generation")
            generate_contract(
                args.root,
                podium_version=args.podium_version,
                baton_version=args.baton_version,
                codex_version=args.codex_version,
                opencode_version=args.opencode_version,
            )
        else:
            verify_contract(
                args.root,
                data_root=args.data_root,
                runtime_root=args.runtime_root,
            )
    except ContractError as exc:
        print(f"image_contract_invalid: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
