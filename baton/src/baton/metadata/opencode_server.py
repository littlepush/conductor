"""Opencode server module."""

from __future__ import annotations

import asyncio
import collections
import contextlib
import json
import os
import secrets
import time
from collections.abc import Sequence

import httpx

from baton.catalog import ProviderEntry
from baton.metadata.collector import MetadataCollectError
from baton.metadata.model import (
    AGENT_KIND_PRIMARY,
    AGENT_KIND_SUBAGENT,
    AgentEntry,
    ChannelResult,
    ModelEntry,
    SkillEntry,
    normalize_text,
    parse_named_commands,
)
from baton.turn import _preexec_set_pdeathsig

CHANNEL_OPENCODE_SERVER = "opencode-server"


PASSWORD_ENV = "OPENCODE_PASSWORD"

SERVER_USERNAME = "opencode"


DEFAULT_READY_TIMEOUT_SECONDS = 10.0
DEFAULT_REQUEST_TIMEOUT_SECONDS = 10.0
DEFAULT_MODEL_POLL_SECONDS = 5.0
DEFAULT_POLL_INTERVAL_SECONDS = 0.5
_TERMINATE_GRACE_SECONDS = 3.0

_STDERR_MAX_LINES = 200


def new_password() -> str:
    """New password."""
    return secrets.token_urlsafe(24)


class OpencodeServerCollector:
    """Opencode Server Collector."""

    channel = CHANNEL_OPENCODE_SERVER

    def __init__(
        self,
        entry: ProviderEntry,
        *,
        serve_args: Sequence[str] | None = None,
        ready_timeout_seconds: float = DEFAULT_READY_TIMEOUT_SECONDS,
        request_timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
        model_poll_seconds: float = DEFAULT_MODEL_POLL_SECONDS,
        poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
    ) -> None:
        self._entry = entry

        self._serve_args = (
            list(serve_args) if serve_args is not None else ["serve", "--stdio", "--port", "0"]
        )
        self._ready_timeout_seconds = ready_timeout_seconds
        self._request_timeout_seconds = request_timeout_seconds
        self._model_poll_seconds = model_poll_seconds
        self._poll_interval_seconds = poll_interval_seconds
        self._process: asyncio.subprocess.Process | None = None
        self._stderr_task: asyncio.Task | None = None
        self.stderr_tail: collections.deque[str] = collections.deque(maxlen=_STDERR_MAX_LINES)

    @property
    def process(self) -> asyncio.subprocess.Process | None:
        """Process."""
        return self._process

    async def collect(self, cwd: str) -> ChannelResult:
        """Collect."""
        password = new_password()
        process = await self._spawn(cwd, password)
        self._process = process
        try:
            base_url = await self._read_ready_url(process)
            self._start_stderr_drain(process)
            models_raw, agents_raw, skills_raw, commands_raw = await self._fetch_all(
                base_url, password
            )
        except BaseException:
            await self._shutdown(process)
            raise
        await self._shutdown(process)

        warnings: list[str] = []
        if isinstance(models_raw, list) and not models_raw:
            warnings.append(
                f"/api/model was still empty after polling for "
                f"{self._model_poll_seconds}s, the model list may be incomplete"
            )
        return ChannelResult(
            channel=self.channel,
            models=_parse_models(models_raw),
            agents=_parse_agents(agents_raw),
            skills=_parse_skills(skills_raw),
            commands=parse_named_commands(commands_raw),
            warnings=warnings,
        )

    async def _spawn(self, cwd: str, password: str) -> asyncio.subprocess.Process:
        argv = [self._entry.command, *self._serve_args]
        env = {**os.environ, PASSWORD_ENV: password}
        try:
            return await asyncio.create_subprocess_exec(
                *argv,
                cwd=cwd,
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                preexec_fn=_preexec_set_pdeathsig,
            )
        except OSError as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"failed to spawn serve: {exc}"
            ) from exc

    async def _shutdown(self, process: asyncio.subprocess.Process) -> None:
        """Shutdown."""
        if process.stdin is not None:
            with contextlib.suppress(OSError, ProcessLookupError):
                process.stdin.close()
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=_TERMINATE_GRACE_SECONDS)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
        if self._stderr_task is not None:
            self._stderr_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._stderr_task
            self._stderr_task = None

    def _start_stderr_drain(self, process: asyncio.subprocess.Process) -> None:
        """Start stderr drain."""

        async def _drain() -> None:
            assert process.stderr is not None
            while True:
                raw = await process.stderr.readline()
                if not raw:
                    break
                self.stderr_tail.append(raw.decode("utf-8", errors="replace").rstrip())

        self._stderr_task = asyncio.get_running_loop().create_task(_drain())

    async def _read_ready_url(self, process: asyncio.subprocess.Process) -> str:
        """Read ready url."""
        assert process.stdout is not None
        try:
            raw = await asyncio.wait_for(
                process.stdout.readline(), timeout=self._ready_timeout_seconds
            )
        except TimeoutError as exc:
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                f"serve not ready in time: no first-line url within {self._ready_timeout_seconds}s",
            ) from exc
        if not raw:
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                "serve process exited before printing the first line",
            )
        text = raw.decode("utf-8", errors="replace").strip()
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"serve first line is not JSON: {text[:100]}"
            ) from exc
        url = payload.get("url") if isinstance(payload, dict) else None
        if not isinstance(url, str) or not url:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", "serve first-line JSON is missing the url field"
            )
        return url.rstrip("/")

    async def _fetch_all(
        self, base_url: str, password: str
    ) -> tuple[object, object, object, object]:
        """Fetch all."""
        auth = (SERVER_USERNAME, password)
        async with httpx.AsyncClient(auth=auth, timeout=self._request_timeout_seconds) as client:
            models_raw = await self._poll_models(client, base_url)
            agents_raw = await self._get_json(client, f"{base_url}/api/agent")
            skills_raw = await self._get_json(client, f"{base_url}/api/skill")
            commands_raw = await self._get_json(client, f"{base_url}/api/command")
        return models_raw, agents_raw, skills_raw, commands_raw

    async def _poll_models(self, client: httpx.AsyncClient, base_url: str) -> object:
        """Poll models."""
        deadline = time.monotonic() + self._model_poll_seconds
        while True:
            data = await self._get_json(client, f"{base_url}/api/model")
            if isinstance(data, list) and data:
                return data
            if time.monotonic() >= deadline:
                return data
            await asyncio.sleep(self._poll_interval_seconds)

    async def _get_json(self, client: httpx.AsyncClient, url: str) -> object:
        """Get json."""
        try:
            response = await client.get(url)
        except (httpx.HTTPError, TimeoutError, OSError) as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"request to {url} failed: {exc}"
            ) from exc
        if response.status_code == 401:
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                f"{url} authentication failed (401): serve password mismatch",
            )
        if response.status_code >= 400:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"{url} returned HTTP {response.status_code}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"{url} response is not JSON: {exc}"
            ) from exc
        if isinstance(payload, dict) and isinstance(payload.get("data"), list):
            return payload["data"]
        return payload


def _parse_models(items: object) -> list[ModelEntry]:
    """Parse models."""
    models: list[ModelEntry] = []
    if not isinstance(items, list):
        return models
    for item in items:
        if not isinstance(item, dict):
            continue
        provider_id = item.get("providerID")
        model_id = item.get("id")
        if (
            not isinstance(provider_id, str)
            or not provider_id
            or not isinstance(model_id, str)
            or not model_id
        ):
            continue
        raw_name = item.get("name")
        name = normalize_text(raw_name) if isinstance(raw_name, str) and raw_name.strip() else ""

        raw_variants = item.get("variants")
        variants: list[str] = []
        if isinstance(raw_variants, list):
            for variant in raw_variants:
                if isinstance(variant, str) and variant:
                    variants.append(variant)
                elif (
                    isinstance(variant, dict)
                    and isinstance(variant.get("id"), str)
                    and variant["id"]
                ):
                    variants.append(variant["id"])
        models.append(
            ModelEntry(
                id=f"{provider_id}/{model_id}",
                provider_id=provider_id,
                model_id=model_id,
                name=name or model_id,
                variants=variants,
            )
        )
    return models


def _parse_agents(items: object) -> list[AgentEntry]:
    """Parse agents."""
    agents: list[AgentEntry] = []
    if not isinstance(items, list):
        return agents
    for item in items:
        if not isinstance(item, dict):
            continue
        agent_id = item.get("id")
        if not isinstance(agent_id, str) or not agent_id:
            continue
        if item.get("hidden") is True:
            continue
        mode = item.get("mode")
        if mode == "primary":
            kind = AGENT_KIND_PRIMARY
        elif mode == "subagent":
            kind = AGENT_KIND_SUBAGENT
        else:
            continue
        raw_name = item.get("name")
        name = normalize_text(raw_name) if isinstance(raw_name, str) and raw_name.strip() else ""
        raw_description = item.get("description")
        agents.append(
            AgentEntry(
                id=agent_id,
                name=name or agent_id,
                kind=kind,
                description=normalize_text(raw_description)
                if isinstance(raw_description, str)
                else "",
            )
        )
    return agents


def _parse_skills(items: object) -> list[SkillEntry]:
    """Parse skills."""
    skills: list[SkillEntry] = []
    if not isinstance(items, list):
        return skills
    for item in items:
        if not isinstance(item, dict):
            continue
        skill_id = item.get("id")
        if not isinstance(skill_id, str) or not skill_id:
            continue
        raw_name = item.get("name")
        name = normalize_text(raw_name) if isinstance(raw_name, str) and raw_name.strip() else ""
        raw_description = item.get("description")
        skills.append(
            SkillEntry(
                id=skill_id,
                name=name or skill_id,
                description=normalize_text(raw_description)
                if isinstance(raw_description, str)
                else "",
            )
        )
    return skills
