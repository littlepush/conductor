"""Orchestration template static validation matrix tests (protocol v4, Issue #151).

Every rule has at least one counterexample: the default-branch position
enforcement, the legal kinds of to values, reserved words and the __formatter
suffix, routingCondition atoms against the referenced entry's value domain, the
final_response graph check, extra_inputs existence, all illegal format schema
shapes, the update_mode value set, the formatter config, human / detector step
constraints, naming and size limits, the legacy-body migrations (v2 transitions
/ early-v3 condition steps / v3 per-entry tables), and the per-entry coverage
warnings.
"""

from __future__ import annotations

import pytest

from podium.conductor.input_protocol import ORIGINAL_REQUIREMENT_ARTIFACT
from podium.conductor.templates import (
    TemplateInvalid,
    compute_warnings,
    migrate_template_body,
    validate_template,
    validate_template_report,
)


def make_body(**overrides) -> dict:
    """A valid minimal template (single step, a when=true routing table ending at "end")."""
    body: dict = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "do the first task",
                "routing": [{"when": True, "to": "end"}],
            }
        },
    }
    for key, value in overrides.items():
        if key == "step_a":
            body["steps"]["a"].update(value)
        else:
            body[key] = value
    return body


def expect_invalid(body: dict, *fragments: str) -> None:
    """Assert the template is rejected and the error message contains the given fragment."""
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template(body)
    message = "; ".join(exc_info.value.errors)
    for fragment in fragments:
        assert fragment in message, f"error message missing {fragment!r}: {message}"


def make_human_body(step: dict) -> dict:
    """Build a Human template without the default agent provider."""
    body = make_body(step_a=step)
    body["steps"]["a"].pop("provider", None)
    return body


def test_valid_minimal_template_passes() -> None:
    validate_template(make_body())


def test_original_requirement_is_a_readable_builtin_input() -> None:
    validate_template(make_body(step_a={"extra_inputs": [ORIGINAL_REQUIREMENT_ARTIFACT]}))


def test_agent_step_provider_required() -> None:
    """Test that agent step provider required."""
    body = make_body()
    del body["steps"]["a"]["provider"]
    expect_invalid(body, "must declare a provider")
    expect_invalid(make_body(step_a={"provider": None}), "must declare a provider")
    expect_invalid(make_body(step_a={"provider": ""}), "must declare a provider")
    expect_invalid(make_body(step_a={"provider": 3}), "must declare a provider")


def make_providers_body(candidates: list, **extra_fields) -> dict:
    """A valid minimal template whose agent step a uses the providers list format
    (the single provider field is removed: the two formats are mutually exclusive)."""
    body = make_body()
    step = body["steps"]["a"]
    step.pop("provider")
    step["providers"] = candidates
    step.update(extra_fields)
    return body


def test_agent_step_providers_list_accepted() -> None:
    """Test that agent step providers list accepted."""
    validate_template(make_providers_body([{"provider": "fake"}]))
    validate_template(
        make_providers_body(
            [
                {"provider": "fake"},
                {"provider": "other", "agent": "yolo", "model": "m1", "thought_level": "high"},
                {"provider": "third", "agent": None, "model": None, "thought_level": None},
            ]
        )
    )
    validate_template(make_body(step_a={"providers": None}))


def test_agent_step_providers_shape_errors() -> None:
    """Test that agent step providers shape errors."""
    expect_invalid(make_providers_body([]), "at least one candidate")
    expect_invalid(make_body(step_a={"providers": "fake"}), "providers must be a list")
    expect_invalid(make_body(step_a={"providers": {}}), "providers must be a list")
    expect_invalid(make_providers_body(["fake"]), "the candidate must be an object")
    expect_invalid(make_providers_body([{"agent": "yolo"}]), "provider must be a non-empty string")
    expect_invalid(make_providers_body([{"provider": ""}]), "provider must be a non-empty string")
    expect_invalid(make_providers_body([{"provider": 3}]), "provider must be a non-empty string")
    expect_invalid(
        make_providers_body([{"provider": "fake", "workdir": "/tmp"}]), "unexpected keys"
    )
    expect_invalid(
        make_providers_body([{"provider": "fake", "agent": 3}]),
        "agent must be a string or null",
    )
    expect_invalid(
        make_providers_body([{"provider": "fake", "model": 3}]),
        "model must be a string or null",
    )
    expect_invalid(
        make_providers_body([{"provider": "fake", "thought_level": 3}]),
        "thought_level must be a string or null",
    )


def test_agent_step_providers_duplicate_rejected() -> None:
    """Test that agent step providers duplicate rejected."""
    expect_invalid(
        make_providers_body([{"provider": "fake"}, {"provider": "fake"}]),
        "duplicate provider 'fake'",
    )
    validate_template(make_providers_body([{"provider": "fake"}, {"provider": "other"}]))


def test_agent_step_providers_mutually_exclusive_with_single_fields() -> None:
    """Test that agent step providers mutually exclusive with single fields."""
    expect_invalid(
        make_body(step_a={"providers": [{"provider": "fake"}]}),
        "providers and provider are mutually exclusive",
    )
    expect_invalid(
        make_providers_body([{"provider": "fake"}], agent="x"),
        "providers and agent are mutually exclusive",
    )
    expect_invalid(
        make_providers_body([{"provider": "fake"}], model="m"),
        "providers and model are mutually exclusive",
    )
    expect_invalid(
        make_providers_body([{"provider": "fake"}], thought_level="high"),
        "providers and thought_level are mutually exclusive",
    )


def test_agent_step_providers_agent_metadata_check() -> None:
    """Test that agent step providers agent metadata check."""
    errors, warnings = validate_template_report(
        make_providers_body([{"provider": "kimi", "agent": "YOLO"}]),
        agent_ids_by_provider=AGENT_IDS,
    )
    assert errors == []
    assert any("agent 'YOLO' is not an available agent of provider kimi" in w for w in warnings)
    validate_template(
        make_providers_body(
            [
                {"provider": "kimi", "agent": "plan"},
                {"provider": "zcode", "agent": "build"},
            ]
        ),
        agent_ids_by_provider=AGENT_IDS,
    )
    validate_template(
        make_providers_body([{"provider": "kimi", "agent": "YOLO"}]),
        agent_ids_by_provider=None,
    )
    validate_template(
        make_providers_body([{"provider": "kimi", "agent": "YOLO"}]),
        agent_ids_by_provider={"other": ["x"]},
    )
    validate_template(
        make_providers_body([{"provider": "kimi", "agent": "YOLO"}]),
        agent_ids_by_provider={"kimi": []},
    )


def test_providers_field_rejected_on_non_agent_steps() -> None:
    """Test that providers field rejected on non agent steps."""
    body = make_body()
    body["steps"]["h"] = {
        "type": "human",
        "providers": [{"provider": "fake"}],
        "routing": [{"when": True, "to": "end"}],
    }
    expect_invalid(body, "a human step must not declare providers")
    body["steps"]["h"]["type"] = "loop_count_detector"
    body["steps"]["h"]["watch"] = "a"
    body["steps"]["h"]["limit"] = 2
    expect_invalid(body, "a loop_count_detector step must not declare providers")
    body["steps"]["h"]["type"] = "for_each"
    body["steps"]["h"].pop("watch")
    body["steps"]["h"].pop("limit")
    body["steps"]["h"]["items"] = "some_list"
    expect_invalid(body, "a for_each step must not declare providers")


def test_providers_list_survives_migration_roundtrip() -> None:
    """Test that providers list survives migration roundtrip."""
    candidates = [{"provider": "fake"}, {"provider": "other", "agent": "yolo"}]
    body = make_providers_body(candidates)
    migrated, notes = migrate_template_body(body)
    assert migrated["steps"]["a"]["providers"] == candidates
    assert notes == []


def test_for_each_requires_list_and_allows_return_after_exhaustion() -> None:
    body = {
        "name": "items",
        "entry": "plan",
        "steps": {
            "plan": {
                "config": "sage hazel river spring",
                "provider": "fake",
                "outputs": [
                    {"name": "todo_list", "format": {"type": "list", "items": {"type": "string"}}}
                ],
                "routing": [{"when": True, "to": "each"}],
            },
            "each": {
                "type": "for_each",
                "items": "todo_list",
                "routing": [
                    {"when": [{"output": "has_item", "op": "match", "value": True}], "to": "code"},
                    {"when": [{"output": "has_item", "op": "match", "value": False}], "to": "end"},
                ],
            },
            "code": {
                "config": "handle",
                "provider": "fake",
                "extra_inputs": ["each.item"],
                "conversation_scope": "item",
                "routing": [{"when": True, "to": "each"}],
            },
        },
    }
    validate_template(body)
    assert compute_warnings(body) == []
    body["steps"]["each"]["items"] = "missing"
    expect_invalid(body, "items must reference exactly one list artifact")
    body["steps"]["each"]["items"] = "todo_list"
    body["steps"]["code"]["routing"] = [{"when": True, "to": "end"}]
    validate_template(body)
    body["steps"]["code"]["routing"] = [{"when": True, "to": "each"}]
    body["steps"]["plan"]["outputs"].append({"name": "each.item", "format": {"type": "string"}})
    expect_invalid(body, "the built-in artifact 'each.item' collides with a declared outputs name")
    body["steps"]["plan"]["outputs"].pop()
    body["steps"]["plan"]["outputs"].append({"name": "each.snapshot", "format": {"type": "string"}})
    expect_invalid(
        body, "the internal artifact 'each.snapshot' collides with a declared outputs name"
    )
    body["steps"]["plan"]["outputs"].pop()
    body["steps"]["finish"] = {"config": "summary", "provider": "fake"}
    body["steps"]["each"]["routing"][1]["to"] = "finish"
    validate_template(body)
    body["steps"]["finish"]["routing"] = [{"when": True, "to": "end"}]
    validate_template(body)
    body["steps"]["code"]["routing"] = [{"when": True, "to": "end"}]
    body["steps"]["finish"]["routing"] = [{"when": True, "to": "each"}]
    validate_template(body)
    body["steps"]["finish"]["routing"] = [{"when": True, "to": "finish"}]
    validate_template(body)


def test_v2_top_level_transitions_rejected() -> None:
    """A v2 body (top-level transitions) is rejected with a pointer to the v3 declaration sites."""
    body = make_body()
    body["transitions"] = [{"from": "a", "when": "always", "to": "end"}]
    expect_invalid(body, "the top-level transitions field is removed")


def test_default_branch_must_be_last() -> None:
    """The otherwise position is enforced: not-last is rejected, two default branches are rejected, last place passes."""
    expect_invalid(
        make_body(
            step_a={
                "routing": [
                    {"when": "otherwise", "to": "end"},
                    {"when": True, "to": "end"},
                ]
            }
        ),
        "otherwise",
        "the last rule",
    )
    expect_invalid(
        make_body(
            step_a={
                "routing": [
                    {"when": "otherwise", "to": "end"},
                    {"when": True, "to": "end"},
                    {"when": "otherwise", "to": "end"},
                ]
            }
        ),
        "at most one otherwise rule",
    )
    validate_template(
        make_body(
            step_a={
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "approve"}],
                        "to": "end",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            }
        )
    )


def test_explicit_null_routing_is_not_an_implicit_terminal() -> None:
    """A present routing field must contain a non-empty rule list."""
    expect_invalid(make_body(step_a={"routing": None}), "routing must be a non-empty list")


def test_to_legal_targets() -> None:
    """The legal kinds of to values: declared step id / "end" / a list of step ids; unknown ids and illegal literals are rejected."""
    body = make_body(
        steps={
            "a": {"provider": "fake", "config": "c", "routing": [{"when": True, "to": "b"}]},
            "b": {"provider": "fake", "config": "c"},
        },
    )
    validate_template(body)
    validate_template(
        make_body(
            final_response={"artifact": "a.step_response"},
            steps={
                "a": {
                    "provider": "fake",
                    "config": "c",
                    "routing": [{"when": True, "to": ["b"]}],
                },
                "b": {"provider": "fake", "config": "c"},
            },
        )
    )
    expect_invalid(make_body(step_a={"routing": [{"when": True, "to": "ghost"}]}), "ghost")
    expect_invalid(make_body(step_a={"routing": [{"when": True, "to": 3}]}), "3")
    expect_invalid(
        make_body(step_a={"routing": [{"when": True, "to": []}]}),
        "the to list must not be empty",
    )
    expect_invalid(
        make_body(
            steps={
                "a": {
                    "provider": "fake",
                    "config": "c",
                    "routing": [{"when": True, "to": ["b", "end"]}],
                },
                "b": {"provider": "fake", "config": "c"},
            }
        ),
        'must not mix in "end"',
    )


def test_continue_branch_constraints() -> None:
    """A continue rule must not target end; the default rule must not declare continue;
    when=true must be the only rule of its table (mixing true with otherwise / conditional rules is rejected)."""
    expect_invalid(
        make_body(step_a={"routing": [{"when": True, "to": "end", "continue": True}]}),
        "continue",
        "end",
    )
    expect_invalid(
        make_body(
            step_a={
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "requires changes"}],
                        "to": "end",
                        "continue": True,
                    }
                ],
            }
        ),
        "continue",
    )
    expect_invalid(
        make_body(
            step_a={
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "approve"}],
                        "to": "end",
                    },
                    {"when": "otherwise", "to": "end", "continue": True},
                ],
            }
        ),
        "otherwise",
        "continue",
    )
    expect_invalid(
        make_body(
            step_a={
                "routing": [
                    {"when": True, "to": "end"},
                    {"when": "otherwise", "to": "end"},
                ],
            }
        ),
        "when=true must be a table's only rule",
    )
    expect_invalid(
        make_body(
            step_a={
                "routing": [
                    {"when": True, "to": "end"},
                    {"when": "x", "to": "end"},
                ],
            }
        ),
        "when=true",
    )


def test_step_name_reserved_and_pattern() -> None:
    """Step names: the reserved words end / failed / main / _main are rejected, the __formatter suffix is rejected, illegal shapes are rejected."""
    for bad in ("failed", "main", "end"):
        body = make_body()
        body["steps"][bad] = body["steps"].pop("a")
        body["entry"] = bad
        expect_invalid(body, "is reserved")
    body = make_body()
    body["steps"]["_main"] = body["steps"].pop("a")
    body["entry"] = "_main"
    with pytest.raises(TemplateInvalid):
        validate_template(body)
    body = make_body()
    body["steps"]["a__formatter"] = body["steps"].pop("a")
    body["entry"] = "a__formatter"
    expect_invalid(body, "__formatter")
    bad_name_body = make_body()
    bad_name_body["steps"]["BadName"] = bad_name_body["steps"].pop("a")
    bad_name_body["entry"] = "BadName"
    expect_invalid(bad_name_body, "is invalid")


def test_condition_atom_against_entry_domain() -> None:
    """routingCondition atoms follow the referenced entry's own domain: enum literals must be members;
    a list entry only takes contains / contains_any; a scalar entry rejects contains; the v3 origin
    format and per-entry routing tables are rejected outright in v4."""
    expect_invalid(
        make_body(
            step_a={
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [
                            {
                                "output": "verdict",
                                "op": "match",
                                "value": "moss vale linden ash approve",
                            }
                        ],
                        "to": "end",
                    }
                ],
            }
        ),
        "is not in the enum",
    )
    validate_template(
        make_body(
            step_a={
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "approve"}],
                        "to": "end",
                    }
                ],
            }
        )
    )
    expect_invalid(
        make_body(
            step_a={
                "outputs": [
                    {"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}
                ],
                "routing": [
                    {
                        "when": [{"output": "tags", "op": "match", "value": "risk"}],
                        "to": "end",
                    }
                ],
            }
        ),
        "the list entry",
    )
    validate_template(
        make_body(
            steps={
                "a": {
                    "provider": "fake",
                    "config": "c",
                    "outputs": [
                        {"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}
                    ],
                    "routing": [
                        {
                            "when": [{"output": "tags", "op": "contains", "value": "risk"}],
                            "to": "end",
                        },
                        {"when": "otherwise", "to": "end"},
                    ],
                }
            }
        )
    )
    expect_invalid(
        make_body(
            step_a={
                "outputs": [{"name": "summary", "format": {"type": "string"}}],
                "routing": [
                    {"when": [{"output": "summary", "op": "contains", "value": "x"}], "to": "end"}
                ],
            }
        ),
        "the scalar entry",
    )
    expect_invalid(
        make_body(
            step_a={
                "outputs": [
                    {"name": "out", "format": "origin", "routing": [{"when": True, "to": "end"}]}
                ],
            }
        ),
        "origin is removed",
        "outputs.routing is removed",
    )
    expect_invalid(
        make_body(step_a={"routing": [{"when": {"bad_op": 1}, "to": "end"}]}),
        "when only allows",
    )


def test_final_response_checks() -> None:
    """final_response: shape restriction, the key must have a write declaration, and deleting the
    writer must leave entry unable to reach a success-class terminal path (rejected)."""
    expect_invalid(make_body(final_response={"artifact": "ghost"}), "is not in the artifacts pool")
    expect_invalid(
        make_body(final_response={"key": "a.step_response"}),
        'only allows the {"artifact": "<key>"} form',
    )
    validate_template(make_body(final_response={"artifact": "a.step_response"}))
    body = {
        "name": "demo",
        "entry": "a",
        "final_response": {"artifact": "b.step_response"},
        "steps": {
            "a": {"provider": "fake", "config": "c", "routing": [{"when": True, "to": "c"}]},
            "b": {"provider": "fake", "config": "c"},
            "c": {"provider": "fake", "config": "c"},
        },
    }
    expect_invalid(body, "success-class terminal path")
    # A to:"end" rule of the writer step is a success-class terminal on the required path: valid
    body_ok = {
        "name": "demo",
        "entry": "a",
        "final_response": {"artifact": "b.step_response"},
        "steps": {
            "a": {"provider": "fake", "config": "c", "routing": [{"when": True, "to": "b"}]},
            "b": {
                "provider": "fake",
                "config": "c",
                "routing": [{"when": True, "to": "end"}],
            },
        },
    }
    validate_template(body_ok)


def test_extra_inputs_existence_and_loopback_passes() -> None:
    """extra_inputs: referencing a nonexistent key is rejected; a loop-back read passes."""
    expect_invalid(
        make_body(step_a={"provider": "fake", "config": "c", "extra_inputs": ["plan"]}),
        "has no artifact write declaration",
    )
    body = {
        "name": "demo",
        "entry": "design",
        "steps": {
            "design": {
                "provider": "fake",
                "config": "c",
                "extra_inputs": ["review-opinion"],
                "routing": [{"when": True, "to": "review"}],
            },
            "review": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {"name": "review-opinion", "format": {"type": "string"}, "consume": "once"},
                    {
                        "name": "verdict",
                        "format": {
                            "type": "enum",
                            "values": ["continue", "linden rain olive coral"],
                        },
                    },
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "continue"}],
                        "to": "design",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            },
        },
    }
    validate_template(body)
    body_ok = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "plan", "format": {"type": "string"}}],
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {"provider": "fake", "config": "c", "extra_inputs": ["plan"]},
        },
    }
    validate_template(body_ok)


def test_extra_input_titles_are_checked_at_template_write() -> None:
    """Prompt titles must be single-line text and may only describe selected inputs."""
    valid = make_body(
        step_a={
            "extra_inputs": ["a.step_response"],
            "extra_input_titles": {"a.step_response": "Approved plan"},
        }
    )
    validate_template(valid)
    validate_template(make_body(step_a={"extra_inputs": ["a.step_response"]}))

    for title in (
        "",
        "  ",
        "two\nlines",
        "two\u2028lines",
        "tab\there",
        "left\u202ato right",
        "isolate\u2066text",
    ):
        body = make_body(
            step_a={
                "extra_inputs": ["a.step_response"],
                "extra_input_titles": {"a.step_response": title},
            }
        )
        with pytest.raises(TemplateInvalid) as exc_info:
            validate_template(body)
        assert "Prompt title must be a non-empty single line." in exc_info.value.errors
        assert exc_info.value.issues[-1]["path"] == [
            "steps",
            "a",
            "extra_input_titles",
            "a.step_response",
        ]

    expect_invalid(
        make_body(step_a={"extra_input_titles": []}),
        "extra_input_titles must be an object",
    )
    expect_invalid(
        make_body(step_a={"extra_input_titles": None}),
        "extra_input_titles must be an object",
    )
    orphan = make_body(
        step_a={
            "extra_inputs": ["a.step_response"],
            "extra_input_titles": {"other.step_response": "Other result"},
        }
    )
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template(orphan)
    issue = next(issue for issue in exc_info.value.issues if "must be declared" in issue["message"])
    assert issue["path"] == ["steps", "a", "extra_input_titles", "other.step_response"]


def test_artifact_name_unique_and_update_mode() -> None:
    """Artifact keys are unique within a template; the update_mode value set."""
    body = make_body(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": {"type": "string"}}],
                "routing": [{"when": True, "to": "end"}],
            },
            "b": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": {"type": "string"}}],
            },
        },
    )
    expect_invalid(body, "duplicates")
    expect_invalid(
        make_body(
            step_a={
                "outputs": [{"name": "out", "format": {"type": "string"}, "update_mode": "merge"}]
            }
        ),
        "update_mode",
    )
    validate_template(
        make_body(
            step_a={
                "outputs": [{"name": "out", "format": {"type": "string"}, "update_mode": "append"}]
            }
        )
    )


@pytest.mark.parametrize(
    "format_spec",
    [
        {"type": "csv"},
        {"type": "enum", "values": []},
        {"type": "enum", "values": ["a", "a"]},
        {"type": "enum"},
        {"type": "number", "min": 5, "max": 1},
        {"type": "string", "max_length": 0},
        {"type": "string", "max_length": "ten"},
        {"type": "list"},
        {"type": "list", "items": {"type": "list"}},
        {"type": "list", "items": {"type": "map"}},
        {"type": "number", "min": "low"},
        {"instruction": 3},
    ],
)
def test_format_schema_illegal_shapes(format_spec: dict) -> None:
    """All illegal format schema shapes are rejected."""
    body = make_body(
        step_a={
            "provider": "fake",
            "config": "c",
            "outputs": [{"name": "out", "format": format_spec}],
        }
    )
    with pytest.raises(TemplateInvalid):
        validate_template(body)


@pytest.mark.parametrize(
    "format_spec",
    [
        {"type": "number"},
        {"type": "number", "min": 0, "max": 10},
        {"type": "boolean"},
        {"type": "enum", "values": ["approve", "requires changes"]},
        {"type": "string"},
        {"type": "string", "max_length": 100},
        {"type": "list", "items": {"type": "string"}},
        {"type": "list", "items": {"type": "enum", "values": ["a"]}},
    ],
)
def test_format_schema_legal_shapes(format_spec: dict) -> None:
    validate_template(
        make_body(
            step_a={
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": format_spec}],
            }
        )
    )


def test_formatter_config_validation() -> None:
    """The formatter config: only provider / agent are allowed, and provider is required to be a non-empty string."""
    expect_invalid(make_body(formatter={}), "provider")
    expect_invalid(make_body(formatter={"provider": ""}), "provider")
    expect_invalid(make_body(formatter={"provider": "fake", "model": "x"}), "unexpected keys")
    expect_invalid(make_body(formatter={"provider": "fake", "agent": 3}), "agent")
    validate_template(make_body(formatter={"provider": "fake", "agent": None}))


def test_human_step_constraints() -> None:
    """Human steps: provider / agent / thought_level must not be declared; outputs entries are
    enum-only (the origin format is rejected too — the submitted text lives in the built-in
    step_response entry)."""
    expect_invalid(
        make_body(step_a={"type": "human", "provider": "fake", "config": "c"}),
        "human",
    )
    expect_invalid(
        make_body(
            step_a={
                "type": "human",
                "config": "c",
                "outputs": [{"name": "r", "format": {"type": "object", "fields": ["a"]}}],
            }
        ),
        "must be enum type only",
    )
    expect_invalid(
        make_body(
            step_a={
                "type": "human",
                "config": "c",
                "outputs": [{"name": "r", "format": "origin"}],
            }
        ),
        "must be enum type only",
    )
    expect_invalid(
        make_body(step_a={"type": "human", "provider": None, "config": "c"}),
        "must not declare provider",
    )
    validate_template(
        make_human_body(
            {
                "type": "human",
                "config": "wait human confirm",
                "outputs": [
                    {"name": "r", "format": {"type": "enum", "values": ["approve", "reject"]}}
                ],
            }
        )
    )


def test_human_default_must_match_enum_and_has_no_step_timeout() -> None:
    """A human default is an enum value; its wait has no duration limit."""
    step = {
        "type": "human",
        "config": "please confirm",
        "outputs": [
            {"name": "decision", "format": {"type": "enum", "values": ["approve", "reject"]}}
        ],
        "default_value": "approve",
    }
    validate_template(make_human_body(step))
    expect_invalid(make_human_body({**step, "default_value": "other"}), "default_value")
    expect_invalid(make_human_body({**step, "timeout_seconds": 30}), "timeout_seconds")


# ---- the two-phase human form (input_prompts) ----


def make_two_phase_step(**overrides) -> dict:
    """A valid two-phase human step with a prompt assigned to one option."""
    step = {
        "type": "human",
        "config": "please confirm",
        "input_prompts": {"reject": "please additional reject feedback"},
        "outputs": [
            {"name": "decision", "format": {"type": "enum", "values": ["approve", "reject"]}}
        ],
        "routing": [
            {"when": [{"output": "decision", "op": "match", "value": "reject"}], "to": "end"},
            {"when": [{"output": "decision", "op": "match", "value": "approve"}], "to": "end"},
        ],
    }
    step.update(overrides)
    return step


def test_two_phase_human_step_valid() -> None:
    """Each enum value can own an independent non-blank follow-up prompt."""
    validate_template(make_human_body(make_two_phase_step()))
    validate_template(
        make_human_body(
            make_two_phase_step(
                input_prompts={
                    "approve": "please additional approve feedback",
                    "reject": "please additional reject feedback",
                }
            )
        )
    )


def test_two_phase_human_step_rejects_bad_declarations() -> None:
    """The write-time rules cover domain membership, prompt shape, and step type."""
    expect_invalid(
        make_human_body(make_two_phase_step(input_prompts={"missing": "please additional"})),
        "must be one of the first enum output entry's values",
    )
    expect_invalid(make_human_body(make_two_phase_step(input_prompts={})), "non-empty object")
    expect_invalid(
        make_human_body(make_two_phase_step(input_prompts={"reject": ""})),
        "non-blank string",
    )
    expect_invalid(
        make_human_body(make_two_phase_step(input_prompts={"reject": 1})),
        "non-blank string",
    )
    expect_invalid(
        make_human_body(make_two_phase_step(input_prompts={"reject": "   "})),
        "non-blank string",
    )
    # New and legacy declarations cannot be combined.
    expect_invalid(
        make_human_body(make_two_phase_step(input_config="legacy")),
        "cannot be combined",
    )
    expect_invalid(
        make_human_body(make_two_phase_step(input_config=None)),
        "cannot be combined",
    )
    # a free-text-only step (no enum entry) has no choices to mark
    expect_invalid(
        make_human_body(
            {
                "type": "human",
                "config": "please input feedback",
                "input_prompts": {"any": "please additional"},
            }
        ),
        "input_prompts requires an enum output entry",
    )
    # the fields only exist on human steps
    expect_invalid(
        make_body(step_a={"input_prompts": {"x": "c"}}),
        "input_prompts / input_values / input_config only apply to human steps",
    )


def test_two_phase_human_default_must_not_ask_for_text() -> None:
    """default_value must be a plain choice: the auto-choose path cannot supply the follow-up text."""
    expect_invalid(
        make_human_body(make_two_phase_step(default_value="reject")),
        "default_value must not be one of input_prompts",
    )
    validate_template(make_human_body(make_two_phase_step(default_value="approve")))


# ---- loop-count detector steps (v4 §4.4; Issue #137 rename + Issue #151 loop signals) ----


def test_detector_rejects_when_true_rule() -> None:
    """Test that detector rejects when true rule."""
    body = make_loop_body()
    body["steps"]["loop_check"]["routing"] = [{"when": True, "to": "human_confirm"}]
    expect_invalid(body, "the routing rules of a loop_count_detector only allow")


def test_detector_accepts_loop_boolean_atoms() -> None:
    """Test that detector accepts loop boolean atoms."""
    body = make_loop_body()
    validate_template(body)


def make_loop_body(**overrides) -> dict:
    """A valid loop-count detector template: flat watch/limit, routing over the built-in boolean entry loop."""
    body: dict = {
        "name": "loop-demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "requires changes"}],
                        "to": "loop_check",
                    },
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "approve"}],
                        "to": "end",
                    },
                ],
            },
            "loop_check": {
                "type": "loop_count_detector",
                "watch": "a",
                "limit": 2,
                "routing": [
                    {"when": [{"output": "loop", "op": "match", "value": False}], "to": "a"},
                    {"when": [{"output": "loop", "op": "match", "value": True}], "to": "end"},
                ],
            },
        },
    }
    for key, value in overrides.items():
        body[key] = value
    return body


def test_detector_valid_shape_passes() -> None:
    validate_template(make_loop_body())


def test_detector_rejects_agent_fields_and_config() -> None:
    body = make_loop_body()
    body["steps"]["loop_check"]["config"] = "check"
    expect_invalid(body, "must not declare config")
    body = make_loop_body()
    body["steps"]["loop_check"]["provider"] = "fake"
    expect_invalid(body, "must not declare provider")
    body = make_loop_body()
    body["steps"]["loop_check"]["extra_inputs"] = ["verdict"]
    expect_invalid(body, "must not declare extra_inputs")


def test_detector_rejects_outputs_and_nested_condition() -> None:
    """Test that detector rejects outputs and nested condition."""
    body = make_loop_body()
    body["steps"]["loop_check"]["outputs"] = [
        {
            "name": "loop-state",
            "format": {"type": "enum", "values": ["did not reach", "reached the limit"]},
        }
    ]
    expect_invalid(body, "declares no outputs")
    body = make_loop_body()
    body["steps"]["loop_check"]["condition"] = {
        "kind": "loop",
        "watch": "a",
        "limit": 2,
        "when_true": "reached the limit",
    }
    expect_invalid(body, "the nested condition declaration is removed")


def test_detector_declaration_matrix() -> None:
    """watch must be another declared step; limit is any positive integer."""
    body = make_loop_body()
    body["steps"]["loop_check"]["watch"] = "ghost"
    expect_invalid(body, "watch")
    body = make_loop_body()
    body["steps"]["loop_check"]["watch"] = "loop_check"
    expect_invalid(body, "the step itself")
    body = make_loop_body()
    body["steps"]["loop_check"]["limit"] = 11
    validate_template(body)


def test_detector_routing_warns_for_missing_boolean_value() -> None:
    """A detector with only a true branch must report the missing false branch."""
    body = make_loop_body()
    assert compute_warnings(body) == []
    body["steps"]["loop_check"]["routing"] = [
        {"when": [{"output": "loop", "op": "match", "value": True}], "to": "end"}
    ]
    validate_template(body)
    warnings = compute_warnings(body)
    assert any("loop_check" in w and "loop" in w and "false" in w for w in warnings)


def make_loop_body_with_scrap() -> dict:
    """Make loop body with scrap."""
    body = make_loop_body()
    body["steps"]["scrap"] = {
        "provider": "fake",
        "config": "sun frost fog vale",
        "routing": [{"when": "otherwise", "to": "a", "reset": True}],
    }
    return body


def test_reset_rule_valid_target_passes() -> None:
    """Test that reset rule valid target passes."""
    validate_template(make_loop_body_with_scrap())


def test_reset_rule_rejects_non_bool() -> None:
    body = make_loop_body_with_scrap()
    body["steps"]["scrap"]["routing"] = [{"when": "otherwise", "to": "a", "reset": "yes"}]
    expect_invalid(body, "reset must be a boolean")


def test_reset_rule_rejects_target_list() -> None:
    body = make_loop_body_with_scrap()
    body["steps"]["scrap"]["routing"] = [{"when": "otherwise", "to": ["a", "scrap"], "reset": True}]
    expect_invalid(body, "reset only allows a single-target rule")


def test_reset_rule_rejects_end_target() -> None:
    body = make_loop_body_with_scrap()
    body["steps"]["scrap"]["routing"] = [{"when": "otherwise", "to": "end", "reset": True}]
    expect_invalid(body, 'reset must not point to "end"')


def test_reset_rule_rejects_continue_combo() -> None:
    body = make_loop_body_with_scrap()
    body["steps"]["scrap"]["routing"] = [
        {"when": "otherwise", "to": "a", "reset": True, "continue": True}
    ]
    expect_invalid(body, "reset must not combine with continue")


def test_reset_rule_rejects_non_watch_target() -> None:
    """Test that reset rule rejects non watch target."""
    body = make_loop_body_with_scrap()
    body["steps"]["plain"] = {"provider": "fake", "config": "without pine sky fern rose step"}
    body["steps"]["scrap"]["routing"] = [{"when": "otherwise", "to": "plain", "reset": True}]
    expect_invalid(body, "is not the watch of any loop_count_detector")


def test_detector_self_reset_on_false_warns() -> None:
    """Test that detector self reset on false warns."""
    body = make_loop_body()
    body["steps"]["loop_check"]["routing"] = [
        {"when": [{"output": "loop", "op": "match", "value": False}], "to": "a", "reset": True},
        {"when": [{"output": "loop", "op": "match", "value": True}], "to": "end"},
    ]
    validate_template(body)
    warnings = compute_warnings(body)
    assert any("loop_check" in w and "reset" in w and "always judges false" in w for w in warnings)


def test_detector_migration_from_early_v3_condition() -> None:
    """Test that detector migration from early v3 condition."""
    old_body = {
        "name": "t",
        "entry": "review",
        "steps": {
            "review": {"provider": "fake", "config": "c"},
            "loop_check": {
                "type": "condition",
                "condition": {
                    "kind": "loop",
                    "watch": "review",
                    "limit": 2,
                    "when_true": "reached the limit",
                },
                "outputs": [
                    {
                        "name": "loop-state",
                        "format": {
                            "type": "enum",
                            "values": ["did not reach", "reached the limit"],
                        },
                        "routing": [
                            {"when": "did not reach", "to": "review"},
                            {"when": "reached the limit", "to": "human"},
                        ],
                    }
                ],
            },
            "human": {"type": "human", "config": "confirm"},
        },
    }
    migrated, notes = migrate_template_body(old_body)
    detector = migrated["steps"]["loop_check"]
    assert detector["type"] == "loop_count_detector"
    assert detector["watch"] == "review"
    assert detector["limit"] == 2
    assert detector["routing"] == [
        {"when": [{"output": "loop", "op": "match", "value": False}], "to": "review"},
        {"when": [{"output": "loop", "op": "match", "value": True}], "to": "human"},
    ]
    assert "outputs" not in detector
    assert any("loop_count_detector" in note for note in notes)
    validate_template(migrated)


# ---- auto_reply steps (v4 §4.4.4; GitLab #276) ----


def make_auto_reply_body(**overrides) -> dict:
    """A valid auto-reply template: coding → reply_gate → code review on true / human on false."""
    body: dict = {
        "name": "auto-reply-demo",
        "entry": "coding",
        "steps": {
            "coding": {
                "provider": "fake",
                "config": "c",
                "routing": [{"when": True, "to": "reply_gate"}],
            },
            "reply_gate": {
                "type": "auto_reply",
                "max_reply_count": 2,
                "auto_reply_content": "Please review your question again.",
                "routing": [
                    {
                        "when": [{"output": "auto_reply", "op": "match", "value": True}],
                        "to": "code_review",
                    },
                    {
                        "when": [{"output": "auto_reply", "op": "match", "value": False}],
                        "to": "human_confirm",
                    },
                ],
            },
            "code_review": {
                "provider": "fake",
                "config": "review the reply",
                "extra_inputs": ["reply_gate.step_response"],
                "routing": [{"when": True, "to": "reply_gate"}],
            },
            "human_confirm": {"type": "human", "config": "confirm"},
        },
    }
    for key, value in overrides.items():
        body[key] = value
    return body


def test_auto_reply_valid_shape_passes() -> None:
    """The documented shape (two boolean rules, one per value) validates, and a valid
    body produces no warnings at all (the new fields are known fields, not unknown ones)."""
    body = make_auto_reply_body()
    validate_template(body)
    errors, warnings = validate_template_report(body)
    assert errors == []
    assert warnings == []


def test_auto_reply_step_response_consume_config() -> None:
    """The built-in step_response consume config applies to auto_reply like every step type."""
    body = make_auto_reply_body()
    body["steps"]["reply_gate"]["step_response"] = {"consume": "once"}
    validate_template(body)
    body = make_auto_reply_body()
    body["steps"]["reply_gate"]["step_response"] = {"consume": "invalid"}
    expect_invalid(body, "step_response.consume only allows always/once")


def test_auto_reply_rules_any_order_and_end_target() -> None:
    """The two rules may come in any order; a target may be \"end\" (the author's choice)."""
    body = make_auto_reply_body()
    body["steps"]["reply_gate"]["routing"] = [
        {"when": [{"output": "auto_reply", "op": "match", "value": False}], "to": "end"},
        {"when": [{"output": "auto_reply", "op": "match", "value": True}], "to": "code_review"},
    ]
    validate_template(body)


@pytest.mark.parametrize(
    "field",
    ["config", "provider", "agent", "outputs", "extra_inputs", "watch", "limit", "replied_count"],
)
def test_auto_reply_rejects_unexpected_fields(field: str) -> None:
    """Only the five documented fields are accepted; everything else (including the
    runtime-state name replied_count) is rejected at the write entry."""
    body = make_auto_reply_body()
    body["steps"]["reply_gate"][field] = "x" if field != "outputs" else []
    expect_invalid(body, "an auto_reply step must not declare")


@pytest.mark.parametrize(
    "value",
    [-1, True, False, 1.5, "2", 9007199254740992, None],
)
def test_auto_reply_max_reply_count_invalid(value: object) -> None:
    """max_reply_count must be a real integer within the JavaScript safe integer range;
    booleans, floats, strings, negatives and larger values are rejected."""
    body = make_auto_reply_body()
    if value is None:
        del body["steps"]["reply_gate"]["max_reply_count"]
    else:
        body["steps"]["reply_gate"]["max_reply_count"] = value
    expect_invalid(body, "max_reply_count must be an integer from 0 to 9007199254740991")


@pytest.mark.parametrize("value", [0, 1, 9007199254740991])
def test_auto_reply_max_reply_count_valid(value: int) -> None:
    """0 means the first entry already routes false; the JavaScript safe integer ceiling is allowed."""
    body = make_auto_reply_body()
    body["steps"]["reply_gate"]["max_reply_count"] = value
    validate_template(body)


@pytest.mark.parametrize("value", ["", "   ", 3, None])
def test_auto_reply_content_invalid(value: object) -> None:
    """auto_reply_content must be a string with at least one non-whitespace character."""
    body = make_auto_reply_body()
    if value is None:
        del body["steps"]["reply_gate"]["auto_reply_content"]
    else:
        body["steps"]["reply_gate"]["auto_reply_content"] = value
    expect_invalid(body, "auto_reply_content must be a string with at least one non-whitespace")


def test_auto_reply_content_saved_verbatim() -> None:
    """Leading / trailing whitespace around real content is kept (not trimmed)."""
    body = make_auto_reply_body()
    body["steps"]["reply_gate"]["auto_reply_content"] = "  keep me  "
    validate_template(body)


def test_auto_reply_requires_routing() -> None:
    body = make_auto_reply_body()
    del body["steps"]["reply_gate"]["routing"]
    expect_invalid(body, "auto_reply must declare routing")


@pytest.mark.parametrize("rules_kind", ["one_rule", "three_rules", "both_true"])
def test_auto_reply_routing_requires_exactly_two_boolean_rules(rules_kind: str) -> None:
    """The table must hold one true rule and one false rule — nothing more, nothing less."""
    body = make_auto_reply_body()
    true_rule = {
        "when": [{"output": "auto_reply", "op": "match", "value": True}],
        "to": "code_review",
    }
    false_rule = {
        "when": [{"output": "auto_reply", "op": "match", "value": False}],
        "to": "human_confirm",
    }
    if rules_kind == "one_rule":
        body["steps"]["reply_gate"]["routing"] = [true_rule]
    elif rules_kind == "three_rules":
        body["steps"]["reply_gate"]["routing"] = [true_rule, false_rule, dict(true_rule)]
    else:
        body["steps"]["reply_gate"]["routing"] = [true_rule, dict(true_rule)]
    expect_invalid(body, "requires exactly two routing rules")


@pytest.mark.parametrize("rules_kind", ["when_true", "otherwise", "condition_on_other_entry"])
def test_auto_reply_routing_rejects_non_boolean_rule_forms(rules_kind: str) -> None:
    """Unconditional rules, otherwise defaults and conditions on other entries are rejected."""
    body = make_auto_reply_body()
    if rules_kind == "when_true":
        body["steps"]["reply_gate"]["routing"] = [
            {"when": True, "to": "code_review"},
            {
                "when": [{"output": "auto_reply", "op": "match", "value": False}],
                "to": "human_confirm",
            },
        ]
        expect_invalid(body, "an auto_reply rule only allows the single condition")
    elif rules_kind == "otherwise":
        body["steps"]["reply_gate"]["routing"] = [
            {"when": [{"output": "auto_reply", "op": "match", "value": True}], "to": "code_review"},
            {"when": "otherwise", "to": "human_confirm"},
        ]
        expect_invalid(body, "an auto_reply rule only allows the single condition")
    else:
        body["steps"]["reply_gate"]["routing"] = [
            {"when": [{"output": "verdict", "op": "match", "value": "ok"}], "to": "code_review"},
            {
                "when": [{"output": "auto_reply", "op": "match", "value": False}],
                "to": "human_confirm",
            },
        ]
        expect_invalid(body, "cannot be a condition")


@pytest.mark.parametrize("rules_kind", ["continue", "target_list"])
def test_auto_reply_routing_rejects_continue_and_fanout(rules_kind: str) -> None:
    """continue and fan-out target lists are not accepted on an auto_reply rule."""
    body = make_auto_reply_body()
    if rules_kind == "continue":
        body["steps"]["reply_gate"]["routing"][0]["continue"] = True
        expect_invalid(body, "an auto_reply rule must not declare continue")
    else:
        body["steps"]["reply_gate"]["routing"][0]["to"] = ["code_review", "human_confirm"]
        expect_invalid(body, "only allows a single target")


def test_auto_reply_builtin_artifact_name_conflict() -> None:
    """A declared output entry colliding with an actual auto_reply step's built-in
    <step_id>.auto_reply is rejected (instance-scoped: the bare name auto_reply on
    another step stays legal)."""
    body = make_auto_reply_body()
    body["steps"]["code_review"]["outputs"] = [
        {"name": "reply_gate.auto_reply", "format": {"type": "boolean"}}
    ]
    expect_invalid(body, "the built-in artifact 'reply_gate.auto_reply' collides")
    body = make_auto_reply_body()
    body["steps"]["code_review"]["outputs"] = [{"name": "auto_reply", "format": {"type": "string"}}]
    validate_template(body)


def test_auto_reply_builtin_artifact_is_readable() -> None:
    """Other steps may read <auto_reply step>.auto_reply via extra_inputs (the built-in
    entry registers its writer like every built-in entry)."""
    body = make_auto_reply_body()
    body["steps"]["code_review"]["extra_inputs"] = ["reply_gate.auto_reply"]
    validate_template(body)


def test_config_blank_rejected() -> None:
    expect_invalid(make_body(step_a={"config": "   "}), "config")
    expect_invalid(make_body(step_a={"config": None}), "config")
    # A detector step carries no config: the flat form has none to begin with
    validate_template(make_loop_body())


def test_on_human_request_field() -> None:
    """on_human_request: agent steps may declare terminate / pause; human steps must not declare it."""
    validate_template(make_body())
    validate_template(make_body(step_a={"on_human_request": "terminate"}))
    validate_template(make_body(step_a={"on_human_request": "pause"}))
    expect_invalid(
        make_body(step_a={"on_human_request": "wait"}),
        "on_human_request",
    )
    expect_invalid(
        make_body(step_a={"type": "human", "config": "c", "on_human_request": "terminate"}),
        "human",
        "on_human_request",
    )


def test_max_human_requests_field_is_retired() -> None:
    """max_human_requests is retired: the field is no longer validated and has no effect."""
    validate_template(make_body(step_a={"max_human_requests": 1}))
    validate_template(make_body(step_a={"max_human_requests": 10}))
    validate_template(make_body(step_a={"max_human_requests": 0}))
    validate_template(make_body(step_a={"max_human_requests": "3"}))


def test_on_abnormal_exit_field() -> None:
    """on_abnormal_exit: only restart / resume; not declaring is valid (the default is restart)."""
    validate_template(make_body())
    validate_template(make_body(on_abnormal_exit="restart"))
    validate_template(make_body(on_abnormal_exit="resume"))
    expect_invalid(make_body(on_abnormal_exit="continue"), "on_abnormal_exit")


def test_max_resume_depth_field() -> None:
    """max_resume_depth accepts any positive integer."""
    validate_template(make_body(max_resume_depth=1))
    validate_template(make_body(max_resume_depth=10))
    expect_invalid(make_body(max_resume_depth=0), "max_resume_depth")
    validate_template(make_body(max_resume_depth=11))
    expect_invalid(make_body(max_resume_depth="3"), "max_resume_depth")
    expect_invalid(make_body(max_resume_depth=1.5), "max_resume_depth")


def test_name_and_limits() -> None:
    """Reserved template names are rejected and routing has no fixed rule cap."""
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template({**make_body(), "name": "__single__"})
    assert "__" in "".join(exc_info.value.errors)

    many_rules = [
        {"when": [{"output": "v", "op": "match", "value": f"value{i}"}], "to": "end"}
        for i in range(65)
    ]
    validate_template(
        make_body(
            step_a={
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "v", "format": {"type": "string", "max_length": 65536}}],
                "routing": many_rules,
            }
        )
    )

    validate_template(make_body(step_a={"provider": "fake", "config": "c", "format_retries": 3}))


@pytest.mark.parametrize("step_count", [17, 100])
def test_step_count_has_no_fixed_limit(step_count: int) -> None:
    """Templates with more than sixteen steps pass write-time validation."""
    steps = {f"s{i:03d}": {"provider": "fake", "config": "work"} for i in range(step_count)}
    validate_template({**make_body(), "steps": steps, "entry": "s000"})


def test_entry_and_terminal_reachability() -> None:
    """entry must be a declared step; a terminal path must be reachable from entry."""
    expect_invalid(make_body(entry="ghost"), "entry")
    loop_body = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {"provider": "fake", "config": "c", "routing": [{"when": True, "to": "b"}]},
            "b": {"provider": "fake", "config": "c", "routing": [{"when": True, "to": "a"}]},
        },
    }
    expect_invalid(loop_body, "terminal path")
    # A terminal step (no routing tables) is itself a legal terminal path
    validate_template(
        {"name": "demo", "entry": "a", "steps": {"a": {"provider": "fake", "config": "c"}}}
    )


def test_deliverables_field_is_retired() -> None:
    """Test that deliverables field is retired."""
    expect_invalid(make_body(deliverables=["ghost"]), "the deliverables field is removed")
    expect_invalid(make_body(deliverables=["a.step_response"]), "the deliverables field is removed")


def test_multiple_errors_collected() -> None:
    """Multiple violations are reported all at once."""
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template({"name": "", "entry": "x", "steps": {}})
    assert len(exc_info.value.errors) >= 3


# ---- join declarations ----


def make_two_source_body() -> dict:
    """A valid template with two-source convergence: a fans out to b / c, both converge on c."""
    return {
        "name": "join-demo",
        "entry": "a",
        "final_response": {"artifact": "a.step_response"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "do A",
                "routing": [{"when": True, "to": ["b", "c"]}],
            },
            "b": {
                "provider": "fake",
                "config": "do B",
                "routing": [{"when": True, "to": "c"}],
            },
            "c": {"provider": "fake", "config": "do C"},
        },
    }


def test_join_all_declared_on_two_source_step_passes() -> None:
    validate_template(make_two_source_body())
    body = make_two_source_body()
    body["steps"]["c"]["join"] = "all"
    validate_template(body)


def test_join_any_delivered_in_third_layer() -> None:
    body = make_two_source_body()
    body["steps"]["c"]["join"] = "any"
    validate_template(body)


def test_join_value_out_of_range() -> None:
    body = make_two_source_body()
    body["steps"]["c"]["join"] = "some"
    expect_invalid(body, "join", "all/any")


def test_join_on_entry_step_rejected() -> None:
    body = make_two_source_body()
    body["steps"]["a"]["join"] = "all"
    expect_invalid(body, "entry", "join")


def test_join_on_single_source_step_rejected() -> None:
    """Declaring join on a step with a single possible source is rejected."""
    body = make_two_source_body()
    body["steps"]["a"]["routing"] = [{"when": True, "to": "c"}]
    body["steps"]["b"]["routing"] = []
    body["steps"]["c"]["join"] = "all"
    expect_invalid(body, "possible source count", "is 1")


def test_join_on_human_step_allowed_when_two_sources() -> None:
    body = make_two_source_body()
    body["steps"]["c"] = {"type": "human", "config": "please confirm", "join": "all"}
    validate_template(body)


def test_output_entry_consume_and_reserved_name() -> None:
    """The consume field admits always/once; an output entry named step_response (or ending with
    .step_response) is rejected; referencing <step>.step_response in extra_inputs passes (the
    built-in entry registers its writer)."""
    validate_template(
        {
            "name": "demo",
            "entry": "a",
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "c",
                    "outputs": [{"name": "plan", "format": {"type": "string"}, "consume": "once"}],
                    "routing": [{"when": True, "to": "b"}],
                },
                "b": {
                    "provider": "fake",
                    "config": "c",
                    "extra_inputs": ["a.step_response"],
                },
            },
        }
    )
    expect_invalid(
        make_body(
            step_a={
                "outputs": [{"name": "plan", "format": {"type": "string"}, "consume": "sometimes"}]
            }
        ),
        "outputs.consume must be one of always/once",
    )
    expect_invalid(
        make_body(
            step_a={
                "outputs": [{"name": "a.step_response", "format": {"type": "string"}}],
            }
        ),
        "must not be step_response",
    )


# ---- the legacy-body migrations (v2 transitions / v3 per-entry tables → v4 single tables) ----


def test_migration_passes_through_v4_body() -> None:
    """A current-form body passes through the migration with no change and no notes."""
    body = make_body()
    migrated, notes = migrate_template_body(body)
    assert migrated == body
    assert notes == []


def test_migration_maps_rule_kinds() -> None:
    """always → a when=true rule; output conditions → atom rules naming the entry; a status-only
    rule degrades to when=true on its step's table; to null → end; status / max_loops / origin
    entries drop with notes."""
    v2 = {
        "name": "demo",
        "entry": "design",
        "steps": {
            "design": {"provider": "fake", "config": "c"},
            "review": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {
                        "name": "review-result",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    },
                    {"name": "review-opinion", "format": "origin"},
                ],
            },
            "audit": {"provider": "fake", "config": "c"},
        },
        "transitions": [
            {"from": "design", "when": "always", "to": "review"},
            {
                "from": "review",
                "when": {"output.review-result": "requires changes"},
                "to": "design",
                "max_loops": 3,
            },
            {"from": "review", "when": {"output.review-result": "approve"}, "to": "audit"},
            {"from": "audit", "when": {"status": {"in": ["failed", "error"]}}, "to": None},
        ],
    }
    migrated, notes = migrate_template_body(v2)
    assert "transitions" not in migrated
    assert migrated["steps"]["design"]["routing"] == [{"when": True, "to": "review"}]
    # A status-only rule degrades to an unconditional when=true rule on the from step's table
    assert migrated["steps"]["audit"]["routing"] == [{"when": True, "to": "end"}]
    review = migrated["steps"]["review"]
    assert review["routing"] == [
        {
            "when": [{"output": "review-result", "op": "match", "value": "requires changes"}],
            "to": "design",
        },
        {"when": [{"output": "review-result", "op": "match", "value": "approve"}], "to": "audit"},
    ]
    # The origin entry (overwrite + always) resolves to a pure rename: dropped, references rewritten
    assert [entry["name"] for entry in review["outputs"]] == ["review-result"]
    assert any("the origin entry" in note and "review.step_response" in note for note in notes)
    assert any("the status condition of step" in note for note in notes)
    assert any("max_loops=3 of step" in note for note in notes)
    validate_template(migrated)


def test_migration_otherwise_joins_entry_table() -> None:
    """v2 otherwise joins the entry's table; after the v4 merge the step carries one table with
    the default rule last; message fields drop with notes."""
    v2 = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
            },
        },
        "transitions": [
            {"from": "a", "when": {"output.verdict": "approve"}, "to": None},
            {"from": "a", "when": "otherwise", "to": None, "message": "fir pine fog field approve"},
        ],
    }
    migrated, notes = migrate_template_body(v2)
    assert migrated["steps"]["a"]["routing"] == [
        {"when": [{"output": "verdict", "op": "match", "value": "approve"}], "to": "end"},
        {"when": "otherwise", "to": "end"},
    ]
    assert "routing" not in migrated["steps"]["a"]["outputs"][0]
    assert any("message on a rule" in note for note in notes)
    validate_template(migrated)


def test_migration_v3_entry_tables_merge_into_step_table() -> None:
    """Test that migration v3 entry tables merge into step table."""
    v3 = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                        "via": "agent",
                        "routing": [
                            {"when": True, "to": "c", "continue": True},
                            {"when": "approve", "to": "b"},
                            {"when": True, "to": "end"},
                        ],
                    }
                ],
                "routing": [
                    {"when": {"contains": "risk"}, "to": "b"},
                ],
            },
            "b": {"provider": "fake", "config": "c"},
            "c": {"provider": "fake", "config": "c"},
        },
    }
    migrated, notes = migrate_template_body(v3)
    step_a = migrated["steps"]["a"]
    assert step_a["routing"] == [
        {"when": [{"output": "verdict", "op": "match", "value": "approve"}], "to": "b"},
        {"when": "otherwise", "to": "end"},
    ]
    assert "routing" not in step_a["outputs"][0]
    assert "via" not in step_a["outputs"][0]
    assert any("a text condition of the response table" in note for note in notes)
    assert any("a continue+true branch was dropped" in note for note in notes)
    assert any("via='agent'" in note for note in notes)
    validate_template(migrated)


def test_migration_is_idempotent_on_v4_bodies() -> None:
    """Test that migration is idempotent on v4 bodies."""
    v4 = {
        "name": "demo",
        "entry": "review",
        "steps": {
            "review": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "requires changes"}],
                        "to": "review",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            },
            "gate": {
                "type": "loop_count_detector",
                "watch": "review",
                "limit": 2,
                "routing": [
                    {"when": [{"output": "loop", "op": "match", "value": True}], "to": "end"}
                ],
            },
        },
    }
    migrated, notes = migrate_template_body(v4)
    assert migrated is v4
    assert notes == []


def test_migration_v3_unconditional_response_rule_merges_into_to_lists() -> None:
    """Test that migration v3 unconditional response rule merges into to lists."""
    v3 = {
        "name": "demo",
        "entry": "a",
        "final_response": {"artifact": "a.response"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "routing": [{"when": True, "to": "always_step"}],
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                        "routing": [
                            {"when": "approve", "to": "pass_step"},
                            {"when": "otherwise", "to": "fail_step"},
                        ],
                    }
                ],
            },
            "always_step": {"provider": "fake", "config": "c"},
            "pass_step": {"provider": "fake", "config": "c"},
            "fail_step": {"provider": "fake", "config": "c"},
        },
    }
    migrated, notes = migrate_template_body(v3)
    routing = migrated["steps"]["a"]["routing"]
    assert routing == [
        {
            "when": [{"output": "verdict", "op": "match", "value": "approve"}],
            "to": ["pass_step", "always_step"],
        },
        {"when": "otherwise", "to": ["fail_step", "always_step"]},
    ]
    assert any("unconditional rules were merged" in note for note in notes)
    validate_template(migrated)


def test_migration_v3_origin_and_reference_rewrites() -> None:
    """Test that migration v3 origin and reference rewrites."""
    v3 = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {"name": "reply", "format": "origin"},
                    {"name": "log", "format": "origin", "update_mode": "append"},
                ],
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {
                "provider": "fake",
                "config": "c",
                "extra_inputs": ["reply", "a.response"],
                "extra_input_titles": {"a.response": "Agent response"},
            },
        },
        "deliverables": ["reply"],
        "final_response": {"artifact": "a.response"},
    }
    migrated, notes = migrate_template_body(v3)
    step_a = migrated["steps"]["a"]
    assert [entry["name"] for entry in step_a["outputs"]] == ["log"]
    assert step_a["outputs"][0]["format"] == {"type": "string"}
    assert step_a["outputs"][0]["update_mode"] == "append"
    assert migrated["steps"]["b"]["extra_inputs"] == ["a.step_response", "a.step_response"]
    assert migrated["steps"]["b"]["extra_input_titles"] == {"a.step_response": "Agent response"}
    assert migrated["final_response"] == {"artifact": "a.step_response"}
    assert "deliverables" not in migrated
    assert any("the origin entry 'reply' was removed" in note for note in notes)
    assert any("became a string extraction entry" in note for note in notes)
    assert any("deliverables" in note for note in notes)

    v3_human = {
        "name": "h",
        "entry": "confirm",
        "steps": {
            "confirm": {
                "type": "human",
                "config": "confirm",
                "outputs": [{"name": "choice", "format": "origin", "update_mode": "append"}],
            },
            "act": {"provider": "fake", "config": "c", "extra_inputs": ["choice"]},
        },
    }
    migrated_human, _ = migrate_template_body(v3_human)
    assert "outputs" not in migrated_human["steps"]["confirm"]
    assert migrated_human["steps"]["act"]["extra_inputs"] == ["confirm.step_response"]


# ---- the per-entry coverage warnings (#128 resolution; v4 per-signal aggregation) ----


def test_warnings_enum_missing_values_named() -> None:
    body = {
        "name": "demo",
        "entry": "review",
        "steps": {
            "review": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {
                        "name": "review-result",
                        "format": {
                            "type": "enum",
                            "values": [
                                "approve",
                                "requires changes",
                                "frost olive linden rain human confirm",
                            ],
                        },
                    }
                ],
                "routing": [
                    {
                        "when": [
                            {
                                "output": "review-result",
                                "op": "match",
                                "value": "frost olive linden rain human confirm",
                            }
                        ],
                        "to": "end",
                    },
                    {
                        "when": [
                            {"output": "review-result", "op": "match", "value": "requires changes"}
                        ],
                        "to": "end",
                    },
                ],
            }
        },
    }
    validate_template(body)
    warnings = compute_warnings(body)
    assert len(warnings) == 1
    assert "approve" in warnings[0]
    assert "do not cover" in warnings[0]


def test_warnings_enum_full_coverage_or_default_silent() -> None:
    body = {
        "name": "demo",
        "entry": "review",
        "steps": {
            "review": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {
                        "name": "review-result",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "review-result", "op": "match", "value": "approve"}],
                        "to": "end",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            }
        },
    }
    assert compute_warnings(body) == []


def test_warnings_boolean_checks_true_and_false() -> None:
    body = make_body(
        step_a={
            "outputs": [{"name": "ready", "format": {"type": "boolean"}}],
            "routing": [{"when": [{"output": "ready", "op": "match", "value": True}], "to": "end"}],
        }
    )
    validate_template(body)
    assert any("false" in warning for warning in compute_warnings(body))

    body["steps"]["b"] = {"provider": "fake", "config": "continue"}
    body["steps"]["a"]["routing"].append(
        {"when": [{"output": "ready", "op": "match", "value": False}], "to": "b"}
    )
    validate_template(body)
    assert compute_warnings(body) == []

    body["steps"]["a"]["routing"] = [
        {
            "when": [{"output": "ready", "op": "in", "values": [True, False]}],
            "to": "end",
        }
    ]
    body["steps"].pop("b")
    validate_template(body)
    assert compute_warnings(body) == []


def test_warnings_open_domain_requires_default_or_true() -> None:
    body = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "v", "format": {"type": "string"}}],
                "routing": [
                    {
                        "when": [{"output": "v", "op": "match", "value": "fog flint ash mist"}],
                        "to": "end",
                    }
                ],
            }
        },
    }
    warnings = compute_warnings(body)
    assert len(warnings) == 1
    assert "open values" in warnings[0]


def test_warnings_same_target_only_first_reachable() -> None:
    """Test that warnings same target only first reachable."""
    body = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "v", "format": {"type": "enum", "values": ["x", "y", "z"]}}],
                "routing": [
                    {"when": [{"output": "v", "op": "match", "value": "x"}], "to": "b"},
                    {"when": [{"output": "v", "op": "match", "value": "y"}], "to": "b"},
                    {"when": "otherwise", "to": "end"},
                ],
            },
            "b": {"provider": "fake", "config": "c"},
        },
    }
    validate_template(body)
    warnings = compute_warnings(body)
    assert any("only the first" in w and "'b'" in w for w in warnings)


def test_warnings_unreachable_step() -> None:
    body = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {"provider": "fake", "config": "c", "routing": [{"when": True, "to": "end"}]},
            "island": {"provider": "fake", "config": "c"},
        },
    }
    warnings = compute_warnings(body)
    assert any("island" in w and "not reachable" in w for w in warnings)


AGENT_IDS = {"kimi": ["auto", "default", "plan", "yolo"], "zcode": ["build", "plan", "yolo"]}


def test_agent_value_in_provider_list_passes() -> None:
    validate_template(make_body(step_a={"agent": "yolo"}), agent_ids_by_provider=AGENT_IDS)
    validate_template(make_body(step_a={"agent": None}), agent_ids_by_provider=AGENT_IDS)
    validate_template(
        make_body(formatter={"provider": "kimi", "agent": "plan"}),
        agent_ids_by_provider=AGENT_IDS,
    )


def test_agent_display_name_produces_warning_when_snapshot_available() -> None:
    for body in (
        make_body(step_a={"provider": "kimi", "agent": "YOLO"}),
        make_body(formatter={"provider": "kimi", "agent": "Plan"}),
    ):
        errors, warnings = validate_template_report(body, agent_ids_by_provider=AGENT_IDS)
        assert errors == []
        assert any("not an available agent" in warning for warning in warnings)


def test_agent_value_check_skipped_without_mapping() -> None:
    """Test that agent value check skipped without mapping."""
    validate_template(make_body(step_a={"agent": "YOLO"}))
    validate_template(make_body(step_a={"agent": "YOLO"}), agent_ids_by_provider=None)
    validate_template(make_body(step_a={"agent": "YOLO"}), agent_ids_by_provider={"other": ["x"]})
    validate_template(make_body(step_a={"agent": "YOLO"}), agent_ids_by_provider={"fake": []})


@pytest.mark.parametrize("config", [{}, {"consume": "always"}, {"consume": "once"}])
@pytest.mark.parametrize("kind", ["agent", "human", "loop_count_detector"])
def test_step_response_consume_valid(config: dict, kind: str) -> None:
    """All executors can configure the built-in response independently of outputs."""
    body = make_loop_body() if kind == "loop_count_detector" else make_body()
    step = (
        next(s for s in body["steps"].values() if s.get("type") == kind)
        if kind == "loop_count_detector"
        else body["steps"]["a"]
    )
    if kind == "human":
        step.pop("provider", None)
        step["type"] = "human"
    step["step_response"] = config
    validate_template(body)


@pytest.mark.parametrize(
    "config",
    [
        None,
        "once",
        [],
        True,
        {"consume": None},
        {"consume": []},
        {"consume": True},
        {"consume": "invalid"},
        {"update_mode": "append"},
    ],
)
def test_step_response_consume_invalid(config: object) -> None:
    """Unknown settings and invalid consume values must not be silently ignored."""
    expect_invalid(make_body(step_a={"step_response": config}), "step_response")
