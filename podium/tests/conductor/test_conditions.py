"""Routing condition evaluation matrix (protocol v4, Issue #151 §4).

Coverage: when=true / the otherwise marker / the conjunction list (every atom
must hold); atom forms match (hit / miss / missing value) and in (hit /
miss); contains (the list contains the value / does not / an empty list);
contains_any (intersection exists / does not); list operators against a
non-list value never match; numeric / boolean / null values are compared in
their text form.
"""

from __future__ import annotations

from podium.conductor.contracts import condition_matches, value_text

# ---- Text forms ----


def test_value_text_forms() -> None:
    """The text forms of numbers / booleans / null: booleans become true / false, numbers become
    their literals, and null becomes null (the JSON spelling — never "None")."""
    assert value_text(3) == "3"
    assert value_text(True) == "true"
    assert value_text(False) == "false"
    assert value_text("通过") == "通过"
    assert value_text(None) == "null"


# ---- Markers ----


def test_true_and_otherwise_markers() -> None:
    """when=true hits unconditionally; the otherwise marker answers False here (the engine
    decides it as the table's default rule — last, no prior hit)."""
    assert condition_matches({}, True)
    assert condition_matches({"verdict": "通过"}, "otherwise") is False


def test_conjunction_list() -> None:
    """The signal form is a conjunction: every atom must hold; one miss fails the rule."""
    extracted = {"verdict": "通过", "risk": "高"}
    hit = [
        {"output": "verdict", "op": "match", "value": "通过"},
        {"output": "risk", "op": "in", "values": ["高", "中"]},
    ]
    assert condition_matches(extracted, hit)
    miss = [
        {"output": "verdict", "op": "match", "value": "通过"},
        {"output": "risk", "op": "in", "values": ["低"]},
    ]
    assert not condition_matches(extracted, miss)
    assert condition_matches(extracted, [{"output": "verdict", "op": "match", "value": "通过"}])


# ---- Atoms ----


def test_match_atom() -> None:
    """match: scalar equality in the text form."""
    assert condition_matches(
        {"verdict": "通过"}, [{"output": "verdict", "op": "match", "value": "通过"}]
    )
    assert not condition_matches(
        {"verdict": "驳回"}, [{"output": "verdict", "op": "match", "value": "通过"}]
    )


def test_missing_value_misses() -> None:
    """A missing entry value (a format failure or an absent entry) never matches."""
    assert not condition_matches({}, [{"output": "verdict", "op": "match", "value": "通过"}])
    assert not condition_matches(
        {"verdict": None}, [{"output": "verdict", "op": "match", "value": "null"}]
    )


def test_number_boolean_text_comparison() -> None:
    """Numeric / boolean values are compared in their text form (a boolean atom value matches the boolean entry)."""
    assert condition_matches({"score": 3}, [{"output": "score", "op": "match", "value": 3}])
    assert condition_matches({"loop": True}, [{"output": "loop", "op": "match", "value": True}])
    assert condition_matches({"loop": False}, [{"output": "loop", "op": "match", "value": False}])
    assert not condition_matches({"score": 30}, [{"output": "score", "op": "match", "value": 3}])


def test_in_operator() -> None:
    """in: the value belongs to one of the text list entries (hit / miss)."""
    when = [{"output": "verdict", "op": "in", "values": ["通过", "需人工确认"]}]
    assert condition_matches({"verdict": "通过"}, when)
    assert condition_matches({"verdict": "需人工确认"}, when)
    assert not condition_matches({"verdict": "驳回"}, when)


def test_contains_operator() -> None:
    """contains: the list value contains the element (element-wise exact equality); an empty list contains nothing."""
    when = [{"output": "tags", "op": "contains", "value": "风险"}]
    assert condition_matches({"tags": ["风险", "合规"]}, when)
    assert not condition_matches({"tags": ["合规"]}, when)
    assert not condition_matches({"tags": []}, when)
    # A non-list value never matches a list operator
    assert not condition_matches({"tags": "风险"}, when)
    assert not condition_matches({}, when)


def test_contains_any_operator() -> None:
    """contains_any: a list and the operand list with an intersection hits."""
    when = [{"output": "tags", "op": "contains_any", "values": ["风险", "安全"]}]
    assert condition_matches({"tags": ["合规", "安全"]}, when)
    assert condition_matches({"tags": ["风险"]}, when)
    assert not condition_matches({"tags": ["合规"]}, when)
    assert not condition_matches({"tags": []}, when)


def test_list_element_text_forms() -> None:
    """List elements compare in their text forms too."""
    assert condition_matches(
        {"tags": [3, "风险"]}, [{"output": "tags", "op": "contains", "value": 3}]
    )
    assert condition_matches(
        {"tags": [True]}, [{"output": "tags", "op": "contains_any", "values": [True]}]
    )
