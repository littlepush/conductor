"""Test kimi title module."""

import json
from pathlib import Path

from baton.providers.kimi_title import read_initial_title


def write_state(kimi_home: Path, session_id: str, state: dict) -> None:
    state_dir = kimi_home / "sessions" / "wd_test" / session_id
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def test_generated_title_read(tmp_path: Path) -> None:
    """Test that generated title read."""
    write_state(
        tmp_path,
        "sess_a",
        {
            "title": "fix login timeout when",
            "titleKind": "generated",
            "isCustomTitle": False,
        },
    )
    assert read_initial_title("sess_a", kimi_home=tmp_path) == {
        "title": "fix login timeout when",
        "source": "generated",
    }


def test_custom_title_read(tmp_path: Path) -> None:
    """Test that custom title read."""
    write_state(
        tmp_path,
        "sess_b",
        {"title": "pond birch shore iris session", "titleKind": "generated", "isCustomTitle": True},
    )
    assert read_initial_title("sess_b", kimi_home=tmp_path) == {
        "title": "pond birch shore iris session",
        "source": "custom",
    }


def test_replaceable_placeholder_not_reported(tmp_path: Path) -> None:
    """Test that replaceable placeholder not reported."""
    write_state(
        tmp_path, "sess_c", {"title": "user input original text", "titleKind": "replaceable"}
    )
    assert read_initial_title("sess_c", kimi_home=tmp_path) is None


def test_missing_or_malformed_state_returns_none(tmp_path: Path) -> None:
    """Test that missing or malformed state returns none."""
    assert read_initial_title("sess_missing", kimi_home=tmp_path) is None

    state_dir = tmp_path / "sessions" / "wd_test" / "sess_d"
    state_dir.mkdir(parents=True)

    assert read_initial_title("sess_d", kimi_home=tmp_path) is None

    (state_dir / "state.json").write_text("{broken json", encoding="utf-8")
    assert read_initial_title("sess_d", kimi_home=tmp_path) is None

    (state_dir / "state.json").write_text(
        json.dumps({"title": "  ", "titleKind": "generated"}), encoding="utf-8"
    )
    assert read_initial_title("sess_d", kimi_home=tmp_path) is None

    assert read_initial_title("", kimi_home=tmp_path) is None
