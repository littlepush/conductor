"""Sync unit tests for the connector's request-building pieces (design doc §7.2)."""

from base64 import b64encode
from dataclasses import replace

from podium.remote.connector import LocalTarget, TunnelSession


def test_location_rewrite_turns_local_absolute_into_relative(podium_config) -> None:
    """§7.2 step one: an absolute Location at the fixed local address becomes a path."""
    target = LocalTarget(replace(podium_config, port=4099))
    session = TunnelSession(ws=None, http=None, target=target, websocket_max_message_bytes=None)
    assert session._rewrite_location("http://127.0.0.1:4099/web/x?a=1") == "/web/x?a=1"
    assert session._rewrite_location("/web/kept") == "/web/kept"
    assert session._rewrite_location("https://other.example/x") == "https://other.example/x"


def test_local_target_adds_configured_credential(podium_config) -> None:
    """The connector authenticates to the local podium with the podium's own credential (§7.2)."""
    config = replace(podium_config, auth_user="alice", auth_password="wonderland")
    target = LocalTarget(config)
    expected = "Basic " + b64encode(b"alice:wonderland").decode()
    assert target.headers["Authorization"] == expected
    assert target.headers["Accept-Encoding"] == "identity"

    token_config = replace(podium_config, api_token="tok-1")
    assert LocalTarget(token_config).headers["Authorization"] == "Bearer tok-1"

    # No credential configured -> none is added (the local API is open then).
    assert "Authorization" not in LocalTarget(podium_config).headers


def test_build_url_drops_token_query_parameter(podium_config) -> None:
    """§7.2: the remote `token` query parameter never reaches the local request."""
    target = LocalTarget(replace(podium_config, port=4099))
    url = target.build_url("/api/sessions", "b=2&token=remote-secret&a=1")
    assert str(url) == "http://127.0.0.1:4099/api/sessions?b=2&a=1"
    # The local credential travels in the header only, never as a query value.
    assert "token" not in str(url)


def test_build_url_reencodes_decoded_path(podium_config) -> None:
    target = LocalTarget(replace(podium_config, port=4099))
    url = target.build_url("/web/a b.txt", "")
    assert str(url) == "http://127.0.0.1:4099/web/a%20b.txt"
