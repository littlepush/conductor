"""Orchestration template static validation matrix tests (design doc §8.2 / §10 C0).

Every rule has at least one counterexample: the otherwise position enforcement,
the three kinds of to values, reserved words and the __formatter suffix,
conditions referencing undeclared contracts, the final_response graph check,
extra_inputs existence and path-required checks, all illegal format schema
shapes, the update_mode value set, the formatter config, human step
constraints, and naming and size limits.
"""

from __future__ import annotations

import pytest

from podium.conductor.templates import TemplateInvalid, validate_template


def make_body(**overrides) -> dict:
    """A valid minimal template (single step, single rule), with fields overridden as needed."""
    body: dict = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "做第一件事",
                "outputs": [{"name": "out", "format": "origin"}],
            }
        },
        "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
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


def test_otherwise_must_be_last() -> None:
    """The otherwise position is enforced: not-last is rejected, two otherwise rules are rejected, last place passes."""
    rules = [
        {"from": "a", "when": "otherwise", "to": None},
        {"from": "a", "when": {"status": "completed"}, "to": None},
    ]
    expect_invalid(make_body(transitions=rules), "otherwise", "最后一条")
    expect_invalid(
        make_body(
            transitions=[
                {"from": "a", "when": "otherwise", "to": None},
                {"from": "a", "when": {"status": "completed"}, "to": None},
                {"from": "a", "when": "otherwise", "to": "failed"},
            ]
        ),
        "至多一条",
    )
    validate_template(
        make_body(
            transitions=[
                {"from": "a", "when": {"status": "completed"}, "to": None},
                {"from": "a", "when": "otherwise", "to": "failed"},
            ]
        )
    )


def test_to_three_legal_targets() -> None:
    """The three legal kinds of to values: declared step id / null / "failed"; unknown ids and illegal literals are rejected."""
    body = make_body(
        steps={
            "a": {"provider": "fake", "config": "c"},
            "b": {"provider": "fake", "config": "c"},
        },
        entry="a",
        transitions=[
            {"from": "a", "when": {"status": "completed"}, "to": "b"},
            {"from": "b", "when": {"status": "completed"}, "to": None},
        ],
    )
    validate_template(body)
    validate_template(
        make_body(
            transitions=[
                {"from": "a", "when": {"status": "completed"}, "to": None},
                {"from": "a", "when": {"status": "failed"}, "to": "failed", "message": "停"},
            ]
        )
    )
    expect_invalid(
        make_body(transitions=[{"from": "a", "when": "otherwise", "to": "ghost"}]),
        "ghost",
    )
    expect_invalid(
        make_body(transitions=[{"from": "a", "when": "otherwise", "to": 3}]),
        "3",
    )


def test_step_name_reserved_and_pattern() -> None:
    """Step names: the reserved words failed / main / _main are rejected, the __formatter suffix is rejected, illegal shapes are rejected."""
    for bad in ("failed", "main"):
        body = make_body()
        body["steps"][bad] = body["steps"].pop("a")
        body["entry"] = bad
        body["transitions"] = [{"from": bad, "when": {"status": "completed"}, "to": None}]
        expect_invalid(body, "保留字")
    # _main starts with a reserved prefix and is rejected directly by the naming rule (unusable as well)
    body = make_body()
    body["steps"]["_main"] = body["steps"].pop("a")
    body["entry"] = "_main"
    body["transitions"] = [{"from": "_main", "when": {"status": "completed"}, "to": None}]
    with pytest.raises(TemplateInvalid):
        validate_template(body)
    body = make_body()
    body["steps"]["a__formatter"] = body["steps"].pop("a")
    body["entry"] = "a__formatter"
    body["transitions"] = [{"from": "a__formatter", "when": {"status": "completed"}, "to": None}]
    expect_invalid(body, "__formatter")
    bad_name_body = make_body()
    bad_name_body["steps"]["BadName"] = bad_name_body["steps"].pop("a")
    bad_name_body["entry"] = "BadName"
    bad_name_body["transitions"] = [{"from": "BadName", "when": "otherwise", "to": None}]
    expect_invalid(bad_name_body, "不合法")


def test_condition_must_reference_declared_contract() -> None:
    """A condition referencing an output contract value that the from step did not declare is rejected
    (no declared contract / value not in the enum / field not in the list)."""
    expect_invalid(
        make_body(transitions=[{"from": "a", "when": {"output.verdict": "通过"}, "to": None}]),
        "不在步骤 outputs 声明的可引用条目",
    )
    validate_template(
        make_body(
            step_a={
                "outputs": [
                    {"name": "verdict", "format": {"type": "enum", "values": ["通过", "需修改"]}}
                ]
            },
            transitions=[
                {"from": "a", "when": {"output.verdict": "通过"}, "to": None},
            ],
        )
    )
    expect_invalid(
        make_body(
            step_a={
                "outputs": [
                    {"name": "verdict", "format": {"type": "enum", "values": ["通过", "需修改"]}}
                ]
            },
            transitions=[{"from": "a", "when": {"output.verdict": "不通过"}, "to": None}],
        ),
        "不在契约枚举",
    )
    expect_invalid(
        make_body(
            step_a={
                "outputs": [
                    {"name": "result", "format": {"type": "object", "fields": ["approved"]}}
                ]
            },
            transitions=[{"from": "a", "when": {"output.other": "x"}, "to": None}],
        ),
        "不在步骤 outputs 声明的可引用条目",
    )
    expect_invalid(
        make_body(transitions=[{"from": "a", "when": {"mood": "好"}, "to": None}]),
        "output.<名>",
    )
    expect_invalid(
        make_body(transitions=[{"from": "a", "when": {"status": "flying"}, "to": None}]),
        "status 条件",
    )


def test_final_response_checks() -> None:
    """final_response: shape restriction, the key must have a write declaration, and deleting the
    writer must leave entry unable to reach a success-class terminal path (rejected); a to:"failed"
    terminal does not count."""
    expect_invalid(make_body(final_response={"artifact": "ghost"}), "没有任何")
    expect_invalid(make_body(final_response={"key": "out"}), "形态")
    # Valid: the writer is on the required path
    validate_template(
        make_body(
            step_a={
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": "origin"}],
            },
            final_response={"artifact": "out"},
        )
    )
    # Counterexample: the writer (b) is not on the required path from entry to a success-class terminal
    body = {
        "name": "demo",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {"provider": "fake", "config": "c"},
            "b": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": "origin"}],
            },
            "c": {"provider": "fake", "config": "c"},
        },
        "transitions": [
            {"from": "a", "when": {"status": "completed"}, "to": "c"},
            {"from": "c", "when": {"status": "completed"}, "to": None},
        ],
    }
    expect_invalid(body, "成功类终态路径")
    # A to:"failed" terminal path is not success-class (does not trigger this check)
    body_failed_terminal = dict(body)
    body_failed_terminal["transitions"] = [
        {"from": "a", "when": {"status": "completed"}, "to": "c"},
        {"from": "c", "when": "otherwise", "to": "failed"},
    ]
    validate_template(body_failed_terminal)


def test_extra_inputs_existence_and_loopback_passes() -> None:
    """extra_inputs: referencing a nonexistent key is rejected; the writer being graph-downstream of the
    reader (a loop-back read) passes — the former must-pass check is gone (the omit-if-missing rule made
    reading a key without a value legal, and loop-back reads are what consume=once entries are for)."""
    expect_invalid(
        make_body(step_a={"provider": "fake", "config": "c", "extra_inputs": ["plan"]}),
        "没有",
    )
    # Loop-back read: the writer (review) is downstream of the reader (design) in graph order — valid
    body = {
        "name": "demo",
        "entry": "design",
        "steps": {
            "design": {
                "provider": "fake",
                "config": "c",
                "extra_inputs": ["review-opinion"],
            },
            "review": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "review-opinion", "format": "origin", "consume": "once"}],
            },
        },
        "transitions": [
            {"from": "design", "when": {"status": "completed"}, "to": "review"},
            {"from": "review", "when": {"status": "completed"}, "to": "design"},
            {"from": "review", "when": {"status": "failed"}, "to": None},
        ],
    }
    validate_template(body)
    # Positive example: the writer is on the required path
    body_ok = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "plan", "format": "origin"}],
            },
            "b": {"provider": "fake", "config": "c", "extra_inputs": ["plan"]},
        },
        "transitions": [
            {"from": "a", "when": {"status": "completed"}, "to": "b"},
            {"from": "b", "when": {"status": "completed"}, "to": None},
        ],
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
            },
            "b": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "out", "format": "origin"}],
            },
        },
        entry="a",
        transitions=[
            {"from": "a", "when": {"status": "completed"}, "to": "b"},
            {"from": "b", "when": {"status": "completed"}, "to": None},
        ],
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


def test_config_blank_rejected() -> None:
    expect_invalid(make_body(step_a={"config": "   "}), "config")
    expect_invalid(make_body(step_a={"config": None}), "config")


def test_on_human_request_field() -> None:
    """on_human_request: agent steps may declare terminate / pause; human steps must not
    declare it; other values are rejected."""
    # Not declaring is valid (the default is terminate)
    validate_template(make_body())
    # Declaring terminate / pause explicitly is valid
    validate_template(make_body(step_a={"on_human_request": "terminate"}))
    validate_template(make_body(step_a={"on_human_request": "pause"}))
    # Other values are rejected
    expect_invalid(
        make_body(step_a={"on_human_request": "wait"}),
        "on_human_request",
    )
    # Human steps must not declare it
    expect_invalid(
        make_body(step_a={"type": "human", "config": "c", "on_human_request": "terminate"}),
        "human",
        "on_human_request",
    )


def test_max_human_requests_field_is_retired() -> None:
    """max_human_requests is retired (no question count cap anymore): the field is no longer
    validated and has no effect; a legacy template carrying it still validates (an upgrade is
    not blocked by a leftover field)."""
    validate_template(make_body(step_a={"max_human_requests": 1}))
    validate_template(make_body(step_a={"max_human_requests": 10}))
    # 任意取值都按未知键忽略(历史上非法的取值也不再拦截升级)
    validate_template(make_body(step_a={"max_human_requests": 0}))
    validate_template(make_body(step_a={"max_human_requests": "3"}))


def test_on_abnormal_exit_field() -> None:
    """on_abnormal_exit: a template-level attribute allowing only restart / resume; not declaring it is
    valid (the default is restart, the behavior is unchanged from current)."""
    validate_template(make_body())
    validate_template(make_body(on_abnormal_exit="restart"))
    validate_template(make_body(on_abnormal_exit="resume"))
    expect_invalid(make_body(on_abnormal_exit="continue"), "on_abnormal_exit")


def test_max_resume_depth_field() -> None:
    """max_resume_depth: the resume-chain length limit, an integer of 1-10; out-of-range and non-integer values are rejected."""
    validate_template(make_body(max_resume_depth=1))
    validate_template(make_body(max_resume_depth=10))
    expect_invalid(make_body(max_resume_depth=0), "max_resume_depth")
    expect_invalid(make_body(max_resume_depth=11), "max_resume_depth")
    expect_invalid(make_body(max_resume_depth="3"), "max_resume_depth")
    expect_invalid(make_body(max_resume_depth=1.5), "max_resume_depth")


def test_name_and_limits() -> None:
    """A template name with a __ prefix is rejected; the step count / transition count / max_loops /
    format_retries caps are enforced."""
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template({**make_body(), "name": "__single__"})
    assert "__" in "".join(exc_info.value.errors)

    big_steps = {f"s{i:02d}": {"provider": "fake", "config": "c"} for i in range(17)}
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template({**make_body(), "steps": big_steps, "entry": "s00"})
    assert "16" in "".join(exc_info.value.errors)

    many_rules = [{"from": "a", "when": {"output.v": f"值{i}"}, "to": None} for i in range(65)]
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template(
            make_body(
                step_a={
                    "provider": "fake",
                    "config": "c",
                    "output": {
                        "type": "marker",
                        "name": "v",
                        "pattern": "|".join(f"值{i}" for i in range(65)),
                    },
                },
                transitions=many_rules,
            )
        )
    assert "64" in "".join(exc_info.value.errors)

    expect_invalid(
        make_body(transitions=[{"from": "a", "when": "otherwise", "to": None, "max_loops": 0}]),
        "max_loops",
    )
    expect_invalid(
        make_body(transitions=[{"from": "a", "when": "otherwise", "to": None, "max_loops": 11}]),
        "max_loops",
    )
    expect_invalid(
        make_body(step_a={"provider": "fake", "config": "c", "format_retries": 3}),
        "format_retries",
    )


def test_entry_and_terminal_reachability() -> None:
    """entry must be a declared step; a terminal path must be reachable from entry."""
    expect_invalid(make_body(entry="ghost"), "entry")
    # a->b loop with no terminal path from either
    loop_body = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {"provider": "fake", "config": "c"},
            "b": {"provider": "fake", "config": "c"},
        },
        "transitions": [
            {"from": "a", "when": {"status": "completed"}, "to": "b"},
            {"from": "b", "when": {"status": "completed"}, "to": "a"},
        ],
    }
    expect_invalid(loop_body, "终态路径")
    # A terminal step (no transition rules) is itself a legal terminal path: a single step without rules passes
    validate_template({**make_body(), "transitions": []})


def test_deliverables_must_reference_declared_key() -> None:
    expect_invalid(make_body(deliverables=["ghost"]), "deliverables")
    validate_template(make_body(deliverables=["out"]))


def test_multiple_errors_collected() -> None:
    """Multiple violations are reported all at once (to make fixing templates easier for authors)."""
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template({"name": "", "entry": "x", "steps": {}})
    assert len(exc_info.value.errors) >= 3


# ---- join declarations (orchestration convergence T1) ----


def make_two_source_body() -> dict:
    """A valid template with two-source convergence: a -> b, a -> c, b -> c (c has two reachable sources);
    a join declaration can be appended to c as needed."""
    return {
        "name": "join-demo",
        "entry": "a",
        "steps": {
            "a": {"provider": "fake", "config": "做 A"},
            "b": {"provider": "fake", "config": "做 B"},
            "c": {"provider": "fake", "config": "做 C"},
        },
        "transitions": [
            {"from": "a", "when": {"status": "completed"}, "to": "b"},
            {"from": "a", "when": {"status": "completed"}, "to": "c"},
            {"from": "b", "when": {"status": "completed"}, "to": "c"},
            {"from": "c", "when": {"status": "completed"}, "to": None},
        ],
    }


def test_join_all_declared_on_two_source_step_passes() -> None:
    """Positive example: a two-source step declaring join="all" passes; the default (not declaring) also passes."""
    validate_template(make_two_source_body())
    body = make_two_source_body()
    body["steps"]["c"]["join"] = "all"
    validate_template(body)


def test_join_any_delivered_in_third_layer() -> None:
    """join="any" is delivered since T3: allowed by static validation (the first completed arrival of the wave enters)."""
    body = make_two_source_body()
    body["steps"]["c"]["join"] = "any"
    validate_template(body)


def test_join_value_out_of_range() -> None:
    """Only all / any are allowed as join values."""
    body = make_two_source_body()
    body["steps"]["c"]["join"] = "some"
    expect_invalid(body, "join", "all/any")


def test_join_on_entry_step_rejected() -> None:
    """Declaring join on the entry step is rejected."""
    body = make_two_source_body()
    body["steps"]["a"]["join"] = "all"
    expect_invalid(body, "entry", "join")


def test_join_on_single_source_step_rejected() -> None:
    """Declaring join on a step with a single possible source is rejected (the possible-source count is 1)."""
    body = make_two_source_body()
    body["transitions"] = [
        {"from": "a", "when": {"status": "completed"}, "to": "c"},
        {"from": "c", "when": {"status": "completed"}, "to": None},
    ]
    body["steps"]["c"]["join"] = "all"
    expect_invalid(body, "可能来源步骤数", "1")


def test_join_source_count_ignores_unreachable_from() -> None:
    """The possible-source count only counts from steps reachable from entry: rules of unreachable steps
    are not counted (the count is not inflated to allow it)."""
    body = make_two_source_body()
    # b is unreachable (no rule points to b) while the b->c rule still exists: the only reachable source is a,
    # the count is 1 -> declaring join is still rejected
    body["transitions"] = [
        {"from": "a", "when": {"status": "completed"}, "to": "c"},
        {"from": "b", "when": {"status": "completed"}, "to": "c"},
        {"from": "c", "when": {"status": "completed"}, "to": None},
    ]
    body["steps"]["c"]["join"] = "all"
    expect_invalid(body, "可能来源步骤数", "1")


def test_join_on_human_step_allowed_when_two_sources() -> None:
    """Human steps may also declare join (passes with two sources)."""
    body = make_two_source_body()
    body["steps"]["c"] = {"type": "human", "config": "请确认", "join": "all"}
    validate_template(body)


def test_output_entry_consume_and_reserved_name() -> None:
    """The consume field admits always/once (once declared by the writer); an output entry name ending
    with the reserved .response suffix is rejected; referencing <step>.response in extra_inputs passes
    (the auto response artifact is registered as a pseudo-writer)."""
    validate_template(
        make_body(
            steps={
                "a": {
                    "provider": "fake",
                    "config": "c",
                    "outputs": [{"name": "plan", "format": "origin", "consume": "once"}],
                },
                "b": {
                    "provider": "fake",
                    "config": "c",
                    "extra_inputs": ["a.response"],
                },
            },
            transitions=[
                {"from": "a", "when": {"status": "completed"}, "to": "b"},
                {"from": "b", "when": {"status": "completed"}, "to": None},
            ],
        )
    )
    expect_invalid(
        make_body(
            steps={
                "a": {
                    "provider": "fake",
                    "config": "c",
                    "outputs": [{"name": "plan", "format": "origin", "consume": "sometimes"}],
                },
            }
        ),
        "outputs.consume 只允许 always/once",
    )
    expect_invalid(
        make_body(
            steps={
                "a": {
                    "provider": "fake",
                    "config": "c",
                    "outputs": [{"name": "a.response", "format": "origin"}],
                },
            }
        ),
        "不允许以 .response 结尾",
    )


# ---- agent 值校验（Issue #90：provider metadata 快照可得时，agent 必须是 id）----


AGENT_IDS = {"kimi": ["auto", "default", "plan", "yolo"], "zcode": ["build", "plan", "yolo"]}


def test_agent_value_in_provider_list_passes() -> None:
    validate_template(make_body(step_a={"agent": "yolo"}), agent_ids_by_provider=AGENT_IDS)
    validate_template(make_body(step_a={"agent": None}), agent_ids_by_provider=AGENT_IDS)
    # formatter.agent 同一契约
    validate_template(
        make_body(formatter={"provider": "kimi", "agent": "plan"}),
        agent_ids_by_provider=AGENT_IDS,
    )


def test_agent_display_name_is_rejected_when_snapshot_available() -> None:
    # 这两条用例必须显式传入映射（expect_invalid 不带 agent_ids_by_provider）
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
    # provider 省略（发布时回填会话缺省）时无从校验
    body = make_body(step_a={"provider": None, "agent": "YOLO"})
    validate_template(body, agent_ids_by_provider=AGENT_IDS)
