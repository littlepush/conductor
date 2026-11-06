"""prompt 文本的技能分词翻译层（设计文档《Musical 输入框斜杠选择 skill》§4.5）。

musical 输入框允许用户以 `/技能名` 开头编写消息，文本原样经 podium 存储
与下发（队列、事件、数据库里都是原文）。baton 在调用 agent 前，对首个
text 块开头的 `/分词` 做两步处理：

    1. 成员校验：对照该 provider 的真实技能清单。清单来自 metadata 的
       磁盘扫描通道（channel 名以 "-fs" 结尾，zcode / kimi 是几次目录
       读取的成本）；仅当出现候选分词时才执行一次，采集失败视为不命中，
       不中断 turn。
    2. 按 provider 翻译：zcode 的会话内技能语法是 `$` 前缀（上游事实，
       见 metadata/zcode_fs.py 模块头），`/name` 改写为 `$name`；其余
       provider 暂无确认的等价语法，原样透传，映射表留待按 provider 扩充。

非技能名（如 `/etc/hosts`）不命中校验，原样透传——这是本层与朴素字符串
替换的核心差别。翻译只影响发给 agent 的调用内容，不回写事件与存储
（时间线 user_input 始终显示用户原文）。
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable
from typing import Protocol

from baton.catalog import ProviderEntry, StartupCheckError
from baton.metadata.collector import MetadataCollectError, build_metadata_collectors

_LOGGER = logging.getLogger("baton.skill_token")

# 首个 text 块开头的 `/分词`（分词 = 不含空白的连续字符，锚定在块文本开头）
_SKILL_TOKEN_PATTERN = re.compile(r"^/(\S+)")


class _CollectableEntry(Protocol):
    """翻译层需要的 catalog 条目最小视图（真实 ProviderEntry 天然满足）。"""

    name: str


async def translate_prompt_blocks(
    entry: ProviderEntry,
    provider_name: str,
    workdir: str,
    blocks: list[dict],
    *,
    name_resolver: Callable[[ProviderEntry, str], Awaitable[set[str]]] | None = None,
) -> list[dict]:
    """按 provider 落实 prompt 首个 text 块的 `/技能名` 分词。

    返回新的块列表（不改传入对象）；无分词 / 无翻译目标 / 校验不命中 /
    采集失败四种情况一律原样返回。name_resolver 供测试注入技能清单来源，
    缺省用磁盘扫描通道采集。
    """
    token = extract_skill_token(blocks)
    if token is None:
        return blocks
    rewrite = TRANSLATIONS.get(provider_name)
    if rewrite is None:
        # 该 provider 尚无确认的会话内技能语法：透传（不采清单，省一次扫描）
        return blocks
    resolver = name_resolver if name_resolver is not None else _collect_fs_skill_names
    try:
        names = await resolver(entry, workdir)
    except Exception:  # 采集层自身已收窄，此处是最后防线：失败按不命中透传
        _LOGGER.warning("技能清单采集异常，按不命中透传：%s", token, exc_info=True)
        return blocks
    if token not in names:
        return blocks
    return _rewrite_first_text_block(blocks, lambda text: rewrite(text, token))


def extract_skill_token(blocks: list[dict]) -> str | None:
    """提取首个 text 块开头的 `/分词` 名字；无 text 块或开头不是 `/` 时返回 None。"""
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            match = _SKILL_TOKEN_PATTERN.match(str(block.get("text", "")))
            return match.group(1) if match else None
    return None


def _rewrite_first_text_block(blocks: list[dict], rewrite: Callable[[str], str]) -> list[dict]:
    """对首个 text 块应用改写，返回新列表；其余块原对象原样保留。"""
    rewritten: list[dict] = []
    done = False
    for block in blocks:
        if not done and isinstance(block, dict) and block.get("type") == "text":
            block = {**block, "text": rewrite(str(block.get("text", "")))}
            done = True
        rewritten.append(block)
    return rewritten


async def _collect_fs_skill_names(entry: ProviderEntry, cwd: str) -> set[str]:
    """磁盘扫描通道（channel 名以 "-fs" 结尾）采集技能名并集；失败降级为空集。

    只构建并调用 "-fs" 通道（zcode-fs / kimi-fs，纯磁盘读取）；主通道
    （acp / zcode-rpc）与 opencode-server 通道要 spawn 进程 / 临时服务，
    不在本层成本范围内。构建与采集两处失败都按不命中处理。
    """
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
            _LOGGER.warning("技能扫描通道 %s 失败，跳过：%s", collector.channel, exc)
            continue
        names.update(skill.name for skill in result.skills)
    return names


def _rewrite_zcode(text: str, token: str) -> str:
    """zcode 翻译：`/name` → `$name`（其余文本不动）。"""
    return f"${token}{text[1 + len(token) :]}"


# provider 名 → 翻译函数。zcode 的 `$` 前缀是上游既有语法（metadata/zcode_fs.py
# 模块头「zcode 的斜杠命令就是 skills 的 $ 前缀投影」）；新 provider 确认语法后
# 在此登记，podium 与前端无需再动。
TRANSLATIONS: dict[str, Callable[[str, str], str]] = {
    "zcode": _rewrite_zcode,
}
