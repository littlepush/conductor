"""版本测试：确认 baton 包可以正常导入，版本号存在。"""

import baton


def test_version_exists() -> None:
    """包必须带有版本号，且是字符串（v1 验收收口版本）。"""
    assert isinstance(baton.__version__, str)
    assert baton.__version__ == "1.0.0"
