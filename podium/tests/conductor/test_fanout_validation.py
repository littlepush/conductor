"""Fan-out static validation matrix (protocol v4, #151).

Coverage: to-list rule shapes, the continue / default / when=true structural
rules, routingCondition atoms against the step's own signal domain, object
entries never serving as conditions, mode / max_parallel / parallel×resume,
the fan-out final_response requirement, and same-wave sibling read rejections.
"""

from __future__ import annotations

import pytest

from podium.conductor.templates import TemplateInvalid, compute_warnings, validate_template


def valid_fanout_body(**overrides) -> dict:
    """A valid fixed fan-out template: brief fans out to plan_a / plan_b, both converge on judge."""
    body: dict = {
        "name": "compete",
        "entry": "brief",
        "final_response": {"artifact": "chosen"},
        "steps": {
            "brief": {
                "provider": "fake",
                "config": "task wood meadow fog orchid",
                "routing": [{"when": True, "to": ["plan_a", "plan_b"]}],
            },
            "plan_a": {
                "provider": "fake",
                "config": "plan A",
                "outputs": [{"name": "pa", "format": {"type": "string"}}],
                "routing": [{"when": True, "to": "judge"}],
            },
            "plan_b": {
                "provider": "fake",
                "config": "plan B",
                "outputs": [{"name": "pb", "format": {"type": "string"}}],
                "routing": [{"when": True, "to": "judge"}],
            },
            "judge": {
                "provider": "fake",
                "config": "review",
                "extra_inputs": ["pa", "pb"],
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["selected", "reject all"]},
                    },
                    {"name": "chosen", "format": {"type": "string"}},
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "selected"}],
                        "to": "end",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            },
        },
    }
    for key, value in overrides.items():
        body[key] = value
    return body


def expect_errors(body: dict) -> list[str]:
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template(body)
    return exc_info.value.errors


def assert_rejected(body: dict, fragment: str) -> None:
    errors = expect_errors(body)
    assert any(fragment in e for e in errors), errors


# ---- to lists ----


def test_to_list_ok_and_single_element_list_ok() -> None:
    validate_template(valid_fanout_body())
    # A single-element list is also a valid syntactic form (fan-out is determined by syntax)
    body = valid_fanout_body()
    body["steps"]["brief"]["routing"] = [{"when": True, "to": ["plan_a"]}]
    body["steps"]["plan_b"].pop("routing")  # plan_b becomes unreachable; warnings only
    validate_template(body)


def test_to_list_rejections() -> None:
    for to, fragment in [
        ([], "the to list must not be empty"),
        (["plan_a", "plan_a"], "duplicate"),
        (["plan_a", "end"], "must not mix in"),
        (["ghost"], "undeclared step"),
    ]:
        body = valid_fanout_body()
        body["steps"]["brief"]["routing"][0]["to"] = to
        assert_rejected(body, fragment)


# ---- continue / default / when=true structure ----


def loop_body() -> dict:
    return {
        "name": "t",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {
                        "name": "v",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    },
                    {"name": "out", "format": {"type": "string"}},
                ],
                "routing": [
                    {"when": [{"output": "v", "op": "match", "value": "approve"}], "to": "end"}
                ],
            },
            "b": {"provider": "fake", "config": "b"},
        },
    }


def test_continue_rejections() -> None:
    body = loop_body()
    body["steps"]["a"]["routing"] = [
        {
            "when": [{"output": "v", "op": "match", "value": "approve"}],
            "to": "end",
            "continue": True,
        }
    ]
    assert_rejected(body, "continue")
    body = loop_body()
    body["steps"]["a"]["routing"] = [
        {"when": [{"output": "v", "op": "match", "value": "approve"}], "to": "b", "continue": "yes"}
    ]
    assert_rejected(body, "continue must be a boolean")


def test_otherwise_must_be_last_and_no_continue() -> None:
    body = loop_body()
    body["steps"]["a"]["routing"] = [
        {"when": "otherwise", "to": "b"},
        {"when": [{"output": "v", "op": "match", "value": "approve"}], "to": "end"},
    ]
    assert_rejected(body, "the last rule")
    body = loop_body()
    body["steps"]["a"]["routing"] = [
        {"when": [{"output": "v", "op": "match", "value": "approve"}], "to": "end"},
        {"when": "otherwise", "to": "b", "continue": True},
    ]
    assert_rejected(body, "the otherwise rule must not declare continue")


def test_true_branch_structure_rejections() -> None:
    # when=true mixed with a conditional rule in one table -> rejected (true is exclusive)
    body = loop_body()
    body["steps"]["a"]["routing"] = [
        {"when": True, "to": "b"},
        {"when": [{"output": "v", "op": "match", "value": "requires changes"}], "to": "b"},
    ]
    assert_rejected(body, "when=true")
    # A table declaring when=true also declaring otherwise -> rejected (a forever-dead branch)
    body = loop_body()
    body["steps"]["a"]["routing"] = [
        {"when": True, "to": "b"},
        {"when": "otherwise", "to": "end"},
    ]
    assert_rejected(body, "otherwise")


# ---- routingCondition atoms against the step's own signal domain ----


def entry_routing_body(entry: dict, routing: list) -> dict:
    body = loop_body()
    body["steps"]["a"]["outputs"][0] = entry
    body["steps"]["a"]["routing"] = routing
    return body


def test_operator_atom_rejections() -> None:
    list_entry = {"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}
    # Unknown keys in an atom
    assert_rejected(
        entry_routing_body(
            list_entry,
            [
                {
                    "when": [{"output": "tags", "op": "contains", "value": "x", "extra": 1}],
                    "to": "end",
                }
            ],
        ),
        "only allows the keys output / op / value / values",
    )
    # Unknown operator
    assert_rejected(
        entry_routing_body(
            list_entry,
            [{"when": [{"output": "tags", "op": "includes", "value": "x"}], "to": "end"}],
        ),
        "op must be one of",
    )
    # match / in on a list entry
    assert_rejected(
        entry_routing_body(
            list_entry,
            [{"when": [{"output": "tags", "op": "match", "value": "risk"}], "to": "end"}],
        ),
        "the list entry",
    )
    assert_rejected(
        entry_routing_body(
            list_entry,
            [{"when": [{"output": "tags", "op": "in", "values": ["risk"]}], "to": "end"}],
        ),
        "the list entry",
    )
    # contains / contains_any on a scalar entry
    scalar_entry = {"name": "summary", "format": {"type": "string"}}
    assert_rejected(
        entry_routing_body(
            scalar_entry,
            [{"when": [{"output": "summary", "op": "contains", "value": "x"}], "to": "end"}],
        ),
        "the scalar entry",
    )
    assert_rejected(
        entry_routing_body(
            scalar_entry,
            [{"when": [{"output": "summary", "op": "contains_any", "values": ["x"]}], "to": "end"}],
        ),
        "the scalar entry",
    )
    # A non-object atom
    assert_rejected(
        entry_routing_body(list_entry, [{"when": ["risk"], "to": "end"}]),
        "routingCondition must be an object",
    )


def test_operand_list_rejections() -> None:
    list_entry = {"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}
    for operand, fragment in [
        ([], "must be a non-empty list"),
        (["a", "a"], "must not contain duplicates"),
        ("risk", "must be a non-empty list"),
    ]:
        assert_rejected(
            entry_routing_body(
                list_entry,
                [
                    {
                        "when": [{"output": "tags", "op": "contains_any", "values": operand}],
                        "to": "end",
                    }
                ],
            ),
            fragment,
        )
    validate_template(
        entry_routing_body(
            list_entry,
            [
                {
                    "when": [
                        {
                            "output": "tags",
                            "op": "contains_any",
                            "values": [str(index) for index in range(33)],
                        }
                    ],
                    "to": "end",
                }
            ],
        )
    )


def test_enum_literal_checks() -> None:
    enum_entry = {
        "name": "verdict",
        "format": {"type": "enum", "values": ["approve", "requires changes"]},
    }
    validate_template(
        entry_routing_body(
            enum_entry,
            [{"when": [{"output": "verdict", "op": "match", "value": "approve"}], "to": "end"}],
        )
    )
    assert_rejected(
        entry_routing_body(
            enum_entry,
            [
                {
                    "when": [{"output": "verdict", "op": "match", "value": "cliff frost wave bay"}],
                    "to": "end",
                }
            ],
        ),
        "is not in the enum",
    )
    assert_rejected(
        entry_routing_body(
            enum_entry,
            [
                {
                    "when": [
                        {
                            "output": "verdict",
                            "op": "in",
                            "values": ["approve", "cliff frost wave bay"],
                        }
                    ],
                    "to": "end",
                }
            ],
        ),
        "are not in the enum",
    )
    validate_template(
        entry_routing_body(
            enum_entry,
            [
                {
                    "when": [
                        {"output": "verdict", "op": "in", "values": ["approve", "requires changes"]}
                    ],
                    "to": "end",
                }
            ],
        )
    )


def test_object_entry_cannot_be_a_condition() -> None:
    """An object entry's value is a whole JSON object — matching against it is not
    meaningful, so v4 rejects the condition reference with a pointer to declaring a
    dedicated entry (the raw layer lives in the built-in step_response)."""
    body = loop_body()
    body["steps"]["a"]["outputs"][0] = {
        "name": "r",
        "format": {"type": "object", "fields": ["tags[]", "summary"]},
    }
    body["steps"]["a"]["routing"] = [
        {"when": [{"output": "r", "op": "match", "value": "risk"}], "to": "end"}
    ]
    assert_rejected(body, "are not routing conditions")


# ---- mode / fan-out final_response / sibling reads ----


def test_mode_serial_ok_and_parallel_delivered() -> None:
    body = valid_fanout_body()
    body["steps"]["brief"]["mode"] = "serial"
    validate_template(body)
    body["steps"]["brief"]["mode"] = "parallel"
    validate_template(body)


def test_max_parallel_range() -> None:
    body = valid_fanout_body()
    body["max_parallel"] = 2
    validate_template(body)
    body["max_parallel"] = 1000
    validate_template(body)
    for bad in (0, "3", True, 2.5):
        body = valid_fanout_body()
        body["max_parallel"] = bad
        assert_rejected(body, "max_parallel")


def test_parallel_resume_combination_accepted() -> None:
    """Task #235: parallel fan-out templates may declare on_abnormal_exit=resume —
    an interrupted wave continues all its broken branches (extra starts)."""
    body = valid_fanout_body()
    body["steps"]["brief"]["mode"] = "parallel"
    validate_template(body)
    body["on_abnormal_exit"] = "restart"
    validate_template(body)
    body["on_abnormal_exit"] = "resume"
    validate_template(body)
    body = valid_fanout_body()
    body["on_abnormal_exit"] = "resume"
    validate_template(body)


def test_fanout_requires_final_response() -> None:
    body = valid_fanout_body()
    body.pop("final_response")
    assert_rejected(body, "final_response")
    # A single-target branch is not a fan-out: plain templates without final_response stay valid
    plain = {
        "name": "plain",
        "entry": "a",
        "steps": {
            "a": {"provider": "fake", "config": "c", "routing": [{"when": True, "to": "end"}]}
        },
    }
    validate_template(plain)


def test_sibling_cross_read_rejected() -> None:
    body = valid_fanout_body()
    body["steps"]["plan_a"]["extra_inputs"] = ["pb"]
    assert_rejected(body, "targets of the same fan-out round must not read each other")


def test_continue_chain_sibling_read_rejected() -> None:
    """Two rules of a continue chain can hit together: cross-reading between the two
    targets belongs to the same fan-out wave and is rejected."""
    body = {
        "name": "chain",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}
                ],
                "routing": [
                    {
                        "when": [
                            {"output": "tags", "op": "contains", "value": "cliff teal hazel linden"}
                        ],
                        "continue": True,
                        "to": "x",
                    },
                    {
                        "when": [{"output": "tags", "op": "contains", "value": "beta"}],
                        "to": "y",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            },
            "x": {
                "provider": "fake",
                "config": "x",
                "extra_inputs": ["ky"],
                "outputs": [{"name": "out", "format": {"type": "string"}}],
            },
            "y": {
                "provider": "fake",
                "config": "y",
                "outputs": [{"name": "ky", "format": {"type": "string"}}],
            },
        },
    }
    assert_rejected(body, "targets of the same fan-out round must not read each other")


def test_sequential_branches_sibling_read_not_rejected() -> None:
    """Two rules without continue cannot hit together (the first hit stops the table):
    the same-wave rejection does not apply."""
    body = {
        "name": "seq",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}
                ],
                "routing": [
                    {
                        "when": [
                            {"output": "tags", "op": "contains", "value": "cliff teal hazel linden"}
                        ],
                        "to": "x",
                    },
                    {
                        "when": [{"output": "tags", "op": "contains", "value": "beta"}],
                        "to": "y",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            },
            "x": {
                "provider": "fake",
                "config": "x",
                "extra_inputs": ["ky"],
                "outputs": [{"name": "out", "format": {"type": "string"}}],
            },
            "y": {
                "provider": "fake",
                "config": "y",
                "outputs": [{"name": "ky", "format": {"type": "string"}}],
            },
        },
    }
    # Sequentially exclusive rules are not same-wave siblings (the template may
    # still be rejected by other checks — e.g. final_response — but never as fan-out cross-read)
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template(body)
    assert not any("targets of the same fan-out round" in e for e in exc_info.value.errors)


def test_delete_semantics_allows_fixed_branch_read() -> None:
    """The judge reads fixed fan-out branch entries: valid."""
    validate_template(valid_fanout_body())


def test_conditional_branch_artifact_read_is_legal() -> None:
    """Reading an entry of a conditionally activated branch passes (omit-if-missing)."""
    body = {
        "name": "t",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {
                        "name": "v",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "v", "op": "match", "value": "requires changes"}],
                        "to": "risk",
                    },
                    {"when": "otherwise", "to": "sum"},
                ],
            },
            "risk": {
                "provider": "fake",
                "config": "r",
                "outputs": [{"name": "risk", "format": {"type": "string"}}],
                "routing": [{"when": True, "to": "sum"}],
            },
            "sum": {
                "provider": "fake",
                "config": "s",
                "extra_inputs": ["risk"],
                "outputs": [{"name": "out", "format": {"type": "string"}}],
            },
        },
    }
    validate_template(body)


# ---- Advisory-level warnings (non-blocking, per-signal coverage) ----


def test_warnings_enum_missing_values() -> None:
    body = valid_fanout_body()
    body["steps"]["judge"]["routing"] = [
        {"when": [{"output": "verdict", "op": "match", "value": "selected"}], "to": "end"},
        {"when": [{"output": "verdict", "op": "match", "value": "reject all"}], "to": "end"},
    ]

    assert not any("judge" in w for w in compute_warnings(body))
    # Dropping one literal's rule leaves the value uncovered -> named warning
    body["steps"]["judge"]["routing"] = [
        {"when": [{"output": "verdict", "op": "match", "value": "selected"}], "to": "end"}
    ]
    warnings = compute_warnings(body)
    assert any("judge" in w and "reject all" in w for w in warnings)


def test_warnings_open_domain_requires_default() -> None:
    body = valid_fanout_body()
    # judge routes on its open-domain string entry with a match atom only (no default) -> warning
    body["steps"]["judge"]["routing"] = [
        {
            "when": [{"output": "chosen", "op": "match", "value": "ash field reed maple"}],
            "to": "end",
        }
    ]
    warnings = compute_warnings(body)
    assert any("judge" in w and "open values" in w for w in warnings)


def test_warnings_absent_for_well_formed_fanout() -> None:
    warnings = compute_warnings(valid_fanout_body())
    assert not any("judge" in w for w in warnings)

    # step b is referenced by no rule -> unreachable warning
    loop_warnings = compute_warnings(loop_body())
    assert len(loop_warnings) == 2
    assert any("step a" in w and "requires changes" in w for w in loop_warnings)
    assert any("step b" in w and "not reachable" in w for w in loop_warnings)
