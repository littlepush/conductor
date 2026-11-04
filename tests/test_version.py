"""版本号测试：确认包可以正常导入，且四个包的版本号统一。

统一版本方案（VERSION.md）：conductor / baton / podium / musical 四个包的
版本号恒等于发布 tag 版本，发版时由 ci/sync-versions.sh 一次性改写全部
版本定义点。本测试在合并请求阶段就拦住「只改了部分包」的不同步提交。

musical 的加载说明：musical 的 wheel 安装到 conductor/musical/ 路径下，
但开发环境的 editable 安装是独立目录树，`from conductor import musical`
不可用；这里用 importlib 按源码文件路径加载，两种环境都成立。
"""

import importlib.util
from pathlib import Path

import baton
import conductor
import podium

_MUSICAL_INIT = (
    Path(__file__).resolve().parents[1]
    / "musical"
    / "src"
    / "conductor"
    / "musical"
    / "__init__.py"
)


def _load_musical_version() -> str:
    """按文件路径加载 musical 包，返回它的 __version__。"""
    spec = importlib.util.spec_from_file_location("conductor.musical", _MUSICAL_INIT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    version = getattr(module, "__version__", None)
    assert isinstance(version, str)
    return version


def test_version_exists() -> None:
    """根包必须带有版本号，且是 X.Y.Z 格式的字符串。"""
    assert isinstance(conductor.__version__, str)
    parts = conductor.__version__.split(".")
    assert len(parts) == 3 and all(p.isdigit() for p in parts), conductor.__version__


def test_versions_unified() -> None:
    """四个包的版本号必须完全一致（统一版本方案）。"""
    versions = {
        "conductor": conductor.__version__,
        "baton": baton.__version__,
        "podium": podium.__version__,
        "musical": _load_musical_version(),
    }
    assert len(set(versions.values())) == 1, (
        f"四个包的版本号不一致（统一版本方案见 VERSION.md，"
        f"发版用 ./ci/bump-tag.sh，手动改版本用 ./ci/sync-versions.sh <版本>）：{versions}"
    )
