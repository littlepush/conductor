"""Provider monitor module."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Callable

from podium.baton_limiter import BatonProcessLimiter
from podium.bus import Bus

logger = logging.getLogger("podium.provider_monitor")

PROVIDER_MONITOR_INTERVAL_SECONDS = 30.0

PROBE_TIMEOUT_SECONDS = 10.0


def parse_providers_snapshot(stdout: bytes) -> dict[str, bool] | None:
    """Parse providers snapshot."""
    try:
        envelope = json.loads(stdout.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    providers = envelope.get("providers") if isinstance(envelope, dict) else None
    if not isinstance(providers, list):
        return None
    snapshot: dict[str, bool] = {}
    for row in providers:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            continue
        snapshot[row["name"]] = bool(row.get("available"))
    return snapshot or None


class ProviderMonitor:
    """Provider Monitor."""

    def __init__(
        self,
        *,
        bus: Bus,
        baton_exec: str,
        interval: float = PROVIDER_MONITOR_INTERVAL_SECONDS,
        on_snapshot: Callable[[dict[str, bool]], None] | None = None,
        baton_limiter: BatonProcessLimiter | None = None,
    ) -> None:
        self._bus = bus
        self._baton_exec = baton_exec
        self._interval = interval
        self._on_snapshot = on_snapshot
        self._baton_limiter = baton_limiter or BatonProcessLimiter()
        self._task: asyncio.Task | None = None

        self._previous: dict[str, bool] | None = None

    def start(self) -> None:
        """Start."""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """Stop."""
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:

        while True:
            try:
                await self.probe_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning(
                    "provider probe round raised an exception, skipping this round", exc_info=True
                )
            await asyncio.sleep(self._interval)

    async def probe_once(self) -> bool:
        """Probe once."""
        snapshot = await self._probe()
        if snapshot is None:
            logger.warning(
                "provider probe returned no valid output (baton unavailable or bad output), skipping this round"
            )
            return False
        previous = self._previous
        self._previous = snapshot

        if self._on_snapshot is not None:
            self._on_snapshot(snapshot)
        if previous is None:
            return False
        if snapshot == previous:
            return False

        changed = {
            name: available
            for name, available in snapshot.items()
            if previous.get(name) != available
        }
        self._bus.publish_server(
            frame={
                "frame": "providers_changed",
                "providers": [
                    {"name": name, "available": available}
                    for name, available in sorted(changed.items())
                ],
            }
        )
        logger.info(
            "provider availability changed: %s (providers_changed broadcast sent; the scheduler follows up with single-provider metadata re-collection)",
            ", ".join(
                f"{name}={'available' if available else 'unavailable'}"
                for name, available in sorted(changed.items())
            ),
        )
        return True

    async def _probe(self) -> dict[str, bool] | None:
        """Probe."""
        try:
            proc = await self._baton_limiter.spawn(
                "provider-monitor",
                self._baton_exec,
                "providers",
                "list",
                "--json",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            logger.warning("provider probe cannot start the baton subprocess: %s", exc)
            return None
        output_complete = False
        try:
            stdout, _stderr = await asyncio.wait_for(proc.communicate(), PROBE_TIMEOUT_SECONDS)
            output_complete = True
        except TimeoutError:
            proc.kill()
            await proc.communicate()
            output_complete = True
            logger.warning(
                "provider probe timed out (%.0f s); the subprocess was killed",
                PROBE_TIMEOUT_SECONDS,
            )
            return None
        finally:
            await self._baton_limiter.complete(proc, output_complete=output_complete)
        return parse_providers_snapshot(stdout)
