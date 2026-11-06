"""kimi 本地会话标题读回（providers/kimi_title.py）的单元测试。"""

import json
from pathlib import Path

from baton.providers.kimi_title import read_initial_title


def write_state(kimi_home: Path, session_id: str, state: dict) -> None:
    state_dir = kimi_home / "sessions" / "wd_test" / session_id
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def test_generated_title_read(tmp_path: Path) -> None:
    """titleKind=generated → source=generated 上报。"""
    write_state(
        tmp_path,
        "sess_a",
        {"title": "修复登录超时", "titleKind": "generated", "isCustomTitle": False},
    )
    assert read_initial_title("sess_a", kimi_home=tmp_path) == {
        "title": "修复登录超时",
        "source": "generated",
    }


def test_custom_title_read(tmp_path: Path) -> None:
    """isCustomTitle=true → source=custom（titleKind 也可能是 generated，以标记优先）。"""
    write_state(
        tmp_path,
        "sess_b",
        {"title": "我的会话", "titleKind": "generated", "isCustomTitle": True},
    )
    assert read_initial_title("sess_b", kimi_home=tmp_path) == {
        "title": "我的会话",
        "source": "custom",
    }


def test_replaceable_placeholder_not_reported(tmp_path: Path) -> None:
    """titleKind=replaceable（原始 prompt 占位）不报——与 server 截断派生重复。

    真机实测（2026-11-06，kimi 2.4.1 无头 ACP 会话）：titleKind 停在
    replaceable，title 是完整 prompt 文本。
    """
    write_state(tmp_path, "sess_c", {"title": "用户输入的原始文本", "titleKind": "replaceable"})
    assert read_initial_title("sess_c", kimi_home=tmp_path) is None


def test_missing_or_malformed_state_returns_none(tmp_path: Path) -> None:
    """缺会话目录 / 缺 state.json / 损坏 JSON / 空 title / 空会话 id 一律 None，不抛。"""
    assert read_initial_title("sess_missing", kimi_home=tmp_path) is None

    state_dir = tmp_path / "sessions" / "wd_test" / "sess_d"
    state_dir.mkdir(parents=True)
    # 无 state.json
    assert read_initial_title("sess_d", kimi_home=tmp_path) is None

    (state_dir / "state.json").write_text("{broken json", encoding="utf-8")
    assert read_initial_title("sess_d", kimi_home=tmp_path) is None

    (state_dir / "state.json").write_text(
        json.dumps({"title": "  ", "titleKind": "generated"}), encoding="utf-8"
    )
    assert read_initial_title("sess_d", kimi_home=tmp_path) is None

    assert read_initial_title("", kimi_home=tmp_path) is None
