"""基础测试：确认包可以正常导入，版本号存在。"""

import conductor


def test_version_exists() -> None:
    """包必须带有版本号，且是字符串。"""
    assert isinstance(conductor.__version__, str)
    assert conductor.__version__ == "0.1.0"
