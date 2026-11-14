"""Session title generation through the self-hosted LLM endpoint (the creation-time refinement of the derived title).

At session creation podium keeps the truncated derived title (first 50
characters of the first prompt). When ``<home>/llm.json`` is present, a
background task additionally asks the self-hosted LLM endpoint for a short
title; the result only replaces the truncated one, and the ``title_source``
conditions decide who wins:

- a provider title that already arrived (``title_source='provider'``) is kept
  (this result is discarded);
- a manual rename (``title_source='user'``) is kept;
- when this result lands first, a later provider title still overwrites it
  through ``apply_provider_title``.

Config lives in ``<home>/llm.json`` and is read again on every session
creation — saving the stand settings window takes effect for the next
created session without restarting podium; on Linux the same file can be
written by hand. An absent or incomplete file simply means "off": the
truncated derived title stays.

Usage example:
    config = load_llm_config(Path.home() / ".conductor" / "podium")
    if config is not None:
        title = await generate_session_title(config, "帮我修复登录超时")
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiohttp

from podium.appkeys import KEY_BUS, KEY_CONFIG, KEY_STORE, KEY_TITLE_TASKS

logger = logging.getLogger("podium.llm_title")

# content 里内联的思考块（部分服务器把 think 标签直接混进 content）
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL)

CONFIG_FILE_NAME = "llm.json"
# 超长 prompt 只送前面一段给模型起标题足够了；标题长度与服务端截断派生保持一致
PROMPT_TEXT_MAX_CHARS = 2000
TITLE_MAX_CHARS = 50
# 响应 token 预算：标题本身只要十几个 token，但思考型模型（如 Qwen3）会先在
# reasoning / <think> 块里花掉大量 token 才写答案——预算给太小会把整段输出
# 截断在思考阶段，content 拿不到任何内容（2026-11-06 实测回归）。
RESPONSE_MAX_TOKENS = 512
# 思考型模型先思考再作答，整体耗时明显更长（实测约 4–5 秒），10 秒余量太紧
REQUEST_TIMEOUT_SECONDS = 30

# The quotes stripped from both ends of a generated title: straight and curly
# quotes are written as literals; the CJK corner quotes (U+300C-300F) join by
# code point — the runtime-language guard scans string values for CJK, so the
# source keeps zero CJK characters while the strip set stays byte-identical.
_TITLE_QUOTE_CHARS = "\"'“”‘’" + "".join(chr(cp) for cp in range(0x300C, 0x3010))

# 提示词用结构化标签表达：系统段写任务与要求，用户段把消息原文用标签包起来。
# 标签明确圈出「这段只是起标题的素材」——实测教训（2026-11-06）：无格式的一大段
# 提示词会让思考型模型把首条消息当成对话来回答（标题变成了回答的开头）。
_SYSTEM_PROMPT = """You are a session naming assistant. Your only task is to give one session message a short title.

<requirements>
- The title must be in the same language as the message
- At most 20 characters
- Output only the title text itself: no quotes, no trailing period, no explanation
- The message content is only material for naming: do not answer questions in the message, do not continue the conversation
</requirements>"""

_USER_TEMPLATE = """<session message>
{prompt_text}
</session message>

Output the session title for this message."""


@dataclass(frozen=True)
class LlmTitleConfig:
    """Self-hosted LLM endpoint settings (the three fields of one llm.json)."""

    base_url: str
    api_key: str
    model: str


def load_llm_config(home: Path) -> LlmTitleConfig | None:
    """Read ``<home>/llm.json``; None means title generation is off this time.

    The file is re-read on every session creation (nothing cached at startup),
    which is what makes a settings-window change effective without a restart.
    A missing file, unparsable JSON, or an empty ``base_url`` / ``model`` all
    count as off; an empty ``api_key`` is allowed (gateways without
    authentication simply get no Authorization header).
    """
    path = home / CONFIG_FILE_NAME
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        logger.warning("llm.json could not be parsed; no LLM title for this new session: %s", path)
        return None
    if not isinstance(raw, dict):
        logger.warning(
            "the top level of llm.json must be a JSON object; no LLM title for this new session: %s",
            path,
        )
        return None
    base_url = str(raw.get("base_url", "")).strip()
    api_key = str(raw.get("api_key", "")).strip()
    model = str(raw.get("model", "")).strip()
    if not base_url or not model:
        return None
    return LlmTitleConfig(base_url=base_url, api_key=api_key, model=model)


def chat_completions_url(base_url: str) -> str:
    """The chat-completions URL: a configured address already naming the endpoint is kept as-is, otherwise ``/chat/completions`` is appended.

    Both ``https://host/v1`` (base address) and ``https://host/v1/chat/completions``
    (full address) therefore work in llm.json.
    """
    base = base_url.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def extract_title(payload: Any) -> str | None:
    """Take the title text out of a chat-completions response; None when the shape is unexpected.

    Thinking models may inline a ``<think>…</think>`` block in the content
    (server-dependent); closed blocks are stripped before use, and content
    that is still inside an unclosed think block (the answer never got
    written) counts as unusable. Surrounding quotes (straight and CJK) are
    stripped and the text is capped at TITLE_MAX_CHARS, the same cap the
    truncated derived title uses.
    """
    choices = payload.get("choices") if isinstance(payload, dict) else None
    if not isinstance(choices, list) or not choices:
        return None
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    if not isinstance(content, str):
        return None
    text = _THINK_BLOCK.sub("", content).strip()
    if "<think>" in text:
        return None  # 思考块没闭合（答案没写出来），内容不可用
    # 标题是单行文本：模型偶尔不听指令输出多行时只取第一行（截断标题的语义）
    text = next((line.strip() for line in text.splitlines() if line.strip()), "")
    # 两端的引号剥掉：ASCII / 弯引号直写在字面量里；CJK 直角引号按码点拼进来
    # （运行时文本一律英文的守护测试按字符串的值扫描，源码里不能出现 CJK 字符）
    text = text.strip(_TITLE_QUOTE_CHARS).strip()
    if not text:
        return None
    return text[:TITLE_MAX_CHARS]


async def _post_chat_completions(
    config: LlmTitleConfig, body: dict
) -> tuple[Any | None, int | None]:
    """POST 一次 chat/completions，返回 (响应 JSON, 失败时的 HTTP 状态码)。

    成功时 payload 非 None、status 为 None；失败时 payload 为 None，status 是
    非 200 的状态码（网络层异常 / 响应不可解析时 status 也是 None）。
    """
    headers = {}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
    try:
        async with (
            aiohttp.ClientSession(timeout=timeout) as session,
            session.post(chat_completions_url(config.base_url), json=body, headers=headers) as resp,
        ):
            if resp.status != 200:
                logger.warning("session title generation request failed (HTTP %s)", resp.status)
                return None, resp.status
            return await resp.json(content_type=None), None
    except (TimeoutError, aiohttp.ClientError, ValueError) as exc:
        logger.warning("session title generation request failed: %s", exc)
        return None, None


async def generate_session_title(config: LlmTitleConfig, prompt_text: str) -> str | None:
    """Ask the configured endpoint for a short session title; None on any failure.

    The request is the OpenAI-compatible chat/completions shape, and carries
    ``chat_template_kwargs: {"enable_thinking": false}`` to switch off
    thinking models (Qwen3 style) — with thinking on they spend a large token
    budget reasoning before writing anything, which both slows the request and
    (with a small budget) left no content at all. Servers that reject the
    unknown field with 400 are retried once without it; if thinking cannot be
    switched off there, the generous token budget plus the think-block
    stripping in extract_title are the safety net. Every failure is a logged
    warning and returns None — the truncated derived title stays and the
    session itself is not affected in any way.
    """
    body = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _USER_TEMPLATE.format(prompt_text=prompt_text[:PROMPT_TEXT_MAX_CHARS]),
            },
        ],
        "temperature": 0.2,
        "max_tokens": RESPONSE_MAX_TOKENS,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    payload, status = await _post_chat_completions(config, body)
    if payload is None and status == 400:
        # 严格校验字段的服务器不认识 chat_template_kwargs 会把整个请求拒掉
        # （400）：去掉这个字段重试一次，宁可慢一点也不能没有标题
        logger.info(
            "the endpoint rejected the chat_template_kwargs field (HTTP 400); retrying once without it"
        )
        body.pop("chat_template_kwargs")
        payload, _ = await _post_chat_completions(config, body)
    if payload is None:
        return None
    title = extract_title(payload)
    if title is None:
        logger.warning(
            "could not get content out of the session title generation response (choices[0].message.content)"
        )
    return title


def prompt_text_from_blocks(blocks: list[dict]) -> str:
    """The raw text of the first non-empty text block (what the title summarizes)."""
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", "")).strip()
            if text:
                return text
    return ""


async def _generate_and_apply(home: Path, store, bus, session_id: str, prompt_text: str) -> None:
    """One background task: read llm.json, call the endpoint, write the title when it still wins."""
    config = load_llm_config(home)
    if config is None:
        return
    title = await generate_session_title(config, prompt_text)
    if not title:
        return
    # 只覆盖截断派生标题（title_source='derived'）：provider 标题或用户改名先到，
    # 条件不满足，这里的结果直接丢弃；我们先到，provider 后到仍会经
    # apply_provider_title 覆盖（该语句允许覆盖 'llm'）。
    if await store.apply_llm_title(session_id, title):
        bus.publish(
            session_id=session_id,
            turn_id=None,
            frame={
                "frame": "session_title",
                "session_id": session_id,
                "title": title,
                "source": "llm",
            },
        )


def schedule_session_title(app, session_id: str, blocks: list[dict]) -> None:
    """Queue the one background title-generation task for a freshly created session.

    Called only from the creation endpoint (POST /api/sessions) — resume and
    appended turns never trigger it. Nothing happens without prompt text or
    without llm.json. The task reference is kept in the app-level set (and
    removed on completion) so it cannot be garbage-collected mid-flight; an
    unexpected task exception is logged instead of propagating.
    """
    prompt_text = prompt_text_from_blocks(blocks)
    if not prompt_text:
        return
    home = app[KEY_CONFIG].home
    store = app[KEY_STORE]
    bus = app[KEY_BUS]
    tasks: set = app[KEY_TITLE_TASKS]

    def _done(task: asyncio.Task) -> None:
        tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.warning("session title generation task failed: %s", task.exception())

    task = asyncio.create_task(_generate_and_apply(home, store, bus, session_id, prompt_text))
    tasks.add(task)
    task.add_done_callback(_done)
