"""Local provider state and immutable managed-session checkpoints."""

from __future__ import annotations

import asyncio
import errno
import hashlib
import json
import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import UUID, uuid4

PROVIDER_RUNTIME_ROOT = Path("/run/conductor/sessions")
PROVIDER_CHECKPOINT_ROOT = Path("/data/provider-checkpoints")
PROVIDER_HOME_NAME = "provider-home"
MANIFEST_NAME = "manifest.json"
CHECKPOINT_SCHEMA_VERSION = 1

_STATE_DIRECTORIES = (
    Path("home"),
    Path("codex"),
    Path("xdg/data"),
    Path("xdg/state"),
    Path("xdg/config"),
    Path("xdg/cache"),
)
_EXCLUDED_COMPONENTS = {
    "cache",
    "caches",
    "log",
    "logs",
    "tmp",
    "temp",
    "socket",
    "sockets",
}
_EXCLUDED_FILES = {
    "auth.json",
    "credentials.json",
    "oauth.json",
    "accounts.json",
    ".credentials",
}
_EXCLUDED_SUFFIXES = (".log", ".pid", ".sock")


class ProviderStateError(RuntimeError):
    """Provider state could not be restored or saved safely."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class CheckpointReference:
    """The database-selected provider checkpoint and current image identity."""

    generation: str | None
    manifest_sha256: str | None
    bindings: tuple[dict[str, str], ...]
    base_image_id: str
    provider_versions: dict[str, str]
    has_prior_execution: bool


@dataclass(frozen=True, slots=True)
class RestoreResult:
    """The restored generation and its versioned bindings."""

    generation: str | None
    bindings: tuple[dict[str, str], ...]


@dataclass(frozen=True, slots=True)
class CheckpointArtifact:
    """An immutable checkpoint ready for its database pointer transaction."""

    generation: str
    manifest_sha256: str
    bindings: tuple[dict[str, str], ...]


def expected_provider_home(site_session_id: str) -> Path:
    """Return the fixed local provider directory for one managed session."""

    session_id = str(UUID(site_session_id))
    return PROVIDER_RUNTIME_ROOT / session_id / PROVIDER_HOME_NAME


def validate_provider_home(site_session_id: str, value: str) -> bool:
    """Check the request path without resolving filesystem symlinks."""

    try:
        expected = expected_provider_home(site_session_id)
    except (ValueError, TypeError):
        return False
    return os.path.normpath(value) == str(expected) and value == str(expected)


def provider_environment(provider_home: Path) -> dict[str, str]:
    """Build the native provider directory environment for one child process."""

    return {
        "HOME": str(provider_home / "home"),
        "CODEX_HOME": str(provider_home / "codex"),
        "XDG_DATA_HOME": str(provider_home / "xdg/data"),
        "XDG_STATE_HOME": str(provider_home / "xdg/state"),
        "XDG_CONFIG_HOME": str(provider_home / "xdg/config"),
        "XDG_CACHE_HOME": str(provider_home / "xdg/cache"),
    }


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _chmod_no_follow(path: Path, mode: int, *, directory: bool) -> None:
    no_follow = getattr(os, "O_NOFOLLOW", None)
    if no_follow is None:
        raise OSError(
            errno.ENOTSUP, "setting permissions without following symlinks is unavailable"
        )
    flags = os.O_RDONLY | no_follow | getattr(os, "O_CLOEXEC", 0)
    if directory:
        flags |= getattr(os, "O_DIRECTORY", 0)
    descriptor = os.open(path, flags)
    try:
        info = os.fstat(descriptor)
        expected_type = stat.S_ISDIR if directory else stat.S_ISREG
        if not expected_type(info.st_mode):
            raise OSError(errno.EINVAL, f"checkpoint path has an unexpected type: {path}")
        os.fchmod(descriptor, mode)
    finally:
        os.close(descriptor)


def _safe_relative_path(value: object) -> Path:
    if not isinstance(value, str) or not value:
        raise ProviderStateError("provider_state_invalid", "checkpoint path must be non-empty")
    pure = PurePosixPath(value)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise ProviderStateError("provider_state_invalid", f"unsafe checkpoint path: {value}")
    if value == MANIFEST_NAME:
        raise ProviderStateError("provider_state_invalid", "manifest path is reserved")
    return Path(*pure.parts)


def _validate_symlink_target(relative: Path, target: object) -> str:
    if not isinstance(target, str) or not target:
        raise ProviderStateError("provider_state_invalid", "symlink target must be non-empty")
    pure = PurePosixPath(target)
    if pure.is_absolute():
        raise ProviderStateError("provider_state_invalid", "absolute symlink targets are forbidden")
    combined = PurePosixPath(relative.parent.as_posix(), pure)
    depth = 0
    for part in combined.parts:
        if part in ("", "."):
            continue
        if part == "..":
            depth -= 1
        else:
            depth += 1
        if depth < 0:
            raise ProviderStateError(
                "provider_state_invalid", "symlink target leaves the provider directory"
            )
    return target


def _excluded(relative: Path) -> bool:
    lowered = tuple(part.casefold() for part in relative.parts)
    name = lowered[-1]
    return (
        any(part in _EXCLUDED_COMPONENTS for part in lowered)
        or name in _EXCLUDED_FILES
        or name.endswith(_EXCLUDED_SUFFIXES)
    )


def _entry_metadata(relative: Path, info: os.stat_result, kind: str) -> dict[str, Any]:
    return {
        "path": relative.as_posix(),
        "type": kind,
        "size": info.st_size if kind == "file" else 0,
        "mode": stat.S_IMODE(info.st_mode),
        "mtime_ns": info.st_mtime_ns,
        "sha256": None,
        "target": None,
    }


class ProviderCheckpointManager:
    """Move closed native provider state between local storage and shared storage."""

    def __init__(
        self,
        *,
        runtime_root: Path = PROVIDER_RUNTIME_ROOT,
        checkpoint_root: Path = PROVIDER_CHECKPOINT_ROOT,
    ) -> None:
        self.runtime_root = runtime_root
        self.checkpoint_root = checkpoint_root

    def provider_home(self, site_session_id: str) -> Path:
        return self.runtime_root / str(UUID(site_session_id)) / PROVIDER_HOME_NAME

    def environment(self, site_session_id: str) -> dict[str, str]:
        return provider_environment(self.provider_home(site_session_id))

    def validate_requested_home(self, site_session_id: str, requested: str) -> None:
        expected = self.provider_home(site_session_id)
        if requested != str(expected) or os.path.normpath(requested) != str(expected):
            raise ProviderStateError(
                "session_contract_conflict",
                f"provider_home must equal {expected}",
            )

    async def restore(
        self,
        site_session_id: str,
        requested_home: str,
        reference: CheckpointReference,
    ) -> RestoreResult:
        """Restore and verify the selected generation before any process starts."""

        return await asyncio.to_thread(
            self._restore_sync,
            site_session_id,
            requested_home,
            reference,
        )

    def _restore_sync(
        self,
        site_session_id: str,
        requested_home: str,
        reference: CheckpointReference,
    ) -> RestoreResult:
        self.validate_requested_home(site_session_id, requested_home)
        provider_home = self.provider_home(site_session_id)
        provider_home.parent.mkdir(parents=True, exist_ok=True)
        if self.runtime_root.is_symlink() or provider_home.parent.is_symlink():
            raise ProviderStateError(
                "provider_state_invalid", "provider runtime path cannot be a symlink"
            )
        if reference.generation is None:
            if reference.manifest_sha256 is not None or reference.bindings:
                raise ProviderStateError(
                    "session_state_unavailable",
                    "checkpoint metadata is incomplete",
                )
            if reference.has_prior_execution:
                raise ProviderStateError(
                    "session_state_unavailable",
                    "a prior execution has no confirmed provider checkpoint",
                )
            staging = provider_home.parent / f".{PROVIDER_HOME_NAME}.restore-{uuid4()}"
            try:
                self._make_empty_state(staging)
                self._replace_provider_home(provider_home, staging)
            finally:
                if staging.exists():
                    shutil.rmtree(staging)
            return RestoreResult(generation=None, bindings=())

        try:
            generation = str(UUID(reference.generation))
        except (ValueError, TypeError) as exc:
            raise ProviderStateError(
                "session_state_unavailable", "checkpoint generation is invalid"
            ) from exc
        if reference.manifest_sha256 is None:
            raise ProviderStateError("session_state_unavailable", "checkpoint digest is missing")
        generation_root = self.checkpoint_root / str(UUID(site_session_id)) / generation
        if (
            self.checkpoint_root.is_symlink()
            or generation_root.is_symlink()
            or generation_root.parent.is_symlink()
            or not generation_root.is_dir()
        ):
            raise ProviderStateError(
                "session_state_unavailable", "checkpoint generation is unavailable"
            )
        manifest_path = generation_root / MANIFEST_NAME
        if manifest_path.is_symlink() or not manifest_path.is_file():
            raise ProviderStateError(
                "session_state_unavailable", "checkpoint manifest is unavailable"
            )
        try:
            manifest_bytes = manifest_path.read_bytes()
        except OSError as exc:
            raise ProviderStateError(
                "session_state_unavailable", f"checkpoint manifest is unavailable: {exc}"
            ) from exc
        actual_manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
        if actual_manifest_sha != reference.manifest_sha256:
            raise ProviderStateError(
                "session_state_unavailable", "checkpoint manifest digest does not match"
            )
        try:
            manifest = json.loads(manifest_bytes)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderStateError(
                "session_state_unavailable", "checkpoint manifest is not valid JSON"
            ) from exc
        self._validate_manifest(
            manifest,
            site_session_id=site_session_id,
            generation=generation,
            reference=reference,
        )

        staging = provider_home.parent / f".{PROVIDER_HOME_NAME}.restore-{uuid4()}"
        try:
            staging.mkdir(mode=0o700)
            self._restore_entries(generation_root, staging, manifest["files"])
            self._replace_provider_home(provider_home, staging)
        except ProviderStateError:
            raise
        except OSError as exc:
            raise ProviderStateError(
                "session_state_unavailable", f"checkpoint restore failed: {exc}"
            ) from exc
        finally:
            if staging.exists():
                shutil.rmtree(staging)
        bindings = tuple(dict(binding) for binding in manifest["bindings"])
        return RestoreResult(generation=generation, bindings=bindings)

    def _make_empty_state(self, staging: Path) -> None:
        staging.mkdir(mode=0o700)
        for relative in _STATE_DIRECTORIES:
            (staging / relative).mkdir(parents=True, mode=0o700, exist_ok=True)

    def _validate_manifest(
        self,
        manifest: object,
        *,
        site_session_id: str,
        generation: str,
        reference: CheckpointReference,
    ) -> None:
        if (
            not isinstance(manifest, dict)
            or manifest.get("schema_version") != CHECKPOINT_SCHEMA_VERSION
        ):
            raise ProviderStateError(
                "session_state_unavailable", "checkpoint schema version is unsupported"
            )
        try:
            UUID(str(manifest.get("task_id")))
        except (ValueError, TypeError) as exc:
            raise ProviderStateError(
                "session_state_unavailable", "checkpoint task ID is invalid"
            ) from exc
        manifest_epoch = manifest.get("owner_epoch")
        if (
            not isinstance(manifest_epoch, int)
            or isinstance(manifest_epoch, bool)
            or manifest_epoch < 0
        ):
            raise ProviderStateError(
                "session_state_unavailable", "checkpoint owner epoch is invalid"
            )
        expected = {
            "session_id": str(UUID(site_session_id)),
            "generation": generation,
            "base_image_id": str(UUID(reference.base_image_id)),
        }
        for name, value in expected.items():
            if manifest.get(name) != value:
                raise ProviderStateError(
                    "session_state_unavailable", f"checkpoint {name} does not match"
                )
        if manifest.get("provider_versions") != reference.provider_versions:
            raise ProviderStateError(
                "session_state_unavailable", "checkpoint provider versions do not match"
            )
        bindings = manifest.get("bindings")
        if not isinstance(bindings, list):
            raise ProviderStateError("session_state_unavailable", "checkpoint bindings are invalid")
        normalized = self._normalize_bindings(bindings)
        reference_bindings = self._normalize_bindings(list(reference.bindings))
        if normalized != reference_bindings:
            raise ProviderStateError(
                "session_state_unavailable", "checkpoint bindings do not match the database"
            )
        files = manifest.get("files")
        if not isinstance(files, list):
            raise ProviderStateError("session_state_unavailable", "checkpoint files are invalid")

    def _restore_entries(
        self,
        generation_root: Path,
        staging: Path,
        entries: list[object],
    ) -> None:
        seen: set[Path] = set()
        parsed: list[tuple[Path, dict[str, Any]]] = []
        for raw in entries:
            if not isinstance(raw, dict):
                raise ProviderStateError("provider_state_invalid", "checkpoint entry is invalid")
            relative = _safe_relative_path(raw.get("path"))
            if relative in seen:
                raise ProviderStateError("provider_state_invalid", "checkpoint path is duplicated")
            seen.add(relative)
            kind = raw.get("type")
            if kind not in ("file", "directory", "symlink"):
                raise ProviderStateError("provider_state_invalid", "checkpoint type is invalid")
            mode = raw.get("mode")
            mtime_ns = raw.get("mtime_ns")
            if (
                not isinstance(mode, int)
                or isinstance(mode, bool)
                or not 0 <= mode <= 0o7777
                or not isinstance(mtime_ns, int)
                or isinstance(mtime_ns, bool)
                or mtime_ns < 0
            ):
                raise ProviderStateError("provider_state_invalid", "checkpoint metadata is invalid")
            parsed.append((relative, raw))

        directories = sorted(
            (item for item in parsed if item[1]["type"] == "directory"),
            key=lambda item: (len(item[0].parts), item[0].as_posix()),
        )
        others = sorted(
            (item for item in parsed if item[1]["type"] != "directory"),
            key=lambda item: item[0].as_posix(),
        )
        for relative, raw in directories:
            target = staging / relative
            source = generation_root / relative
            if source.is_symlink() or not source.is_dir():
                raise ProviderStateError(
                    "provider_state_invalid", "checkpoint directory type does not match"
                )
            if not target.parent.is_dir():
                raise ProviderStateError(
                    "provider_state_invalid", "checkpoint entry parent is missing"
                )
            target.mkdir(mode=raw["mode"], parents=False, exist_ok=False)
        for relative, raw in others:
            target = staging / relative
            if not target.parent.is_dir():
                raise ProviderStateError(
                    "provider_state_invalid", "checkpoint entry parent is missing"
                )
            source = generation_root / relative
            if raw["type"] == "file":
                if not source.is_file() or source.is_symlink():
                    raise ProviderStateError(
                        "provider_state_invalid", "checkpoint file type does not match"
                    )
                size = raw.get("size")
                digest = raw.get("sha256")
                if (
                    not isinstance(size, int)
                    or isinstance(size, bool)
                    or size < 0
                    or not isinstance(digest, str)
                    or len(digest) != 64
                    or any(ch not in "0123456789abcdef" for ch in digest)
                    or source.stat().st_size != size
                    or _sha256_file(source) != digest
                ):
                    raise ProviderStateError(
                        "provider_state_invalid", "checkpoint file verification failed"
                    )
                shutil.copyfile(source, target, follow_symlinks=False)
                _chmod_no_follow(target, raw["mode"], directory=False)
                os.utime(target, ns=(raw["mtime_ns"], raw["mtime_ns"]), follow_symlinks=False)
            else:
                symlink_target = _validate_symlink_target(relative, raw.get("target"))
                if not source.is_symlink() or os.readlink(source) != symlink_target:
                    raise ProviderStateError(
                        "provider_state_invalid", "checkpoint symlink does not match"
                    )
                os.symlink(symlink_target, target)
        for relative, raw in sorted(
            directories, key=lambda item: (-len(item[0].parts), item[0].as_posix())
        ):
            target = staging / relative
            _chmod_no_follow(target, raw["mode"], directory=True)
            os.utime(target, ns=(raw["mtime_ns"], raw["mtime_ns"]), follow_symlinks=False)

    def _replace_provider_home(self, provider_home: Path, staging: Path) -> None:
        previous = provider_home.parent / f".{PROVIDER_HOME_NAME}.previous-{uuid4()}"
        moved_previous = False
        if provider_home.exists() or provider_home.is_symlink():
            if provider_home.is_symlink() or not provider_home.is_dir():
                raise ProviderStateError(
                    "provider_state_invalid", "provider_home must be a local directory"
                )
            os.replace(provider_home, previous)
            moved_previous = True
        try:
            os.replace(staging, provider_home)
            _fsync_directory(provider_home.parent)
        except BaseException:
            if moved_previous and not provider_home.exists():
                os.replace(previous, provider_home)
            raise
        if moved_previous:
            shutil.rmtree(previous)

    async def save(
        self,
        *,
        site_session_id: str,
        task_id: str,
        owner_epoch: int,
        base_image_id: str,
        provider_versions: dict[str, str],
        bindings: list[dict[str, str]],
    ) -> CheckpointArtifact:
        """Copy closed local state to one immutable shared generation."""

        return await asyncio.to_thread(
            self._save_sync,
            site_session_id=site_session_id,
            task_id=task_id,
            owner_epoch=owner_epoch,
            base_image_id=base_image_id,
            provider_versions=provider_versions,
            bindings=bindings,
        )

    def _save_sync(
        self,
        *,
        site_session_id: str,
        task_id: str,
        owner_epoch: int,
        base_image_id: str,
        provider_versions: dict[str, str],
        bindings: list[dict[str, str]],
    ) -> CheckpointArtifact:
        session_id = str(UUID(site_session_id))
        task_uuid = str(UUID(task_id))
        image_uuid = str(UUID(base_image_id))
        normalized_bindings = self._normalize_bindings(bindings)
        if not isinstance(owner_epoch, int) or isinstance(owner_epoch, bool) or owner_epoch < 0:
            raise ProviderStateError("provider_state_checkpoint_failed", "owner epoch is invalid")
        if not isinstance(provider_versions, dict) or any(
            not isinstance(name, str) or not name or not isinstance(version, str) or not version
            for name, version in provider_versions.items()
        ):
            raise ProviderStateError(
                "provider_state_checkpoint_failed", "provider versions are invalid"
            )
        provider_home = self.provider_home(session_id)
        if provider_home.is_symlink() or not provider_home.is_dir():
            raise ProviderStateError(
                "provider_state_checkpoint_failed", "local provider state is unavailable"
            )

        generation = str(uuid4())
        session_root = self.checkpoint_root / session_id
        if self.checkpoint_root.is_symlink():
            raise ProviderStateError(
                "provider_state_checkpoint_failed", "checkpoint root cannot be a symlink"
            )
        session_root.mkdir(parents=True, exist_ok=True)
        if session_root.is_symlink():
            raise ProviderStateError(
                "provider_state_checkpoint_failed", "checkpoint session path cannot be a symlink"
            )
        staging = session_root / f"{generation}.tmp"
        final = session_root / generation
        if staging.exists() or final.exists():
            raise ProviderStateError(
                "provider_state_checkpoint_failed", "checkpoint generation already exists"
            )
        try:
            staging.mkdir(mode=0o700)
            entries = self._copy_state(provider_home, staging)
            manifest = {
                "schema_version": CHECKPOINT_SCHEMA_VERSION,
                "session_id": session_id,
                "generation": generation,
                "owner_epoch": owner_epoch,
                "task_id": task_uuid,
                "base_image_id": image_uuid,
                "provider_versions": dict(sorted(provider_versions.items())),
                "bindings": [dict(binding) for binding in normalized_bindings],
                "files": entries,
            }
            manifest_bytes = _canonical_json(manifest)
            manifest_path = staging / MANIFEST_NAME
            with manifest_path.open("xb") as output:
                output.write(manifest_bytes)
                output.flush()
                os.fsync(output.fileno())
            _fsync_directory(staging)
            os.replace(staging, final)
            _fsync_directory(session_root)
        except ProviderStateError:
            raise
        except OSError as exc:
            raise ProviderStateError(
                "provider_state_checkpoint_failed", f"provider checkpoint save failed: {exc}"
            ) from exc
        finally:
            if staging.exists():
                shutil.rmtree(staging)
        return CheckpointArtifact(
            generation=generation,
            manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
            bindings=normalized_bindings,
        )

    def _copy_state(self, source_root: Path, target_root: Path) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []

        def visit(relative: Path) -> None:
            source = source_root / relative
            for child in sorted(os.scandir(source), key=lambda item: item.name):
                child_relative = relative / child.name
                if _excluded(child_relative):
                    continue
                info = child.stat(follow_symlinks=False)
                target = target_root / child_relative
                if stat.S_ISDIR(info.st_mode):
                    target.mkdir(mode=stat.S_IMODE(info.st_mode), parents=False)
                    entry = _entry_metadata(child_relative, info, "directory")
                    entries.append(entry)
                    visit(child_relative)
                    _chmod_no_follow(target, entry["mode"], directory=True)
                    os.utime(
                        target,
                        ns=(entry["mtime_ns"], entry["mtime_ns"]),
                        follow_symlinks=False,
                    )
                    _fsync_directory(target)
                elif stat.S_ISREG(info.st_mode):
                    if stat.S_IMODE(info.st_mode) & 0o111:
                        raise ProviderStateError(
                            "provider_state_checkpoint_failed",
                            f"executable provider state is forbidden: {child_relative.as_posix()}",
                        )
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(child.path, target, follow_symlinks=False)
                    current = child.stat(follow_symlinks=False)
                    if (
                        not stat.S_ISREG(current.st_mode)
                        or current.st_size != info.st_size
                        or current.st_mtime_ns != info.st_mtime_ns
                        or target.stat().st_size != info.st_size
                    ):
                        raise ProviderStateError(
                            "provider_state_checkpoint_failed",
                            f"provider state changed while saving: {child_relative.as_posix()}",
                        )
                    _chmod_no_follow(target, stat.S_IMODE(info.st_mode), directory=False)
                    os.utime(
                        target,
                        ns=(info.st_mtime_ns, info.st_mtime_ns),
                        follow_symlinks=False,
                    )
                    with target.open("rb") as copied:
                        os.fsync(copied.fileno())
                    entry = _entry_metadata(child_relative, info, "file")
                    entry["sha256"] = _sha256_file(target)
                    entries.append(entry)
                elif stat.S_ISLNK(info.st_mode):
                    link_target = _validate_symlink_target(child_relative, os.readlink(child.path))
                    os.symlink(link_target, target)
                    entry = _entry_metadata(child_relative, info, "symlink")
                    entry["target"] = link_target
                    entries.append(entry)
                elif stat.S_ISSOCK(info.st_mode):
                    continue
                else:
                    raise ProviderStateError(
                        "provider_state_checkpoint_failed",
                        f"unsupported provider state file: {child_relative.as_posix()}",
                    )

        visit(Path())
        entries.sort(key=lambda entry: entry["path"])
        return entries

    @staticmethod
    def _normalize_bindings(bindings: list[object]) -> tuple[dict[str, str], ...]:
        normalized: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for binding in bindings:
            if not isinstance(binding, dict) or set(binding) != {
                "provider",
                "conversation",
                "agent_session_id",
            }:
                raise ProviderStateError("provider_state_invalid", "checkpoint binding is invalid")
            values = tuple(binding[name] for name in sorted(binding))
            if any(not isinstance(value, str) or not value for value in values):
                raise ProviderStateError("provider_state_invalid", "checkpoint binding is invalid")
            key = (binding["provider"], binding["conversation"])
            if key in seen:
                raise ProviderStateError(
                    "provider_state_invalid", "checkpoint binding is duplicated"
                )
            seen.add(key)
            normalized.append(
                {
                    "provider": binding["provider"],
                    "conversation": binding["conversation"],
                    "agent_session_id": binding["agent_session_id"],
                }
            )
        normalized.sort(key=lambda item: (item["provider"], item["conversation"]))
        return tuple(normalized)
