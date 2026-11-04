"""musical 静态资源目录的布局校验。

构建输出目录（musical/src/conductor/musical/）不入版本库，打包 / 发版前
由 `npm run build` 现场生成（CI 的 macOS / Linux 打包 job 均已自带构建步骤）。
目录里只有 __init__.py（版本号载体）入库。

因此本测试分两层：
- __init__.py 的存在性始终校验（它与前端是否构建无关）；
- index.html / assets/ / favicon 等构建产物的布局，只在本地已构建时校验，
  未构建（如新克隆、未跑过 npm run build 的 CI check-python job）时跳过。
"""

from pathlib import Path

import pytest

# musical 子项目根目录（本文件位于 musical/tests/ 下）
MUSICAL_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = MUSICAL_ROOT / "src" / "conductor" / "musical"

# 前端是否已构建：以 index.html 是否存在为准（podium 探测也用同一个判据）
BUILT = (ASSETS_DIR / "index.html").is_file()

needs_build = pytest.mark.skipif(
    not BUILT,
    reason="前端未构建（musical/frontend 下 npm run build 后再校验产物布局）",
)


def test_package_init_exists() -> None:
    """目录里必须有 __init__.py（版本号载体，唯一入库的文件）。"""
    init = ASSETS_DIR / "__init__.py"
    assert init.is_file(), f"__init__.py 缺失：{init}"


@needs_build
def test_index_html_exists() -> None:
    """目录里必须有 index.html（首页入口，podium 探测也依赖它）。"""
    index = ASSETS_DIR / "index.html"
    assert index.is_file(), f"index.html 缺失：{index}"
    assert index.stat().st_size > 0, "index.html 不能为空文件"


@needs_build
def test_assets_dir_has_bundled_assets() -> None:
    """目录里必须有 assets/（vite 输出的带哈希 js / css）。"""
    assets = ASSETS_DIR / "assets"
    assert assets.is_dir(), f"assets/ 目录缺失：{assets}"
    bundled = [p for p in assets.iterdir() if p.is_file()]
    assert bundled, f"assets/ 目录为空：{assets}"


@needs_build
def test_favicon_ico_has_three_sizes() -> None:
    """favicon.ico 必须包含 16 / 32 / 48 三档。

    ICO 文件开头 6 字节是目录头（保留 2 字节 + 类型 2 字节 + 条目数 2 字节），
    随后每条目录项 16 字节，第 0、1 字节分别是宽和高（0 表示 256）。
    三档齐全，浏览器才能在不同显示场景选到合适尺寸；这是现有测试和
    视觉基线都没覆盖到的环节（重新生成图标的脚本自检只验证图形位置，
    不验证 ICO 结构）。
    """
    ico = ASSETS_DIR / "favicon.ico"
    assert ico.is_file(), f"favicon.ico 缺失：{ico}"
    raw = ico.read_bytes()
    assert len(raw) >= 6, "favicon.ico 太小，不是合法 ICO"
    count = int.from_bytes(raw[4:6], "little")
    assert count >= 3, f"favicon.ico 条目数不足 3：{count}"
    sizes = set()
    for i in range(count):
        entry = raw[6 + i * 16 : 6 + (i + 1) * 16]
        assert len(entry) == 16, "favicon.ico 目录项被截断"
        sizes.add((entry[0] or 256, entry[1] or 256))
    assert {(16, 16), (32, 32), (48, 48)} <= sizes, (
        f"favicon.ico 缺少 16/32/48 档，实际条目：{sorted(sizes)}"
    )
