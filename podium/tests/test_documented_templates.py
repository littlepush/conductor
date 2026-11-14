"""Validate complete JSON templates embedded in the protocol documentation."""

import json
import re
from pathlib import Path

import pytest

from podium.conductor.templates import validate_template

_DOCS = Path(__file__).resolve().parents[1] / "docs"


def _templates() -> list[tuple[str, dict]]:
    examples = []
    for path in (_DOCS / "templates.md", _DOCS / "api.md"):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"^```([^\n]*)\n(.*?)\n```", text, re.DOTALL | re.MULTILINE):
            if match[1].strip() not in {"", "json"}:
                continue
            content = match[2]
            if content.startswith(("POST /api/templates", "PUT /api/templates")):
                content = content.partition("\n\n")[2]
            try:
                value = json.loads(content)
            except json.JSONDecodeError:
                # A complete template must also have valid JSON syntax.
                if '"steps"' in content and '"entry"' in content:
                    raise
                continue
            if isinstance(value, dict) and "steps" in value and "entry" in value:
                line = text[: match.start()].count("\n") + 1
                examples.append((f"{path.name}:{line}", value))
    return examples


_EXAMPLES = _templates()


def test_complete_template_examples_exist() -> None:
    assert len(_EXAMPLES) >= 8


@pytest.mark.parametrize("location,body", _EXAMPLES, ids=[name for name, _ in _EXAMPLES])
def test_documented_template_passes_write_validation(location: str, body: dict) -> None:
    """Use the same semantic validator as template creation and update."""
    validate_template(body)
