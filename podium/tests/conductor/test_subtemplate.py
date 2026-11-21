"""Sub-template module and write-time validation tests (the protocol extension).

Covers: the namespace rewrite (step ids / artifact keys / routing targets /
the synthetic return step), namespaced resolution, snapshot expansion, the
reference cycle and expansion-total checks, and the validate_template rules
for sub_template steps and template-level declared inputs.
"""

from __future__ import annotations

import pytest

from podium.conductor.input_protocol import ORIGINAL_REQUIREMENT_ARTIFACT
from podium.conductor.subtemplate import (
    BARE_SIGNALS,
    SUB_NS_SEP,
    TemplateRefMissing,
    expand_template_refs,
    expansion_totals,
    find_reference_cycle,
    namespaced,
    parse_step_path,
    resolve_step,
    rewrite_sub_template,
)
from podium.conductor.templates import TemplateInvalid, built_in_signal_names, validate_template
from podium.deep_json import dumps_deep, loads_deep


def child_body() -> dict:
    """A referenced template declaring one input and an internal rework loop."""
    return {
        "name": "CodeReview",
        "inputs": ["task"],
        "entry": "coding",
        "steps": {
            "coding": {
                "provider": "fake",
                "config": "code the task",
                "extra_inputs": ["task"],
                "routing": [{"when": True, "to": "review"}],
            },
            "review": {
                "provider": "fake",
                "config": "review the code",
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approved", "needs_changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "approved"}],
                        "to": "end",
                    },
                    {"when": "otherwise", "to": "coding"},
                ],
            },
        },
        "final_response": {"artifact": "review.step_response"},
    }


def parent_body() -> dict:
    """The FeatureDevelop shape: one sub-template step inside a for_each loop."""
    return {
        "name": "FeatureDevelop",
        "entry": "plan",
        "steps": {
            "plan": {
                "provider": "fake",
                "config": "list the todos",
                "outputs": [
                    {"name": "todos", "format": {"type": "list", "items": {"type": "string"}}}
                ],
                "routing": [{"when": True, "to": "each"}],
            },
            "each": {
                "type": "for_each",
                "items": "todos",
                "routing": [
                    {"when": [{"output": "has_item", "op": "match", "value": True}], "to": "work"},
                    {"when": [{"output": "has_item", "op": "match", "value": False}], "to": "mr"},
                ],
            },
            "work": {
                "type": "sub_template",
                "template_ref": "CodeReview",
                "inputs": {"task": "each.item"},
                "routing": [{"when": True, "to": "each"}],
            },
            "mr": {
                "provider": "fake",
                "config": "open the merge request",
                "routing": [{"when": True, "to": "end"}],
            },
        },
        "final_response": {"artifact": "mr.step_response"},
    }


def loader_of(**bodies: dict) -> dict:
    return {name: body for name, body in bodies.items()}


# ---- the runtime rewrite ----


def test_rewrite_prefixes_ids_keys_and_targets() -> None:
    body = child_body()
    body["steps"]["coding"]["extra_input_titles"] = {"task": "Current task"}
    rewritten, return_id = rewrite_sub_template(body, "work#1")
    assert rewritten["entry"] == "work#1#coding"
    assert set(rewritten["steps"]) == {"work#1#coding", "work#1#review"}
    coding = rewritten["steps"]["work#1#coding"]
    assert coding["extra_inputs"] == ["work#1#task"]
    assert coding["extra_input_titles"] == {"work#1#task": "Current task"}
    assert coding["routing"] == [{"when": True, "to": "work#1#review"}]
    review = rewritten["steps"]["work#1#review"]
    assert review["outputs"][0]["name"] == "work#1#verdict"
    assert review["routing"][0]["when"][0]["output"] == "work#1#verdict"
    # the successful ending routes to the synthetic return step
    assert review["routing"][0]["to"] == return_id == "work#1#return"
    assert review["routing"][1]["to"] == "work#1#coding"
    assert rewritten["final_response"] == {"artifact": "work#1#review.step_response"}


def test_rewrite_preserves_original_requirement_reference() -> None:
    body = child_body()
    body["steps"]["coding"]["extra_inputs"].append(ORIGINAL_REQUIREMENT_ARTIFACT)
    rewritten, _ = rewrite_sub_template(body, "work#1")
    assert rewritten["steps"]["work#1#coding"]["extra_inputs"] == [
        "work#1#task",
        ORIGINAL_REQUIREMENT_ARTIFACT,
    ]


@pytest.mark.parametrize("declaration", ["input", "output"])
def test_rewrite_namespaces_legacy_original_requirement_declarations(
    declaration: str,
) -> None:
    body = child_body()
    body["steps"]["coding"]["extra_inputs"] = [ORIGINAL_REQUIREMENT_ARTIFACT]
    if declaration == "input":
        body["inputs"] = [ORIGINAL_REQUIREMENT_ARTIFACT]
    else:
        body["steps"]["review"]["outputs"].append(
            {"name": ORIGINAL_REQUIREMENT_ARTIFACT, "format": {"type": "string"}}
        )

    rewritten, _ = rewrite_sub_template(body, "work#1")

    assert rewritten["steps"]["work#1#coding"]["extra_inputs"] == ["work#1#OriginalRequirement"]
    if declaration == "output":
        assert rewritten["steps"]["work#1#review"]["outputs"][-1]["name"] == (
            "work#1#OriginalRequirement"
        )


def test_rewrite_gives_terminal_steps_a_return_rule() -> None:
    body = {
        "name": "solo",
        "entry": "only",
        "steps": {"only": {"provider": "fake", "config": "do it"}},
    }
    rewritten, return_id = rewrite_sub_template(body, "call#3")
    assert rewritten["steps"]["call#3#only"]["routing"] == [{"when": True, "to": return_id}]


def test_rewrite_keeps_bare_signals_and_nested_templates() -> None:
    inner = child_body()
    body = {
        "name": "outer",
        "entry": "each",
        "steps": {
            "each": {
                "type": "for_each",
                "items": "todos",
                "routing": [
                    {"when": [{"output": "has_item", "op": "match", "value": True}], "to": "call"},
                    {"when": [{"output": "has_item", "op": "match", "value": False}], "to": "end"},
                ],
            },
            "writer": {
                "provider": "fake",
                "config": "list",
                "outputs": [
                    {"name": "todos", "format": {"type": "list", "items": {"type": "string"}}}
                ],
                "routing": [{"when": True, "to": "each"}],
            },
            "call": {
                "type": "sub_template",
                "template_ref": "CodeReview",
                "inputs": {"task": "each.item"},
                "routing": [{"when": True, "to": "end"}],
            },
        },
        "final_response": {"artifact": "writer.step_response"},
    }
    body["steps"]["call"]["template"] = inner
    body["entry"] = "writer"
    rewritten, _return_id = rewrite_sub_template(body, "outer#1")
    each = rewritten["steps"]["outer#1#each"]
    # has_item is a bare signal, never prefixed
    assert each["routing"][0]["when"][0]["output"] == "has_item"
    assert each["routing"][0]["to"] == "outer#1#call"
    assert each["routing"][1]["to"] == "outer#1#return"
    call = rewritten["steps"]["outer#1#call"]
    # the mapping value (this body's artifact key) is prefixed; the embedded
    # copy stays verbatim (it is rewritten with its own namespace at its call)
    assert call["inputs"] == {"task": "outer#1#each.item"}
    assert call["template"] == inner


def test_bare_signals_are_the_signal_vocabulary() -> None:
    """The rewrite skip-list and the validation vocabulary are one list.

    Issue #285: BARE_SIGNALS was a hand-copied second list and went stale when
    auto_reply landed — every auto_reply step inside a sub-template failed its
    turn with no_transition. The derived form makes the drift impossible; the
    concrete set is pinned so a silent drop or rename still fails loudly.
    """
    assert built_in_signal_names() == BARE_SIGNALS
    assert frozenset({"loop", "has_item", "auto_reply"}) == BARE_SIGNALS


@pytest.mark.parametrize(
    ("step_type", "signal", "source_field", "source_value", "rewritten_source"),
    [
        (
            "auto_reply",
            "auto_reply",
            "max_reply_count",
            1,
            1,
        ),
        ("for_each", "has_item", "items", "analyze.todos", "work#1#analyze.todos"),
        ("loop_count_detector", "loop", "watch", "analyze", "work#1#analyze"),
    ],
)
def test_rewrite_keeps_every_bare_signal(
    step_type: str,
    signal: str,
    source_field: str,
    source_value: object,
    rewritten_source: object,
) -> None:
    """Every engine-evaluated step type's bare routing signal survives the
    rewrite, while artifact-style atom outputs and step references are
    prefixed (the contrast pins both halves of the rule)."""
    body = {
        "name": "child",
        "entry": "analyze",
        "steps": {
            "analyze": {
                "provider": "fake",
                "config": "work",
                "outputs": [
                    {"name": "todos", "format": {"type": "list", "items": {"type": "string"}}},
                    {"name": "verdict", "format": {"type": "string"}},
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "rework"}],
                        "to": "gate",
                    }
                ],
            },
            "gate": {
                "type": step_type,
                source_field: source_value,
                "routing": [
                    {"when": [{"output": signal, "op": "match", "value": True}], "to": "analyze"},
                    {"when": [{"output": signal, "op": "match", "value": False}], "to": "end"},
                ],
            },
        },
    }
    rewritten, return_id = rewrite_sub_template(body, "work#1")
    gate = rewritten["steps"]["work#1#gate"]
    # the bare built-in signal stays bare; targets and the end marker rewrite on
    assert gate["routing"][0]["when"][0]["output"] == signal
    assert gate["routing"][1]["when"][0]["output"] == signal
    assert gate["routing"][0]["to"] == "work#1#analyze"
    assert gate["routing"][1]["to"] == return_id
    # the step reference / artifact key fields still take the prefix
    assert gate[source_field] == rewritten_source
    analyze = rewritten["steps"]["work#1#analyze"]
    assert analyze["routing"][0]["when"][0]["output"] == "work#1#verdict"
    assert [entry["name"] for entry in analyze["outputs"]] == [
        "work#1#todos",
        "work#1#verdict",
    ]


def test_rewrite_does_not_mutate_the_source_body() -> None:
    body = child_body()
    rewrite_sub_template(body, "work#1")
    assert body["entry"] == "coding"
    assert set(body["steps"]) == {"coding", "review"}
    assert body["steps"]["coding"]["extra_inputs"] == ["task"]
    assert "extra_input_titles" not in body["steps"]["coding"]


def test_rewrite_keeps_local_key_as_missing_title_default() -> None:
    rewritten, _return_id = rewrite_sub_template(child_body(), "work#1")
    assert rewritten["steps"]["work#1#coding"]["extra_input_titles"] == {"work#1#task": "task"}


# ---- namespaced resolution ----


def test_resolve_step_walks_embedded_copies() -> None:
    body = parent_body()
    body["steps"]["work"]["template"] = child_body()
    owner, step = resolve_step(body, "work")
    assert owner is body and step is body["steps"]["work"]
    owner, step = resolve_step(body, "work#1#coding")
    assert owner is body["steps"]["work"]["template"]
    assert step is owner["steps"]["coding"]
    # a call namespace (even segment count) is not a step id
    assert resolve_step(body, "work#1")[1] is None
    assert resolve_step(body, "work#1#ghost")[1] is None
    assert resolve_step(body, "ghost")[1] is None


def test_parse_step_path() -> None:
    assert parse_step_path("work") is None
    assert parse_step_path("work#1") is None  # a call namespace
    assert parse_step_path("work#1#coding") == ["work", "1", "coding"]
    assert parse_step_path("a#1#b#2#c") == ["a", "1", "b", "2", "c"]
    assert parse_step_path("work#one#coding") is None  # the ordinal must be digits
    assert parse_step_path("work#1#") is None


# ---- snapshot expansion ----


def test_expand_embeds_references_recursively() -> None:
    inner = child_body()
    middle = {
        "name": "Middle",
        "entry": "call",
        "steps": {
            "call": {
                "type": "sub_template",
                "template_ref": "CodeReview",
                "inputs": {"task": "middle_input"},
                "routing": [{"when": True, "to": "end"}],
            }
        },
        "inputs": ["middle_input"],
        "final_response": {"artifact": "call.step_response"},
    }
    # middle's own input must have a writer: declare it as the template input
    middle["inputs"] = ["middle_input"]
    outer = {
        "name": "Outer",
        "entry": "call",
        "steps": {
            "call": {
                "type": "sub_template",
                "template_ref": "Middle",
                "inputs": {"middle_input": "todo.item"},
                "routing": [{"when": True, "to": "end"}],
            }
        },
        "final_response": {"artifact": "call.step_response"},
    }
    expanded = expand_template_refs(
        outer, lambda name: {"Middle": middle, "CodeReview": inner}.get(name)
    )
    embedded_middle = expanded["steps"]["call"]["template"]
    assert embedded_middle["name"] == "Middle"
    assert embedded_middle["steps"]["call"]["template"] == inner
    # the original body is untouched
    assert "template" not in outer["steps"]["call"]


def test_expand_rejects_missing_references() -> None:
    with pytest.raises(TemplateRefMissing, match="does not exist"):
        expand_template_refs(parent_body(), lambda name: None)


def test_expand_keeps_already_embedded_copies() -> None:
    body = parent_body()
    body["steps"]["work"]["template"] = child_body()
    expanded = expand_template_refs(body, lambda name: None)
    assert expanded["steps"]["work"]["template"] == body["steps"]["work"]["template"]


def test_reference_cycle_detection() -> None:
    body = parent_body()
    # a chain back to the root name is a cycle
    other = dict(child_body())
    other["steps"]["back"] = {
        "type": "sub_template",
        "template_ref": "FeatureDevelop",
        "routing": [{"when": True, "to": "end"}],
    }
    other["steps"]["review"]["routing"] = [
        {"when": True, "to": "back"},
    ]
    cycle = find_reference_cycle(
        body, "FeatureDevelop", lambda name: other if name == "CodeReview" else None
    )
    assert cycle is not None and cycle[0] == "FeatureDevelop" and cycle[-1] == "FeatureDevelop"
    # a self reference is a cycle too
    self_ref = {
        "name": "self",
        "entry": "call",
        "steps": {
            "call": {
                "type": "sub_template",
                "template_ref": "self",
                "routing": [{"when": True, "to": "end"}],
            }
        },
    }
    assert find_reference_cycle(self_ref, "self", lambda name: self_ref) is not None
    # the healthy chain has none
    assert (
        find_reference_cycle(
            body, "FeatureDevelop", lambda name: child_body() if name == "CodeReview" else None
        )
        is None
    )


def test_expansion_totals_count_every_occurrence() -> None:
    body = parent_body()
    loader = lambda name: child_body() if name == "CodeReview" else None  # noqa: E731
    steps, rules = expansion_totals(body, loader)
    # 4 parent steps (5 rules) + the child's 2 steps (3 rules)
    assert steps == 6
    assert rules == 8
    # two references count twice
    body["steps"]["work2"] = {
        "type": "sub_template",
        "template_ref": "CodeReview",
        "inputs": {"task": "each.item"},
        "routing": [{"when": True, "to": "end"}],
    }
    steps, _rules = expansion_totals(body, loader)
    assert steps == 9
    # an unresolvable reference stops its branch
    steps, rules = expansion_totals(body, lambda name: None)
    assert steps == 5 and rules == 6


def test_deep_reference_chains_do_not_use_python_recursion() -> None:
    """Reference checks and snapshot expansion support chains deeper than the call stack."""
    depth = 1200
    bodies = {
        f"child_{index}": {
            "name": f"child_{index}",
            "entry": "call",
            "steps": {
                "call": (
                    {"provider": "fake", "config": "done"}
                    if index == depth - 1
                    else {
                        "type": "sub_template",
                        "template_ref": f"child_{index + 1}",
                    }
                )
            },
        }
        for index in range(depth)
    }
    root = {
        "name": "root",
        "entry": "call",
        "steps": {"call": {"type": "sub_template", "template_ref": "child_0"}},
    }
    assert find_reference_cycle(root, "root", bodies.get) is None
    assert expansion_totals(root, bodies.get) == (depth + 1, 0)
    expanded = expand_template_refs(root, bodies.get)
    expanded = loads_deep(dumps_deep(expanded))
    current = expanded
    for _ in range(depth):
        current = current["steps"]["call"]["template"]
    assert current["steps"]["call"]["config"] == "done"
    rewritten, _ = rewrite_sub_template(expanded["steps"]["call"]["template"], "root#1")
    assert rewritten["entry"] == "root#1#call"


# ---- write-time validation ----


def _validate(body: dict, loader=None) -> list[str]:
    ref_loader = loader.get if isinstance(loader, dict) else loader
    try:
        validate_template(body, ref_loader=ref_loader)
        return []
    except TemplateInvalid as exc:
        return exc.errors


def test_valid_parent_with_references_passes() -> None:
    loader = loader_of(CodeReview=child_body())
    assert _validate(parent_body(), loader) == []


def test_sub_template_step_field_rules() -> None:
    body = parent_body()
    step = body["steps"]["work"]
    for field, value in (
        ("config", "do things"),
        ("provider", "fake"),
        ("conversation_scope", "item"),
        ("timeout_seconds", 5),
    ):
        broken = parent_body()
        broken["steps"]["work"] = {**step, field: value}
        errors = _validate(broken, loader_of(CodeReview=child_body()))
        assert any(f"a sub_template step must not declare {field}" in error for error in errors), (
            field
        )
    # template_ref is required
    broken = parent_body()
    del broken["steps"]["work"]["template_ref"]
    assert any("template_ref is required" in error for error in _validate(broken))


def test_sub_template_accepts_extra_inputs_without_child_declarations() -> None:
    body = parent_body()
    body["steps"]["work"]["extra_inputs"] = ["each.item"]
    child = child_body()
    child["inputs"] = []
    body["steps"]["work"].pop("inputs")
    assert _validate(body, loader_of(CodeReview=child)) == []

    body["steps"]["work"]["extra_inputs"] = ["missing.step_response"]
    errors = _validate(body, loader_of(CodeReview=child))
    assert any("missing.step_response" in error and "extra_inputs" in error for error in errors)


def test_reference_must_exist_and_mapping_must_match() -> None:
    errors = _validate(parent_body(), loader_of())
    assert any("the referenced template 'CodeReview' does not exist" in error for error in errors)

    # a declared input the mapping does not provide
    child = child_body()
    child["inputs"] = ["task", "extra"]
    errors = _validate(parent_body(), loader_of(CodeReview=child))
    assert any("does not provide extra" in error for error in errors)

    # a mapping name the child does not declare
    child = child_body()
    child["inputs"] = []
    errors = _validate(parent_body(), loader_of(CodeReview=child))
    assert any("does not declare" in error for error in errors)


def test_mapping_source_key_needs_a_writer() -> None:
    body = parent_body()
    body["steps"]["work"]["inputs"] = {"task": "nowhere.key"}
    errors = _validate(body, loader_of(CodeReview=child_body()))
    assert any("nowhere.key" in error and "extra_inputs" in error for error in errors)


def test_reference_cycle_rejected_at_write_time() -> None:
    body = parent_body()
    child = child_body()
    child["steps"]["back"] = {
        "type": "sub_template",
        "template_ref": "FeatureDevelop",
        "routing": [{"when": True, "to": "end"}],
    }
    child["steps"]["review"]["routing"] = [{"when": True, "to": "back"}]
    errors = _validate(body, loader_of(CodeReview=child))
    assert any("form a cycle" in error for error in errors)


@pytest.mark.parametrize("child_step_count", [13, 17, 40])
def test_expanded_step_count_has_no_fixed_limit(child_step_count: int) -> None:
    """Sub-template composition may exceed sixteen total steps."""
    ids = [f"s{i}" for i in range(child_step_count)]
    child = {
        "name": "big",
        "inputs": ["task"],
        "entry": ids[0],
        "steps": {
            step_id: (
                {"provider": "fake", "config": "work", "routing": [{"when": True, "to": nxt}]}
                if nxt
                else {"provider": "fake", "config": "work"}
            )
            for step_id, nxt in zip(ids, ids[1:] + [None], strict=True)
        },
    }
    assert _validate(child) == []
    body = parent_body()
    body["steps"]["work"]["template_ref"] = "big"
    assert _validate(body, loader_of(big=child)) == []


def test_expanded_routing_rules_have_no_fixed_limit() -> None:
    """Sub-template expansion does not impose a fixed routing rule count."""
    child = {
        "name": "big",
        "inputs": ["task"],
        "entry": "s0",
        "steps": {
            f"s{index}": {
                "provider": "fake",
                "config": "work",
                "routing": [{"when": True, "to": "end"}],
            }
            for index in range(64)
        },
    }
    assert _validate(child) == []
    body = parent_body()
    body["steps"]["work"]["template_ref"] = "big"
    assert _validate(body, loader_of(big=child)) == []


def test_template_inputs_declaration_rules() -> None:
    # valid declaration already covered by test_valid_parent_with_references_passes
    # duplicates rejected
    broken = child_body()
    broken["inputs"] = ["task", "task"]
    assert any("duplicate" in error for error in _validate(broken))
    # illegal names rejected
    broken = child_body()
    broken["inputs"] = ["not legal"]
    assert any("inputs must be a non-empty list" in error for error in _validate(broken))
    # a declared input colliding with an outputs name of the same template
    broken = child_body()
    broken["steps"]["review"]["outputs"][0]["name"] = "task"
    assert any("collides with the outputs name" in error for error in _validate(broken))
    # internal steps may read a declared input (the existence check accepts it)
    ok = child_body()
    ok["steps"]["coding"]["extra_inputs"] = ["task", "ghost_key"]
    assert any("ghost_key" in error for error in _validate(ok))


def test_validation_without_loader_checks_shape_only() -> None:
    """Without a loader only the body-own shape is checked (the engine reads embedded copies and never re-validates)."""
    assert _validate(parent_body()) == []


def test_namespaced_helper() -> None:
    assert namespaced("work#1", "coding") == f"work#1{SUB_NS_SEP}coding"


def test_user_supplied_embedded_template_rejected() -> None:
    """The embedded copy is written by task acceptance; a body carrying it is rejected at write time."""
    body = parent_body()
    body["steps"]["work"]["template"] = {"name": "garbage"}
    errors = _validate(body, loader_of(CodeReview=child_body()))
    assert any(
        "embedded template copy is written when a task is accepted" in error for error in errors
    )


def test_sub_template_supports_formatted_outputs_and_routing() -> None:
    body = parent_body()
    step = body["steps"]["work"]
    body.pop("final_response")
    step["outputs"] = [{"name": "passed", "format": {"type": "boolean"}}]
    step["format_retries"] = 2
    step["routing"] = [
        {
            "when": [{"output": "passed", "op": "match", "value": True}],
            "to": "each",
            "conversation": "new",
        },
        {"when": "otherwise", "to": "end"},
    ]
    assert not _validate(body, loader_of(CodeReview=child_body()))
    step["format_retries"] = 3
    assert not _validate(body, loader_of(CodeReview=child_body()))
    step["format_retries"] = -1
    assert any("format_retries" in e for e in _validate(body, loader_of(CodeReview=child_body())))


@pytest.mark.parametrize("mode", [None, True, "fresh", {}, []])
def test_transition_rejects_invalid_conversation(mode) -> None:
    body = parent_body()
    body["steps"]["work"]["routing"][0]["conversation"] = mode
    assert any("conversation" in e for e in _validate(body, loader_of(CodeReview=child_body())))
