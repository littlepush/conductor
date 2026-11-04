"""工具行为归一化测试：通用映射表 + 参数嗅探（action / targets）。"""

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
    """Read 工具 → read_file；file_path 相对路径按 workdir 解析为绝对路径。"""
    action, targets = resolve("Read", {"file_path": "src/api.py"}, "read", "/ws")
    assert action == ACTION_READ_FILE
    assert targets == ["/ws/src/api.py"]


def test_shell_sniffing_sed_n_is_read() -> None:
    """sed -n 是读。"""
    action, _ = resolve("Bash", {"command": "sed -n '1,5p' src/a.txt"}, None, "/ws")
    assert action == ACTION_READ_FILE


def test_shell_sniffing_sed_i_is_edit() -> None:
    """sed -i 是改；targets 取文件路径且跳过脚本表达式。"""
    action, targets = resolve("Bash", {"command": "sed -i 's/a/b/' src/b.txt"}, None, "/ws")
    assert action == ACTION_EDIT_FILE
    assert targets == ["/ws/src/b.txt"]


def test_shell_sniffing_sed_i_with_empty_backup_arg() -> None:
    """macOS 风格 `sed -i '' 's/a/b/' f.txt`：空串备份参数不算内容。"""
    action, targets = resolve(
        "Bash", {"command": "sed -i '' 's/earth/WORLD/' note.txt"}, None, "/ws"
    )
    assert action == ACTION_EDIT_FILE
    assert targets == ["/ws/note.txt"]


def test_shell_sniffing_redirect_is_write() -> None:
    """重定向写文件。"""
    action, targets = resolve("Bash", {"command": "echo hi > out.txt"}, None, "/ws")
    assert action == ACTION_WRITE_FILE
    assert "/ws/out.txt" in targets


def test_grep_is_search_and_pattern_not_target() -> None:
    """grep → search；pattern 不进 targets。"""
    action, targets = resolve("Grep", {"command": "grep -rn 'def main' src/"}, "search", "/ws")
    assert action == ACTION_SEARCH
    assert "/ws/src" in targets
    assert all("def main" not in t for t in targets)


def test_absolute_path_passthrough() -> None:
    """已是绝对路径的 target 原样保留并规范化。"""
    _, targets = resolve("Read", {"file_path": "/abs/x.py"}, "read", "/ws")
    assert targets == ["/abs/x.py"]


def test_kind_fallback() -> None:
    """映射表不认识的工具名，退到 ACP kind 粗映射。"""
    action, _ = resolve("WeirdTool", None, "fetch", "/ws")
    assert action == ACTION_FETCH


def test_other_fallback_keeps_no_targets() -> None:
    """完全判定不了 → other 兜底，不瞎猜。"""
    action, targets = resolve("WeirdTool", None, None, "/ws")
    assert action == ACTION_OTHER
    assert targets == []


def test_execute_command_default() -> None:
    """非嗅探白名单的命令按 execute 处理。"""
    action, _ = resolve("Bash", {"command": "my-custom-binary --flag"}, None, "/ws")
    assert action == ACTION_EXECUTE


def test_targets_dedup_preserve_order() -> None:
    """targets 去重保序。"""
    _, targets = resolve("Read", {"file_path": "a.py", "path": ["a.py", "b.py"]}, "read", "/ws")
    assert targets == ["/ws/a.py", "/ws/b.py"]


def test_clean_targets_drops_workdir_and_dirs(tmp_path) -> None:
    """clean_targets：工作目录本身与目录路径过滤掉（Issue #40）。"""
    from baton.providers.acp.toolmap import clean_targets

    workdir = str(tmp_path / "repo")
    (tmp_path / "repo" / "src").mkdir(parents=True)
    targets = [
        workdir,  # 工作目录本身（shell 工具会把当前目录报成 location）
        f"{workdir}/src",  # 目录
        f"{workdir}/src/a.py",  # 文件，保留
    ]
    assert clean_targets(targets, workdir) == [f"{workdir}/src/a.py"]


# ---- targets 误报治理回归（真实垃圾样本取自 podium 数据库中的历史事件）----


def test_dev_null_redirect_is_not_write() -> None:
    """`ls … 2>/dev/null` 是丢弃不是写：/dev/null 不当写目标，命令不判 write。

    旧实现扫整串找 ">"，凡带 2>/dev/null 的命令全被判 write_file，
    `2>/dev/null` 还被当成路径塞进 targets（FILES 页签的 114 行垃圾的主要来源）。
    """
    action, targets = resolve(
        "Bash",
        {"command": "ls ~/.conductor/podium/ 2>/dev/null; ls .opencode/tmp 2>/dev/null | head"},
        None,
        "/ws",
    )
    assert action == ACTION_SEARCH
    # ls 的目录实参可以报（normalizer 的 clean_targets 会滤目录），
    # 但重定向目标 /dev/null 绝不能混进来
    assert all("/dev/null" not in t for t in targets)


def test_fd_dup_and_dev_null_discard_keeps_read() -> None:
    """`grep -c x file > /dev/null 2>&1`：输出全丢弃，读文件语义不变。"""
    action, targets = resolve(
        "Bash", {"command": "grep -c x file.txt > /dev/null 2>&1"}, None, "/ws"
    )
    assert action == ACTION_SEARCH
    assert targets == ["/ws/file.txt"]


def test_pipeline_second_grep_pattern_dropped() -> None:
    """管道后段 grep 的 pattern 也要丢（旧实现只看 tokens[0]，管道形态全漏）。

    真实样本：`FileViewerDrawer|stores/fileViewer` 曾被拼成 workdir 下的
    假路径进 targets。
    """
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
    """python -c / heredoc 的内嵌代码不做路径嗅探。

    真实样本：`json.load(open('/…/events-exclude.json'))`、`import urllib.request`
    都曾被当路径。heredoc 体在分词前整段剔除。
    """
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
    """未知首命令（sqlite3 / git log …）按 execute 处理且不报 targets。

    真实样本：`~/.conductor/podium/podium.db`、`origin/main` 都曾是假 target。
    """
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
    """URL / glob / 纯数字 token 一律不配当路径（curl 的 URL、*.yml、1.5）。"""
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
    """`cat a b > c` 只报目的地 c——输入与输出分离，FILES 只列写入的文件。"""
    action, targets = resolve("Bash", {"command": "cat a.md b.md > c.md"}, None, "/ws")
    assert action == ACTION_WRITE_FILE
    assert targets == ["/ws/c.md"]


def test_echo_and_append_redirect_is_write() -> None:
    """echo > file / cmd >> file / 管道 tee 都是写。"""
    action, targets = resolve("Bash", {"command": "echo hi > out.txt"}, None, "/ws")
    assert action == ACTION_WRITE_FILE
    assert targets == ["/ws/out.txt"]

    action, targets = resolve(
        "Bash", {"command": "npm run build 2>&1 | tee build.log"}, None, "/ws"
    )
    assert action == ACTION_WRITE_FILE
    assert targets == ["/ws/build.log"]


def test_sed_in_place_beats_redirect_sniff() -> None:
    """`sed -i … 2>/dev/null` 是 edit 不是写 /dev/null（就地编辑优先）。"""
    action, targets = resolve(
        "Bash", {"command": "sed -i 's/a/b/' src/lib.ts 2>/dev/null"}, None, "/ws"
    )
    assert action == ACTION_EDIT_FILE
    assert targets == ["/ws/src/lib.ts"]


def test_pipeline_sed_pattern_not_target() -> None:
    """管道中段的 sed 表达式不是路径（真实样本 `/### Page/,$p` 曾是假 target）。"""
    action, targets = resolve(
        "Bash",
        {"command": "echo x | sed -n '/### Page/,$p' file.md | head -20"},
        None,
        "/ws",
    )
    assert action == ACTION_READ_FILE
    assert targets == ["/ws/file.md"]


def test_cp_mv_report_destination_only() -> None:
    """cp 只报目的地；mv 报目的地为 move；rm 报全部实参为 delete。"""
    action, targets = resolve("Bash", {"command": "cp src/a.py dst/b.py"}, None, "/ws")
    assert action == ACTION_WRITE_FILE
    assert targets == ["/ws/dst/b.py"]

    action, targets = resolve(
        "Bash", {"command": "mv old.py new.py && rm -rf build dist"}, None, "/ws"
    )
    assert action == ACTION_MOVE_FILE
    assert targets == ["/ws/new.py"]


def test_curl_output_flag_is_write() -> None:
    """curl -o file 是写文件（下载保存到文件），不带 -o 是 fetch。"""
    action, targets = resolve(
        "Bash",
        {"command": "curl -s http://127.0.0.1:4099/api/health -o out.json"},
        None,
        "/ws",
    )
    assert action == ACTION_WRITE_FILE
    assert targets == ["/ws/out.json"]


def test_home_tilde_expanded() -> None:
    """~ 前缀按 baton 主机展开，不再拼成 workdir 下的 `~` 假路径。"""
    from baton.providers.acp.toolmap import to_absolute

    assert to_absolute("~/.zcode", "/ws") == os.path.expanduser("~") + "/.zcode"

    # cat ~/.zcode/sessions 的读目标并展开
    action, targets = resolve("Bash", {"command": "cat ~/.zcode/sessions/last.json"}, None, "/ws")
    assert action == ACTION_READ_FILE
    assert targets == [os.path.expanduser("~") + "/.zcode/sessions/last.json"]


def test_stdin_tail_stage_does_not_upgrade_action() -> None:
    """`ls | head` 里无实参的 head（读 stdin）不该把整条命令抬成 read_file。"""
    action, targets = resolve("Bash", {"command": "ls -la | head -5"}, None, "/ws")
    assert action == ACTION_SEARCH
    assert targets == []


def test_shell_pending_frame_without_command_keeps_name_action() -> None:
    """shell 类工具 pending 帧无命令串：退回工具名映射，不猜 targets。"""
    action, targets = resolve("Bash", {"description": "listing"}, "execute", "/ws")
    assert action == ACTION_EXECUTE
    assert targets == []
