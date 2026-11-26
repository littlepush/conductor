"""Skill token module."""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable

from baton.catalog import ProviderEntry, StartupCheckError
from baton.metadata.collector import MetadataCollectError, build_metadata_collectors

_LOGGER = logging.getLogger("baton.skill_token")


_SKILL_TOKEN_PATTERN = re.compile(r"^/(\S+)$")

_TOKEN_SPLIT = re.compile(r"(\s+)")


async def translate_prompt_blocks(
    entry: ProviderEntry,
    provider_name: str,
    workdir: str,
    blocks: list[dict],
    *,
    name_resolver: Callable[[ProviderEntry, str], Awaitable[set[str]]] | None = None,
) -> list[dict]:
    """Translate prompt blocks."""
    rewrite = TRANSLATIONS.get(provider_name)
    if rewrite is None:
        return blocks
    text = _first_text(blocks)
    if text is None or not has_skill_shaped_token(text):
        return blocks
    resolver = name_resolver if name_resolver is not None else _collect_fs_skill_names
    try:
        names = await resolver(entry, workdir)
    except Exception:
        _LOGGER.warning(
            "the skill list collection failed; treating it as no match and passing blocks through",
            exc_info=True,
        )
        return blocks
    if not names:
        return blocks
    return _rewrite_first_text_block(blocks, lambda part: rewrite(part, names))


def has_skill_shaped_token(text: str) -> bool:
    """Has skill shaped token."""
    return any(
        _SKILL_TOKEN_PATTERN.match(token) is not None
        for token in _TOKEN_SPLIT.split(text)
        if not token.isspace()
    )


def translate_text_tokens(text: str, names: set[str], prefix: str) -> str:
    """Translate text tokens."""
    rewritten: list[str] = []
    for part in _TOKEN_SPLIT.split(text):
        match = None if part.isspace() else _SKILL_TOKEN_PATTERN.match(part)
        rewritten.append(prefix + match.group(1) if match and match.group(1) in names else part)
    return "".join(rewritten)


def _first_text(blocks: list[dict]) -> str | None:
    """First text."""
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            return str(block.get("text", ""))
    return None


def _rewrite_first_text_block(blocks: list[dict], rewrite: Callable[[str], str]) -> list[dict]:
    """Rewrite first text block."""
    rewritten: list[dict] = []
    done = False
    for block in blocks:
        if not done and isinstance(block, dict) and block.get("type") == "text":
            block = {**block, "text": rewrite(str(block.get("text", "")))}
            done = True
        rewritten.append(block)
    return rewritten


async def _collect_fs_skill_names(entry: ProviderEntry, cwd: str) -> set[str]:
    """Collect fs skill names."""
    try:
        collectors = build_metadata_collectors(entry)
    except StartupCheckError:
        return set()
    names: set[str] = set()
    for collector in collectors:
        if not collector.channel.endswith("-fs"):
            continue
        try:
            result = await collector.collect(cwd)
        except (MetadataCollectError, OSError) as exc:
            _LOGGER.warning(
                "the skill scan channel %s failed; skipping it: %s", collector.channel, exc
            )
            continue
        names.update(skill.name for skill in result.skills)
    return names


def _rewrite_zcode(text: str, names: set[str]) -> str:
    """Rewrite zcode."""
    return translate_text_tokens(text, names, prefix="$")


TRANSLATIONS: dict[str, Callable[[str, set[str]], str]] = {
    "zcode": _rewrite_zcode,
}
