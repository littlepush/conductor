"""Test toolmap module."""

import os

from baton.events import (
    ACTION_EDIT_FILE,
    ACTION_EXECUTE,
    ACTION_FETCH,
    ACTION_MOVE_FILE,
    ACTION_OTHER,
    ACTION_READ_FILE,
    ACTION_SEARCH,
    ACTION_WRITE_FILE,
)
from baton.providers.acp.toolmap import resolve


def test_read_tool_and_targets() -> None:
    """Test that read tool and targets."""
    action, targets = resolve("Read", {"file_path": "src/api.py"}, "read", "/ws")
    assert action == ACTION_READ_FILE
    assert targets == ["/ws/src/api.py"]


def test_shell_sniffing_sed_n_is_read() -> None:
    """Test that shell sniffing sed n is read."""
    action, _ = resolve("Bash", {"command": "sed -n '1,5p' src/a.txt"}, None, "/ws")
    assert action == ACTION_READ_FILE


def test_shell_sniffing_sed_i_is_edit() -> None:
    """Test that shell sniffing sed i is edit."""
    action, targets = resolve("Bash", {"command": "sed -i 's/a/b/' src/b.txt"}, None, "/ws")
    assert action == ACTION_EDIT_FILE
    assert targets == ["/ws/src/b.txt"]


def test_shell_sniffing_sed_i_with_empty_backup_arg() -> None:
    """Test that shell sniffing sed i with empty backup arg."""
    action, targets = resolve(
        "Bash", {"command": "sed -i '' 's/earth/WORLD/' note.txt"}, None, "/ws"
    )
    assert action == ACTION_EDIT_FILE
    assert targets == ["/ws/note.txt"]


def test_shell_sniffing_redirect_is_write() -> None:
    """Test that shell sniffing redirect is write."""
    action, targets = resolve("Bash", {"command": "echo hi > out.txt"}, None, "/ws")
    assert action == ACTION_WRITE_FILE
    assert "/ws/out.txt" in targets


def test_grep_is_search_and_pattern_not_target() -> None:
    """Test that grep is search and pattern not target."""
    action, targets = resolve("Grep", {"command": "grep -rn 'def main' src/"}, "search", "/ws")
    assert action == ACTION_SEARCH
    assert "/ws/src" in targets
    assert all("def main" not in t for t in targets)


def test_absolute_path_passthrough() -> None:
    """Test that absolute path passthrough."""
    _, targets = resolve("Read", {"file_path": "/abs/x.py"}, "read", "/ws")
    assert targets == ["/abs/x.py"]


def test_kind_fallback() -> None:
    """Test that kind fallback."""
    action, _ = resolve("WeirdTool", None, "fetch", "/ws")
    assert action == ACTION_FETCH


def test_other_fallback_keeps_no_targets() -> None:
    """Test that other fallback keeps no targets."""
    action, targets = resolve("WeirdTool", None, None, "/ws")
    assert action == ACTION_OTHER
    assert targets == []


def test_execute_command_default() -> None:
    """Test that execute command default."""
    action, _ = resolve("Bash", {"command": "my-custom-binary --flag"}, None, "/ws")
    assert action == ACTION_EXECUTE


def test_targets_dedup_preserve_order() -> None:
    """Test that targets dedup preserve order."""
    _, targets = resolve("Read", {"file_path": "a.py", "path": ["a.py", "b.py"]}, "read", "/ws")
    assert targets == ["/ws/a.py", "/ws/b.py"]


def test_clean_targets_drops_workdir_and_dirs(tmp_path) -> None:
    """Test that clean targets drops workdir and dirs."""
    from baton.providers.acp.toolmap import clean_targets

    workdir = str(tmp_path / "repo")
    (tmp_path / "repo" / "src").mkdir(parents=True)
    targets = [
        workdir,
        f"{workdir}/src",
        f"{workdir}/src/a.py",
    ]
    assert clean_targets(targets, workdir) == [f"{workdir}/src/a.py"]


def test_dev_null_redirect_is_not_write() -> None:
    """Test that dev null redirect is not write."""
    action, targets = resolve(
        "Bash",
        {"command": "ls ~/.conductor/podium/ 2>/dev/null; ls ~/.agents/tmp 2>/dev/null | head"},
        None,
        "/ws",
    )
    assert action == ACTION_SEARCH

    assert all("/dev/null" not in t for t in targets)


def test_fd_dup_and_dev_null_discard_keeps_read() -> None:
    """Test that fd dup and dev null discard keeps read."""
    action, targets = resolve(
        "Bash", {"command": "grep -c x file.txt > /dev/null 2>&1"}, None, "/ws"
    )
    assert action == ACTION_SEARCH
    assert targets == ["/ws/file.txt"]


def test_pipeline_second_grep_pattern_dropped() -> None:
    """Test that pipeline second grep pattern dropped."""
    action, targets = resolve(
        "Bash",
        {
            "command": (
                'grep -rn "openFile" musical/frontend/src --include="*.tsx" '
                '| grep -v test | grep -viE "FileViewerDrawer|stores/fileViewer" | head -30'
            )
        },
        None,
        "/ws",
    )
    assert action == ACTION_SEARCH
    assert targets == ["/ws/musical/frontend/src"]
    assert all("FileViewerDrawer" not in t for t in targets)


def test_embedded_interpreter_code_not_sniffed() -> None:
    """Test that embedded interpreter code not sniffed."""
    action, targets = resolve(
        "Bash",
        {"command": "python3 -c \"import urllib.request; print('ok')\""},
        None,
        "/ws",
    )
    assert action == ACTION_EXECUTE
    assert targets == []

    heredoc = (
        "python3 - <<'PY'\n"
        "import json\n"
        "data = json.load(open('/Users/x/.cache/events-exclude.json'))\n"
        "print(json.dumps(data))\n"
        "PY"
    )
    action, targets = resolve("Bash", {"command": heredoc}, None, "/ws")
    assert action == ACTION_EXECUTE
    assert targets == []


def test_unknown_execute_reports_no_targets() -> None:
    """Test that unknown execute reports no targets."""
    action, targets = resolve(
        "Bash",
        {"command": 'sqlite3 -readonly ~/.conductor/podium/podium.db "SELECT 1"'},
        None,
        "/ws",
    )
    assert action == ACTION_EXECUTE
    assert targets == []

    action, targets = resolve(
        "Bash", {"command": "git log origin/main..HEAD --oneline | head -5"}, None, "/ws"
    )
    assert action == ACTION_EXECUTE
    assert targets == []


def test_url_and_glob_and_number_tokens_rejected() -> None:
    """Test that url and glob and number tokens rejected."""
    action, targets = resolve(
        "Bash",
        {"command": "curl -s http://127.0.0.1:4099/api/health 2>/dev/null"},
        None,
        "/ws",
    )
    assert action == ACTION_FETCH
    assert targets == []

    action, targets = resolve("Bash", {"command": "ls .playwright-cli/page-*.yml"}, None, "/ws")
    assert targets == []


def test_redirect_write_reports_output_side_only() -> None:
    """Test that redirect write reports output side only."""
    action, targets = resolve("Bash", {"command": "cat a.md b.md > c.md"}, None, "/ws")
    assert action == ACTION_WRITE_FILE
    assert targets == ["/ws/c.md"]


def test_echo_and_append_redirect_is_write() -> None:
    """Test that echo and append redirect is write."""
    action, targets = resolve("Bash", {"command": "echo hi > out.txt"}, None, "/ws")
    assert action == ACTION_WRITE_FILE
    assert targets == ["/ws/out.txt"]

    action, targets = resolve(
        "Bash", {"command": "npm run build 2>&1 | tee build.log"}, None, "/ws"
    )
    assert action == ACTION_WRITE_FILE
    assert targets == ["/ws/build.log"]


def test_sed_in_place_beats_redirect_sniff() -> None:
    """Test that sed in place beats redirect sniff."""
    action, targets = resolve(
        "Bash", {"command": "sed -i 's/a/b/' src/lib.ts 2>/dev/null"}, None, "/ws"
    )
    assert action == ACTION_EDIT_FILE
    assert targets == ["/ws/src/lib.ts"]


def test_pipeline_sed_pattern_not_target() -> None:
    """Test that pipeline sed pattern not target."""
    action, targets = resolve(
        "Bash",
        {"command": "echo x | sed -n '/### Page/,$p' file.md | head -20"},
        None,
        "/ws",
    )
    assert action == ACTION_READ_FILE
    assert targets == ["/ws/file.md"]


def test_cp_mv_report_destination_only() -> None:
    """Test that cp mv report destination only."""
    action, targets = resolve("Bash", {"command": "cp src/a.py dst/b.py"}, None, "/ws")
    assert action == ACTION_WRITE_FILE
    assert targets == ["/ws/dst/b.py"]

    action, targets = resolve(
        "Bash", {"command": "mv old.py new.py && rm -rf build dist"}, None, "/ws"
    )
    assert action == ACTION_MOVE_FILE
    assert targets == ["/ws/new.py"]


def test_curl_output_flag_is_write() -> None:
    """Test that curl output flag is write."""
    action, targets = resolve(
        "Bash",
        {"command": "curl -s http://127.0.0.1:4099/api/health -o out.json"},
        None,
        "/ws",
    )
    assert action == ACTION_WRITE_FILE
    assert targets == ["/ws/out.json"]


def test_home_tilde_expanded() -> None:
    """Test that home tilde expanded."""
    from baton.providers.acp.toolmap import to_absolute

    assert to_absolute("~/.zcode", "/ws") == os.path.expanduser("~") + "/.zcode"

    action, targets = resolve("Bash", {"command": "cat ~/.zcode/sessions/last.json"}, None, "/ws")
    assert action == ACTION_READ_FILE
    assert targets == [os.path.expanduser("~") + "/.zcode/sessions/last.json"]


def test_stdin_tail_stage_does_not_upgrade_action() -> None:
    """Test that stdin tail stage does not upgrade action."""
    action, targets = resolve("Bash", {"command": "ls -la | head -5"}, None, "/ws")
    assert action == ACTION_SEARCH
    assert targets == []


def test_shell_pending_frame_without_command_keeps_name_action() -> None:
    """Test that shell pending frame without command keeps name action."""
    action, targets = resolve("Bash", {"description": "listing"}, "execute", "/ws")
    assert action == ACTION_EXECUTE
    assert targets == []
