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


# ---- the built-in auto_reply step (v4 §4.4.4; GitLab #276) ----


def make_auto_reply_body() -> dict:
    """A valid auto-reply template: coding → reply_gate → code review on true / human on false."""
    return {
        "name": "auto-reply-locations",
        "entry": "coding",
        "steps": {
            "coding": {
                "provider": "fake",
                "config": "c",
                "routing": [{"when": True, "to": "reply_gate"}],
            },
            "reply_gate": {
                "type": "auto_reply",
                "max_reply_count": 2,
                "auto_reply_content": "Please review your question again.",
                "routing": [
                    {
                        "when": [{"output": "auto_reply", "op": "match", "value": True}],
                        "to": "code_review",
                    },
                    {
                        "when": [{"output": "auto_reply", "op": "match", "value": False}],
                        "to": "human_confirm",
                    },
                ],
            },
            "code_review": {
                "provider": "fake",
                "config": "review the reply",
                "routing": [{"when": True, "to": "reply_gate"}],
            },
            "human_confirm": {"type": "human", "config": "confirm"},
        },
    }


def test_auto_reply_error_locations() -> None:
    """Every auto_reply write-check error marks the control the author must fix:
    an unexpected field locates the field itself, a bad parameter locates the
    parameter field, a rule violation locates the offending rule, a missing
    routing table locates the step's routing field, and the built-in
    artifact-name conflict locates the outputs field that declared the name."""
    body = make_auto_reply_body()
    body["steps"]["reply_gate"]["config"] = "x"
    _, _, issues = validate_template_issue_report(body)
    assert any(
        item["path"] == ["steps", "reply_gate", "config"] and item.get("field") == "config"
        for item in issues
    )

    body = make_auto_reply_body()
    body["steps"]["reply_gate"]["max_reply_count"] = -1
    _, _, issues = validate_template_issue_report(body)
    assert any(
        item["path"] == ["steps", "reply_gate", "max_reply_count"]
        and item.get("field") == "max_reply_count"
        for item in issues
    )

    body = make_auto_reply_body()
    body["steps"]["reply_gate"]["routing"][0]["continue"] = True
    _, _, issues = validate_template_issue_report(body)
    assert any(
        item["path"] == ["steps", "reply_gate", "routing", 0] and item.get("rule_index") == 0
        for item in issues
    )

    body = make_auto_reply_body()
    del body["steps"]["reply_gate"]["routing"]
    _, _, issues = validate_template_issue_report(body)
    assert any(
        item["path"] == ["steps", "reply_gate", "routing"] and item.get("field") == "routing"
        for item in issues
    )

    # a table whose rule count or boolean values are wrong locates the routing table
    body = make_auto_reply_body()
    body["steps"]["reply_gate"]["routing"] = body["steps"]["reply_gate"]["routing"][:1]
    _, _, issues = validate_template_issue_report(body)
    assert any(
        item["path"] == ["steps", "reply_gate", "routing"]
        and item.get("field") == "routing"
        and "requires exactly two routing rules" in item["message"]
        for item in issues
    )

    body = make_auto_reply_body()
    body["steps"]["code_review"]["outputs"] = [
        {"name": "reply_gate.auto_reply", "format": {"type": "boolean"}}
    ]
    _, _, issues = validate_template_issue_report(body)
    assert any(
        item["path"] == ["steps", "code_review", "outputs"] and item.get("field") == "outputs"
        for item in issues
    )
