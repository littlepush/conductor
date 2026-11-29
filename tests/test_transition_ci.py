"""Checks for the temporary product CI used during the configuration switch."""

from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
CI_CONFIGURATION = REPOSITORY_ROOT / ".gitlab-ci.yml"


def test_transition_ci_keeps_the_old_merge_request_checks() -> None:
    """The temporary root configuration provides the three old check jobs."""
    content = CI_CONFIGURATION.read_text(encoding="utf-8")

    for job_name in ("check-python:", "check-musical:", "check-stand:"):
        assert content.count(job_name) == 1
    assert 'CI_PIPELINE_SOURCE == "merge_request_event"' in content
    assert "tools/run_python_tests.py" in content
    assert "ci/run_python_tests.py" not in content


def test_transition_ci_excludes_private_release_tasks() -> None:
    """The temporary configuration does not restore private release tasks."""
    content = CI_CONFIGURATION.read_text(encoding="utf-8")

    for removed_value in (
        "build-builder-image:",
        "package-macos:",
        "package-linux:",
        "publish-release:",
        "ci/preflight-macos.sh",
        "ci/publish-release.sh",
    ):
        assert removed_value not in content
    for fixed_address_marker in ("https://", "http://", "ssh://", "git@"):
        assert fixed_address_marker not in content
