"""版本测试：确认 baton 包可以正常导入，版本号存在。"""

import baton


def test_version_exists() -> None:
    """包必须带有版本号，且是 X.Y.Z 格式的字符串。

    统一版本方案（根目录 VERSION.md）：baton 与 conductor / podium / musical
    共用同一个版本号，具体的相等关系由根目录 tests/test_version.py 断言，
    这里不再硬编码具体数字（避免每次发版都要手改这个测试）。
    """
    assert isinstance(baton.__version__, str)
    parts = baton.__version__.split(".")
    assert len(parts) == 3 and all(p.isdigit() for p in parts), baton.__version__
