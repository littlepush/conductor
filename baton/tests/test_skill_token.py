"""skill_token 翻译层的单元测试（设计方案 v2 §4.4）。

覆盖：多分词改写（行首 / 行中 / 尾部）、整词精确匹配（路径 / 标点紧邻
不命中）、成员校验命中 / 不命中 / 无翻译目标 / 采集失败四种透传路径、
不改传入块对象、磁盘通道过滤与失败降级。
"""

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
    assert skill_token.has_skill_shaped_token("/how-to-coding 请重构")
    assert skill_token.has_skill_shaped_token("先看 /make-design 再说")
    # /etc/hosts 同样是「/形态」分词（是否为技能由成员校验判定，不在本判定内）
    assert skill_token.has_skill_shaped_token("普通文本 /etc/hosts 检查")
    assert not skill_token.has_skill_shaped_token("没有分词")
    assert not skill_token.has_skill_shaped_token("/ 单独一个斜杠不算")


# ---------- translate_text_tokens：多分词整词改写 ----------


def test_translate_multiple_tokens():
    text = "/how-to-coding 先看 /make-design 再说"
    assert (
        skill_token.translate_text_tokens(text, NAMES, prefix="$")
        == "$how-to-coding 先看 $make-design 再说"
    )


def test_translate_partial_hit_keeps_rest():
    text = "/how-to-coding 检查 /etc/hosts 与 /make-design, 以及 /make-design"
    # /etc/hosts 不是技能；/make-design,（紧邻标点）整词不命中；末尾整词命中
    assert (
        skill_token.translate_text_tokens(text, NAMES, prefix="$")
        == "$how-to-coding 检查 /etc/hosts 与 /make-design, 以及 $make-design"
    )


def test_translate_leading_and_trailing_only_tokens():
    assert skill_token.translate_text_tokens("/make-design", NAMES, prefix="$") == "$make-design"
    assert skill_token.translate_text_tokens("无分词文本", NAMES, prefix="$") == "无分词文本"
    assert (
        skill_token.translate_text_tokens("/nope /how-to-coding", {"how-to-coding"}, prefix="$")
        == "/nope $how-to-coding"
    )


# ---------- translate_prompt_blocks：透传与接线 ----------


async def resolve_names(names: set[str], calls: list[bool] | None = None):
    async def resolver(entry, workdir: str) -> set[str]:
        if calls is not None:
            calls.append(True)
        return names

    return resolver


@pytest.mark.asyncio
async def test_translate_multi_tokens_in_first_text_block():
    calls: list[bool] = []
    blocks = [link_block("file:///tmp/a.txt"), text_block("/how-to-coding 先 /make-design 后")]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "zcode",
        "/tmp/wd",
        blocks,
        name_resolver=await resolve_names({"how-to-coding", "make-design"}, calls),
    )
    assert calls
    assert result[1]["text"] == "$how-to-coding 先 $make-design 后"
    # 其余块原对象原样保留；传入块不被修改
    assert result[0] is blocks[0]
    assert blocks[1]["text"] == "/how-to-coding 先 /make-design 后"


@pytest.mark.asyncio
async def test_translate_non_skill_shaped_token_passes_through():
    # /etc/hosts 形态命中但成员不命中：采集一次，改写时逐词放过
    calls: list[bool] = []
    blocks = [text_block("普通消息 /etc/hosts 检查")]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "zcode",
        "/tmp/wd",
        blocks,
        name_resolver=await resolve_names({"how-to-coding"}, calls),
    )
    assert result == blocks
    assert calls  # 形态命中会采集清单，成员校验阶段逐词判定


@pytest.mark.asyncio
async def test_translate_no_token_at_all_skips_resolver():
    calls: list[bool] = []
    blocks = [text_block("普通消息，没有任何分词")]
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
    # opencode / kimi 暂无翻译目标：透传且不采清单
    calls: list[bool] = []
    blocks = [text_block("/how-to-coding 请重构")]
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
    blocks = [text_block("/how-to-coding 请重构")]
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
        raise RuntimeError("采集失败")

    blocks = [text_block("/how-to-coding 请重构")]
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
    # 只翻译首个 text 块；podium 附加说明段等后续块保持原样
    blocks = [text_block("/how-to-coding 请重构"), text_block("/make-design")]
    result = await skill_token.translate_prompt_blocks(
        SimpleNamespace(),
        "zcode",
        "/tmp/wd",
        blocks,
        name_resolver=await resolve_names({"how-to-coding", "make-design"}),
    )
    assert result[1]["text"] == "/make-design"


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
