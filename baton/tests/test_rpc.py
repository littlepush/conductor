"""ACP JSON-RPC 层单元测试：RpcError 的消息形态（data 详情序列化）。

口径（改进项三，Issue #55）：agent 错误应答的 data 字段此前只在异常对象
上，字符串形式不带，podium 界面只能看到干巴巴的 message（如 Invalid
params），agent 指出的具体问题（第 0 个块缺 name 字段）全被丢掉。
现在 data 序列化进消息尾部；data 缺省时消息保持既有形态，任何序列化
失败都安静降级，不得抛新异常。
"""

from baton.providers.acp.rpc import RpcError


def test_rpc_error_with_dict_data_appends_json_tail() -> None:
    """带 data 的错误应答：消息尾部序列化出详情（对齐 opencode 缺 name 现场）。"""
    data = {
        "prompt": {
            "0": {"name": {"_errors": ["Invalid input: expected string, received undefined"]}}
        }
    }
    exc = RpcError(-32602, "Invalid params", data)
    assert exc.data is data  # data 属性照旧可用
    text = str(exc)
    assert text.startswith("agent error response code=-32602: Invalid params; data=")
    # 详情内容可见（键与错误说明都在消息里）
    assert '"prompt"' in text
    assert '"name"' in text
    assert "expected string, received undefined" in text


def test_rpc_error_without_data_keeps_legacy_format() -> None:
    """不带 data：消息与既有格式逐字一致（向后兼容红线）。"""
    assert str(RpcError(-32602, "Invalid params")) == (
        "agent error response code=-32602: Invalid params"
    )
    assert str(RpcError(-32000, "rejected", None)) == ("agent error response code=-32000: rejected")


def test_rpc_error_with_list_data() -> None:
    """data 为 list：同样序列化进消息。"""
    text = str(RpcError(-32000, "x", ["a", "b"]))
    assert "data=" in text
    assert '["a", "b"]' in text


def test_rpc_error_with_non_json_type_falls_back_to_repr() -> None:
    """data 是 JSON 外的类型（如 set）：按 default=repr 渲染成 repr 文本，不抛异常。"""
    text = str(RpcError(-32000, "x", {1, 2}))
    assert "data=" in text
    assert "1" in text and "2" in text


def test_rpc_error_with_circular_data_does_not_raise() -> None:
    """循环引用：JSON 序列化失败回退 repr，消息仍可用。"""
    data: dict = {}
    data["self"] = data
    text = str(RpcError(-32000, "x", data))
    assert text.startswith("agent error response code=-32000: x; data=")


def test_rpc_error_when_rendering_fails_entirely_degrades_to_no_tail() -> None:
    """repr 也失败（极端对象）：消息退回既有形态，不抛新异常。"""

    class Evil:
        def __repr__(self) -> str:
            raise RuntimeError("boom")

    assert str(RpcError(-32000, "x", Evil())) == "agent error response code=-32000: x"
