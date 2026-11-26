"""Test metadata render module."""

import json
import re

from baton import __version__
from baton.metadata.merge import merge_results
from baton.metadata.model import (
    AGENT_KIND_SUBAGENT,
    ProviderMetadata,
    Scope,
    make_failure,
)
from baton.metadata.render import render_human, render_json
from metadata_helpers import (
    ACP,
    SERVER,
    agent,
    channel,
    command,
    model,
    skill,
    thought_level,
)


def build_meta() -> ProviderMetadata:
    """Build meta."""
    acp = channel(
        ACP,
        models=[
            model("zhipuai-coding-plan/glm-5.3"),
            model("acme/one", name="Acme One", default=True),
        ],
        agents=[
            agent("plan"),
            agent("build", default=True),
        ],
        commands=[
            command("review", description="review changes"),
            command("init", description="guided setup"),
        ],
        thought_levels=[
            thought_level("low"),
            thought_level("medium", default=True),
            thought_level("high"),
        ],
        agent_name="OpenCode",
        agent_version="2.0.18",
        warnings=["supplemental channel fallback notice"],
    )
    server = channel(
        SERVER,
        models=[model("acme/two", name="Acme Two")],
        agents=[agent("archer", AGENT_KIND_SUBAGENT), agent("clara", AGENT_KIND_SUBAGENT)],
        skills=[skill("glab-cli", description="Gitlab manual"), skill("playwright")],
        commands=[command("extra")],
    )
    return merge_results("opencode", acp, [server], scope=Scope(mode="global"), duration_ms=2412)


def section_rows(text: str, title: str) -> list[str]:
    """Section rows."""
    lines = text.splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith(f"[{title}]"))
    end = start + 1
    while end < len(lines) and lines[end].startswith("  "):
        end += 1
    return lines[start + 1 : end]


def test_human_readable_header_and_four_sections() -> None:
    """Test that human readable header and four sections."""
    text = render_human(build_meta())
    lines = text.splitlines()
    assert (
        lines[0]
        == "== provider: opencode (OpenCode 2.0.18) scope: global (no workdir given) took 2.4s =="
    )
    assert "[models] 3 items (default acme/one)" in text
    assert "[agents] 4 items (primary 2 / subagents 2)" in text
    assert "[skills] 2 items" in text
    assert "[commands] 3 items" in text
    assert "[thought_levels] 3 items (default medium)" in text
    assert "(warning) supplemental channel fallback notice" in text
    positions = [
        text.index(marker)
        for marker in (
            "[models]",
            "[agents]",
            "[skills]",
            "[commands]",
            "[thought_levels]",
            "(warning)",
        )
    ]
    assert positions == sorted(positions)


def test_human_thought_levels_section() -> None:
    """Test that human thought levels section."""
    text = render_human(build_meta())
    rows = section_rows(text, "thought_levels")
    assert [row.strip() for row in rows] == [
        "high    high",
        "low     low",
        "medium  medium",
    ]


def test_human_agents_grouping_primary_first_and_sorted_within_group() -> None:
    """Test that human agents grouping primary first and sorted within group."""
    text = render_human(build_meta())
    rows = section_rows(text, "agents")
    ids = [row.split()[0] for row in rows]
    assert ids == ["build", "plan", "archer", "clara"]
    assert "primary" in rows[0]
    assert all("subagent" in row for row in rows[2:])


def test_human_non_agent_sections_match_json_order() -> None:
    """Test that human non agent sections match json order."""
    meta = build_meta()
    text = render_human(meta)
    assert [row.split()[0] for row in section_rows(text, "models")] == [
        entry.id for entry in meta.models
    ]
    assert [row.split()[0] for row in section_rows(text, "skills")] == [
        entry.id for entry in meta.skills
    ]
    assert [row.split()[0] for row in section_rows(text, "commands")] == [
        entry.name for entry in meta.commands
    ]
    assert [row.split()[0] for row in section_rows(text, "thought_levels")] == [
        entry.value for entry in meta.thought_levels
    ]


def test_human_source_annotation() -> None:
    """Test that human source annotation."""
    text = render_human(build_meta())
    model_rows = section_rows(text, "models")
    two = next(row for row in model_rows if row.split()[0] == "acme/two")
    assert two.rstrip().endswith("[opencode-server]")
    one = next(row for row in model_rows if row.split()[0] == "acme/one")
    assert "[opencode-server]" not in one
    assert all(row.rstrip().endswith("[opencode-server]") for row in section_rows(text, "skills"))


def test_human_display_truncation_at_160_chars() -> None:
    """Test that human display truncation at 160 chars."""
    long_description = "x" * 200
    acp = channel(ACP, agents=[agent("long", description=long_description)], agent_name="Long")
    meta = merge_results("opencode", acp, [])
    text = render_human(meta)
    rows = section_rows(text, "agents")
    assert len(rows) == 1
    assert ("x" * 160 + "…") in rows[0]
    assert long_description not in text

    block = json.loads(render_json([meta]))["providers"][0]
    agent_block = next(a for a in block["agents"] if a["id"] == "long")
    assert agent_block["description"] == long_description


def test_human_display_exact_160_chars_not_truncated() -> None:
    """Test that human display exact 160 chars not truncated."""
    text_160 = "x" * 160
    acp = channel(ACP, commands=[command("edge", description=text_160)], agent_name="Edge")
    meta = merge_results("opencode", acp, [])
    rows = section_rows(render_human(meta), "commands")
    assert rows[0].rstrip().endswith(text_160)
    assert "…" not in rows[0]


def test_human_multiline_description_flattened() -> None:
    """Test that human multiline description flattened."""
    acp = channel(
        ACP,
        agents=[agent("messy", description="line one\nline two")],
        commands=[command("init", description="guided\nAGENTS.md setup")],
        agent_name="Messy",
    )
    text = render_human(merge_results("opencode", acp, []))
    agent_rows = section_rows(text, "agents")
    command_rows = section_rows(text, "commands")
    assert len(agent_rows) == 1
    assert "line one line two" in agent_rows[0]
    assert len(command_rows) == 1
    assert "guided AGENTS.md setup" in command_rows[0]


def test_human_models_without_default() -> None:
    """Test that human models without default."""
    meta = merge_results("opencode", channel(ACP, models=[model("acme/one")]), [])
    text = render_human(meta)
    assert "[models] 1 items" in text
    assert "default" not in text


def test_human_empty_metadata_still_has_four_sections() -> None:
    """Test that human empty metadata still has four sections."""
    meta = merge_results(
        "opencode", channel(ACP, agent_name="OpenCode", agent_version="2.0.18"), []
    )
    text = render_human(meta)
    assert (
        text.splitlines()[0]
        == "== provider: opencode (OpenCode 2.0.18) scope: global (no workdir given) =="
    )
    assert "[models] 0 items" in text
    assert "[agents] 0 items (primary 0 / subagents 0)" in text
    assert "[skills] 0 items" in text
    assert "[commands] 0 items" in text
    assert "[thought_levels] 0 items" in text
    assert "(warning)" not in text


def test_human_project_scope_header() -> None:
    """Test that human project scope header."""
    meta = merge_results(
        "opencode",
        channel(ACP, agent_name="OpenCode", agent_version="2.0.18"),
        [],
        scope=Scope(mode="project", workdir="/repo/demo"),
    )
    assert render_human(meta).splitlines()[0] == (
        "== provider: opencode (OpenCode 2.0.18) scope: project (workdir: /repo/demo) =="
    )


def test_human_failure_entry() -> None:
    """Test that human failure entry."""
    failed = make_failure(
        "x",
        "agent_start_failed",
        "without fog thorn dune thorn agent",
        warnings=["supplemental channel fallback"],
    )
    lines = render_human(failed).splitlines()
    assert lines[0] == "== provider: x =="
    assert lines[1] == "(failed agent_start_failed) without fog thorn dune thorn agent"
    assert lines[2] == "(warning) supplemental channel fallback"


def test_json_envelope_and_provider_block_contract() -> None:
    """Test that json envelope and provider block contract."""
    raw = render_json(
        [build_meta()],
        baton_version="1.0.0",
        generated_at="2026-10-16T11:00:00+08:00",
    )
    assert raw.endswith("}")
    envelope = json.loads(raw)
    assert list(envelope) == ["baton_version", "generated_at", "providers"]
    assert envelope["baton_version"] == "1.0.0"
    assert envelope["generated_at"] == "2026-10-16T11:00:00+08:00"
    (block,) = envelope["providers"]
    assert list(block) == [
        "provider",
        "ok",
        "agent",
        "scope",
        "duration_ms",
        "models",
        "agents",
        "skills",
        "commands",
        "thought_levels",
        "warnings",
    ]
    assert block["provider"] == "opencode"
    assert block["ok"] is True
    assert block["agent"] == {"name": "OpenCode", "version": "2.0.18"}
    assert block["scope"] == {"mode": "global", "workdir": None}
    assert block["duration_ms"] == 2412
    assert block["warnings"] == ["supplemental channel fallback notice"]


def test_json_entry_field_contracts() -> None:
    """Test that json entry field contracts."""
    block = json.loads(render_json([build_meta()]))["providers"][0]

    one = next(entry for entry in block["models"] if entry["id"] == "acme/one")
    assert list(one) == ["id", "provider_id", "model_id", "name", "default", "variants", "source"]
    assert one["default"] is True
    assert one["source"] == ACP

    build = next(entry for entry in block["agents"] if entry["id"] == "build")
    assert list(build) == ["id", "name", "kind", "description", "default", "source"]
    assert build["kind"] == "primary"
    assert build["default"] is True

    archer = next(entry for entry in block["agents"] if entry["id"] == "archer")
    assert list(archer) == ["id", "name", "kind", "description", "source"]
    assert archer["kind"] == "subagent"
    assert archer["source"] == SERVER

    first_skill = block["skills"][0]
    assert list(first_skill) == ["id", "name", "description", "source"]
    assert first_skill["source"] == SERVER

    first_command = block["commands"][0]
    assert list(first_command) == ["name", "description", "source"]

    assert list(block)[-2] == "thought_levels"
    assert list(block)[-1] == "warnings"
    assert [entry["value"] for entry in block["thought_levels"]] == ["high", "low", "medium"]
    medium = next(entry for entry in block["thought_levels"] if entry["value"] == "medium")
    assert list(medium) == ["value", "name", "default", "source"]
    assert medium["default"] is True
    low = next(entry for entry in block["thought_levels"] if entry["value"] == "low")
    assert list(low) == ["value", "name", "source"]
    assert all("settings" not in entry for entry in block["thought_levels"])


def test_json_sorted_by_identifier() -> None:
    """Test that json sorted by identifier."""
    block = json.loads(render_json([build_meta()]))["providers"][0]
    assert [entry["id"] for entry in block["models"]] == sorted(
        entry["id"] for entry in block["models"]
    )
    assert [entry["id"] for entry in block["agents"]] == sorted(
        entry["id"] for entry in block["agents"]
    )
    assert [entry["id"] for entry in block["skills"]] == sorted(
        entry["id"] for entry in block["skills"]
    )
    assert [entry["name"] for entry in block["commands"]] == sorted(
        entry["name"] for entry in block["commands"]
    )


def test_json_failure_entry_shape() -> None:
    """Test that json failure entry shape."""
    failed = make_failure("x", "deadline_exceeded", "overall deadline expired")
    block = json.loads(render_json([failed]))["providers"][0]
    assert list(block) == ["provider", "ok", "error", "warnings"]
    assert block["provider"] == "x"
    assert block["ok"] is False
    assert block["error"] == {"code": "deadline_exceeded", "message": "overall deadline expired"}
    assert block["warnings"] == []


def test_json_defaults_use_baton_version_and_local_time() -> None:
    """Test that json defaults use baton version and local time."""
    envelope = json.loads(render_json([make_failure("x", "startup_check_failed", "not installed")]))
    assert envelope["baton_version"] == __version__
    assert re.match(
        r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$", envelope["generated_at"]
    )


def test_json_empty_provider_lists() -> None:
    """Test that json empty provider lists."""
    meta = merge_results(
        "opencode", channel(ACP, agent_name="OpenCode", agent_version="2.0.18"), []
    )
    block = json.loads(render_json([meta]))["providers"][0]
    assert block["models"] == []
    assert block["agents"] == []
    assert block["skills"] == []
    assert block["commands"] == []
    assert block["warnings"] == []
