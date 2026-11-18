"""Stored identities for turn startup input and the original requirement.

New publish entries write an exact source for the current turn input. The
legacy value is only for queued rows created before the source column existed.
One turn contains one startup input, so its turn identifier is also the stable
identity used to compare that input with the original requirement.
"""

from __future__ import annotations

from typing import Any

TURN_INPUT_SOURCE_USER = "user"
TURN_INPUT_SOURCE_SYSTEM = "system"
TURN_INPUT_SOURCE_LEGACY_UNKNOWN = "legacy_unknown"
TURN_INPUT_SOURCES = frozenset(
    {
        TURN_INPUT_SOURCE_USER,
        TURN_INPUT_SOURCE_SYSTEM,
        TURN_INPUT_SOURCE_LEGACY_UNKNOWN,
    }
)

ORIGINAL_REQUIREMENT_ARTIFACT = "OriginalRequirement"


def validate_turn_input_source(source: str) -> None:
    """Reject a turn input source outside the stored protocol values."""
    if source not in TURN_INPUT_SOURCES:
        allowed = ", ".join(sorted(TURN_INPUT_SOURCES))
        raise ValueError(f"turn input source must be one of: {allowed}")


def validate_startup_paths(paths: Any) -> None:
    """Validate the starting paths written with an orchestration turn."""
    if not isinstance(paths, list):
        raise ValueError("startup paths must be a list")
    for path in paths:
        if not isinstance(path, list) or not path:
            raise ValueError("each startup path must be a non-empty list")
        if not all(isinstance(step_id, str) and step_id for step_id in path):
            raise ValueError("each startup path step must be a non-empty string")


def template_declares_original_requirement(body: dict[str, Any]) -> bool:
    """Return whether a saved template owns the legacy artifact name.

    A template-level input or a step output with this name predates the built-in
    artifact and must keep its existing meaning. Merely selecting the name in
    ``extra_inputs`` is not ownership; that is how a step reads the built-in
    artifact in the new protocol.
    """
    declared_inputs = body.get("inputs")
    if isinstance(declared_inputs, list) and ORIGINAL_REQUIREMENT_ARTIFACT in declared_inputs:
        return True
    steps = body.get("steps")
    if not isinstance(steps, dict):
        return False
    return any(
        isinstance(output, dict) and output.get("name") == ORIGINAL_REQUIREMENT_ARTIFACT
        for step in steps.values()
        if isinstance(step, dict)
        for output in (step.get("outputs") or [])
    )
