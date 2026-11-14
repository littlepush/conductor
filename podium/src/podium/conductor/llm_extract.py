"""The direct LLM extraction channel (via=llm_endpoint): podium calls the configured OpenAI-compatible endpoint with a forced tool_call, and the model's tool arguments are the structured result.

The channel is the strong-constraint counterpart of the formatter job channel: the API server validates the tool arguments against the JSON Schema generated from the entry's format declaration, so the model cannot drift in output shape. Plain HTTP / network failures are reported separately from validation failures (the caller turns the former into an immediate output_format_error and the latter into a repair rerun).

Usage example:
    value, error = await extract_via_tool_call(config, format_spec, response_text)
    # value: the extracted structured value (dict / list / scalar); error: None
    # on validation failure: value=None, error="validation: <reason>"
    # on HTTP failure: value=None, error="http: <reason>"
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import aiohttp

from podium.conductor.contracts import parse_json_block
from podium.llm_title import LlmTitleConfig, chat_completions_url

logger = logging.getLogger("podium.llm_extract")

REQUEST_TIMEOUT_SECONDS = 60

_SYSTEM_PROMPT = """You are a formatted-information extractor. The user gives you a piece of text and the format requirements.
Your only task is to call the submit_formatted_result tool and submit the extracted result as its tool argument.
Do not output the result in your reply body; do not explain."""

_TOOL_NAME = "submit_formatted_result"


@dataclass(frozen=True)
class ExtractOutcome:
    """One extraction attempt: value on success; otherwise an error string prefixed with validation: / http:."""

    value: Any | None
    error: str | None


def format_spec_to_json_schema(format_spec: dict[str, Any]) -> dict[str, Any]:
    """An entry's format declaration -> the JSON Schema of the tool parameters (the value key carries the result)."""
    return {
        "type": "object",
        "properties": {"value": _schema_for(format_spec)},
        "required": ["value"],
        "additionalProperties": False,
    }


def _schema_for(spec: dict[str, Any]) -> dict[str, Any]:
    """The single-type schema generation (mirrors describe_format_schema in renderer)."""
    ftype = spec.get("type")
    if ftype == "number":
        schema: dict[str, Any] = {"type": "number"}
        if spec.get("min") is not None:
            schema["minimum"] = spec["min"]
        if spec.get("max") is not None:
            schema["maximum"] = spec["max"]
        return schema
    if ftype == "boolean":
        return {"type": "boolean"}
    if ftype == "enum":
        return {"type": "string", "enum": list(spec.get("values", []))}
    if ftype == "string":
        schema = {"type": "string"}
        if spec.get("max_length") is not None:
            schema["maxLength"] = spec["max_length"]
        return schema
    if ftype == "list":
        return {
            "type": "array",
            "items": _schema_for(spec.get("items") or {"type": "string"}),
        }
    if ftype == "object":
        fields = spec.get("fields") or []
        properties: dict[str, Any] = {}
        required: list[str] = []
        for f in fields:
            text = str(f)
            if text.endswith("[]"):
                properties[text[:-2]] = {"type": "array", "items": {"type": "string"}}
            else:
                properties[text] = {}
            required.append(text[:-2] if text.endswith("[]") else text)
        return {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        }
    return {}


async def _post(config: LlmTitleConfig, body: dict) -> tuple[Any | None, int | None]:
    """POST one chat/completions call; returns (payload, None) or (None, status)."""
    headers = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
    try:
        async with (
            aiohttp.ClientSession(timeout=timeout) as session,
            session.post(chat_completions_url(config.base_url), json=body, headers=headers) as resp,
        ):
            if resp.status != 200:
                return None, resp.status
            return await resp.json(content_type=None), None
    except (TimeoutError, aiohttp.ClientError, ValueError) as exc:
        logger.warning("LLM extraction request failed: %s", exc)
        return None, None


def _extract_value(payload: Any) -> Any:
    """Take the tool-call arguments out of a chat/completions response; falls back to the last fenced json block."""
    choices = payload.get("choices") if isinstance(payload, dict) else None
    if not isinstance(choices, list) or not choices:
        raise ValueError("the response has no choices")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        raise ValueError("the response has no message")
    tool_calls = message.get("tool_calls")
    if isinstance(tool_calls, list) and tool_calls:
        first = tool_calls[0]
        fn = first.get("function") if isinstance(first, dict) else None
        args = fn.get("arguments") if isinstance(fn, dict) else None
        if isinstance(args, str) and args.strip():
            return (
                json.loads(args).get("value")
                if isinstance(json.loads(args), dict)
                else json.loads(args)
            )
    content = message.get("content")
    if isinstance(content, str) and content.strip():
        parsed = parse_json_block(content)
        if isinstance(parsed, dict) and "value" in parsed:
            return parsed["value"]
        return parsed
    raise ValueError("the response has neither tool_calls nor body content")


def build_extract_user_message(response_text: str, format_spec: dict[str, Any]) -> str:
    """The user message of one extraction call: the raw response + the task + the schema.

    The format declaration's optional instruction rides inside the task part as an
    "Additional note:" line after the schema JSON — the same form the formatter-job
    channel uses (renderer.render_formatter_prompt), so both channels carry the author's
    extraction-intent note identically. A missing / blank instruction omits the line.
    """
    schema = format_spec_to_json_schema(format_spec)
    message = (
        "[Existing Task Output]\n"
        + response_text
        + "\n\n[Your Task]\nExtract the result according to the format requirements below, then call the "
        + _TOOL_NAME
        + " tool to submit it (the tool's value argument is the extracted result):\n"
        + json.dumps(schema, ensure_ascii=False)
    )
    instruction = (format_spec.get("instruction") or "").strip()
    if instruction:
        message += f"\nAdditional note: {instruction}"
    return message


async def extract_via_tool_call(
    config: LlmTitleConfig, format_spec: dict[str, Any], response_text: str
) -> ExtractOutcome:
    """One extraction attempt: forced tool_call with the generated schema; returns ExtractOutcome.

    A 400 (the server rejects tools / tool_choice) retries once with tool_choice auto; a
    model that then answers without calling the tool falls back to the fenced json block
    in its content. Validation of the extracted value against the declaration is the
    caller's job (artifacts.check_format_value).
    """
    schema = format_spec_to_json_schema(format_spec)
    base_body: dict[str, Any] = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": build_extract_user_message(response_text, format_spec)},
        ],
        "temperature": 0.2,
        "tools": [
            {
                "type": "function",
                "function": {
                    "name": _TOOL_NAME,
                    "description": "Submit the formatted extraction result",
                    "parameters": schema,
                },
            }
        ],
    }
    for tool_choice in ({"type": "function", "function": {"name": _TOOL_NAME}}, "auto"):
        body = {**base_body, "tool_choice": tool_choice}
        payload, status = await _post(config, body)
        if payload is None and status == 400 and tool_choice != "auto":
            logger.info(
                "the endpoint rejected the forced tool_choice (HTTP 400); retrying once with auto"
            )
            continue
        if payload is None:
            return ExtractOutcome(None, f"http: request failed (HTTP {status or 'network error'})")
        try:
            return ExtractOutcome(_extract_value(payload), None)
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            return ExtractOutcome(
                None, f"validation: could not get the extracted result out of the response: {exc}"
            )
    return ExtractOutcome(None, "http: request failed")
