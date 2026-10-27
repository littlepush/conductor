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


def test_assets_dir_has_bundled_assets() -> None:
    """目录里必须有 assets/（vite 输出的带哈希 js / css）。

    M1 阶段只有占位 index.html，没有这个断言；M2 起前端正式构建，
    产物里必然带 assets/ 目录，缺了说明构建产物没提交或被误删。
    """
    assets = ASSETS_DIR / "assets"
    assert assets.is_dir(), f"assets/ 目录缺失：{assets}"
    bundled = [p for p in assets.iterdir() if p.is_file()]
    assert bundled, f"assets/ 目录为空：{assets}"
