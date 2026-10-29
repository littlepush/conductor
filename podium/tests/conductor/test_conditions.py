"""Condition operator evaluation matrix (T2 fan-out, design doc §8.3 verification item 3).

Coverage: bare values are equivalent to explicit match; in (hit / miss / empty
operand lists are rejected by static validation, and the evaluation side treats
them as not-contained); contains (the list contains the value / does not / an
empty list); contains_any (intersection exists / does not); in on status;
always is handled by the engine at the rule level (it never enters this
function); multiple keys are ANDed; numeric / boolean extracted values are
compared in their text form (the new definition); scalar equality regresses
verbatim against current behavior (string equal / not equal).
"""

from __future__ import annotations

from podium.conductor.contracts import condition_matches, value_text

# ---- Text forms (new definition) ----


def test_value_text_forms() -> None:
    """The text forms of numbers / booleans / null: booleans become true / false, numbers become
    their literals, and null becomes null (the JSON spelling — never "None")."""
    assert value_text(3) == "3"
    assert value_text(True) == "true"
    assert value_text(False) == "false"
    assert value_text("通过") == "通过"
    assert value_text(None) == "null"


def test_bare_and_match_equivalent() -> None:
    """A bare-value condition is equivalent to an explicit match (scalar equality)."""
    extracted = {"verdict": "通过"}
    when_bare = {"output.verdict": "通过"}
    when_match = {"output.verdict": {"match": "通过"}}
    assert condition_matches(extracted, when_bare, job_status="completed")
    assert condition_matches(extracted, when_match, job_status="completed")
    # Miss
    assert not condition_matches({"verdict": "驳回"}, when_bare, job_status="completed")


def test_scalar_equality_legacy_regression() -> None:
    """Scalar equality regresses verbatim against current semantics: equal strings hit, unequal miss, missing misses."""
    when = {"output.verdict": "通过"}
    assert condition_matches({"verdict": "通过"}, when, job_status="completed")
    assert not condition_matches({"verdict": "需修改"}, when, job_status="completed")
    assert not condition_matches(None, when, job_status="completed")
    assert not condition_matches({}, when, job_status="completed")


def test_number_boolean_text_comparison() -> None:
    """Numeric / boolean extracted values are compared in their text form (the new definition; the current JSON text comparison is a dead path)."""
    assert condition_matches({"score": 3}, {"output.score": "3"}, job_status="completed")
    assert condition_matches({"ok": True}, {"output.ok": "true"}, job_status="completed")
    assert condition_matches(
        {"ok": False}, {"output.ok": {"match": "false"}}, job_status="completed"
    )
    assert not condition_matches({"score": 30}, {"output.score": "3"}, job_status="completed")


def test_null_value_text_comparison() -> None:
    """A null field value is compared in its JSON spelling: it hits "null" and misses other strings
    (the old implementation's value_text(None) = "None" could produce false hits)."""
    assert condition_matches({"score": None}, {"output.score": "null"}, job_status="completed")
    assert not condition_matches({"score": None}, {"output.score": "None"}, job_status="completed")
    assert not condition_matches({"score": None}, {"output.score": "通过"}, job_status="completed")
    assert condition_matches(
        {"score": None}, {"output.score": {"in": ["null", "通过"]}}, job_status="completed"
    )


def test_in_operator() -> None:
    """in: the scalar value belongs to one of the text list entries (hit / miss)."""
    when = {"output.verdict": {"in": ["通过", "需人工确认"]}}
    assert condition_matches({"verdict": "通过"}, when, job_status="completed")
    assert condition_matches({"verdict": "需人工确认"}, when, job_status="completed")
    assert not condition_matches({"verdict": "驳回"}, when, job_status="completed")
    # in on status
    when_status = {"status": {"in": ["failed", "error"]}}
    assert condition_matches(None, when_status, job_status="failed")
    assert not condition_matches(None, when_status, job_status="completed")


def test_contains_operator() -> None:
    """contains: the list field contains the value (element-wise exact equality); an empty list contains nothing."""
    when = {"output.tags": {"contains": "风险"}}
    assert condition_matches({"tags": ["风险", "合规"]}, when, job_status="completed")
    assert not condition_matches({"tags": ["合规"]}, when, job_status="completed")
    assert not condition_matches({"tags": []}, when, job_status="completed")
    # Missing extraction (no such field) -> miss
    assert not condition_matches({}, when, job_status="completed")


def test_contains_any_operator() -> None:
    """contains_any: a list and a list with an intersection hits."""
    when = {"output.tags": {"contains_any": ["风险", "安全"]}}
    assert condition_matches({"tags": ["合规", "安全"]}, when, job_status="completed")
    assert condition_matches({"tags": ["风险"]}, when, job_status="completed")
    assert not condition_matches({"tags": ["合规"]}, when, job_status="completed")
    assert not condition_matches({"tags": []}, when, job_status="completed")


def test_multi_keys_are_and() -> None:
    """Multiple keys are still ANDed (current behavior)."""
    when = {"status": "completed", "output.verdict": "通过"}
    assert condition_matches({"verdict": "通过"}, when, job_status="completed")
    assert not condition_matches({"verdict": "通过"}, when, job_status="failed")
    assert not condition_matches({"verdict": "驳回"}, when, job_status="completed")


def test_empty_list_falls_through_operators() -> None:
    """An empty list -> no list operator hits (falling to otherwise / no_transition is handled by the engine)."""
    when = {"output.tags": {"contains_any": ["风险"]}}
    assert not condition_matches({"tags": []}, when, job_status="completed")
