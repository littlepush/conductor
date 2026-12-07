"""Provisioning module."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import shutil
from pathlib import Path

from podium.baton_limiter import BatonProcessLimiter
from podium.extensions import ExtensionStore
from podium.ids import new_sync_run_id, now_ts
from podium.metadata_service import MetadataCollectError, MetadataService
from podium.store import Store

logger = logging.getLogger("podium.provisioning")

SYNC_TIMEOUT_SECONDS = 60.0


KIND_AGENTS_MD = "agents_md"
KIND_MCP = "mcp"
KIND_SKILLS = "skills"

_SHARED_AGENTS_MD_PROVIDER = "global"
_SHARED_AGENTS_MD_LEDGER_NAME = "shared-file"
_PROVIDER_AGENTS_MD_LEDGER_NAME = "provider-section"


_LEDGER_ACTIONS = ("written", "unchanged", "removed")


def compute_manifest(
    *,
    layouts: dict[str, dict],
    mcp_servers: list[dict],
    agents_sections: list[dict],
    skills: list[dict],
    ledger: list[dict],
) -> tuple[dict, list[str]]:
    """Compute manifest."""
    warnings: list[str] = []
    shared_manifest: dict[str, dict] = {}
    providers_manifest: dict[str, dict] = {}

    def support(dim: str) -> list[str]:
        return sorted(
            name for name, layout in layouts.items() if (layout or {}).get(dim) is not None
        )

    mcp_support = support("mcp")
    agents_md_support = support("agents_md")
    skills_support = support("skills")

    known_ledger: dict[tuple[str, str], set[str]] = {}
    for row in ledger:
        known_ledger.setdefault((row["provider"], row["kind"]), set()).add(row["name"])

    # ---- AGENTS.md: shared content and provider sections are separate targets ----
    sections = {row["provider"]: row["content"] for row in agents_sections}
    global_text = sections.get("global", "")
    shared_managed = _SHARED_AGENTS_MD_LEDGER_NAME in known_ledger.get(
        (_SHARED_AGENTS_MD_PROVIDER, KIND_AGENTS_MD), set()
    )
    if global_text:
        shared_manifest[KIND_AGENTS_MD] = {"content": global_text}
    elif shared_managed:
        shared_manifest[KIND_AGENTS_MD] = {"remove": True}

    for provider in agents_md_support:
        provider_text = sections.get(provider, "")
        provider_managed = _PROVIDER_AGENTS_MD_LEDGER_NAME in known_ledger.get(
            (provider, KIND_AGENTS_MD), set()
        )
        if provider_text:
            providers_manifest.setdefault(provider, {})[KIND_AGENTS_MD] = {"content": provider_text}
        elif provider_managed:
            providers_manifest.setdefault(provider, {})[KIND_AGENTS_MD] = {"remove": True}

    enabled_servers = [row for row in mcp_servers if row["enabled"]]
    disabled_names = {row["name"] for row in mcp_servers if not row["enabled"]}
    per_provider_entries: dict[str, list[dict]] = {name: [] for name in mcp_support}
    for server in enabled_servers:
        base = server["base"]
        overrides = server["overrides"]
        for provider_name in overrides:
            if provider_name not in layouts:
                warnings.append(
                    f"entry {server['name']}: unknown override provider name ignored: {provider_name}"
                )
        if base is not None:
            scope = mcp_support
        else:
            scope = [name for name in overrides if name in mcp_support]
        if not scope:
            warnings.append(
                f"entry {server['name']} has an empty effective scope, no targets produced this run"
            )
            continue
        for provider in scope:
            value = overrides.get(provider) or base
            per_provider_entries[provider].append({"name": server["name"], **value})
    for provider in mcp_support:
        entries = per_provider_entries[provider]
        entry_names = {entry["name"] for entry in entries}
        remove = sorted(
            known_ledger.get((provider, KIND_MCP), set()) - entry_names - disabled_names
        )
        if entries or remove:
            providers_manifest.setdefault(provider, {})[KIND_MCP] = {
                "entries": entries,
                "remove": remove,
            }

    skill_items = [{"name": row["name"], "source": f"skills/{row['name']}/"} for row in skills]
    skill_names = {item["name"] for item in skill_items}
    for provider in skills_support:
        remove = sorted(known_ledger.get((provider, KIND_SKILLS), set()) - skill_names)
        if skill_items or remove:
            providers_manifest.setdefault(provider, {})[KIND_SKILLS] = {
                "items": skill_items,
                "remove": remove,
            }

    return {
        "manifest_version": 2,
        "generated_at": now_ts(),
        "shared": shared_manifest,
        "providers": providers_manifest,
    }, warnings


def _layouts_from_envelope(envelope: dict) -> dict[str, dict]:
    """Layouts from envelope."""
    layouts: dict[str, dict] = {}
    for entry in envelope.get("providers", []):
        if isinstance(entry, dict) and isinstance(entry.get("provider"), str):
            layout = entry.get("config_layout")
            layouts[entry["provider"]] = layout if isinstance(layout, dict) else {}
    return layouts


def _copy_tree(source: Path, target: Path) -> None:
    """Copy tree."""
    shutil.copytree(source, target)
    for item in target.rglob("*"):
        if item.is_dir():
            item.chmod(0o755)
        else:
            item.chmod(0o644)
    target.chmod(0o755)


class ProvisioningService:
    """Provisioning Service."""

    def __init__(
        self,
        store: Store,
        metadata_service: MetadataService,
        extensions: ExtensionStore,
        baton_exec: str,
        *,
        spawn_env: dict[str, str] | None = None,
        timeout: float = SYNC_TIMEOUT_SECONDS,
        baton_limiter: BatonProcessLimiter | None = None,
    ) -> None:
        self._store = store
        self._metadata = metadata_service
        self._extensions = extensions
        self._baton_exec = baton_exec
        self._spawn_env = dict(spawn_env or {})
        self._timeout = timeout
        self._baton_limiter = baton_limiter or BatonProcessLimiter()
        self._task: asyncio.Task | None = None
        self._rerun = False
        self._current_run_id: str | None = None
        self.last_error: str | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def current_run_id(self) -> str | None:
        return self._current_run_id

    def schedule(self, trigger: str, providers: list[str] | None = None) -> tuple[str | None, str]:
        """Schedule."""
        if self.running:
            self._rerun = True
            return (self._current_run_id, "queued")

        run_id = new_sync_run_id()
        self._current_run_id = run_id
        self._task = asyncio.create_task(self._run_round(run_id, trigger, providers))
        return (run_id, "running")

    async def run_now(self, trigger: str, providers: list[str] | None = None) -> None:
        """Run now."""
        run_id = new_sync_run_id()
        self._current_run_id = run_id
        await self._run_once(run_id, trigger, providers)

    async def wait_idle(self) -> None:
        """Wait idle."""
        task = self._task
        if task is not None:
            with contextlib.suppress(Exception):
                await task

    async def _run_round(self, run_id: str, trigger: str, providers: list[str] | None) -> None:
        """Run round."""
        while True:
            rerun = False
            try:
                await self._run_once(run_id, trigger, providers)
            except Exception as exc:
                self.last_error = str(exc)
                logger.exception(
                    "sync run terminated by an exception (run_id=%s)", self._current_run_id
                )
            rerun = self._rerun
            self._rerun = False
            if not rerun:
                break
            run_id = new_sync_run_id()
            self._current_run_id = run_id
            trigger = "auto"
            providers = None

    async def _run_once(self, run_id: str, trigger: str, providers: list[str] | None) -> None:
        started_at = now_ts()
        await self._store.insert_sync_run(run_id=run_id, trigger=trigger, started_at=started_at)

        async def _fail(code: str, message: str) -> None:
            self.last_error = message
            logger.warning("sync failed (run_id=%s): %s: %s", run_id, code, message)
            await self._store.finish_sync_run(
                run_id, status="failed", finished_at=now_ts(), result_json=None
            )
            self._extensions.drop_staging_dir(run_id)

        try:
            collected = await self._metadata.collect_full()
        except MetadataCollectError as exc:
            await _fail(
                exc.code,
                f"cannot determine the distribution layout (metadata collection failed): {exc.message}",
            )
            return
        layouts = _layouts_from_envelope(collected.envelope)

        mcp_servers = []
        for row in await self._store.list_mcp_servers():
            mcp_servers.append(
                {
                    "name": row["name"],
                    "base": json.loads(row["base_json"]) if row["base_json"] else None,
                    "overrides": json.loads(row["overrides_json"] or "{}"),
                    "enabled": row["enabled"],
                }
            )
        manifest, warnings = compute_manifest(
            layouts=layouts,
            mcp_servers=mcp_servers,
            agents_sections=await self._store.list_agents_md_sections(),
            skills=await self._store.list_skills(),
            ledger=await self._store.list_provision_ledger(),
        )
        for warning in warnings:
            logger.info("manifest computation warning (run_id=%s): %s", run_id, warning)

        staging = self._extensions.new_staging_dir(run_id)
        manifest_path = staging / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        with contextlib.suppress(OSError):
            manifest_path.chmod(0o600)
        for row in await self._store.list_skills():
            source = self._extensions.skill_dir(row["id"])
            if source.is_dir():
                target = staging / "skills" / row["name"]
                target.parent.mkdir(parents=True, exist_ok=True)
                _copy_tree(source, target)

        try:
            envelope, exit_code, ok = await self._spawn_sync(manifest_path, providers)
        except TimeoutError:
            await _fail(
                "sync_timeout",
                f"baton sync timed out ({self._timeout:.0f} seconds), child process killed",
            )
            return
        except OSError as exc:
            await _fail(
                "sync_unavailable",
                f"baton unavailable (cannot start the sync child process): {exc}",
            )
            return
        if not ok:
            await _fail("sync_failed", f"baton sync failed (exit={exit_code})")
            return

        status = await self._apply_result(manifest, envelope, started_at)
        await self._store.finish_sync_run(
            run_id,
            status=status,
            finished_at=now_ts(),
            result_json=json.dumps(envelope, ensure_ascii=False),
        )
        self._extensions.drop_staging_dir(run_id)
        logger.info("sync run finished (run_id=%s, status=%s)", run_id, status)

    async def _spawn_sync(
        self, manifest_path: Path, providers: list[str] | None
    ) -> tuple[dict, int | None, bool]:
        """Spawn sync."""
        argv = [self._baton_exec, "sync", "--manifest", str(manifest_path), "--json"]
        if providers:
            for name in providers:
                argv.extend(["--provider", name])
        env = {**self._spawn_env} if self._spawn_env else None
        proc = await self._baton_limiter.spawn(
            "configuration-sync",
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        output_complete = False
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), self._timeout)
            output_complete = True
        except TimeoutError:
            proc.kill()
            await proc.communicate()
            output_complete = True
            raise
        finally:
            await self._baton_limiter.complete(proc, output_complete=output_complete)
        envelope = None
        try:
            parsed = json.loads(stdout.decode("utf-8", errors="replace"))
            if (
                isinstance(parsed, dict)
                and isinstance(parsed.get("providers"), list)
                and (isinstance(parsed.get("shared"), dict) or parsed.get("shared") is None)
                and "shared" in parsed
            ):
                envelope = parsed
        except json.JSONDecodeError:
            envelope = None
        if envelope is None:
            tail = stderr.decode("utf-8", errors="replace").strip()[-2000:]
            logger.warning(
                "baton sync output has no valid result (exit=%s): %s", proc.returncode, tail
            )
            return {}, proc.returncode, False
        return envelope, proc.returncode, True

    def _applied_names(self, manifest: dict, provider: str, kind: str) -> list[str]:
        """Applied names."""
        spec = manifest.get("providers", {}).get(provider)
        if not isinstance(spec, dict) or kind not in spec:
            return []
        section = spec[kind]
        if kind == KIND_AGENTS_MD:
            return [_PROVIDER_AGENTS_MD_LEDGER_NAME] if "content" in section else []
        if kind == KIND_MCP:
            return [entry.get("name", "") for entry in section.get("entries", [])]
        return [item.get("name", "") for item in section.get("items", [])]

    async def _apply_result(self, manifest: dict, envelope: dict, started_at: str) -> str:
        """Apply result."""
        providers = envelope.get("providers", [])
        shared = envelope.get("shared")
        if not providers and not isinstance(shared, dict):
            return "success"
        all_ok = True
        any_ok = False
        if isinstance(shared, dict):
            shared_ok = bool(shared.get("ok"))
            all_ok = all_ok and shared_ok
            any_ok = any_ok or shared_ok
            for target in shared.get("targets", []):
                if (
                    target.get("kind") != KIND_AGENTS_MD
                    or target.get("action") not in _LEDGER_ACTIONS
                ):
                    continue
                section = manifest.get("shared", {}).get(KIND_AGENTS_MD, {})
                names = [_SHARED_AGENTS_MD_LEDGER_NAME] if "content" in section else []
                await self._store.ledger_align(
                    _SHARED_AGENTS_MD_PROVIDER,
                    KIND_AGENTS_MD,
                    names,
                    started_at,
                )
        for entry in providers:
            provider = entry.get("provider")
            ok = bool(entry.get("ok"))
            all_ok = all_ok and ok
            any_ok = any_ok or ok
            for target in entry.get("targets", []):
                kind = target.get("kind")
                action = target.get("action")
                if kind is None or action not in _LEDGER_ACTIONS:
                    continue
                names = self._applied_names(manifest, provider, kind)
                await self._store.ledger_align(provider, kind, names, started_at)
        if all_ok:
            return "success"
        return "partial" if any_ok else "failed"
