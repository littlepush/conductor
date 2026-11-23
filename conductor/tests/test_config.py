"""Configuration tests (design doc §3, §4): the public URL scheme rule and env/flag merge.

Remote entry points must be HTTPS/WSS, so plain HTTP is only accepted for
loopback hosts (localhost / 127.x / ::1) where local development runs; the
rule is enforced at load_config, the single write entry of the configuration.
"""

from __future__ import annotations

import pytest

from conductor_service.config import (
    load_config,
    public_origin_of,
    validate_public_url,
)


@pytest.mark.parametrize(
    "url",
    [
        "https://conductor.example.com",
        "http://127.0.0.1:8420",
        "http://127.168.1.2:8420",
        "http://localhost:8420",
        "http://[::1]:8420",
    ],
)
def test_validate_public_url_accepts_https_and_loopback_http(url: str) -> None:
    """HTTPS everywhere; plain HTTP only for the localhost name and loopback IP literals."""
    validate_public_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://conductor.example.com",
        "http://conductor.example.com:8443",
        "ftp://conductor.example.com",
        # Domain names that merely look like loopback addresses are still
        # domains: only the localhost name and IP literals count as loopback.
        "http://127.example.com:8420",
        "http://sub.localhost:8420",
    ],
)
def test_validate_public_url_rejects_plain_http_sites(url: str) -> None:
    """A non-loopback plain-HTTP address cannot become the public origin (design doc §3)."""
    with pytest.raises(ValueError, match="HTTPS"):
        validate_public_url(url)


def test_load_config_rejects_plain_http_site(tmp_path, monkeypatch) -> None:
    """load_config fails fast when the environment carries a plain-HTTP site origin."""
    monkeypatch.setenv("CONDUCTOR_SERVICE_PUBLIC_URL", "http://conductor.example.com")
    with pytest.raises(ValueError, match="HTTPS"):
        load_config(cli_home=str(tmp_path))


def test_load_config_defaults_to_loopback_http(tmp_path, monkeypatch) -> None:
    """Without configuration the service defaults to the loopback development origin."""
    for name in (
        "CONDUCTOR_SERVICE_PUBLIC_URL",
        "CONDUCTOR_SERVICE_HOST",
        "CONDUCTOR_SERVICE_PORT",
    ):
        monkeypatch.delenv(name, raising=False)
    config = load_config(cli_home=str(tmp_path))
    assert config.public_url == "http://127.0.0.1:8420"
    assert config.public_origin == "http://127.0.0.1:8420"


def test_load_config_accepts_https_public_url(tmp_path) -> None:
    """An HTTPS origin passes through with its origin form normalized."""
    config = load_config(
        cli_home=str(tmp_path),
        cli_port=8443,
        cli_public_url="https://conductor.example.com",
    )
    assert config.public_url == "https://conductor.example.com"
    assert config.public_origin == "https://conductor.example.com"
    assert config.db_path == tmp_path / "conductor-service.db"


def test_load_config_rejects_url_with_path_or_query(tmp_path) -> None:
    """The public URL is an origin only: no path, query or fragment (design doc §4)."""
    with pytest.raises(ValueError, match="path"):
        load_config(cli_home=str(tmp_path), cli_public_url="https://conductor.example.com/site")


def test_public_origin_normalizes_explicit_and_default_ports() -> None:
    """Origin comparison input: default ports dropped, explicit ports kept, host lowercased."""
    assert public_origin_of("https://Conductor.Example.com") == "https://conductor.example.com"
    assert public_origin_of("https://conductor.example.com:8443") == (
        "https://conductor.example.com:8443"
    )
    assert public_origin_of("http://localhost") == "http://localhost"
