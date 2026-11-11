"""Fan-out static validation matrix (protocol v3, #134).

Coverage: to-list branch shapes, the continue / default / when=true structural
rules, condition operators against the table's own result domain, object
entries carrying no routing, mode / max_parallel / parallel×resume, the
fan-out final_response requirement, and same-wave sibling read rejections.
"""

from __future__ import annotations

import pytest

from podium.conductor.templates import TemplateInvalid, compute_warnings, validate_template


def valid_fanout_body(**overrides) -> dict:
    """A valid fixed fan-out template: brief fans out to plan_a / plan_b, both converge on judge."""
    body: dict = {
        "name": "compete",
        "entry": "brief",
        "deliverables": ["chosen"],
        "final_response": {"artifact": "chosen"},
        "steps": {
            "brief": {
                "provider": "fake",
                "config": "任务书",
                "routing": [{"when": True, "to": ["plan_a", "plan_b"]}],
            },
            "plan_a": {
                "provider": "fake",
                "config": "方案 A",
                "outputs": [{"name": "pa", "format": "origin"}],
                "routing": [{"when": True, "to": "judge"}],
            },
            "plan_b": {
                "provider": "fake",
                "config": "方案 B",
                "outputs": [{"name": "pb", "format": "origin"}],
                "routing": [{"when": True, "to": "judge"}],
            },
            "judge": {
                "provider": "fake",
                "config": "评审",
                "extra_inputs": ["pa", "pb"],
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["已选定", "全部不合格"]},
                        "routing": [
                            {"when": "已选定", "to": "end"},
                            {"when": "otherwise", "to": "end"},
                        ],
                    },
                    {"name": "chosen", "format": "origin"},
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
    body["steps"]["plan_b"]["routing"] = []  # plan_b becomes unreachable; warnings only
    validate_template(body)


def test_to_list_rejections() -> None:
    for to, fragment in [
        ([], "to 列表不允许为空"),
        (["plan_a", "plan_a"], "不允许重复"),
        (["plan_a", "end"], "不允许混入"),
        (["ghost"], "未声明的步骤"),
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
                        "format": {"type": "enum", "values": ["通过", "需修改"]},
                        "routing": [{"when": "通过", "to": "end"}],
                    },
                    {"name": "out", "format": "origin"},
                ],
            },
            "b": {"provider": "fake", "config": "b"},
        },
    }


def test_continue_rejections() -> None:
    body = loop_body()
    body["steps"]["a"]["outputs"][0]["routing"] = [{"when": "通过", "to": "end", "continue": True}]
    assert_rejected(body, "continue")
    body = loop_body()
    body["steps"]["a"]["outputs"][0]["routing"] = [{"when": "通过", "to": "b", "continue": "yes"}]
    assert_rejected(body, "continue 必须是布尔值")


def test_otherwise_must_be_last_and_no_continue() -> None:
    body = loop_body()
    body["steps"]["a"]["outputs"][0]["routing"] = [
        {"when": "otherwise", "to": "b"},
        {"when": "通过", "to": "end"},
    ]
    assert_rejected(body, "最后一条")
    body = loop_body()
    body["steps"]["a"]["outputs"][0]["routing"] = [
        {"when": "通过", "to": "end"},
        {"when": "otherwise", "to": "b", "continue": True},
    ]
    assert_rejected(body, "otherwise 分支不允许声明 continue")


def test_true_branch_structure_rejections() -> None:
    # when=true without continue followed by more branches -> rejected
    body = loop_body()
    body["steps"]["a"]["routing"] = [
        {"when": True, "to": "b"},
        {"when": "重来", "to": "b"},
    ]
    assert_rejected(body, "when=true")
    # A table declaring when=true also declaring otherwise -> rejected (a forever-dead branch)
    body = loop_body()
    body["steps"]["a"]["routing"] = [
        {"when": True, "to": "b"},
        {"when": "otherwise", "to": "end"},
    ]
    assert_rejected(body, "otherwise")


# ---- Condition operators against the table's own result domain ----


def entry_routing_body(entry: dict, routing: list) -> dict:
    body = loop_body()
    body["steps"]["a"]["outputs"][0] = {**entry, "routing": routing}
    return body


def test_operator_object_rejections() -> None:
    list_entry = {"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}
    # Multiple operator keys
    assert_rejected(
        entry_routing_body(list_entry, [{"when": {"contains": "x", "in": ["y"]}, "to": "end"}]),
        "恰好一个操作符键",
    )
    # Unknown operator
    assert_rejected(
        entry_routing_body(list_entry, [{"when": {"includes": "x"}, "to": "end"}]),
        "操作符只允许",
    )
    # match / in / bare literal on a list result
    assert_rejected(entry_routing_body(list_entry, [{"when": "风险", "to": "end"}]), "清单结果")
    assert_rejected(
        entry_routing_body(list_entry, [{"when": {"match": "风险"}, "to": "end"}]), "清单结果"
    )
    assert_rejected(
        entry_routing_body(list_entry, [{"when": {"in": ["风险"]}, "to": "end"}]), "清单结果"
    )
    # contains / contains_any on a scalar result
    scalar_entry = {"name": "summary", "format": {"type": "string"}}
    assert_rejected(
        entry_routing_body(scalar_entry, [{"when": {"contains": "x"}, "to": "end"}]),
        "标量结果不允许 contains",
    )
    assert_rejected(
        entry_routing_body(scalar_entry, [{"when": {"contains_any": ["x"]}, "to": "end"}]),
        "标量结果不允许 contains_any",
    )


def test_operand_list_rejections() -> None:
    list_entry = {"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}
    for operand, fragment in [
        ([], "非空字符串列表"),
        (["a", "a"], "不允许重复"),
        ([str(i) for i in range(33)], "超过 32 项"),
        ("风险", "非空字符串列表"),
    ]:
        assert_rejected(
            entry_routing_body(list_entry, [{"when": {"contains_any": operand}, "to": "end"}]),
            fragment,
        )


def test_enum_literal_checks() -> None:
    enum_entry = {"name": "verdict", "format": {"type": "enum", "values": ["通过", "需修改"]}}
    validate_template(entry_routing_body(enum_entry, [{"when": "通过", "to": "end"}]))
    assert_rejected(entry_routing_body(enum_entry, [{"when": "意外", "to": "end"}]), "不在结果枚举")
    assert_rejected(
        entry_routing_body(enum_entry, [{"when": {"in": ["通过", "意外"]}, "to": "end"}]),
        "不在结果枚举",
    )
    validate_template(
        entry_routing_body(enum_entry, [{"when": {"in": ["通过", "需修改"]}, "to": "end"}])
    )


def test_object_entry_cannot_carry_routing() -> None:
    """An object entry's value is a whole JSON object — branch matching against it is not
    meaningful, so v3 rejects the routing with a pointer to declaring a dedicated entry."""
    body = loop_body()
    body["steps"]["a"]["outputs"][0] = {
        "name": "r",
        "format": {"type": "object", "fields": ["tags[]", "summary"]},
        "routing": [{"when": {"contains": "风险"}, "to": "end"}],
    }
    assert_rejected(body, "object 条目不支持路由")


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
    for bad in (0, 9, "3", True, 2.5):
        body = valid_fanout_body()
        body["max_parallel"] = bad
        assert_rejected(body, "max_parallel")


def test_parallel_resume_combination_rejected() -> None:
    body = valid_fanout_body()
    body["steps"]["brief"]["mode"] = "parallel"
    validate_template(body)
    body["on_abnormal_exit"] = "restart"
    validate_template(body)
    body["on_abnormal_exit"] = "resume"
    assert_rejected(body, "resume")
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
    assert_rejected(body, "同一分流轮的目标之间不允许互相")


def test_continue_chain_sibling_read_rejected() -> None:
    """Two branches of a continue chain can hit together: cross-reading between the two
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
                    {
                        "name": "tags",
                        "format": {"type": "list", "items": {"type": "string"}},
                        "routing": [
                            {"when": {"contains": "甲"}, "continue": True, "to": "x"},
                            {"when": {"contains": "乙"}, "to": "y"},
                            {"when": "otherwise", "to": "end"},
                        ],
                    }
                ],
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
    }
    assert_rejected(body, "同一分流轮的目标之间不允许互相")


def test_sequential_branches_sibling_read_not_rejected() -> None:
    """Two branches without continue cannot hit together (the first hit stops the table):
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
                    {
                        "name": "tags",
                        "format": {"type": "list", "items": {"type": "string"}},
                        "routing": [
                            {"when": {"contains": "甲"}, "to": "x"},
                            {"when": {"contains": "乙"}, "to": "y"},
                            {"when": "otherwise", "to": "end"},
                        ],
                    }
                ],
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
    }
    # Sequentially exclusive branches are not same-wave siblings (the template may
    # still be rejected by other checks — e.g. final_response — but never as fan-out cross-read)
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template(body)
    assert not any("同一分流轮" in e for e in exc_info.value.errors)


def test_delete_semantics_allows_fixed_branch_read() -> None:
    """The judge reads fixed fan-out branch artifacts: valid."""
    validate_template(valid_fanout_body())


def test_conditional_branch_artifact_read_is_legal() -> None:
    """Reading an artifact of a conditionally activated branch passes (omit-if-missing)."""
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
                        "format": {"type": "enum", "values": ["通过", "需修改"]},
                        "routing": [
                            {"when": "需修改", "to": "risk"},
                            {"when": "otherwise", "to": "sum"},
                        ],
                    }
                ],
            },
            "risk": {
                "provider": "fake",
                "config": "r",
                "outputs": [{"name": "risk", "format": "origin"}],
                "routing": [{"when": True, "to": "sum"}],
            },
            "sum": {
                "provider": "fake",
                "config": "s",
                "extra_inputs": ["risk"],
                "outputs": [{"name": "out", "format": "origin"}],
            },
        },
    }
    validate_template(body)


# ---- Advisory-level warnings (non-blocking, per-Result coverage) ----


def test_warnings_enum_missing_values() -> None:
    body = valid_fanout_body()
    body["steps"]["judge"]["outputs"][0]["routing"] = [
        {"when": "已选定", "to": "end"},
        {"when": "全部不合格", "to": "end"},
    ]
    # Removing the default branch leaves 已选定 covered but... both literals covered -> silent
    assert not any("judge" in w for w in compute_warnings(body))
    # Dropping one literal's branch leaves the value uncovered -> named warning
    body["steps"]["judge"]["outputs"][0]["routing"] = [{"when": "已选定", "to": "end"}]
    warnings = compute_warnings(body)
    assert any("judge" in w and "全部不合格" in w for w in warnings)


def test_warnings_open_domain_requires_default() -> None:
    body = valid_fanout_body()
    # judge routes on its response with a literal only (open domain, no default) -> warning
    body["steps"]["judge"]["outputs"][0].pop("routing")
    body["steps"]["judge"]["routing"] = [{"when": "选定完毕", "to": "end"}]
    warnings = compute_warnings(body)
    assert any("judge" in w and "开放取值" in w for w in warnings)


def test_warnings_absent_for_well_formed_fanout() -> None:
    warnings = compute_warnings(valid_fanout_body())
    assert not any("judge" in w for w in warnings)
    # loop_body: step a's enum table covers only 通过 (需修改 uncovered -> named warning);
    # step b is referenced by no branch -> unreachable warning
    loop_warnings = compute_warnings(loop_body())
    assert len(loop_warnings) == 2
    assert any("步骤 a" in w and "需修改" in w for w in loop_warnings)
    assert any("步骤 b" in w and "不可达" in w for w in loop_warnings)
