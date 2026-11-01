"""工具行为归一化测试：通用映射表 + 参数嗅探（action / targets）。"""

from baton.events import (
    ACTION_EDIT_FILE,
    ACTION_EXECUTE,
    ACTION_FETCH,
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
