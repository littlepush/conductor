"""Prompt write validation and text rendering shared by baton and podium."""

ALLOWED_PROMPT_BLOCK_TYPES = frozenset({"text", "resource_link"})


class InvalidPromptBlock(ValueError):
    """A prompt write does not satisfy the block contract."""


def validate_prompt_blocks(prompt_blocks: object) -> None:
    """Validate prompt blocks at a write entry without changing user data.

    Example: validate_prompt_blocks([{"type": "text", "text": "Review the change"}])
    Inner fields retain their existing optional semantics; only block kinds
    and the non-empty list shape are checked here.
    """
    if not isinstance(prompt_blocks, list) or not prompt_blocks:
        raise InvalidPromptBlock("prompt must not be empty (at least one block is required)")
    for block in prompt_blocks:
        if (
            not isinstance(block, dict)
            or not isinstance(block.get("type"), str)
            or block["type"] not in ALLOWED_PROMPT_BLOCK_TYPES
        ):
            raise InvalidPromptBlock(
                f"the prompt block type is not on the allowlist (only {sorted(ALLOWED_PROMPT_BLOCK_TYPES)} are allowed)"
            )


def prompt_text(blocks: list[dict]) -> str:
    """Render text blocks and resource URIs for text-only provider inputs.

    Example: prompt_text([{"type": "text", "text": "Review"}]) == "Review"
    """
    parts: list[str] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            parts.append(str(block.get("text", "")))
        elif block.get("type") == "resource_link":
            parts.append(str(block.get("uri", "")))
    return "\n".join(parts)
