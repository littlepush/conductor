"""Provider metadata collection and caching (design doc D10 / §6.6 / §7.1; Issue #184).

- Collection: spawn `<baton_exec> metadata <provider> --json`, parse the JSON
  envelope on stdout (baton_version / generated_at / providers[]);
- Workdir is NOT part of collection (GitLab Issue #47): the provider / agent /
  model catalogs come from the account and the global config, not from a
  workdir — the spawn never passes --workdir (baton runs in its own neutral
  directory), so one collection result is shared globally;
- Single-provider collection is the only spawn shape (Issue #184): every
  collection lands the per-provider row immediately (ok=false entries included
  — an unavailable provider fails its startup check in milliseconds and the
  entry keeps the dropdown greyed), upserts the baton version row, and
  broadcasts the server-scoped `metadata_updated` frame. The old full-volume
  spawn (one subprocess iterating all providers serially, ~20s measured) is
  retired — the full-volume endpoint assembles from the cache instead;
- Fallback priority (§6.6): a valid envelope -> pass through (a non-zero exit
  code is only logged, covering the baton contract of "the single-provider
  form exits 2 with --json while printing the full envelope"); no envelope and
  a non-zero exit code -> metadata_failed; a timeout hard kill (15s) ->
  metadata_timeout; baton unavailable -> metadata_unavailable;
- Cache: the metadata_snapshots table, soft TTL 3600s (aligned with the
  refresher patrol, Issue #184). The full-volume read is stale-while-
  revalidate: rows are returned even when past the TTL (the refresher keeps
  them fresh in the background), the freshness only shows in the assembled
  status (hit / stale / empty);
- Concurrent merging: concurrent collections with the same cache_key only
  spawn once (in-flight Future merging).

Usage examples:
    service = MetadataService(store=store, baton_exec="baton")
    result = await service.collect(provider="opencode")
    result.cache_status   # "hit" | "miss"
    result.envelope       # the provider entry as-is dict
    assembled = await service.assemble()
    assembled.status      # "hit" | "stale" | "empty"
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from podium.baton_limiter import BatonProcessLimiter
from podium.bus import Bus
from podium.ids import now_ts
from podium.store import VERSION_CACHE_KEY, Store

logger = logging.getLogger("podium.metadata")


TTL_SECONDS = 3600
SINGLE_TIMEOUT_SECONDS = 15.0

NAMES_TIMEOUT_SECONDS = 10.0


COLLECT_CONCURRENCY = 3


class MetadataCollectError(Exception):
    """Collection failure (the API layer turns it into 502; code ∈ metadata_failed / metadata_timeout /
    metadata_unavailable, §8.1 error code enum)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class MetadataEntryNotFoundError(MetadataCollectError):
    """A valid envelope carries no entry for the provider — the single-provider endpoint answers 404."""

    def __init__(self, provider: str) -> None:
        super().__init__(
            "not_found", f"metadata envelope has no entry for this provider: {provider}"
        )


@dataclass
class CollectResult:
    """The result of one collection / hit."""

    cache_status: str  # "hit" | "miss"
    envelope: dict  # the provider entry as-is (passed through to the client)


@dataclass
class AssembledResult:
    """The assembled full-volume read (Issue #184): built from the per-provider rows, never spawns."""

    status: str
    envelope: dict


def cache_key(provider: str) -> str:
    """The normalized cache_key: the provider name.

    workdir is not part of the key (GitLab Issue #47): collection is
    workdir-independent, one global result is shared by everyone.
    """
    return provider


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def parse_envelope(stdout: bytes) -> dict | None:
    """stdout -> a valid envelope (a dict with providers as a list); otherwise None."""
    try:
        envelope = json.loads(stdout.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(envelope, dict) or not isinstance(envelope.get("providers"), list):
        return None
    return envelope


def parse_provider_names(stdout: bytes) -> list[str] | None:
    """baton `providers list --json` stdout -> the sorted provider names; None on an invalid envelope.

    Used by collect_full / request_all to discover the catalog without depending
    on the monitor having run (millisecond local probe, no agent spawn).
    """
    try:
        envelope = json.loads(stdout.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    providers = envelope.get("providers") if isinstance(envelope, dict) else None
    if not isinstance(providers, list):
        return None
    names = {
        row.get("name")
        for row in providers
        if isinstance(row, dict) and isinstance(row.get("name"), str)
    }
    return sorted(names) or None


class MetadataService:
    """The single-provider collection primitive + the assembled full-volume read.

    Collection lands the per-provider row (and the baton version row) and
    broadcasts `metadata_updated` on success; concurrent collections with the
    same cache_key spawn once. The full-volume endpoint reads the assembled
    envelope (stale-while-revalidate); the only blocking full-volume consumer
    left is provisioning's collect_full (parallel single-provider collection).
    """

    def __init__(
        self,
        store: Store,
        baton_exec: str,
        *,
        bus: Bus | None = None,
        ttl: int = TTL_SECONDS,
        single_timeout: float = SINGLE_TIMEOUT_SECONDS,
        concurrency: int = COLLECT_CONCURRENCY,
        baton_limiter: BatonProcessLimiter | None = None,
    ) -> None:
        self._store = store
        self._baton_exec = baton_exec
        self._bus = bus
        self.ttl = ttl
        self.single_timeout = single_timeout
        self.concurrency = concurrency
        self._baton_limiter = baton_limiter or BatonProcessLimiter()
        self._inflight: dict[str, asyncio.Future] = {}

    # ---- single-provider collection (the only spawn shape, Issue #184) ----

    async def collect(self, provider: str, *, refresh: bool = False) -> CollectResult:
        """Collect one provider (or hit the cache). Failures raise MetadataCollectError (the API layer turns it into 502)."""
        key = cache_key(provider)
        if not refresh:
            payload = await self._store.get_fresh_metadata_snapshot(key, ttl=self.ttl, now=now_ts())
            if payload is not None:
                return CollectResult(cache_status="hit", envelope=payload)
        # Concurrent merging: an in-flight collection with the same cache_key is awaited directly (only one spawn, D10)
        inflight = self._inflight.get(key)
        if inflight is not None:
            entry = await inflight
            return CollectResult(cache_status="miss", envelope=entry)
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._inflight[key] = future
        try:
            envelope = await self._spawn_collect(provider)
            entry = await self._land(provider, envelope)
            future.set_result(entry)
            return CollectResult(cache_status="miss", envelope=entry)
        except MetadataCollectError as exc:
            future.set_exception(exc)

            future.exception()
            raise
        finally:
            self._inflight.pop(key, None)

    async def collect_isolated(self, provider: str, *, env: Mapping[str, str]) -> CollectResult:
        """Collect provider metadata with one managed session environment.

        Isolated results are not cached because their model and agent catalog
        belongs to one endpoint snapshot and must not be shared with another
        session.
        """

        envelope = await self._spawn_collect(provider, env=env)
        entries = [
            entry
            for entry in envelope.get("providers", [])
            if isinstance(entry, dict) and entry.get("provider") == provider
        ]
        if not entries:
            raise MetadataEntryNotFoundError(provider)
        return CollectResult(cache_status="miss", envelope=entries[0])

    async def collect_full(self) -> CollectResult:
        """Collect every catalog provider in parallel and return the assembled envelope.

        The blocking full-volume shape for provisioning (extension sync needs the
        complete layout): replaces the retired serial full-volume spawn (one
        subprocess iterating providers took ~20s measured; parallel single-
        provider collection is bounded by the slowest provider). The provider
        list comes from `baton providers list --json` (a failed probe raises
        MetadataCollectError — same "cannot determine the layout" semantics as
        before); each provider that fails collection still lands an ok=false
        entry (the old full-volume shape kept them too).
        """
        names = await self.list_provider_names()
        semaphore = asyncio.Semaphore(self.concurrency)

        async def _one(name: str) -> dict:
            async with semaphore:
                try:
                    envelope = await self._spawn_collect(name)
                    return await self._land(name, envelope)
                except MetadataCollectError as exc:
                    failure = {
                        "provider": name,
                        "ok": False,
                        "error": {"code": exc.code, "message": exc.message},
                    }
                    await self._store.upsert_metadata_snapshots(
                        [
                            {
                                "cache_key": cache_key(name),
                                "provider": name,
                                "workdir": None,
                                "payload": failure,
                                "collected_at": now_ts(),
                            }
                        ]
                    )
                    return failure

        entries = await asyncio.gather(*[_one(name) for name in names])
        return CollectResult(cache_status="miss", envelope=self._assemble_entries(list(entries)))

    async def list_provider_names(self) -> list[str]:
        """The catalog provider names via `baton providers list --json` (millisecond local probe).

        Raises MetadataCollectError when the probe cannot run or answers no
        valid envelope — callers treat that as "cannot determine the layout".
        """
        try:
            proc = await self._baton_limiter.spawn(
                "metadata",
                self._baton_exec,
                "providers",
                "list",
                "--json",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            raise MetadataCollectError(
                "metadata_unavailable",
                f"baton unavailable (cannot start the providers list subprocess): {exc}",
            ) from exc
        output_complete = False
        try:
            stdout, _stderr = await asyncio.wait_for(proc.communicate(), NAMES_TIMEOUT_SECONDS)
            output_complete = True
        except TimeoutError:
            proc.kill()
            await proc.communicate()
            output_complete = True
            raise MetadataCollectError(
                "metadata_timeout", "providers list probe timed out; the subprocess was killed"
            ) from None
        finally:
            await self._baton_limiter.complete(proc, output_complete=output_complete)
        names = parse_provider_names(stdout)
        if names is None:
            raise MetadataCollectError(
                "metadata_failed", "providers list output is not a valid envelope"
            )
        return names

    # ---- assembled full-volume read (stale-while-revalidate, Issue #184) ----

    async def assemble(self) -> AssembledResult:
        """Build the full-volume envelope from the per-provider rows; never spawns.

        Empty table -> status "empty" with an empty providers list (the client
        renders the collecting placeholder and fills in via frames). Stale rows
        are returned as-is — the refresher refreshes them in the background.
        """
        rows = await self._store.latest_metadata_entries()
        if not rows:
            return AssembledResult(status="empty", envelope={"providers": []})
        now_dt = _parse_iso(now_ts())
        all_fresh = all(
            (now_dt - _parse_iso(collected_at)).total_seconds() <= self.ttl
            for _name, _payload, collected_at in rows
        )
        version = await self._store.get_metadata_baton_version()
        envelope = self._assemble_entries([payload for _name, payload, _collected_at in rows])
        if version is not None:
            envelope["baton_version"] = version
        return AssembledResult(status="hit" if all_fresh else "stale", envelope=envelope)

    @staticmethod
    def _assemble_entries(entries: list[dict]) -> dict:
        """Entries -> an envelope-shaped dict (sorted by provider, generated_at = now)."""
        return {
            "generated_at": now_ts(),
            "providers": sorted(entries, key=lambda entry: str(entry.get("provider", ""))),
        }

    # ---- collection subprocess ----

    def build_argv(self, provider: str) -> list[str]:
        """Assemble the collection argv: `metadata <provider> --json` (§2.2 contract).

        No --workdir (GitLab Issue #47): the catalogs do not depend on a
        workdir, baton runs in its own neutral directory.
        """
        return [self._baton_exec, "metadata", provider, "--json"]

    async def _spawn_collect(self, provider: str, *, env: Mapping[str, str] | None = None) -> dict:
        try:
            proc = await self._baton_limiter.spawn(
                "metadata",
                *self.build_argv(provider),
                env=dict(env) if env is not None else None,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            raise MetadataCollectError(
                "metadata_unavailable",
                f"baton unavailable (cannot start the collection subprocess): {exc}",
            ) from exc
        timeout = self.single_timeout
        output_complete = False
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout)
            output_complete = True
        except TimeoutError:
            proc.kill()  # hard kill
            await proc.communicate()
            output_complete = True
            raise MetadataCollectError(
                "metadata_timeout",
                f"metadata collection timed out ({timeout:.0f} s); the subprocess was killed",
            ) from None
        finally:
            await self._baton_limiter.complete(proc, output_complete=output_complete)
        envelope = parse_envelope(stdout)
        if envelope is None:
            stderr_tail = stderr.decode("utf-8", errors="replace").strip()[-2000:]
            raise MetadataCollectError(
                "metadata_failed",
                f"metadata output is not a valid envelope (exit={proc.returncode})"
                + (f": {stderr_tail}" if stderr_tail else ""),
            )
        if proc.returncode != 0:
            # A valid envelope -> pass through per the envelope, the exit code only logged (§6.6 covers the baton single-form exit 2 contract)
            logger.warning(
                "metadata collection exited with code %s (valid envelope, passing through per the envelope): %s",
                proc.returncode,
                stderr.decode("utf-8", errors="replace").strip()[:500],
            )
        return envelope

    async def _land(self, provider: str, envelope: dict) -> dict:
        """Land one collected envelope: the entry row + the baton version row + the frame.

        Raises metadata_failed when the envelope carries no entry for the
        provider (the caller keeps the previous row untouched on failure).
        """
        entries = [
            entry
            for entry in envelope.get("providers", [])
            if isinstance(entry, dict) and entry.get("provider") == provider
        ]
        if not entries:
            raise MetadataEntryNotFoundError(provider)
        entry = entries[0]
        collected_at = now_ts()
        rows = [
            {
                "cache_key": cache_key(provider),
                "provider": provider,
                "workdir": None,
                "payload": entry,
                "collected_at": collected_at,
            }
        ]
        baton_version = envelope.get("baton_version")
        if isinstance(baton_version, str):
            rows.append(
                {
                    "cache_key": VERSION_CACHE_KEY,
                    "provider": "",
                    "workdir": None,
                    "payload": {"baton_version": baton_version},
                    "collected_at": collected_at,
                }
            )
        await self._store.upsert_metadata_snapshots(rows)
        if self._bus is not None:
            self._bus.publish_server(
                frame={
                    "frame": "metadata_updated",
                    "provider": provider,
                    "ok": bool(entry.get("ok")),
                    "collected_at": collected_at,
                }
            )
        return entry
