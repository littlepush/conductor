"""Orchestration template static validation matrix tests (protocol v3, Issue #134).

Every rule has at least one counterexample: the default-branch position
enforcement, the legal kinds of to values, reserved words and the __formatter
suffix, branch literals against the result's value domain, the final_response
graph check, extra_inputs existence, all illegal format schema shapes, the
update_mode value set, the formatter config, human / condition step
constraints, naming and size limits, the v2→v3 migration, and the per-Result
coverage warnings.
"""

from __future__ import annotations

import pytest

from podium.conductor.templates import (
    TemplateInvalid,
    compute_warnings,
    migrate_template_body,
    validate_template,
)


def make_body(**overrides) -> dict:
    """A valid minimal template (single step, a response routing table ending at "end")."""
    body: dict = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "做第一件事",
                "outputs": [{"name": "out", "format": "origin"}],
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
    message = "；".join(exc_info.value.errors)
    for fragment in fragments:
        assert fragment in message, f"error message missing {fragment!r}: {message}"


def test_valid_minimal_template_passes() -> None:
    validate_template(make_body())


def test_v2_top_level_transitions_rejected() -> None:
    """A v2 body (top-level transitions) is rejected with a pointer to the v3 declaration sites."""
    body = make_body()
    body["transitions"] = [{"from": "a", "when": "always", "to": "end"}]
    expect_invalid(body, "顶层 transitions 已废除")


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
        "最后一条",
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
        "至多一条",
    )
    validate_template(
        make_body(
            step_a={
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["通过", "需修改"]},
                        "routing": [
                            {"when": "通过", "to": "end"},
                            {"when": "otherwise", "to": "end"},
                        ],
                    }
                ],
            }
        )
    )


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
            final_response={"artifact": "out"},
            steps={
                "a": {
                    "provider": "fake",
                    "config": "c",
                    "outputs": [{"name": "out", "format": "origin"}],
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
        "不允许为空",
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
        '不允许混入 "end"',
    )


def test_continue_branch_constraints() -> None:
    """A continue branch must not target end; the default branch must not declare continue; a
    non-continue when=true branch must be the last of its table; true + otherwise are mutually exclusive."""
    expect_invalid(
        make_body(step_a={"routing": [{"when": True, "to": "end", "continue": True}]}),
        "continue",
        "end",
    )
    expect_invalid(
        make_body(
            step_a={
                "routing": [
                    {"when": "需修改", "to": "end", "continue": True},
                ],
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["通过", "需修改"]},
                        "routing": [{"when": "需修改", "to": "end", "continue": True}],
                    }
                ],
            }
        ),
        "continue",
    )
    expect_invalid(
        make_body(
            step_a={
                "routing": [{"when": True, "to": "end"}],
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["通过", "需修改"]},
                        "routing": [
                            {"when": "通过", "to": "end"},
                            {"when": "otherwise", "to": "end", "continue": True},
                        ],
                    }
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
        "true",
        "otherwise",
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
        expect_invalid(body, "保留字")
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
    expect_invalid(bad_name_body, "不合法")


def test_branch_literal_against_result_domain() -> None:
    """Branch literals follow the table's own result domain: enum literals must be members;
    a list result only takes contains; a scalar result rejects contains; an origin entry may not carry routing."""
    expect_invalid(
        make_body(
            step_a={
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["通过", "需修改"]},
                        "routing": [{"when": "不通过", "to": "end"}],
                    }
                ],
            }
        ),
        "不在结果枚举",
    )
    validate_template(
        make_body(
            step_a={
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["通过", "需修改"]},
                        "routing": [{"when": "通过", "to": "end"}],
                    }
                ],
            }
        )
    )
    expect_invalid(
        make_body(
            step_a={
                "outputs": [
                    {
                        "name": "tags",
                        "format": {"type": "list", "items": {"type": "string"}},
                        "routing": [{"when": "风险", "to": "end"}],
                    }
                ],
            }
        ),
        "清单结果只允许 contains",
    )
    validate_template(
        make_body(
            steps={
                "a": {
                    "provider": "fake",
                    "config": "c",
                    "outputs": [
                        {
                            "name": "tags",
                            "format": {"type": "list", "items": {"type": "string"}},
                            "routing": [
                                {"when": {"contains": "风险"}, "to": "end"},
                                {"when": "otherwise", "to": "end"},
                            ],
                        }
                    ],
                }
            }
        )
    )
    expect_invalid(
        make_body(
            step_a={
                "routing": [{"when": {"contains": "x"}, "to": "end"}],
            }
        ),
        "标量结果不允许 contains",
    )
    expect_invalid(
        make_body(
            step_a={
                "outputs": [
                    {"name": "out", "format": "origin", "routing": [{"when": True, "to": "end"}]}
                ],
            }
        ),
        "origin 的条目不允许声明 routing",
    )
    expect_invalid(
        make_body(step_a={"routing": [{"when": {"bad_op": 1}, "to": "end"}]}),
        "操作符",
    )


def test_final_response_checks() -> None:
    """final_response: shape restriction, the key must have a write declaration, and deleting the
    writer must leave entry unable to reach a success-class terminal path (rejected)."""
    expect_invalid(make_body(final_response={"artifact": "ghost"}), "没有任何")
    expect_invalid(make_body(final_response={"key": "out"}), "形态")
    validate_template(make_body(final_response={"artifact": "out"}))
    body = {
        "name": "demo",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {"provider": "fake", "config": "c", "routing": [{"when": True, "to": "c"}]},
            "b": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": "origin"}],
            },
            "c": {"provider": "fake", "config": "c"},
        },
    }
    expect_invalid(body, "成功类终态路径")
    # A to:"end" branch of the writer step is a success-class terminal on the required path: valid
    body_ok = {
        "name": "demo",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {"provider": "fake", "config": "c", "routing": [{"when": True, "to": "b"}]},
            "b": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": "origin"}],
                "routing": [{"when": True, "to": "end"}],
            },
        },
    }
    validate_template(body_ok)


def test_extra_inputs_existence_and_loopback_passes() -> None:
    """extra_inputs: referencing a nonexistent key is rejected; a loop-back read passes."""
    expect_invalid(
        make_body(step_a={"provider": "fake", "config": "c", "extra_inputs": ["plan"]}),
        "没有",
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
                "outputs": [{"name": "review-opinion", "format": "origin", "consume": "once"}],
                "routing": [
                    {"when": "继续", "to": "design"},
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
                "outputs": [{"name": "plan", "format": "origin"}],
                "routing": [{"when": True, "to": "b"}],
            },
            "b": {"provider": "fake", "config": "c", "extra_inputs": ["plan"]},
        },
    }
    validate_template(body_ok)


def test_artifact_name_unique_and_update_mode() -> None:
    """Artifact keys are unique within a template; the update_mode value set."""
    body = make_body(
        steps={
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": "origin"}],
                "routing": [{"when": True, "to": "end"}],
            },
            "b": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": "origin"}],
            },
        },
    )
    expect_invalid(body, "重复")
    expect_invalid(
        make_body(
            step_a={"outputs": [{"name": "out", "format": "origin", "update_mode": "merge"}]}
        ),
        "update_mode",
    )
    validate_template(
        make_body(
            step_a={"outputs": [{"name": "out", "format": "origin", "update_mode": "append"}]}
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
        {"type": "string", "max_length": 65537},
        {"type": "string", "max_length": "ten"},
        {"type": "list"},
        {"type": "list", "items": {"type": "list"}},
        {"type": "list", "items": {"type": "map"}},
        {"type": "list", "items": {"type": "string"}, "min_items": 5, "max_items": 2},
        {"type": "list", "items": {"type": "string"}, "min_items": "x"},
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
        {"type": "enum", "values": ["通过", "需修改"]},
        {"type": "string"},
        {"type": "string", "max_length": 100},
        {"type": "list", "items": {"type": "string"}},
        {"type": "list", "items": {"type": "enum", "values": ["a"]}, "min_items": 1},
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
    expect_invalid(make_body(formatter={"provider": "fake", "model": "x"}), "多余键")
    expect_invalid(make_body(formatter={"provider": "fake", "agent": 3}), "agent")
    validate_template(make_body(formatter={"provider": "fake", "agent": None}))


def test_human_step_constraints() -> None:
    """Human steps: provider / agent / thought_level must not be declared; only enum / origin output entries are allowed."""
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
        "只允许 enum / origin",
    )
    validate_template(make_body(step_a={"type": "human", "config": "等人工确认", "provider": None}))


# ---- loop-count detector steps (v3 §4.4; Issue #137 rename pass) ----


def make_loop_body(**overrides) -> dict:
    """A valid loop-count detector template: flat watch/limit, implicit binary Result routing."""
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
                        "format": {"type": "enum", "values": ["通过", "需修改"]},
                        "routing": [
                            {"when": "需修改", "to": "loop_check"},
                            {"when": "通过", "to": "end"},
                        ],
                    }
                ],
            },
            "loop_check": {
                "type": "loop_count_detector",
                "watch": "a",
                "limit": 2,
                "routing": [
                    {"when": "false", "to": "a"},
                    {"when": "true", "to": "end"},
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
    body["steps"]["loop_check"]["config"] = "检查"
    expect_invalid(body, "不允许声明 config")
    body = make_loop_body()
    body["steps"]["loop_check"]["provider"] = "fake"
    expect_invalid(body, "不允许声明 provider")
    body = make_loop_body()
    body["steps"]["loop_check"]["extra_inputs"] = ["verdict"]
    expect_invalid(body, "不允许声明 extra_inputs")


def test_detector_rejects_outputs_and_nested_condition() -> None:
    """Issue #137：判断输出是机制内置的二值结果——outputs 声明与嵌套 condition 形态都拒收。"""
    body = make_loop_body()
    body["steps"]["loop_check"]["outputs"] = [
        {
            "name": "loop-state",
            "format": {"type": "enum", "values": ["未达到", "达到上限"]},
            "routing": [{"when": "otherwise", "to": "a"}],
        }
    ]
    expect_invalid(body, "不声明 outputs")
    body = make_loop_body()
    body["steps"]["loop_check"]["condition"] = {
        "kind": "loop",
        "watch": "a",
        "limit": 2,
        "when_true": "达到上限",
    }
    expect_invalid(body, "嵌套 condition 声明已废除")


def test_detector_declaration_matrix() -> None:
    """watch must be a declared other step; limit is 1-10."""
    body = make_loop_body()
    body["steps"]["loop_check"]["watch"] = "ghost"
    expect_invalid(body, "watch")
    body = make_loop_body()
    body["steps"]["loop_check"]["watch"] = "loop_check"
    expect_invalid(body, "自身")
    body = make_loop_body()
    body["steps"]["loop_check"]["limit"] = 11
    expect_invalid(body, "limit")


def test_detector_routing_literals_covered() -> None:
    """detector 的隐式 Result 值域是 true/false——分支字面量按覆盖检查点名。"""
    body = make_loop_body()
    body["steps"]["loop_check"]["routing"] = [{"when": "true", "to": "end"}]
    validate_template(body)  # 结构合法（保存放行）
    warnings = compute_warnings(body)
    assert any("loop_check" in w and "false" in w for w in warnings)


def test_detector_migration_from_early_v3_condition() -> None:
    """迁移（Issue #137）：旧 type=condition（嵌套声明 + 两值 enum 条目）拍平为新形态，
    路由字面量从旧枚举值改写为 true/false。"""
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
                    "when_true": "达到上限",
                },
                "outputs": [
                    {
                        "name": "loop-state",
                        "format": {"type": "enum", "values": ["未达到", "达到上限"]},
                        "routing": [
                            {"when": "未达到", "to": "review"},
                            {"when": "达到上限", "to": "human"},
                        ],
                    }
                ],
            },
            "human": {"type": "human", "config": "确认"},
        },
    }
    migrated, notes = migrate_template_body(old_body)
    detector = migrated["steps"]["loop_check"]
    assert detector["type"] == "loop_count_detector"
    assert detector["watch"] == "review"
    assert detector["limit"] == 2
    assert detector["routing"] == [
        {"when": "false", "to": "review"},
        {"when": "true", "to": "human"},
    ]
    assert "outputs" not in detector
    assert any("loop_count_detector" in note for note in notes)
    # 幂等：新形态再迁移无变化
    again, again_notes = migrate_template_body(migrated)
    assert again is migrated and again_notes == []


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
    """max_resume_depth: the resume-chain length limit, an integer of 1-10."""
    validate_template(make_body(max_resume_depth=1))
    validate_template(make_body(max_resume_depth=10))
    expect_invalid(make_body(max_resume_depth=0), "max_resume_depth")
    expect_invalid(make_body(max_resume_depth=11), "max_resume_depth")
    expect_invalid(make_body(max_resume_depth="3"), "max_resume_depth")
    expect_invalid(make_body(max_resume_depth=1.5), "max_resume_depth")


def test_name_and_limits() -> None:
    """A template name with a __ prefix is rejected; the step count / branch count caps are enforced."""
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template({**make_body(), "name": "__single__"})
    assert "__" in "".join(exc_info.value.errors)

    big_steps = {f"s{i:02d}": {"provider": "fake", "config": "c"} for i in range(17)}
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template({**make_body(), "steps": big_steps, "entry": "s00"})
    assert "16" in "".join(exc_info.value.errors)

    many_branches = [{"when": f"值{i}", "to": "end"} for i in range(65)]
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template(
            make_body(
                step_a={
                    "provider": "fake",
                    "config": "c",
                    "outputs": [
                        {
                            "name": "v",
                            "format": {"type": "string", "max_length": 65536},
                            "routing": many_branches,
                        }
                    ],
                    "routing": None,
                }
            )
        )
    assert "64" in "".join(exc_info.value.errors)

    expect_invalid(
        make_body(step_a={"provider": "fake", "config": "c", "format_retries": 3}),
        "format_retries",
    )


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
    expect_invalid(loop_body, "终态路径")
    # A terminal step (no routing tables) is itself a legal terminal path
    validate_template(
        {"name": "demo", "entry": "a", "steps": {"a": {"provider": "fake", "config": "c"}}}
    )


def test_deliverables_must_reference_declared_key() -> None:
    expect_invalid(make_body(deliverables=["ghost"]), "deliverables")
    validate_template(make_body(deliverables=["out"]))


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
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "做 A",
                "outputs": [{"name": "out", "format": "origin"}],
                "routing": [{"when": True, "to": ["b", "c"]}],
            },
            "b": {"provider": "fake", "config": "做 B", "routing": [{"when": True, "to": "c"}]},
            "c": {"provider": "fake", "config": "做 C"},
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
    expect_invalid(body, "可能来源步骤数", "1")


def test_join_on_human_step_allowed_when_two_sources() -> None:
    body = make_two_source_body()
    body["steps"]["c"] = {"type": "human", "config": "请确认", "join": "all"}
    validate_template(body)


def test_output_entry_consume_and_reserved_name() -> None:
    """The consume field admits always/once; an output entry name ending with .response is rejected;
    referencing <step>.response in extra_inputs passes (the auto response artifact registers a pseudo-writer)."""
    validate_template(
        {
            "name": "demo",
            "entry": "a",
            "steps": {
                "a": {
                    "provider": "fake",
                    "config": "c",
                    "outputs": [{"name": "plan", "format": "origin", "consume": "once"}],
                    "routing": [{"when": True, "to": "b"}],
                },
                "b": {
                    "provider": "fake",
                    "config": "c",
                    "extra_inputs": ["a.response"],
                },
            },
        }
    )
    expect_invalid(
        make_body(
            step_a={"outputs": [{"name": "plan", "format": "origin", "consume": "sometimes"}]}
        ),
        "outputs.consume 只允许 always/once",
    )
    expect_invalid(
        make_body(
            step_a={
                "outputs": [{"name": "a.response", "format": "origin"}],
            }
        ),
        "不允许以 .response 结尾",
    )


# ---- the v2 → v3 migration ----


def test_migration_passes_through_v3_body() -> None:
    body = make_body()
    migrated, notes = migrate_template_body(body)
    assert migrated is body
    assert notes == []


def test_migration_maps_rule_kinds() -> None:
    """always → response when=true; output conditions → the entry's routing; otherwise joins the
    entry table; to null → end; status / to:"failed" / max_loops / message drop with notes."""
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
                        "format": {"type": "enum", "values": ["通过", "需修改"]},
                    },
                    {"name": "review-opinion", "format": "origin"},
                ],
            },
        },
        "transitions": [
            {"from": "design", "when": "always", "to": "review"},
            {
                "from": "review",
                "when": {"output.review-result": "需修改"},
                "to": "design",
                "max_loops": 3,
            },
            {"from": "review", "when": {"output.review-result": "通过"}, "to": None},
            {"from": "review", "when": {"status": {"in": ["failed", "error"]}}, "to": "design"},
        ],
    }
    migrated, notes = migrate_template_body(v2)
    assert "transitions" not in migrated
    assert migrated["steps"]["design"]["routing"] == [{"when": True, "to": "review"}]
    # A status-only rule degrades to an unconditional branch on the from step's response table
    assert migrated["steps"]["review"].get("routing") == [{"when": True, "to": "design"}]
    review_result = migrated["steps"]["review"]["outputs"][0]
    assert review_result["routing"] == [
        {"when": "需修改", "to": "design"},
        {"when": "通过", "to": "end"},
    ]
    assert "routing" not in migrated["steps"]["review"]["outputs"][1]
    assert any("status 条件已丢弃" in note for note in notes)
    assert any("max_loops=3 已丢弃" in note for note in notes)
    validate_template(migrated)


def test_migration_otherwise_joins_entry_table() -> None:
    v2 = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {"name": "verdict", "format": {"type": "enum", "values": ["通过", "需修改"]}}
                ],
            },
        },
        "transitions": [
            {"from": "a", "when": {"output.verdict": "通过"}, "to": None},
            {"from": "a", "when": "otherwise", "to": None, "message": "未通过"},
        ],
    }
    migrated, notes = migrate_template_body(v2)
    assert migrated["steps"]["a"]["outputs"][0]["routing"] == [
        {"when": "通过", "to": "end"},
        {"when": "otherwise", "to": "end"},
    ]
    assert "routing" not in migrated["steps"]["a"]
    assert any("message 已丢弃" in note for note in notes)
    validate_template(migrated)


# ---- the per-Result coverage warnings (#128 resolution) ----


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
                        "format": {"type": "enum", "values": ["通过", "需修改", "需人工确认"]},
                        "routing": [
                            {"when": "需人工确认", "to": "end"},
                            {"when": "需修改", "to": "end"},
                        ],
                    }
                ],
            }
        },
    }
    validate_template(body)
    warnings = compute_warnings(body)
    assert len(warnings) == 1
    assert "通过" in warnings[0]
    assert "未覆盖" in warnings[0]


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
                        "format": {"type": "enum", "values": ["通过", "需修改"]},
                        "routing": [
                            {"when": "通过", "to": "end"},
                            {"when": "otherwise", "to": "end"},
                        ],
                    }
                ],
            }
        },
    }
    assert compute_warnings(body) == []


def test_warnings_open_domain_requires_default_or_true() -> None:
    body = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "routing": [{"when": "特定文案", "to": "end"}],
            }
        },
    }
    warnings = compute_warnings(body)
    assert len(warnings) == 1
    assert "开放取值" in warnings[0]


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
    assert any("island" in w and "不可达" in w for w in warnings)


# ---- agent 值校验（Issue #90）----


AGENT_IDS = {"kimi": ["auto", "default", "plan", "yolo"], "zcode": ["build", "plan", "yolo"]}


def test_agent_value_in_provider_list_passes() -> None:
    validate_template(make_body(step_a={"agent": "yolo"}), agent_ids_by_provider=AGENT_IDS)
    validate_template(make_body(step_a={"agent": None}), agent_ids_by_provider=AGENT_IDS)
    validate_template(
        make_body(formatter={"provider": "kimi", "agent": "plan"}),
        agent_ids_by_provider=AGENT_IDS,
    )


def test_agent_display_name_is_rejected_when_snapshot_available() -> None:
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template(
            make_body(step_a={"provider": "kimi", "agent": "YOLO"}),
            agent_ids_by_provider=AGENT_IDS,
        )
    assert "agent 'YOLO' 不是 provider kimi 的可用 agent" in "；".join(exc_info.value.errors)
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template(
            make_body(formatter={"provider": "kimi", "agent": "Plan"}),
            agent_ids_by_provider=AGENT_IDS,
        )
    assert "formatter.agent 'Plan' 不是 provider kimi 的可用 agent" in "；".join(
        exc_info.value.errors
    )


def test_agent_value_check_skipped_without_mapping() -> None:
    """映射缺省 / provider 不在映射里 / 清单为空时跳过（前向引用原则保留）。"""
    validate_template(make_body(step_a={"agent": "YOLO"}))
    validate_template(make_body(step_a={"agent": "YOLO"}), agent_ids_by_provider=None)
    validate_template(make_body(step_a={"agent": "YOLO"}), agent_ids_by_provider={"other": ["x"]})
    validate_template(make_body(step_a={"agent": "YOLO"}), agent_ids_by_provider={"fake": []})
    body = make_body(step_a={"provider": None, "agent": "YOLO"})
    validate_template(body, agent_ids_by_provider=AGENT_IDS)
