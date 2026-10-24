"""条件操作符求值矩阵（T2 分流，设计文档 §8.3 验证项 3）。

覆盖：裸值与显式 match 等价；in（命中 / 不命中 / 空操作数清单由静态校验
拦截，求值侧按不含处理）；contains（清单含值 / 不含值 / 空清单）；
contains_any（有交集 / 无交集）；status 的 in；always 由引擎按规则级处理
（不进入本函数）；多键 AND；数字 / 布尔提取值按文本形态比较（新口径）；
标量等值与现行行为逐字回归（字符串相等 / 不等）。
"""

from __future__ import annotations

from podium.conductor.contracts import condition_matches, value_text

# ---- 文本形态（新口径） ----


def test_value_text_forms() -> None:
    """数字 / 布尔 / null 的文本形态：布尔转 true / false，数字转字面量，
    null 转 null（JSON 书写形态，不产出 "None"）。"""
    assert value_text(3) == "3"
    assert value_text(True) == "true"
    assert value_text(False) == "false"
    assert value_text("通过") == "通过"
    assert value_text(None) == "null"


def test_bare_and_match_equivalent() -> None:
    """裸值条件与显式 match 等价（标量等值）。"""
    extracted = {"verdict": "通过"}
    when_bare = {"output.verdict": "通过"}
    when_match = {"output.verdict": {"match": "通过"}}
    assert condition_matches(extracted, when_bare, job_status="completed")
    assert condition_matches(extracted, when_match, job_status="completed")
    # 不命中
    assert not condition_matches({"verdict": "驳回"}, when_bare, job_status="completed")


def test_scalar_equality_legacy_regression() -> None:
    """标量等值与现行语义逐字回归：字符串相等命中、不等不命中、缺失不命中。"""
    when = {"output.verdict": "通过"}
    assert condition_matches({"verdict": "通过"}, when, job_status="completed")
    assert not condition_matches({"verdict": "需修改"}, when, job_status="completed")
    assert not condition_matches(None, when, job_status="completed")
    assert not condition_matches({}, when, job_status="completed")


def test_number_boolean_text_comparison() -> None:
    """数字 / 布尔提取值按文本形态比较（新口径；现行 JSON 文本比较是死路径）。"""
    assert condition_matches({"score": 3}, {"output.score": "3"}, job_status="completed")
    assert condition_matches({"ok": True}, {"output.ok": "true"}, job_status="completed")
    assert condition_matches(
        {"ok": False}, {"output.ok": {"match": "false"}}, job_status="completed"
    )
    assert not condition_matches({"score": 30}, {"output.score": "3"}, job_status="completed")


def test_null_value_text_comparison() -> None:
    """null 字段值按 JSON 书写形态比较：与 "null" 命中，与其他字符串不命中
    （旧实现 value_text(None) = "None" 可误命中）。"""
    assert condition_matches({"score": None}, {"output.score": "null"}, job_status="completed")
    assert not condition_matches({"score": None}, {"output.score": "None"}, job_status="completed")
    assert not condition_matches({"score": None}, {"output.score": "通过"}, job_status="completed")
    assert condition_matches(
        {"score": None}, {"output.score": {"in": ["null", "通过"]}}, job_status="completed"
    )


def test_in_operator() -> None:
    """in：标量值属于文本清单之一（命中 / 不命中）。"""
    when = {"output.verdict": {"in": ["通过", "需人工确认"]}}
    assert condition_matches({"verdict": "通过"}, when, job_status="completed")
    assert condition_matches({"verdict": "需人工确认"}, when, job_status="completed")
    assert not condition_matches({"verdict": "驳回"}, when, job_status="completed")
    # status 的 in
    when_status = {"status": {"in": ["failed", "error"]}}
    assert condition_matches(None, when_status, job_status="failed")
    assert not condition_matches(None, when_status, job_status="completed")


def test_contains_operator() -> None:
    """contains：清单字段含该值（逐元素精确等值）；空清单不含任何值。"""
    when = {"output.tags": {"contains": "风险"}}
    assert condition_matches({"tags": ["风险", "合规"]}, when, job_status="completed")
    assert not condition_matches({"tags": ["合规"]}, when, job_status="completed")
    assert not condition_matches({"tags": []}, when, job_status="completed")
    # 提取缺失（无该字段）→ 不命中
    assert not condition_matches({}, when, job_status="completed")


def test_contains_any_operator() -> None:
    """contains_any：清单与清单有交集即命中。"""
    when = {"output.tags": {"contains_any": ["风险", "安全"]}}
    assert condition_matches({"tags": ["合规", "安全"]}, when, job_status="completed")
    assert condition_matches({"tags": ["风险"]}, when, job_status="completed")
    assert not condition_matches({"tags": ["合规"]}, when, job_status="completed")
    assert not condition_matches({"tags": []}, when, job_status="completed")


def test_multi_keys_are_and() -> None:
    """多键条件仍为 AND（现行）。"""
    when = {"status": "completed", "output.verdict": "通过"}
    assert condition_matches({"verdict": "通过"}, when, job_status="completed")
    assert not condition_matches({"verdict": "通过"}, when, job_status="failed")
    assert not condition_matches({"verdict": "驳回"}, when, job_status="completed")


def test_empty_list_falls_through_operators() -> None:
    """清单为空 → 无清单操作符命中（落 otherwise / no_transition 由引擎处理）。"""
    when = {"output.tags": {"contains_any": ["风险"]}}
    assert not condition_matches({"tags": []}, when, job_status="completed")
