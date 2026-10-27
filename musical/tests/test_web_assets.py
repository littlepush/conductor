"""musical 静态资源目录的布局校验。

目的：构建输出目录（musical/src/conductor/musical/）会被提交进 git，
也是 wheel 的打包内容。这个测试保证目录里始终有 index.html，
防止它被误删、或被 .gitignore 忽略。
"""

from pathlib import Path

# musical 子项目根目录（本文件位于 musical/tests/ 下）
MUSICAL_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = MUSICAL_ROOT / "src" / "conductor" / "musical"


def test_assets_dir_exists() -> None:
    """构建输出目录必须存在。"""
    assert ASSETS_DIR.is_dir(), f"构建输出目录不存在：{ASSETS_DIR}"


def test_index_html_exists() -> None:
    """目录里必须有 index.html（首页入口，podium 探测也依赖它）。"""
    index = ASSETS_DIR / "index.html"
    assert index.is_file(), f"index.html 缺失：{index}"
    assert index.stat().st_size > 0, "index.html 不能为空文件"


def test_package_init_exists() -> None:
    """目录里必须有 __init__.py（构建清空输出目录后由脚本恢复）。"""
    init = ASSETS_DIR / "__init__.py"
    assert init.is_file(), f"__init__.py 缺失：{init}"
