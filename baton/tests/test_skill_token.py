"""skill_token 翻译层的单元测试（设计文档 §4.5）。

覆盖：分词提取、zcode 改写、成员校验命中 / 不命中 / 无翻译目标 /
采集失败四种透传路径、不改传入块对象、磁盘通道过滤与失败降级。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from baton import skill_token
from baton.metadata.collector import MetadataCollectError
from baton.metadata.model import ChannelResult, SkillEntry


def text_block(text: str) -> dict:
    return {"type": "text", "text": text}


def link_block(uri: str) -> dict:
    return {"type": "resource_link", "uri": uri, "name": "a.txt"}


# ---------- extract_skill_token ----------


def test_extract_token_basic():
    blocks = [link_block("file:///tmp/a.txt"), text_block("/how-to-coding 请重构")]
    assert skill_token.extract_skill_token(blocks) == "how-to-coding"


def test_extract_token_ignores_link_blocks():
    # 分词看的是第一个 text 块，resource_link 块在前不干扰
    blocks = [link_block("file:///x"), text_block("先看附件"), text_block("/name y")]
    assert skill_token.extract_skill_token(blocks) is None


def test_extract_token_negative():
    assert skill_token.extract_skill_token([]) is None
    assert skill_token.extract_skill_token([text_block("普通文本 /name")]) is None
    assert skill_token.extract_skill_token([text_block("/etc/hosts 检查")]) == "etc/hosts"


# ---------- zcode 改写 ----------


def test_rewrite_zcode_with_body():
    assert (
        skill_token._rewrite_zcode("/how-to-coding 请重构", "how-to-coding")
        == "$how-to-coding 请重构"
    )


def test_rewrite_zcode_token_only():
    assert skill_token._rewrite_zcode("/how-to-coding", "how-to-coding") == "$how-to-coding"


# ---------- translate_prompt_blocks ----------


async def _resolve_names(names: set[str], calls: list[bool] | None = None):
    async def resolver(entry, workdir: str) -> set[str]:
        if calls is not None:
            calls.append(True)
        return names

    return resolver


@pytest.mark.asyncio
async def test_translate_zcode_hit_rewrites_first_text_block():
    calls: list[bool] = []
    blocks = [
        link_block("file:///tmp/a.txt"),
        text_block("/how-to-coding 请重构"),
        text_block("第二段"),
    ]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "zcode",
        "/tmp/wd",
        blocks,
        name_resolver=await _resolve_names({"how-to-coding"}, calls),
    )
    assert calls
    assert result[1]["text"] == "$how-to-coding 请重构"
    # 其余块原对象原样保留
    assert result[0] is blocks[0]
    assert result[2] is blocks[2]
    # 传入对象不被修改
    assert blocks[1]["text"] == "/how-to-coding 请重构"


@pytest.mark.asyncio
async def test_translate_miss_passes_through():
    blocks = [text_block("/etc/hosts 检查一下")]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "zcode",
        "/tmp/wd",
        blocks,
        name_resolver=await _resolve_names({"how-to-coding"}),
    )
    assert result == blocks


@pytest.mark.asyncio
async def test_translate_no_token_skips_resolver():
    calls: list[bool] = []
    blocks = [text_block("普通消息")]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "zcode",
        "/tmp/wd",
        blocks,
        name_resolver=await _resolve_names({"how-to-coding"}, calls),
    )
    assert result == blocks
    assert calls == []  # 无分词不触发清单采集


@pytest.mark.asyncio
async def test_translate_no_rewrite_target_skips_resolver():
    # opencode / kimi 暂无翻译目标：透传且不采清单（省一次扫描）
    calls: list[bool] = []
    blocks = [text_block("/how-to-coding 请重构")]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "kimi",
        "/tmp/wd",
        blocks,
        name_resolver=await _resolve_names({"how-to-coding"}, calls),
    )
    assert result == blocks
    assert calls == []


@pytest.mark.asyncio
async def test_translate_resolver_failure_passes_through():
    async def broken_resolver(entry, workdir: str) -> set[str]:
        raise RuntimeError("采集炸了")

    blocks = [text_block("/how-to-coding 请重构")]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "zcode",
        "/tmp/wd",
        blocks,
        name_resolver=broken_resolver,
    )
    assert result == blocks


# ---------- _collect_fs_skill_names：通道过滤与失败降级 ----------


class _FakeCollector:
    def __init__(self, channel: str, skills: list[SkillEntry] | None = None, fail: bool = False):
        self.channel = channel
        self._skills = skills or []
        self._fail = fail

    async def collect(self, cwd: str) -> ChannelResult:
        if self._fail:
            raise MetadataCollectError(self.channel, "unavailable", "磁盘不可读")
        return ChannelResult(channel=self.channel, skills=self._skills)


@pytest.mark.asyncio
async def test_collect_names_uses_fs_channels_only(monkeypatch: pytest.MonkeyPatch):
    fs_skills = [
        SkillEntry(id="how-to-coding", name="how-to-coding", description="规范"),
        SkillEntry(id="jargon-blocklist", name="jargon-blocklist", description="用词"),
    ]
    collectors = [
        _FakeCollector("zcode-rpc"),
        _FakeCollector("zcode-fs", skills=fs_skills),
        _FakeCollector(
            "opencode-server", skills=[SkillEntry(id="x", name="x", description="不该出现")]
        ),
    ]
    monkeypatch.setattr(skill_token, "build_metadata_collectors", lambda entry: collectors)
    names = await skill_token._collect_fs_skill_names(SimpleNamespace(), "/tmp/wd")
    assert names == {"how-to-coding", "jargon-blocklist"}


@pytest.mark.asyncio
async def test_collect_names_degrades_on_failure(monkeypatch: pytest.MonkeyPatch):
    collectors = [
        _FakeCollector("zcode-fs", fail=True),
        _FakeCollector("kimi-fs", skills=[SkillEntry(id="k", name="k", description="kimi 技能")]),
    ]
    monkeypatch.setattr(skill_token, "build_metadata_collectors", lambda entry: collectors)
    names = await skill_token._collect_fs_skill_names(SimpleNamespace(), "/tmp/wd")
    assert names == {"k"}


@pytest.mark.asyncio
async def test_collect_names_no_channels_declared(monkeypatch: pytest.MonkeyPatch):
    from baton.catalog import StartupCheckError

    def _raise(entry):
        raise StartupCheckError("未声明采集通道")

    monkeypatch.setattr(skill_token, "build_metadata_collectors", _raise)
    assert await skill_token._collect_fs_skill_names(SimpleNamespace(), "/tmp/wd") == set()
