"""Branch condition evaluation matrix (protocol v3, #134 §4.2).

Coverage: true / the otherwise marker / bare values equivalent to explicit
match; in (hit / miss); contains (the list contains the value / does not /
an empty list); contains_any (intersection exists / does not); list operators
against a non-list value never match; numeric / boolean / null values are
compared in their text form.
"""

from __future__ import annotations

from podium.conductor.contracts import branch_matches, value_text

# ---- Text forms ----


def test_value_text_forms() -> None:
    """The text forms of numbers / booleans / null: booleans become true / false, numbers become
    their literals, and null becomes null (the JSON spelling — never "None")."""
    assert value_text(3) == "3"
    assert value_text(True) == "true"
    assert value_text(False) == "false"
    assert value_text("通过") == "通过"
    assert value_text(None) == "null"


def test_true_and_otherwise_markers() -> None:
    """when=true hits unconditionally; the otherwise marker answers False here (the engine
    decides it as the table's default branch — last, no prior hit)."""
    assert branch_matches("任何值", True)
    assert branch_matches(None, True)
    assert branch_matches("任何值", "otherwise") is False


def test_bare_and_match_equivalent() -> None:
    """A bare literal is equivalent to an explicit match (scalar equality)."""
    assert branch_matches("通过", "通过")
    assert branch_matches("通过", {"match": "通过"})
    assert not branch_matches("驳回", "通过")


def test_missing_value_misses() -> None:
    """A missing result value (None) only matches true / an explicit "null" literal."""
    assert not branch_matches(None, "通过")
    assert branch_matches(None, "null")
    assert branch_matches(None, {"in": ["null", "通过"]})


def test_number_boolean_text_comparison() -> None:
    """Numeric / boolean values are compared in their text form."""
    assert branch_matches(3, "3")
    assert branch_matches(True, "true")
    assert branch_matches(False, {"match": "false"})
    assert not branch_matches(30, "3")


def test_in_operator() -> None:
    """in: the value belongs to one of the text list entries (hit / miss)."""
    when = {"in": ["通过", "需人工确认"]}
    assert branch_matches("通过", when)
    assert branch_matches("需人工确认", when)
    assert not branch_matches("驳回", when)


def test_contains_operator() -> None:
    """contains: the list value contains the element (element-wise exact equality); an empty list contains nothing."""
    when = {"contains": "风险"}
    assert branch_matches(["风险", "合规"], when)
    assert not branch_matches(["合规"], when)
    assert not branch_matches([], when)
    # A non-list value never matches a list operator
    assert not branch_matches("风险", when)
    assert not branch_matches(None, when)


def test_contains_any_operator() -> None:
    """contains_any: a list and the operand list with an intersection hits."""
    when = {"contains_any": ["风险", "安全"]}
    assert branch_matches(["合规", "安全"], when)
    assert branch_matches(["风险"], when)
    assert not branch_matches(["合规"], when)
    assert not branch_matches([], when)


def test_list_element_text_forms() -> None:
    """List elements compare in their text forms too."""
    assert branch_matches([3, "风险"], {"contains": "3"})
    assert branch_matches([True], {"contains_any": ["true"]})
