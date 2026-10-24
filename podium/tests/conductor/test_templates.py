"""编排模板静态校验矩阵测试（设计文档 §8.2 / §10 C0）。

每条规则至少一个反例：otherwise 位置强制、to 三类取值、保留字与
__formatter 后缀、条件引用未声明契约、final_response 图检查、
extra_inputs 存在性与路径必经、format schema 全部非法形态、
update_mode 值域、formatter 配置、human 步骤约束、命名与规模限制。
"""

from __future__ import annotations

import pytest

from podium.conductor.templates import TemplateInvalid, validate_template


def make_body(**overrides) -> dict:
    """合法最小模板（单步骤单规则），按需覆盖字段。"""
    body: dict = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "做第一件事",
                "artifact": {"name": "out"},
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
    """断言模板被拒，且错误信息含给定片段。"""
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template(body)
    message = "；".join(exc_info.value.errors)
    for fragment in fragments:
        assert fragment in message, f"错误信息缺少 {fragment!r}：{message}"


def test_valid_minimal_template_passes() -> None:
    validate_template(make_body())


def test_otherwise_must_be_last() -> None:
    """otherwise 位置强制：非最后一条被拒、两条被拒、位列最后通过。"""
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
    """to 三类合法取值：已声明步骤 id / null / "failed"；未知 id 与非法字面量被拒。"""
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
    """步骤名：保留字 failed / main / _main 被拒，__formatter 后缀被拒，非法形态被拒。"""
    for bad in ("failed", "main"):
        body = make_body()
        body["steps"][bad] = body["steps"].pop("a")
        body["entry"] = bad
        body["transitions"] = [{"from": bad, "when": {"status": "completed"}, "to": None}]
        expect_invalid(body, "保留字")
    # _main 以保留前缀开头，命名规则直接拒绝（同样不可用）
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
    """条件引用 from 步骤未声明的 output 契约值被拒（未声明契约 / 值不在枚举 / 字段不在列表）。"""
    expect_invalid(
        make_body(transitions=[{"from": "a", "when": {"output.verdict": "通过"}, "to": None}]),
        "未声明 output 契约",
    )
    validate_template(
        make_body(
            step_a={"output": {"type": "marker", "name": "verdict", "pattern": "通过|需修改"}},
            transitions=[
                {"from": "a", "when": {"output.verdict": "通过"}, "to": None},
            ],
        )
    )
    expect_invalid(
        make_body(
            step_a={"output": {"type": "marker", "name": "verdict", "pattern": "通过|需修改"}},
            transitions=[{"from": "a", "when": {"output.verdict": "不通过"}, "to": None}],
        ),
        "不在契约枚举",
    )
    expect_invalid(
        make_body(
            step_a={"output": {"type": "json", "name": "result", "fields": ["approved"]}},
            transitions=[{"from": "a", "when": {"output.other": "x"}, "to": None}],
        ),
        "不在 json 契约",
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
    """final_response：形态限制、key 必须有写入声明、写入步骤删除后 entry 仍可达
    成功类终态路径被拒；to:"failed" 终态不计入。"""
    expect_invalid(make_body(final_response={"artifact": "ghost"}), "没有任何")
    expect_invalid(make_body(final_response={"key": "out"}), "形态")
    # 合法：writer 在必经路径上
    validate_template(
        make_body(
            step_a={"provider": "fake", "config": "c", "artifact": {"name": "out"}},
            final_response={"artifact": "out"},
        )
    )
    # 反例：writer（b）不在 entry 到成功终态的必经路径上
    body = {
        "name": "demo",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {"provider": "fake", "config": "c"},
            "b": {"provider": "fake", "config": "c", "artifact": {"name": "out"}},
            "c": {"provider": "fake", "config": "c"},
        },
        "transitions": [
            {"from": "a", "when": {"status": "completed"}, "to": "c"},
            {"from": "c", "when": {"status": "completed"}, "to": None},
        ],
    }
    expect_invalid(body, "成功类终态路径")
    # to:"failed" 终态路径不算成功类（不触发该检查）
    body_failed_terminal = dict(body)
    body_failed_terminal["transitions"] = [
        {"from": "a", "when": {"status": "completed"}, "to": "c"},
        {"from": "c", "when": "otherwise", "to": "failed"},
    ]
    validate_template(body_failed_terminal)


def test_extra_inputs_existence_and_path_must_pass() -> None:
    """extra_inputs：引用不存在的 key 被拒；删除写入步骤后 entry 仍可达读取步骤被拒；
    写入步骤在必经路径上通过。"""
    expect_invalid(
        make_body(step_a={"provider": "fake", "config": "c", "extra_inputs": ["plan"]}),
        "没有",
    )
    # 反例：writer（c）不在 entry→reader（b）的路径上
    body = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {"provider": "fake", "config": "c"},
            "b": {"provider": "fake", "config": "c", "extra_inputs": ["plan"]},
            "c": {"provider": "fake", "config": "c", "artifact": {"name": "plan"}},
        },
        "transitions": [
            {"from": "a", "when": {"status": "completed"}, "to": "b"},
            {"from": "b", "when": {"status": "completed"}, "to": None},
        ],
    }
    expect_invalid(body, "绕过 key 'plan'")
    # 正例：writer 在必经路径上
    body_ok = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {"provider": "fake", "config": "c", "artifact": {"name": "plan"}},
            "b": {"provider": "fake", "config": "c", "extra_inputs": ["plan"]},
        },
        "transitions": [
            {"from": "a", "when": {"status": "completed"}, "to": "b"},
            {"from": "b", "when": {"status": "completed"}, "to": None},
        ],
    }
    validate_template(body_ok)


def test_artifact_name_unique_and_update_mode() -> None:
    """artifact key 模板内唯一；update_mode 值域。"""
    body = make_body(
        steps={
            "a": {"provider": "fake", "config": "c", "artifact": {"name": "out"}},
            "b": {"provider": "fake", "config": "c", "artifact": {"name": "out"}},
        },
        entry="a",
        transitions=[
            {"from": "a", "when": {"status": "completed"}, "to": "b"},
            {"from": "b", "when": {"status": "completed"}, "to": None},
        ],
    )
    expect_invalid(body, "重复")
    expect_invalid(
        make_body(step_a={"artifact": {"name": "out", "update_mode": "merge"}}),
        "update_mode",
    )
    validate_template(make_body(step_a={"artifact": {"name": "out", "update_mode": "append"}}))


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
    """format schema 全部非法形态被拒。"""
    body = make_body(
        step_a={
            "provider": "fake",
            "config": "c",
            "artifact": {"name": "out", "format": format_spec},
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
                "artifact": {"name": "out", "format": format_spec},
            }
        )
    )


def test_formatter_config_validation() -> None:
    """formatter 配置：只允许 provider / agent，provider 必填非空。"""
    expect_invalid(make_body(formatter={}), "provider")
    expect_invalid(make_body(formatter={"provider": ""}), "provider")
    expect_invalid(make_body(formatter={"provider": "fake", "model": "x"}), "多余键")
    expect_invalid(make_body(formatter={"provider": "fake", "agent": 3}), "agent")
    validate_template(make_body(formatter={"provider": "fake", "agent": None}))


def test_human_step_constraints() -> None:
    """human 步骤：不得声明 provider / agent / thought_level，只允许 marker 契约。"""
    expect_invalid(
        make_body(step_a={"type": "human", "provider": "fake", "config": "c"}),
        "human",
    )
    expect_invalid(
        make_body(
            step_a={
                "type": "human",
                "config": "c",
                "output": {"type": "json", "name": "r", "fields": ["a"]},
            }
        ),
        "marker",
    )
    validate_template(make_body(step_a={"type": "human", "config": "等人工确认", "provider": None}))


def test_config_blank_rejected() -> None:
    expect_invalid(make_body(step_a={"config": "   "}), "config")
    expect_invalid(make_body(step_a={"config": None}), "config")


def test_on_human_request_field() -> None:
    """on_human_request：agent 步骤可声明 terminate / pause；human 步骤不得
    声明；其它取值被拒。"""
    # 缺省不声明 → 合法（缺省就是 terminate）
    validate_template(make_body())
    # 显式声明 terminate / pause → 合法
    validate_template(make_body(step_a={"on_human_request": "terminate"}))
    validate_template(make_body(step_a={"on_human_request": "pause"}))
    # 其它取值被拒
    expect_invalid(
        make_body(step_a={"on_human_request": "wait"}),
        "on_human_request",
    )
    # human 步骤不得声明
    expect_invalid(
        make_body(step_a={"type": "human", "config": "c", "on_human_request": "terminate"}),
        "human",
        "on_human_request",
    )


def test_max_human_requests_field() -> None:
    """max_human_requests：agent 步骤可声明 1–10 次；human 步骤不得声明；
    越界与非整数被拒。"""
    validate_template(make_body(step_a={"max_human_requests": 1}))
    validate_template(make_body(step_a={"max_human_requests": 10}))
    expect_invalid(
        make_body(step_a={"max_human_requests": 0}),
        "max_human_requests",
    )
    expect_invalid(
        make_body(step_a={"max_human_requests": 11}),
        "max_human_requests",
    )
    expect_invalid(
        make_body(step_a={"max_human_requests": "3"}),
        "max_human_requests",
    )
    expect_invalid(
        make_body(step_a={"type": "human", "config": "c", "max_human_requests": 3}),
        "human",
        "max_human_requests",
    )


def test_on_abnormal_exit_field() -> None:
    """on_abnormal_exit：模板级属性，只允许 restart / resume；缺省不声明
    合法（缺省就是 restart，行为与现状一致）。"""
    validate_template(make_body())
    validate_template(make_body(on_abnormal_exit="restart"))
    validate_template(make_body(on_abnormal_exit="resume"))
    expect_invalid(make_body(on_abnormal_exit="continue"), "on_abnormal_exit")


def test_max_resume_depth_field() -> None:
    """max_resume_depth：接续链长度上限，1–10 的整数；越界与非整数被拒。"""
    validate_template(make_body(max_resume_depth=1))
    validate_template(make_body(max_resume_depth=10))
    expect_invalid(make_body(max_resume_depth=0), "max_resume_depth")
    expect_invalid(make_body(max_resume_depth=11), "max_resume_depth")
    expect_invalid(make_body(max_resume_depth="3"), "max_resume_depth")
    expect_invalid(make_body(max_resume_depth=1.5), "max_resume_depth")


def test_name_and_limits() -> None:
    """模板名 __ 前缀被拒；步骤数 / 转移数 / max_loops / format_retries 上限。"""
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
    """entry 必须是已声明步骤；从 entry 必须可达终态路径。"""
    expect_invalid(make_body(entry="ghost"), "entry")
    # a→b 循环且都无终态路径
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
    # 终态步骤（无转移规则）本身是合法终态路径：单步骤无规则通过
    validate_template({**make_body(), "transitions": []})


def test_deliverables_must_reference_declared_key() -> None:
    expect_invalid(make_body(deliverables=["ghost"]), "deliverables")
    validate_template(make_body(deliverables=["out"]))


def test_multiple_errors_collected() -> None:
    """多个违例一次报全（便于模板作者修正）。"""
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template({"name": "", "entry": "x", "steps": {}})
    assert len(exc_info.value.errors) >= 3


# ---- join 声明（编排汇聚 T1） ----


def make_two_source_body() -> dict:
    """双来源汇聚形态的合法模板：a → b、a → c、b → c（c 有两个可达来源），
    c 可按需追加 join 声明。"""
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
    """正例：双来源步骤声明 join="all" 通过；缺省（不声明）也通过。"""
    validate_template(make_two_source_body())
    body = make_two_source_body()
    body["steps"]["c"]["join"] = "all"
    validate_template(body)


def test_join_any_is_reserved_for_third_layer() -> None:
    """any 是保留取值：T1/T2 静态校验拒绝，提示属第三层能力。"""
    body = make_two_source_body()
    body["steps"]["c"]["join"] = "any"
    expect_invalid(body, "join", "第三层", "尚未交付")


def test_join_value_out_of_range() -> None:
    """join 取值只允许 all / any。"""
    body = make_two_source_body()
    body["steps"]["c"]["join"] = "some"
    expect_invalid(body, "join", "all/any")


def test_join_on_entry_step_rejected() -> None:
    """entry 步骤声明 join 拒绝。"""
    body = make_two_source_body()
    body["steps"]["a"]["join"] = "all"
    expect_invalid(body, "entry", "join")


def test_join_on_single_source_step_rejected() -> None:
    """唯一来源的步骤声明 join 拒绝（可能来源步骤数为 1）。"""
    body = make_two_source_body()
    body["transitions"] = [
        {"from": "a", "when": {"status": "completed"}, "to": "c"},
        {"from": "c", "when": {"status": "completed"}, "to": None},
    ]
    body["steps"]["c"]["join"] = "all"
    expect_invalid(body, "可能来源步骤数", "1")


def test_join_source_count_ignores_unreachable_from() -> None:
    """可能来源数只计 entry 可达的 from：不可达步骤的规则不计入（不虚高放行）。"""
    body = make_two_source_body()
    # b 不可达（没有指向 b 的规则），b→c 的规则仍存在：可达来源只有 a，
    # 计数为 1 → 声明 join 仍被拒绝
    body["transitions"] = [
        {"from": "a", "when": {"status": "completed"}, "to": "c"},
        {"from": "b", "when": {"status": "completed"}, "to": "c"},
        {"from": "c", "when": {"status": "completed"}, "to": None},
    ]
    body["steps"]["c"]["join"] = "all"
    expect_invalid(body, "可能来源步骤数", "1")


def test_join_on_human_step_allowed_when_two_sources() -> None:
    """human 步骤同样可声明 join（双来源时通过）。"""
    body = make_two_source_body()
    body["steps"]["c"] = {"type": "human", "config": "请确认", "join": "all"}
    validate_template(body)
