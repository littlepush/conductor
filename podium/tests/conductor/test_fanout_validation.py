"""T2 fan-out static validation matrix (the validation part of design doc §8.3 verification items 1 / 2 / 13).

Coverage: every static rejection item of §4.2.5 and the advisory-level warnings
(non-blocking).
"""

from __future__ import annotations

import pytest

from podium.conductor.templates import TemplateInvalid, compute_warnings, validate_template


def valid_fanout_body(**overrides) -> dict:
    """A valid fixed fan-out template (the skeleton of §4.2.6 competition mode)."""
    body: dict = {
        "name": "compete",
        "entry": "brief",
        "deliverables": ["chosen"],
        "final_response": {"artifact": "chosen"},
        "steps": {
            "brief": {"provider": "fake", "config": "任务书"},
            "plan_a": {
                "provider": "fake",
                "config": "方案 A",
                "outputs": [{"name": "pa", "format": "origin"}],
            },
            "plan_b": {
                "provider": "fake",
                "config": "方案 B",
                "outputs": [{"name": "pb", "format": "origin"}],
            },
            "judge": {
                "provider": "fake",
                "config": "评审",
                "extra_inputs": ["pa", "pb"],
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["已选定", "全部不合格"]},
                    },
                    {"name": "chosen", "format": "origin"},
                ],
            },
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["plan_a", "plan_b"]},
            {"from": "plan_a", "when": {"status": "completed"}, "to": "judge"},
            {"from": "plan_b", "when": {"status": "completed"}, "to": "judge"},
            {"from": "judge", "when": {"output.verdict": "已选定"}, "to": None},
            {"from": "judge", "when": "otherwise", "to": "failed", "message": "全部不合格"},
        ],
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


def test_to_list_ok_and_single_string_shorthand_ok() -> None:
    validate_template(valid_fanout_body())  # a target-list template is valid
    # A single-element list is also a valid syntactic form (fan-out is determined by syntax, not by normalized semantics)
    body = {
        "name": "t1",
        "entry": "brief",
        "final_response": {"artifact": "out"},
        "steps": {
            "brief": {"provider": "fake", "config": "c"},
            "plan_a": {
                "provider": "fake",
                "config": "a",
                "outputs": [{"name": "pa", "format": "origin"}],
            },
            "end": {
                "provider": "fake",
                "config": "e",
                "extra_inputs": ["pa"],
                "outputs": [{"name": "out", "format": "origin"}],
            },
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["plan_a"]},
            {"from": "plan_a", "when": {"status": "completed"}, "to": "end"},
            {"from": "end", "when": {"status": "completed"}, "to": None},
        ],
    }
    validate_template(body)


def test_to_list_rejections() -> None:
    for to, fragment in [
        ([], "to 列表不允许为空"),
        (["plan_a", "plan_a"], "不允许重复"),
        (["plan_a", None], "不允许混入"),
        (["plan_a", "failed"], "不允许混入"),
        (["ghost"], "未声明的步骤"),
    ]:
        body = valid_fanout_body()
        body["transitions"][0]["to"] = to
        assert_rejected(body, fragment)


# ---- continue and always / otherwise structure ----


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
                    {"name": "v", "format": {"type": "enum", "values": ["通过", "需修改"]}},
                    {"name": "out", "format": "origin"},
                ],
            },
            "b": {"provider": "fake", "config": "b"},
        },
        "transitions": [
            {"from": "a", "when": {"output.v": "通过"}, "to": None},
        ],
    }


def test_continue_rejections() -> None:
    body = loop_body()
    body["transitions"] = [
        {"from": "a", "when": {"output.v": "通过"}, "to": None, "continue": True},
    ]
    assert_rejected(body, "continue")
    body = loop_body()
    body["transitions"] = [
        {"from": "a", "when": {"output.v": "通过"}, "to": "b", "continue": "yes"},
    ]
    assert_rejected(body, "continue 必须是布尔值")


def test_otherwise_must_be_last_and_no_continue() -> None:
    body = loop_body()
    body["transitions"] = [
        {"from": "a", "when": "otherwise", "to": "b"},
        {"from": "a", "when": {"output.v": "通过"}, "to": None},
    ]
    assert_rejected(body, "最后一条")
    body = loop_body()
    body["transitions"] = [
        {"from": "a", "when": {"output.v": "通过"}, "to": None},
        {"from": "a", "when": "otherwise", "to": "b", "continue": True},
    ]
    assert_rejected(body, "otherwise 规则不允许声明 continue")


def test_always_structure_rejections() -> None:
    # always without continue followed by more rules -> rejected
    body = loop_body()
    body["transitions"] = [
        {"from": "a", "when": "always", "to": "b"},
        {"from": "a", "when": {"output.v": "通过"}, "to": None},
    ]
    assert_rejected(body, "always 规则之后不允许再有规则")
    # A step declaring always also declaring otherwise -> rejected (an always-false dead rule)
    body = loop_body()
    body["transitions"] = [
        {"from": "a", "when": "always", "to": "b"},
        {"from": "a", "when": "otherwise", "to": None},
    ]
    assert_rejected(body, "otherwise")


# ---- Condition operators ----


def condition_step_body(entries: list, when: dict) -> dict:
    return {
        "name": "t",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [*entries, {"name": "out", "format": "origin"}],
            },
            "b": {"provider": "fake", "config": "b"},
        },
        "transitions": [{"from": "a", "when": when, "to": "b"}],
    }


def test_operator_object_rejections() -> None:
    entries = [{"name": "r", "format": {"type": "object", "fields": ["tags[]", "summary"]}}]
    # Multiple operator keys
    assert_rejected(
        condition_step_body(entries, {"output.tags": {"contains": "x", "in": ["y"]}}),
        "恰好一个操作符键",
    )
    # Unknown operator
    assert_rejected(
        condition_step_body(entries, {"output.tags": {"includes": "x"}}), "操作符只允许"
    )
    # match / in on a list field
    assert_rejected(condition_step_body(entries, {"output.tags": "风险"}), "清单字段")
    assert_rejected(condition_step_body(entries, {"output.tags": {"match": "风险"}}), "清单字段")
    assert_rejected(condition_step_body(entries, {"output.tags": {"in": ["风险"]}}), "清单字段")
    # contains / contains_any on a scalar field
    assert_rejected(condition_step_body(entries, {"output.summary": {"contains": "x"}}), "标量字段")
    assert_rejected(
        condition_step_body(entries, {"output.summary": {"contains_any": ["x"]}}), "标量字段"
    )
    # A bare-value condition on a list field is rejected (a list operator must be declared explicitly)
    assert_rejected(condition_step_body(entries, {"output.tags": "风险"}), "清单字段")


def test_operand_list_rejections() -> None:
    entries = [{"name": "r", "format": {"type": "object", "fields": ["tags[]"]}}]
    for operand, fragment in [
        ([], "非空字符串列表"),
        (["a", "a"], "不允许重复"),
        ([str(i) for i in range(33)], "超过 32 项"),
        ("风险", "非空字符串列表"),
    ]:
        assert_rejected(
            condition_step_body(entries, {"output.tags": {"contains_any": operand}}), fragment
        )
    # status in containing an illegal terminal state
    assert_rejected(
        condition_step_body(entries, {"status": {"in": ["failed", "running"]}}), "in 取值只允许"
    )
    # contains is not allowed on status
    assert_rejected(
        condition_step_body(entries, {"status": {"contains": "failed"}}), "裸值 / match / in"
    )


def test_marker_condition_enum_checks() -> None:
    entries = [{"name": "verdict", "format": {"type": "enum", "values": ["通过", "需修改"]}}]
    validate_template(condition_step_body(entries, {"output.verdict": "通过"}))
    assert_rejected(condition_step_body(entries, {"output.verdict": "意外"}), "不在契约枚举")
    assert_rejected(
        condition_step_body(entries, {"output.verdict": {"in": ["通过", "意外"]}}), "不在契约枚举"
    )
    validate_template(condition_step_body(entries, {"output.verdict": {"in": ["通过", "需修改"]}}))


# ---- mode / fan-out final_response / sibling reads ----


def test_mode_serial_ok_and_parallel_delivered() -> None:
    """mode=serial is the valid default; parallel is delivered since T3 (allowed by validation)."""
    body = valid_fanout_body()
    body["steps"]["brief"]["mode"] = "serial"
    validate_template(body)
    body["steps"]["brief"]["mode"] = "parallel"
    validate_template(body)


def test_max_parallel_range() -> None:
    """max_parallel must be an integer within [1, 8]; out-of-range / non-integer values are rejected."""
    body = valid_fanout_body()
    body["max_parallel"] = 2
    validate_template(body)
    for bad in (0, 9, "3", True, 2.5):
        body = valid_fanout_body()
        body["max_parallel"] = bad
        assert_rejected(body, "max_parallel")


def test_parallel_resume_combination_rejected() -> None:
    """parallel x resume are mutually exclusive (§4.3.4 first-version limitation): rejected statically with the alternative named."""
    body = valid_fanout_body()
    body["steps"]["brief"]["mode"] = "parallel"
    validate_template(body)  # no resume declared: valid
    body["on_abnormal_exit"] = "restart"
    validate_template(body)  # restart: valid
    body["on_abnormal_exit"] = "resume"
    assert_rejected(body, "resume")
    # serial templates x resume: supported as usual
    body = valid_fanout_body()
    body["on_abnormal_exit"] = "resume"
    validate_template(body)


def test_fanout_requires_final_response() -> None:
    body = valid_fanout_body()
    body.pop("final_response")
    assert_rejected(body, "final_response")
    # A single-value shorthand is not a fan-out: plain templates without final_response stay valid
    plain = loop_body()
    plain.pop("final_response")
    plain["steps"]["a"].pop("outputs")
    plain["transitions"] = [{"from": "a", "when": {"status": "completed"}, "to": None}]
    validate_template(plain)


def test_sibling_cross_read_rejected() -> None:
    body = valid_fanout_body()
    # plan_a reading a key written by same-wave target plan_b -> rejected
    body["steps"]["plan_a"]["extra_inputs"] = ["pb"]
    assert_rejected(body, "同一分流轮的目标之间不允许互相")


def test_continue_chain_sibling_read_rejected() -> None:
    """Two rules of a continue chain can hit together (the whole interval [i, j) declares continue):
    cross-reading between the two targets belongs to the same fan-out wave and is rejected as well
    (resolution #17: between the targets of one fan-out wave)."""
    body = {
        "name": "chain",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "r", "format": {"type": "object", "fields": ["tags[]"]}}],
            },
            "x": {
                "provider": "fake",
                "config": "x",
                "extra_inputs": ["ky"],
                "outputs": [{"name": "out", "format": "origin"}],
            },
            "y": {
                "provider": "fake",
                "config": "y",
                "outputs": [{"name": "ky", "format": "origin"}],
            },
        },
        "transitions": [
            {"from": "a", "when": {"output.tags": {"contains": "甲"}}, "continue": True, "to": "x"},
            {"from": "a", "when": {"output.tags": {"contains": "乙"}}, "to": "y"},
            {"from": "x", "when": {"status": "completed"}, "to": None},
            {"from": "y", "when": {"status": "completed"}, "to": None},
        ],
    }
    assert_rejected(body, "同一分流轮的目标之间不允许互相")


def test_sequential_rules_sibling_read_not_sibling_rejected() -> None:
    """Two rules without continue cannot hit together (different waves): the same-wave rejection does not
    apply (it may still be rejected by other checks such as "path required", but not as fan-out cross-read)."""
    body = {
        "name": "seq",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [{"name": "r", "format": {"type": "object", "fields": ["tags[]"]}}],
            },
            "x": {
                "provider": "fake",
                "config": "x",
                "extra_inputs": ["ky"],
                "outputs": [{"name": "out", "format": "origin"}],
            },
            "y": {
                "provider": "fake",
                "config": "y",
                "outputs": [{"name": "ky", "format": "origin"}],
            },
        },
        "transitions": [
            {"from": "a", "when": {"output.tags": {"contains": "甲"}}, "to": "x"},
            {"from": "a", "when": {"output.tags": {"contains": "乙"}}, "to": "y"},
            {"from": "x", "when": {"status": "completed"}, "to": None},
            {"from": "y", "when": {"status": "completed"}, "to": None},
        ],
    }
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template(body)
    assert not any("同一分流轮" in e for e in exc_info.value.errors)


def test_delete_semantics_upgrade_allows_fixed_branch_read() -> None:
    """A §4.2.6 template (the judge reads fixed fan-out branch artifacts) passes the validator — the old deletion definition would have rejected it wrongly."""
    validate_template(valid_fanout_body())


def test_conditional_branch_artifact_read_is_legal() -> None:
    """Reading an artifact of a conditionally activated branch passes (the former must-pass
    rejection is gone — the omit-if-missing rule made a valueless key a legal prompt: when
    the branch is not activated, the reader simply omits the key)."""
    body = {
        "name": "t",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "outputs": [
                    {"name": "v", "format": {"type": "enum", "values": ["通过", "需修改"]}}
                ],
            },
            "risk": {
                "provider": "fake",
                "config": "r",
                "outputs": [{"name": "risk", "format": "origin"}],
            },
            "sum": {
                "provider": "fake",
                "config": "s",
                "extra_inputs": ["risk"],
                "outputs": [{"name": "out", "format": "origin"}],
            },
        },
        "transitions": [
            {"from": "a", "when": {"output.v": "需修改"}, "to": "risk"},
            {"from": "a", "when": "otherwise", "to": "sum"},
            {"from": "risk", "when": {"status": "completed"}, "to": "sum"},
            {"from": "sum", "when": {"status": "completed"}, "to": None},
        ],
    }
    validate_template(body)


# ---- Advisory-level warnings (non-blocking) ----


def test_warnings_contract_condition_without_otherwise() -> None:
    body = valid_fanout_body()
    body["transitions"] = [
        {"from": "brief", "when": {"status": "completed"}, "to": ["plan_a", "plan_b"]},
        {"from": "plan_a", "when": {"status": "completed"}, "to": "judge"},
        {"from": "plan_b", "when": {"status": "completed"}, "to": "judge"},
        # judge has an output-contract condition rule but no otherwise -> warning
        {"from": "judge", "when": {"output.verdict": "已选定"}, "to": None},
    ]
    assert validate_template(body) is None  # non-blocking
    warnings = compute_warnings(body)
    assert any("judge" in w and "otherwise" in w for w in warnings)


def test_warnings_status_conditions_incomplete() -> None:
    body = valid_fanout_body()
    body["steps"]["judge"].pop("outputs")
    body["transitions"] = [
        {"from": "brief", "when": {"status": "completed"}, "to": ["plan_a", "plan_b"]},
        {"from": "plan_a", "when": {"status": "completed"}, "to": "judge"},
        {"from": "plan_b", "when": {"status": "completed"}, "to": "judge"},
        # Only status conditions (covering completed alone) with no otherwise -> warning
        {"from": "judge", "when": {"status": "completed"}, "to": None},
    ]
    warnings = compute_warnings(body)
    assert any("judge" in w and "status" in w for w in warnings)


def test_warnings_status_in_operator_expanded_not_crash() -> None:
    """A status condition in the in-operator form: expanded per operand for normalization (no crash);
    covering only part of the terminal states with no otherwise -> a warning instead of a runtime exception."""
    body = valid_fanout_body()
    body["steps"]["judge"].pop("outputs")
    body["steps"]["judge"].pop("extra_inputs")
    body["steps"]["judge"]["outputs"] = [{"name": "chosen", "format": "origin"}]
    body["transitions"] = [
        {"from": "brief", "when": {"status": "completed"}, "to": ["plan_a", "plan_b"]},
        {"from": "plan_a", "when": {"status": "completed"}, "to": "judge"},
        {"from": "plan_b", "when": {"status": "completed"}, "to": "judge"},
        {
            "from": "judge",
            "when": {"status": {"in": ["completed", "failed"]}},
            "to": None,
        },
    ]
    validate_template(body)  # a valid template, non-blocking
    warnings = compute_warnings(body)
    assert any("judge" in w and "status" in w for w in warnings)


def test_warnings_status_in_full_coverage_no_warning() -> None:
    """A status in covering all four terminal states: no uncovered warning anymore."""
    body = valid_fanout_body()
    body["steps"]["judge"].pop("outputs")
    body["transitions"] = [
        {"from": "brief", "when": {"status": "completed"}, "to": ["plan_a", "plan_b"]},
        {"from": "plan_a", "when": {"status": "completed"}, "to": "judge"},
        {"from": "plan_b", "when": {"status": "completed"}, "to": "judge"},
        {
            "from": "judge",
            "when": {"status": {"in": ["completed", "failed", "error", "cancelled"]}},
            "to": None,
        },
    ]
    assert not any("judge" in w and "status" in w for w in compute_warnings(body))


def test_warnings_absent_for_well_formed_fanout() -> None:
    warnings = compute_warnings(valid_fanout_body())
    # The judge / manual-style exits are already converged with otherwise, so no warning; plan_a / plan_b
    # only having a status:completed single rule is within the warning scope (exit-risk advisory, non-blocking)
    assert not any("judge" in w for w in warnings)
    # loop_body：步骤 a 只有单条输出条件规则、没有 otherwise / always → 缺 otherwise
    # 提示；步骤 b 未被任何转移引用 → 从 entry 不可达提示（扩展后的全量提示口径，
    # 模板校验单点化）
    loop_warnings = compute_warnings(loop_body())
    assert len(loop_warnings) == 2
    assert any("步骤 a" in w and "otherwise" in w for w in loop_warnings)
    assert any("步骤 b" in w and "不可达" in w for w in loop_warnings)
