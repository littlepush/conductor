"""Test rpc module."""

from baton.providers.acp.rpc import RpcError


def test_rpc_error_with_dict_data_appends_json_tail() -> None:
    """Test that rpc error with dict data appends json tail."""
    data = {
        "prompt": {
            "0": {"name": {"_errors": ["Invalid input: expected string, received undefined"]}}
        }
    }
    exc = RpcError(-32602, "Invalid params", data)
    assert exc.data is data
    text = str(exc)
    assert text.startswith("agent error response code=-32602: Invalid params; data=")

    assert '"prompt"' in text
    assert '"name"' in text
    assert "expected string, received undefined" in text


def test_rpc_error_without_data_keeps_legacy_format() -> None:
    """Test that rpc error without data keeps legacy format."""
    assert str(RpcError(-32602, "Invalid params")) == (
        "agent error response code=-32602: Invalid params"
    )
    assert str(RpcError(-32000, "rejected", None)) == ("agent error response code=-32000: rejected")


def test_rpc_error_with_list_data() -> None:
    """Test that rpc error with list data."""
    text = str(RpcError(-32000, "x", ["a", "b"]))
    assert "data=" in text
    assert '["a", "b"]' in text


def test_rpc_error_with_non_json_type_falls_back_to_repr() -> None:
    """Test that rpc error with non json type falls back to repr."""
    text = str(RpcError(-32000, "x", {1, 2}))
    assert "data=" in text
    assert "1" in text and "2" in text


def test_rpc_error_with_circular_data_does_not_raise() -> None:
    """Test that rpc error with circular data does not raise."""
    data: dict = {}
    data["self"] = data
    text = str(RpcError(-32000, "x", data))
    assert text.startswith("agent error response code=-32000: x; data=")


def test_rpc_error_when_rendering_fails_entirely_degrades_to_no_tail() -> None:
    """Test that rpc error when rendering fails entirely degrades to no tail."""

    class Evil:
        def __repr__(self) -> str:
            raise RuntimeError("boom")

    assert str(RpcError(-32000, "x", Evil())) == "agent error response code=-32000: x"
