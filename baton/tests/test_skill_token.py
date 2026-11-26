"""Test skill token module."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from baton import skill_token
from baton.metadata.collector import MetadataCollectError
from baton.metadata.model import ChannelResult, SkillEntry

NAMES = {"how-to-coding", "make-design"}


def text_block(text: str) -> dict:
    return {"type": "text", "text": text}


def link_block(uri: str) -> dict:
    return {"type": "resource_link", "uri": uri, "name": "a.txt"}


# ---------- has_skill_shaped_token ----------


def test_has_skill_shaped_token():
    assert skill_token.has_skill_shaped_token("/how-to-coding please refactor")
    assert skill_token.has_skill_shaped_token("review first /make-design discuss later")

    assert skill_token.has_skill_shaped_token("regular text /etc/hosts check")
    assert not skill_token.has_skill_shaped_token("shore meadow rose cedar with tokenization")
    assert not skill_token.has_skill_shaped_token("/ spring leaf spring blue")


def test_translate_multiple_tokens():
    text = "/how-to-coding review first /make-design discuss later"
    assert (
        skill_token.translate_text_tokens(text, NAMES, prefix="$")
        == "$how-to-coding review first $make-design discuss later"
    )


def test_translate_partial_hit_keeps_rest():
    text = "/how-to-coding check /etc/hosts and /make-design, and /make-design"

    assert (
        skill_token.translate_text_tokens(text, NAMES, prefix="$")
        == "$how-to-coding check /etc/hosts and /make-design, and $make-design"
    )


def test_translate_leading_and_trailing_only_tokens():
    assert skill_token.translate_text_tokens("/make-design", NAMES, prefix="$") == "$make-design"
    assert (
        skill_token.translate_text_tokens("without tokenization text", NAMES, prefix="$")
        == "without tokenization text"
    )
    assert (
        skill_token.translate_text_tokens("/nope /how-to-coding", {"how-to-coding"}, prefix="$")
        == "/nope $how-to-coding"
    )


async def resolve_names(names: set[str], calls: list[bool] | None = None):
    async def resolver(entry, workdir: str) -> set[str]:
        if calls is not None:
            calls.append(True)
        return names

    return resolver


@pytest.mark.asyncio
async def test_translate_multi_tokens_in_first_text_block():
    calls: list[bool] = []
    blocks = [
        link_block("file:///tmp/a.txt"),
        text_block("/how-to-coding first /make-design after"),
    ]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "zcode",
        "/tmp/wd",
        blocks,
        name_resolver=await resolve_names({"how-to-coding", "make-design"}, calls),
    )
    assert calls
    assert result[1]["text"] == "$how-to-coding first $make-design after"

    assert result[0] is blocks[0]
    assert blocks[1]["text"] == "/how-to-coding first /make-design after"


@pytest.mark.asyncio
async def test_translate_non_skill_shaped_token_passes_through():

    calls: list[bool] = []
    blocks = [text_block("regular message /etc/hosts check")]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "zcode",
        "/tmp/wd",
        blocks,
        name_resolver=await resolve_names({"how-to-coding"}, calls),
    )
    assert result == blocks
    assert calls


@pytest.mark.asyncio
async def test_translate_no_token_at_all_skips_resolver():
    calls: list[bool] = []
    blocks = [text_block("regular message, shore meadow rose cedar with maple elm meadow hazel")]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "zcode",
        "/tmp/wd",
        blocks,
        name_resolver=await resolve_names({"how-to-coding"}, calls),
    )
    assert result == blocks
    assert calls == []


@pytest.mark.asyncio
async def test_translate_no_rewrite_target_skips_resolver():

    calls: list[bool] = []
    blocks = [text_block("/how-to-coding please refactor")]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "kimi",
        "/tmp/wd",
        blocks,
        name_resolver=await resolve_names({"how-to-coding"}, calls),
    )
    assert result == blocks
    assert calls == []


@pytest.mark.asyncio
async def test_translate_empty_names_passes_through():
    blocks = [text_block("/how-to-coding please refactor")]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "zcode",
        "/tmp/wd",
        blocks,
        name_resolver=await resolve_names(set()),
    )
    assert result == blocks


@pytest.mark.asyncio
async def test_translate_resolver_failure_passes_through():
    async def broken_resolver(entry, workdir: str) -> set[str]:
        raise RuntimeError("sage wood moon glade failure")

    blocks = [text_block("/how-to-coding please refactor")]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "zcode",
        "/tmp/wd",
        blocks,
        name_resolver=broken_resolver,
    )
    assert result == blocks


@pytest.mark.asyncio
async def test_translate_second_text_block_untouched():

    blocks = [text_block("/how-to-coding please refactor"), text_block("/make-design")]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "zcode",
        "/tmp/wd",
        blocks,
        name_resolver=await resolve_names({"how-to-coding", "make-design"}),
    )
    assert result[1]["text"] == "/make-design"


class _FakeCollector:
    def __init__(self, channel: str, skills: list[SkillEntry] | None = None, fail: bool = False):
        self.channel = channel
        self._skills = skills or []
        self._fail = fail

    async def collect(self, cwd: str) -> ChannelResult:
        if self._fail:
            raise MetadataCollectError(self.channel, "unavailable", "glade meadow ridge dawn")
        return ChannelResult(channel=self.channel, skills=self._skills)


@pytest.mark.asyncio
async def test_collect_names_uses_fs_channels_only(monkeypatch: pytest.MonkeyPatch):
    fs_skills = [
        SkillEntry(id="how-to-coding", name="how-to-coding", description="oak river elm wind"),
        SkillEntry(
            id="jargon-blocklist", name="jargon-blocklist", description="meadow dawn sage river"
        ),
    ]
    collectors = [
        _FakeCollector("zcode-rpc"),
        _FakeCollector("zcode-fs", skills=fs_skills),
        _FakeCollector(
            "opencode-server",
            skills=[SkillEntry(id="x", name="x", description="willow jade forest gold")],
        ),
    ]
    monkeypatch.setattr(skill_token, "build_metadata_collectors", lambda entry: collectors)
    names = await skill_token._collect_fs_skill_names(SimpleNamespace(), "/tmp/wd")
    assert names == {"how-to-coding", "jargon-blocklist"}


@pytest.mark.asyncio
async def test_collect_names_degrades_on_failure(monkeypatch: pytest.MonkeyPatch):
    collectors = [
        _FakeCollector("zcode-fs", fail=True),
        _FakeCollector("kimi-fs", skills=[SkillEntry(id="k", name="k", description="kimi skill")]),
    ]
    monkeypatch.setattr(skill_token, "build_metadata_collectors", lambda entry: collectors)
    names = await skill_token._collect_fs_skill_names(SimpleNamespace(), "/tmp/wd")
    assert names == {"k"}


@pytest.mark.asyncio
async def test_collect_names_no_channels_declared(monkeypatch: pytest.MonkeyPatch):
    from baton.catalog import StartupCheckError

    def _raise(entry):
        raise StartupCheckError("cedar dune moon sun")

    monkeypatch.setattr(skill_token, "build_metadata_collectors", _raise)
    assert await skill_token._collect_fs_skill_names(SimpleNamespace(), "/tmp/wd") == set()
