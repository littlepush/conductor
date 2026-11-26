"""Provision module."""

from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from baton import __version__
from baton.metadata.model import now_local_ts

WRITE_WHOLE_FILE = "whole-file"
WRITE_KEY_MERGE = "key-merge"
WRITE_DIR_OVERLAY = "dir-overlay"

FORMAT_OPENCODE = "opencode-jsonc"
FORMAT_KIMI = "kimi-json"
FORMAT_ZCODE = "zcode-json"


KIND_AGENTS_MD = "agents_md"
KIND_MCP = "mcp"
KIND_SKILLS = "skills"
ALL_KINDS = (KIND_AGENTS_MD, KIND_MCP, KIND_SKILLS)


WRITE_MODE_ZH = {
    WRITE_WHOLE_FILE: "whole-file rewrite",
    WRITE_KEY_MERGE: "key-level merge",
    WRITE_DIR_OVERLAY: "directory align",
}

BACKUP_SUFFIX = ".conductor-bak"


MODE_SECRET_FILE = 0o600
MODE_PUBLIC_FILE = 0o644
MODE_PUBLIC_DIR = 0o755


@dataclass(frozen=True)
class FileTarget:
    """File Target."""

    path: str
    write_mode: str


SHARED_AGENTS_MD_TARGET = FileTarget("~/.agents/AGENTS.md", WRITE_WHOLE_FILE)


@dataclass(frozen=True)
class McpTarget:
    """Mcp Target."""

    path: str
    format: str
    key_path: tuple[str, ...]
    write_mode: str = WRITE_KEY_MERGE


@dataclass(frozen=True)
class Layout:
    """Layout."""

    agents_md: FileTarget | None
    mcp: McpTarget | None
    skills: FileTarget | None


CONFIG_LAYOUTS: dict[str, Layout] = {
    "opencode": Layout(
        agents_md=FileTarget("~/.config/opencode/AGENTS.md", WRITE_WHOLE_FILE),
        mcp=McpTarget("~/.config/opencode/opencode.jsonc", FORMAT_OPENCODE, ("mcp",)),
        skills=FileTarget("~/.agents/skills", WRITE_DIR_OVERLAY),
    ),
    "kimi": Layout(
        agents_md=FileTarget("~/.kimi-code/AGENTS.md", WRITE_WHOLE_FILE),
        mcp=McpTarget("~/.kimi-code/mcp.json", FORMAT_KIMI, ("mcpServers",)),
        skills=FileTarget("~/.agents/skills", WRITE_DIR_OVERLAY),
    ),
    "zcode": Layout(
        agents_md=FileTarget("~/.zcode/AGENTS.md", WRITE_WHOLE_FILE),
        mcp=McpTarget("~/.zcode/cli/config.json", FORMAT_ZCODE, ("mcp", "servers")),
        skills=FileTarget("~/.agents/skills", WRITE_DIR_OVERLAY),
    ),
}


def config_layout_json(provider: str) -> dict | None:
    """Config layout json."""
    layout = CONFIG_LAYOUTS.get(provider)
    if layout is None:
        return None

    def file_dict(target: FileTarget | None) -> dict | None:
        if target is None:
            return None
        return {"path": target.path, "write_mode": target.write_mode}

    def mcp_dict(target: McpTarget | None) -> dict | None:
        if target is None:
            return None
        return {
            "path": target.path,
            "format": target.format,
            "key_path": list(target.key_path),
            "write_mode": target.write_mode,
        }

    return {
        "agents_md": file_dict(layout.agents_md),
        "mcp": mcp_dict(layout.mcp),
        "skills": file_dict(layout.skills),
    }


class SyncError(Exception):
    """Sync Error."""

    exit_code = 2


class TargetFailed(Exception):
    """Target Failed."""

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


def load_manifest(manifest_path: str) -> tuple[dict, Path]:
    """Load manifest."""
    path = Path(manifest_path).expanduser()
    if not path.is_file():
        raise SyncError(f"manifest file does not exist: {manifest_path}")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SyncError(f"manifest is not valid JSON: {exc}") from exc
    if not isinstance(manifest, dict):
        raise SyncError("manifest top level must be a JSON object")
    if manifest.get("manifest_version") != 2:
        raise SyncError(
            f"manifest_version only supports 2, got: {manifest.get('manifest_version')!r}"
        )
    shared = manifest.get("shared")
    if not isinstance(shared, dict):
        raise SyncError("manifest.shared must be an object")
    providers = manifest.get("providers")
    if not isinstance(providers, dict):
        raise SyncError("manifest.providers must be an object")
    shared_agents_md = shared.get(KIND_AGENTS_MD)
    if shared_agents_md is not None:
        _validate_agents_md_section(shared_agents_md, "shared.agents_md")
    base_dir = path.parent.resolve()
    for provider_name, spec in providers.items():
        if not isinstance(spec, dict):
            raise SyncError(f"providers.{provider_name} must be an object")
        mcp = spec.get("mcp")
        if mcp is not None:
            if not isinstance(mcp, dict):
                raise SyncError(f"providers.{provider_name}.mcp must be an object")
            entries = mcp.get("entries", [])
            remove = mcp.get("remove", [])
            if not isinstance(entries, list) or not isinstance(remove, list):
                raise SyncError(f"providers.{provider_name}.mcp entries / remove must be arrays")
            if not entries and not remove:
                raise SyncError(
                    f"providers.{provider_name}.mcp has empty entries and remove -- "
                    "no targets for this dimension this round, omit the mcp key"
                )
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                    raise SyncError(
                        f"providers.{provider_name}.mcp.entries items must carry a name string"
                    )
            if any(not isinstance(name, str) for name in remove):
                raise SyncError(f"providers.{provider_name}.mcp.remove must be an array of strings")
        agents_md = spec.get("agents_md")
        if agents_md is not None:
            _validate_agents_md_section(agents_md, f"providers.{provider_name}.agents_md")
        for kind in (KIND_SKILLS,):
            section = spec.get(kind)
            if section is None:
                continue
            if not isinstance(section, dict):
                raise SyncError(f"providers.{provider_name}.{kind} must be an object")
            items = section.get("items", [])
            remove = section.get("remove", [])
            if not isinstance(items, list) or not isinstance(remove, list):
                raise SyncError(f"providers.{provider_name}.{kind} items / remove must be arrays")
            if not items and not remove:
                raise SyncError(
                    f"providers.{provider_name}.{kind} has empty items and remove -- "
                    "no targets for this dimension this round, omit the key"
                )
            for item in items:
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("name"), str)
                    or not isinstance(item.get("source"), str)
                ):
                    raise SyncError(
                        f"providers.{provider_name}.{kind}.items entries must carry "
                        "name / source strings"
                    )
                source = item["source"]
                if source.startswith("/") or ".." in Path(source).parts:
                    raise SyncError(
                        f"providers.{provider_name}.{kind} source must be a relative path "
                        f"under the manifest directory: {source!r}"
                    )
            if any(not isinstance(name, str) for name in remove):
                raise SyncError(
                    f"providers.{provider_name}.{kind}.remove must be an array of strings"
                )
    return manifest, base_dir


def _validate_agents_md_section(section: object, field: str) -> None:
    """Validate one shared or provider AGENTS.md manifest section."""
    if not isinstance(section, dict):
        raise SyncError(f"{field} must be an object")
    content = section.get("content")
    if "content" not in section and section.get("remove") is not True:
        raise SyncError(f'{field} only supports content or {{"remove": true}}')
    if "content" in section and not isinstance(content, str):
        raise SyncError(f"{field}.content must be a string")


def translate_mcp_entry(fmt: str, entry: dict) -> dict:
    """Translate mcp entry."""
    entry_type = entry.get("type")
    headers = entry.get("headers") or {}
    env = entry.get("env") or {}
    if entry_type == "http":
        url = entry.get("url")
        if not isinstance(url, str) or not url:
            raise TargetFailed("http entry is missing url")
        if fmt == FORMAT_OPENCODE:
            native: dict = {"type": "remote", "url": url, "enabled": True}
            if headers:
                native["headers"] = dict(headers)
            return native
        if fmt == FORMAT_KIMI:
            native = {"transport": "http", "url": url}
            if headers:
                native["headers"] = dict(headers)
            return native
        if fmt == FORMAT_ZCODE:
            native = {"type": "http", "url": url, "protocolVersion": "legacy"}
            if headers:
                native["headers"] = dict(headers)
            return native
        raise TargetFailed(f"unknown MCP target format: {fmt}")
    if entry_type == "stdio":
        command = entry.get("command")
        if (
            not isinstance(command, list)
            or not command
            or any(not isinstance(a, str) for a in command)
        ):
            raise TargetFailed("stdio entry command must be a non-empty array of strings")
        if fmt == FORMAT_OPENCODE:
            native = {"type": "local", "command": list(command), "enabled": True}
            if env:
                native["env"] = dict(env)
            return native

        native = {"command": command[0], "args": list(command[1:])}
        if env:
            native["env"] = dict(env)
        return native
    raise TargetFailed(f"unknown MCP entry type: {entry_type!r}")


def strip_jsonc_comments(text: str) -> str:
    """Strip jsonc comments."""
    out: list[str] = []
    i, n = 0, len(text)
    in_string = False
    while i < n:
        char = text[i]
        if in_string:
            out.append(char)
            if char == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if char == '"':
                in_string = False
            i += 1
            continue
        if char == '"':
            in_string = True
            out.append(char)
            i += 1
            continue
        if char == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            if j == -1:
                break
            i = j
            continue
        if char == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            if j == -1:
                raise ValueError("block comment has no end marker")
            i = j + 2
            continue
        out.append(char)
        i += 1
    return "".join(out)


@dataclass
class _ConfigFile:
    """Config File."""

    data: dict
    existed: bool
    had_comments: bool = False


def _read_config_file(path: Path) -> _ConfigFile:
    """Read config file."""
    if not path.is_file():
        return _ConfigFile(data={}, existed=False)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise TargetFailed(f"target file is not readable: {exc}") from exc
    try:
        return _ConfigFile(data=json.loads(text), existed=True)
    except ValueError:
        pass
    try:
        stripped = strip_jsonc_comments(text)
        return _ConfigFile(data=json.loads(stripped), existed=True, had_comments=True)
    except ValueError as exc:
        raise TargetFailed(
            f"target file is not valid JSON (comment stripping was tried): {exc}; "
            "manual fix needed, nothing was written"
        ) from exc


def _random_tag() -> str:
    return f"{random.randrange(16**6):06x}"


def _atomic_write_bytes(path: Path, data: bytes, *, new_mode: int) -> None:
    """Atomic write bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = (os.stat(path).st_mode & 0o777) if path.exists() else new_mode
    except OSError:
        mode = new_mode
    tmp = path.parent / f"{path.name}.tmp-{_random_tag()}"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def _atomic_write_text(path: Path, text: str, *, new_mode: int) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"), new_mode=new_mode)


def _backup(path: Path) -> str:
    """Backup."""
    bak = path.with_name(path.name + BACKUP_SUFFIX)
    shutil.copy2(path, bak)
    return bak.name


def _hash_file(path: Path) -> tuple[int, str]:
    """Hash file."""
    data = path.read_bytes()
    return len(data), hashlib.sha256(data).hexdigest()


def _tree_snapshot(root: Path) -> dict[str, tuple[int, str]] | None:
    """Tree snapshot."""
    if not root.is_dir():
        return None
    snapshot: dict[str, tuple[int, str]] = {}
    for item in sorted(root.rglob("*")):
        if item.is_symlink():
            snapshot[str(item.relative_to(root))] = (-1, "symlink")
        elif item.is_file():
            snapshot[str(item.relative_to(root))] = _hash_file(item)
        else:
            snapshot[str(item.relative_to(root))] = (0, "dir")
    return snapshot


def _tree_equal(left: Path, right: Path) -> bool:
    """Tree equal."""
    left_snap = _tree_snapshot(left)
    right_snap = _tree_snapshot(right)
    return left_snap is not None and left_snap == right_snap


def _replace_dir(source: Path, target: Path) -> None:
    """Replace dir."""
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.parent / f"{target.name}.new-{_random_tag()}"
    shutil.copytree(source, staging)
    for item in staging.rglob("*"):
        if item.is_dir():
            os.chmod(item, MODE_PUBLIC_DIR)
        else:
            os.chmod(item, MODE_PUBLIC_FILE)
    os.chmod(staging, MODE_PUBLIC_DIR)
    old = target.parent / f"{target.name}.old-{_random_tag()}"
    if target.exists():
        os.rename(target, old)
    try:
        os.rename(staging, target)
    except OSError:
        if old.exists() and not target.exists():
            os.rename(old, target)
        raise
    if old.exists():
        shutil.rmtree(old, ignore_errors=True)


def _execute_whole_file(
    path: Path,
    spec: dict,
    dry_run: bool,
) -> tuple[str, str]:
    """Execute whole file."""
    if spec.get("remove") is True:
        if not path.is_file():
            return "removed", "target file does not exist, treated as already cleaned"
        if dry_run:
            return "planned", f"will back up and delete (backup name {path.name + BACKUP_SUFFIX})"
        backup = _backup(path)
        path.unlink()
        return "removed", f"backup -> {backup}"
    content = spec.get("content", "")
    try:
        current = path.read_text(encoding="utf-8") if path.is_file() else None
    except OSError as exc:
        raise TargetFailed(f"target file is not readable: {exc}") from exc
    if current == content:
        return "unchanged", ""
    if dry_run:
        return "planned", "will rewrite the whole file"
    backup_detail = ""
    if path.is_file():
        backup_detail = f"backup -> {_backup(path)}"
    _atomic_write_text(path, content, new_mode=MODE_SECRET_FILE)
    return "written", backup_detail


def _execute_key_merge(
    path: Path,
    fmt: str,
    key_path: tuple[str, ...],
    entries: list[dict],
    remove: list[str],
    dry_run: bool,
) -> tuple[str, str]:
    """Execute key merge."""
    config = _read_config_file(path)
    node = config.data
    for key in key_path[:-1]:
        child = node.get(key)
        if child is None:
            child = {}
            node[key] = child
        if not isinstance(child, dict):
            raise TargetFailed(
                f"intermediate key {key!r} under {'.'.join(key_path)} "
                "is not an object, cannot merge"
            )
        node = child
    leaf_key = key_path[-1]
    current = node.get(leaf_key)
    if current is None:
        current = {}
    if not isinstance(current, dict):
        raise TargetFailed(
            f"key {'.'.join(key_path)} already exists and is not an object, cannot merge"
        )
    managed_names = {entry["name"] for entry in entries} | set(remove)
    updated = {name: value for name, value in current.items() if name not in managed_names}
    for entry in entries:
        updated[entry["name"]] = translate_mcp_entry(fmt, entry)
    if updated == current:
        return "unchanged", ""
    if dry_run:
        return "planned", "will merge and write back the managed keys"
    node[leaf_key] = updated
    backup_detail = ""
    if config.existed:
        backup_detail = f"backup -> {_backup(path)}"
    text = json.dumps(config.data, ensure_ascii=False, indent=2) + "\n"
    _atomic_write_text(path, text, new_mode=MODE_SECRET_FILE)
    if config.had_comments:
        note = (
            "the original file had comments, they are lost after rewrite, "
            "the backup can restore them"
        )
        backup_detail = f"{backup_detail}; {note}" if backup_detail else note
    return "written", backup_detail


def _execute_dir_overlay(
    target: Path,
    items: list[dict],
    remove: list[str],
    base_dir: Path,
    dry_run: bool,
) -> tuple[str, str]:
    """Execute dir overlay."""
    managed = {item["name"] for item in items} | set(remove)
    written = 0
    removed = 0
    for item in items:
        name = item["name"]
        source = (base_dir / item["source"]).resolve()
        if not source.exists():
            raise TargetFailed(f"source for {name} does not exist: {item['source']}")
        destination = target / name
        if not source.is_dir():
            raise TargetFailed(f"source for {name} must be a directory: {item['source']}")
        if _tree_equal(source, destination):
            continue
        if not dry_run:
            _replace_dir(source, destination)
        written += 1
    for name in remove:
        victim = target / name
        if not victim.exists():
            continue
        if not dry_run:
            if victim.is_dir():
                shutil.rmtree(victim)
            else:
                victim.unlink()
        removed += 1
    if written:
        action = "written"
    elif removed:
        action = "removed"
    else:
        action = "unchanged"
    foreign = 0
    if target.is_dir():
        foreign = sum(1 for child in target.iterdir() if child.name not in managed)
    detail_bits = []
    if written:
        detail_bits.append(f"wrote {written}")
    if removed:
        detail_bits.append(f"removed {removed}")
    detail_bits.append(f"kept {foreign} unmanaged entries")
    return action, ", ".join(detail_bits)


def _make_expand(home: str | None) -> Callable[[str], Path]:
    """Make expand."""
    if home is None:
        return lambda p: Path(p).expanduser()
    base = Path(home).expanduser()

    def expand(path: str) -> Path:
        text = str(path)
        if text == "~":
            return base
        if text.startswith("~/"):
            return base / text[2:]
        return Path(text)

    return expand


def run_sync(
    manifest: dict,
    base_dir: Path,
    *,
    provider_filter: list[str] | None = None,
    dry_run: bool = False,
    home: str | None = None,
) -> tuple[dict, bool]:
    """Run sync."""
    if provider_filter:
        unknown = [name for name in provider_filter if name not in CONFIG_LAYOUTS]
        if unknown:
            raise SyncError(f"--provider not in the layout table: {', '.join(unknown)}")
    expand = _make_expand(home)

    shared_section = manifest.get("shared", {}).get(KIND_AGENTS_MD)
    shared_path = expand(SHARED_AGENTS_MD_TARGET.path)
    shared_result: dict | None = None
    any_failed = False
    if shared_section:
        try:
            action, detail = _execute_whole_file(shared_path, shared_section, dry_run)
        except TargetFailed as exc:
            action, detail = "failed", exc.detail
        except OSError as exc:
            action, detail = "failed", f"write failed: {exc}"
        shared_ok = action != "failed"
        shared_result = {
            "ok": shared_ok,
            "targets": [
                {
                    "kind": KIND_AGENTS_MD,
                    "path": str(shared_path),
                    "action": action,
                    "detail": detail,
                }
            ],
            "error": None,
        }
        any_failed = not shared_ok

    manifest_providers = manifest.get("providers", {})
    if provider_filter:
        names = [name for name in manifest_providers if name in provider_filter]
        names += [name for name in provider_filter if name not in names]
    else:
        names = sorted(manifest_providers)

    groups: dict[tuple[str, str], dict] = {}
    for name in names:
        layout = CONFIG_LAYOUTS.get(name)
        if layout is None:
            continue
        spec = manifest_providers.get(name, {})
        for kind in ALL_KINDS:
            target = getattr(layout, kind)
            if target is None:
                continue
            section = spec.get(kind)
            if kind == KIND_MCP:
                if not section:
                    continue
            elif not section:
                continue
            key = (kind, str(expand(target.path).resolve()))
            group = groups.setdefault(key, {"providers": [], "path": expand(target.path)})
            group[kind] = section
            if name not in group["providers"]:
                group["providers"].append(name)
            if kind == KIND_MCP:
                group["fmt"] = target.format
                group["key_path"] = target.key_path

    outcomes: dict[tuple[str, str], tuple[str, str]] = {}
    for key, group in groups.items():
        kind, _ = key
        path: Path = group["path"]
        section = group[kind]
        try:
            if kind == KIND_AGENTS_MD:
                outcomes[key] = _execute_whole_file(path, section, dry_run)
            elif kind == KIND_MCP:
                outcomes[key] = _execute_key_merge(
                    path,
                    group["fmt"],
                    group["key_path"],
                    section.get("entries", []),
                    section.get("remove", []),
                    dry_run,
                )
            else:
                outcomes[key] = _execute_dir_overlay(
                    path,
                    section.get("items", []),
                    section.get("remove", []),
                    base_dir,
                    dry_run,
                )
        except TargetFailed as exc:
            outcomes[key] = ("failed", exc.detail)
        except OSError as exc:
            outcomes[key] = ("failed", f"write failed: {exc}")

    providers_result: list[dict] = []
    for name in names:
        layout = CONFIG_LAYOUTS.get(name)
        if layout is None:
            providers_result.append(
                {
                    "provider": name,
                    "ok": False,
                    "targets": [],
                    "error": "provider is not in the baton layout table, cannot sync",
                }
            )
            any_failed = True
            continue
        targets: list[dict] = []
        provider_ok = True
        for kind in ALL_KINDS:
            declared = getattr(layout, kind)
            if declared is None:
                targets.append(
                    {
                        "kind": kind,
                        "path": "",
                        "action": "skipped",
                        "detail": "this provider does not support this dimension",
                    }
                )
                continue
            key = (kind, str(expand(declared.path).resolve()))
            if key not in outcomes:
                targets.append(
                    {
                        "kind": kind,
                        "path": str(expand(declared.path)),
                        "action": "skipped",
                        "detail": "manifest has no content of this kind this round",
                    }
                )
                continue
            action, detail = outcomes[key]
            targets.append(
                {
                    "kind": kind,
                    "path": str(expand(declared.path)),
                    "action": action,
                    "detail": detail,
                }
            )
            if action == "failed":
                provider_ok = False
        providers_result.append(
            {"provider": name, "ok": provider_ok, "targets": targets, "error": None}
        )
        if not provider_ok:
            any_failed = True

    result = {
        "baton_version": __version__,
        "generated_at": now_local_ts(),
        "dry_run": dry_run,
        "shared": shared_result,
        "providers": providers_result,
    }
    return result, any_failed


def render_sync_human(result: dict) -> str:
    """Render sync human."""
    lines: list[str] = []
    if result["dry_run"]:
        lines.append("(dry-run preview, nothing written)")
    shared = result.get("shared")
    if isinstance(shared, dict):
        lines.append("== shared ==")
        for target in shared["targets"]:
            suffix = f" ({target['detail']})" if target["detail"] else ""
            lines.append(f"  {target['kind']:<10} {target['action']:<10} {target['path']}{suffix}")
    for provider in result["providers"]:
        head = f"== provider: {provider['provider']}"
        if not provider["ok"]:
            lines.append(f"{head} == (failed) {provider['error']}")
            continue
        lines.append(f"{head} ==")
        for target in provider["targets"]:
            suffix = f" ({target['detail']})" if target["detail"] else ""
            lines.append(f"  {target['kind']:<10} {target['action']:<10} {target['path']}{suffix}")
    return "\n".join(lines)
