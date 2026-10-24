"""T2 分流静态校验矩阵（设计文档 §8.3 验证项 1 / 2 / 13 的校验部分）。

覆盖 §4.2.5 全部静态拒绝项与提示级 warnings（不阻断）。
"""

from __future__ import annotations

import pytest

from podium.conductor.templates import TemplateInvalid, compute_warnings, validate_template


def valid_fanout_body(**overrides) -> dict:
    """合法的固定分流模板（§4.2.6 竞争模式的骨架）。"""
    body: dict = {
        "name": "compete",
        "entry": "brief",
        "deliverables": ["chosen"],
        "final_response": {"artifact": "chosen"},
        "steps": {
            "brief": {"provider": "fake", "config": "任务书"},
            "plan_a": {"provider": "fake", "config": "方案 A", "artifact": {"name": "pa"}},
            "plan_b": {"provider": "fake", "config": "方案 B", "artifact": {"name": "pb"}},
            "judge": {
                "provider": "fake",
                "config": "评审",
                "extra_inputs": ["pa", "pb"],
                "output": {"type": "marker", "name": "verdict", "pattern": "已选定|全部不合格"},
                "artifact": {"name": "chosen"},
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


# ---- to 列表 ----


def test_to_list_ok_and_single_string_shorthand_ok() -> None:
    validate_template(valid_fanout_body())  # 目标列表模板合法
    # 单元素列表同样是合法语法形态（fan-out 判定按语法，不按归一化语义）
    body = {
        "name": "t1",
        "entry": "brief",
        "final_response": {"artifact": "out"},
        "steps": {
            "brief": {"provider": "fake", "config": "c"},
            "plan_a": {"provider": "fake", "config": "a", "artifact": {"name": "pa"}},
            "end": {
                "provider": "fake",
                "config": "e",
                "extra_inputs": ["pa"],
                "artifact": {"name": "out"},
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


# ---- continue 与 always / otherwise 结构 ----


def loop_body() -> dict:
    return {
        "name": "t",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "output": {"type": "marker", "name": "v", "pattern": "通过|需修改"},
                "artifact": {"name": "out"},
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
    # always 未声明 continue 且其后还有规则 → 拒绝
    body = loop_body()
    body["transitions"] = [
        {"from": "a", "when": "always", "to": "b"},
        {"from": "a", "when": {"output.v": "通过"}, "to": None},
    ]
    assert_rejected(body, "always 规则之后不允许再有规则")
    # 声明 always 的步骤同时声明 otherwise → 拒绝（永假死规则）
    body = loop_body()
    body["transitions"] = [
        {"from": "a", "when": "always", "to": "b"},
        {"from": "a", "when": "otherwise", "to": None},
    ]
    assert_rejected(body, "otherwise")


# ---- 条件操作符 ----


def json_step_body(output: dict, when: dict) -> dict:
    return {
        "name": "t",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {"provider": "fake", "config": "c", "output": output, "artifact": {"name": "out"}},
            "b": {"provider": "fake", "config": "b"},
        },
        "transitions": [{"from": "a", "when": when, "to": "b"}],
    }


def test_operator_object_rejections() -> None:
    output = {"type": "json", "name": "r", "fields": ["tags[]", "summary"]}
    # 多个操作符键
    assert_rejected(
        json_step_body(output, {"output.tags": {"contains": "x", "in": ["y"]}}),
        "恰好一个操作符键",
    )
    # 未知操作符
    assert_rejected(json_step_body(output, {"output.tags": {"includes": "x"}}), "操作符只允许")
    # match / in 用于清单字段
    assert_rejected(json_step_body(output, {"output.tags": "风险"}), "清单字段")
    assert_rejected(json_step_body(output, {"output.tags": {"match": "风险"}}), "清单字段")
    assert_rejected(json_step_body(output, {"output.tags": {"in": ["风险"]}}), "清单字段")
    # contains / contains_any 用于标量字段
    assert_rejected(json_step_body(output, {"output.summary": {"contains": "x"}}), "标量字段")
    assert_rejected(json_step_body(output, {"output.summary": {"contains_any": ["x"]}}), "标量字段")
    # 清单字段裸值条件拒绝（必须显式声明清单操作符）
    assert_rejected(json_step_body(output, {"output.tags": "风险"}), "清单字段")


def test_operand_list_rejections() -> None:
    output = {"type": "json", "name": "r", "fields": ["tags[]"]}
    for operand, fragment in [
        ([], "非空字符串列表"),
        (["a", "a"], "不允许重复"),
        ([str(i) for i in range(33)], "超过 32 项"),
        ("风险", "非空字符串列表"),
    ]:
        assert_rejected(
            json_step_body(output, {"output.tags": {"contains_any": operand}}), fragment
        )
    # status 的 in 含非法终态
    assert_rejected(
        json_step_body(output, {"status": {"in": ["failed", "running"]}}), "in 取值只允许"
    )
    # status 不允许 contains
    assert_rejected(json_step_body(output, {"status": {"contains": "failed"}}), "裸值 / match / in")


def test_marker_condition_enum_checks() -> None:
    output = {"type": "marker", "name": "verdict", "pattern": "通过|需修改"}
    validate_template(json_step_body(output, {"output.verdict": "通过"}))
    assert_rejected(json_step_body(output, {"output.verdict": "意外"}), "不在契约枚举")
    assert_rejected(
        json_step_body(output, {"output.verdict": {"in": ["通过", "意外"]}}), "不在契约枚举"
    )
    validate_template(json_step_body(output, {"output.verdict": {"in": ["通过", "需修改"]}}))


# ---- mode / fan-out final_response / 兄弟读取 ----


def test_mode_serial_ok_and_parallel_delivered() -> None:
    """mode=serial 缺省合法；parallel 自 T3 起交付（校验放行）。"""
    body = valid_fanout_body()
    body["steps"]["brief"]["mode"] = "serial"
    validate_template(body)
    body["steps"]["brief"]["mode"] = "parallel"
    validate_template(body)


def test_max_parallel_range() -> None:
    """max_parallel 必须是 [1, 8] 内的整数；越界 / 非整数拒绝。"""
    body = valid_fanout_body()
    body["max_parallel"] = 2
    validate_template(body)
    for bad in (0, 9, "3", True, 2.5):
        body = valid_fanout_body()
        body["max_parallel"] = bad
        assert_rejected(body, "max_parallel")


def test_parallel_resume_combination_rejected() -> None:
    """parallel × resume 互斥（§4.3.4 首版限制）：静态拒绝且信息指明替代。"""
    body = valid_fanout_body()
    body["steps"]["brief"]["mode"] = "parallel"
    validate_template(body)  # 未声明 resume：合法
    body["on_abnormal_exit"] = "restart"
    validate_template(body)  # restart：合法
    body["on_abnormal_exit"] = "resume"
    assert_rejected(body, "resume")
    # serial 模板 × resume：照常支持
    body = valid_fanout_body()
    body["on_abnormal_exit"] = "resume"
    validate_template(body)


def test_fanout_requires_final_response() -> None:
    body = valid_fanout_body()
    body.pop("final_response")
    assert_rejected(body, "final_response")
    # 单值简写不算 fan-out：普通模板无 final_response 仍然合法
    plain = loop_body()
    plain.pop("final_response")
    plain["steps"]["a"].pop("artifact")
    validate_template(plain)


def test_sibling_cross_read_rejected() -> None:
    body = valid_fanout_body()
    # plan_a 读取同波目标 plan_b 写入的 key → 拒绝
    body["steps"]["plan_a"]["extra_inputs"] = ["pb"]
    assert_rejected(body, "同一分流轮的目标之间不允许互相")


def test_continue_chain_sibling_read_rejected() -> None:
    """continue 链两规则可同命中（区间 [i, j) 全部声明 continue）：两目标的
    互相读取同属一轮，同样拒绝（决议 #17：同一分流轮的目标之间）。"""
    body = {
        "name": "chain",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "output": {"type": "json", "name": "r", "fields": ["tags[]"]},
            },
            "x": {
                "provider": "fake",
                "config": "x",
                "extra_inputs": ["ky"],
                "artifact": {"name": "out"},
            },
            "y": {"provider": "fake", "config": "y", "artifact": {"name": "ky"}},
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
    """两规则无 continue 不可同命中（不同轮）：不做同波拒绝（可被
    「路径必经」等其他检查拒绝，但不是分流轮互读）。"""
    body = {
        "name": "seq",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "output": {"type": "json", "name": "r", "fields": ["tags[]"]},
            },
            "x": {
                "provider": "fake",
                "config": "x",
                "extra_inputs": ["ky"],
                "artifact": {"name": "out"},
            },
            "y": {"provider": "fake", "config": "y", "artifact": {"name": "ky"}},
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
    """§4.2.6 模板（judge 读固定分流分支产物）过校验器——旧删除口径会误拒。"""
    validate_template(valid_fanout_body())


def test_conditional_branch_artifact_read_still_rejected() -> None:
    """读取条件激活分支的产物仍被拒（读取保证不被条件激活破坏）。"""
    body = {
        "name": "t",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {
                "provider": "fake",
                "config": "c",
                "output": {"type": "marker", "name": "v", "pattern": "通过|需修改"},
            },
            "risk": {"provider": "fake", "config": "r", "artifact": {"name": "risk"}},
            "sum": {
                "provider": "fake",
                "config": "s",
                "extra_inputs": ["risk"],
                "artifact": {"name": "out"},
            },
        },
        "transitions": [
            {"from": "a", "when": {"output.v": "需修改"}, "to": "risk"},
            {"from": "a", "when": "otherwise", "to": "sum"},
            {"from": "risk", "when": {"status": "completed"}, "to": "sum"},
            {"from": "sum", "when": {"status": "completed"}, "to": None},
        ],
    }
    assert_rejected(body, "绕过 key")


# ---- 提示级 warnings（不阻断） ----


def test_warnings_contract_condition_without_otherwise() -> None:
    body = valid_fanout_body()
    body["transitions"] = [
        {"from": "brief", "when": {"status": "completed"}, "to": ["plan_a", "plan_b"]},
        {"from": "plan_a", "when": {"status": "completed"}, "to": "judge"},
        {"from": "plan_b", "when": {"status": "completed"}, "to": "judge"},
        # judge 有输出契约条件规则但无 otherwise → 提示
        {"from": "judge", "when": {"output.verdict": "已选定"}, "to": None},
    ]
    assert validate_template(body) is None  # 不阻断
    warnings = compute_warnings(body)
    assert any("judge" in w and "otherwise" in w for w in warnings)


def test_warnings_status_conditions_incomplete() -> None:
    body = valid_fanout_body()
    body["steps"]["judge"].pop("output")
    body["transitions"] = [
        {"from": "brief", "when": {"status": "completed"}, "to": ["plan_a", "plan_b"]},
        {"from": "plan_a", "when": {"status": "completed"}, "to": "judge"},
        {"from": "plan_b", "when": {"status": "completed"}, "to": "judge"},
        # 仅 status 条件（只覆盖 completed）且无 otherwise → 提示
        {"from": "judge", "when": {"status": "completed"}, "to": None},
    ]
    warnings = compute_warnings(body)
    assert any("judge" in w and "status" in w for w in warnings)


def test_warnings_status_in_operator_expanded_not_crash() -> None:
    """status 条件为 in 操作符形态：按操作数展开归一（不崩溃）；只覆盖部分
    终态且无 otherwise → 提示而非运行期异常。"""
    body = valid_fanout_body()
    body["steps"]["judge"].pop("output")
    body["steps"]["judge"].pop("extra_inputs")
    body["steps"]["judge"].pop("artifact")
    body["steps"]["judge"]["artifact"] = {"name": "chosen"}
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
    validate_template(body)  # 合法模板，不阻断
    warnings = compute_warnings(body)
    assert any("judge" in w and "status" in w for w in warnings)


def test_warnings_status_in_full_coverage_no_warning() -> None:
    """status 的 in 覆盖全部四种终态：不再提示未覆盖。"""
    body = valid_fanout_body()
    body["steps"]["judge"].pop("output")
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
    # judge / manual 类出口已用 otherwise 收敛，不再提示；plan_a / plan_b
    # 仅有 status:completed 单规则属提示范围（出口风险提示，不阻断）
    assert not any("judge" in w for w in warnings)
    assert compute_warnings(loop_body()) == []
