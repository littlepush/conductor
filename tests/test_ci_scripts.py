"""Static checks for the ci/ release scripts.

The release scripts are plain bash with no runtime test harness, so these
checks pin the two cheapest failure modes: a script that does not parse,
and the rejected release flow (pushing the release commit straight to main,
or the release branch triggering MR check pipelines) quietly coming back.
"""

import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CI_DIR = REPO_ROOT / "ci"
SHELL_SCRIPTS = sorted(CI_DIR.glob("*.sh"))
BUMP_TAG = CI_DIR / "bump-tag.sh"
GITLAB_CI = REPO_ROOT / ".gitlab-ci.yml"


def test_ci_scripts_exist() -> None:
    """The release entrypoint and the version sync helper must be present."""
    names = {p.name for p in SHELL_SCRIPTS}
    assert {"bump-tag.sh", "sync-versions.sh"} <= names


def test_ci_scripts_pass_bash_syntax_check() -> None:
    """Every ci/ shell script must parse (bash -n)."""
    bash = shutil.which("bash")
    if bash is None:
        return  # no bash on this machine; nothing to verify with
    for script in SHELL_SCRIPTS:
        result = subprocess.run(
            [bash, "-n", str(script)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"bash -n failed for {script.name}: {result.stderr}"


def test_bump_tag_never_pushes_main_directly() -> None:
    """The release commit must go through a release branch + MR, not main.

    AGENTS.md forbids direct commits on main without exception; the release
    flow was reworked so bump-tag.sh pushes only its chore/release-* branch
    and lands the commit on main via a squash-merged merge request. A
    `git push origin main` here means the old (rejected) flow came back.
    """
    content = BUMP_TAG.read_text(encoding="utf-8")
    assert "git push origin main" not in content
    assert "chore/release-" in content, "release branch naming missing"
    assert "git push -u origin" in content, "release branch push missing"


def test_gitlab_ci_excludes_release_branch_from_mr_pipelines() -> None:
    """chore/release-* branches must not create merge request pipelines.

    The release script merges the release MR immediately; if an MR pipeline
    were created for it, the merge would sit waiting on checks that mean
    nothing for a version-line-only rewrite. The exclusion lives in the
    workflow rules keyed on the MR source branch name.
    """
    content = GITLAB_CI.read_text(encoding="utf-8")
    assert "chore\\/release-" in content, "release branch exclusion missing from workflow rules"
    assert "$CI_MERGE_REQUEST_SOURCE_BRANCH_NAME" in content, (
        "exclusion must match the MR source branch (CI_COMMIT_BRANCH is unset "
        "in merge request pipelines)"
    )


def test_bump_tag_waits_for_mergeability_before_merging() -> None:
    """The script must wait for mergeability before calling the merge API.

    GitLab computes merge_status asynchronously after a merge request is
    created; for the first seconds it reports "checking" and a merge call
    in that window fails with 422 "Branch cannot be merged". The script
    must poll merge_status first and retry the merge on transient failures.
    """
    content = BUMP_TAG.read_text(encoding="utf-8")
    assert '"merge_status"' in content, "mergeability poll missing before merge"
    assert "checking" in content, "checking-state guard missing"
    assert "Branch cannot be merged" in content, "merge 422 explanation missing"
    assert "MERGED_OK" in content, "merge retry loop missing"


def test_bump_tag_reads_mr_state_from_first_json_occurrence() -> None:
    """MR state must be read from the first "state" field in the JSON.

    The merge request JSON carries several "state" fields: the MR's own
    comes first, nested objects (reviewers and friends) come later and
    read "active". A greedy sed grabs the last one, so the post-merge poll
    never sees "merged", waits out its full timeout, then reports a merged
    merge request as still open (!198).
    """
    content = BUMP_TAG.read_text(encoding="utf-8")
    assert 's/.*"state"' not in content, (
        "greedy sed takes the LAST state field (nested objects read "
        '"active"); extract the first occurrence with grep -oE instead'
    )
    assert 'grep -oE \'"state" *: *"[a-z_]+"\' ' in content, (
        "post-merge poll must extract the first state with grep -oE"
    )
