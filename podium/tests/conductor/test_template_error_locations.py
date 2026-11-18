"""Editor locations are derived from the shared validator's report."""

from podium.conductor.templates import template_error_locations, validate_template_report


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
    errors, _ = validate_template_report(body)
    issues = template_error_locations(body, errors)
    assert [item["message"] for item in issues] == errors
    assert any(
        item.get("field") == "extra_inputs" and item["step_id"] == "design" for item in issues
    )
    assert any(item.get("field") == "routing" and item.get("rule_index") == 0 for item in issues)


def test_global_errors_and_overlapping_step_names() -> None:
    body = {"steps": {"a": {}, "a routing": {}}}
    issues = template_error_locations(
        body,
        ["step a routing: config is required", "name is required", "final_response is missing"],
    )
    assert issues[0]["step_id"] == "a routing"
    assert "step_id" not in issues[1]
    assert issues[2]["field"] == "final_response"
    assert template_error_locations({"steps": None}, ["invalid steps"]) == [
        {
            "severity": "error",
            "code": "template_invalid",
            "message": "invalid steps",
            "path": [],
        }
    ]
