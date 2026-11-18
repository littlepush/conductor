"""Editor locations are emitted by the shared validator's rules."""

from podium.conductor.templates import validate_template_issue_report


def test_missing_input_and_routing_locations() -> None:
    body = {
        "name": "locations",
        "entry": "design",
        "steps": {
            "design": {
                "provider": "fake",
                "config": "Design",
                "extra_inputs": ["old.step_response"],
                "routing": [{"when": True, "to": "missing"}],
            },
        },
    }
    errors, _, issues = validate_template_issue_report(body)
    error_issues = [item for item in issues if item["severity"] == "error"]
    assert [item["message"] for item in error_issues] == errors
    assert any(
        item.get("field") == "extra_inputs" and item["step_id"] == "design" for item in error_issues
    )
    assert any(
        item.get("field") == "routing" and item.get("rule_index") == 0 for item in error_issues
    )


def test_template_field_errors_and_overlapping_step_names() -> None:
    body = {"steps": {"a": {}, "a routing": {}}}
    _, _, issues = validate_template_issue_report(body)
    assert any(item.get("step_id") == "a routing" for item in issues)
    assert any(item["path"] == ["name"] and item.get("field") == "name" for item in issues)
    assert any(item["path"] == ["entry"] and item.get("field") == "entry" for item in issues)


def test_template_limits_have_direct_field_locations() -> None:
    body = {
        "name": "limits",
        "entry": "a",
        "steps": {"a": {"provider": "fake", "config": "Run"}},
        "timeout_seconds": "large",
        "max_parallel": 0,
        "on_abnormal_exit": "wait",
        "max_resume_depth": 0,
    }
    _, _, issues = validate_template_issue_report(body)
    assert {
        (tuple(item["path"]), item.get("field")) for item in issues if item["severity"] == "error"
    } >= {
        (("timeout_seconds",), "timeout_seconds"),
        (("max_parallel",), "max_parallel"),
        (("on_abnormal_exit",), "on_abnormal_exit"),
        (("max_resume_depth",), "max_resume_depth"),
    }


def test_forbidden_null_field_has_its_declared_path() -> None:
    body = {
        "name": "human-null",
        "entry": "review",
        "steps": {"review": {"type": "human", "config": "Review", "provider": None}},
    }
    _, _, issues = validate_template_issue_report(body)
    assert any(item["path"] == ["steps", "review", "provider"] for item in issues)


def test_warning_locations_are_emitted_by_warning_rules() -> None:
    body = {
        "name": "warnings",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "Route",
                "extra_setting": True,
                "routing": [
                    {"when": [{"output": "result", "op": "match", "value": "yes"}], "to": "b"},
                    {"when": [{"output": "result", "op": "match", "value": "no"}], "to": "b"},
                ],
                "outputs": [
                    {"name": "result", "format": {"type": "enum", "values": ["yes", "no"]}}
                ],
            },
            "b": {"provider": "fake", "config": "Finish"},
        },
    }
    errors, _, issues = validate_template_issue_report(body)
    assert errors == []
    warning_issues = [item for item in issues if item["severity"] == "warning"]
    assert any(
        item.get("rule_index") == 1 and item.get("step_id") == "a" for item in warning_issues
    )
    assert any(item["path"] == ["steps", "a", "extra_setting"] for item in warning_issues)
