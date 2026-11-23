"""Service configuration: environment variables plus CLI flags (flags win).

Names follow the podium convention (``PODIUM_*``): everything the service
reads comes from ``CONDUCTOR_SERVICE_*``. ``public_url`` is the origin users
reach the site on; it feeds verification URLs, the per-service ``web_url`` /
``app_base_url`` values, and the Origin check for state-changing browser
requests (design doc §3, §4). Remote entry points must be HTTPS/WSS
(design doc §3), so ``load_config`` rejects plain-HTTP addresses for any
non-loopback host; HTTP stays available for local development on
localhost / 127.x / ::1 only. The rule is enforced here, at the single
write entry of the configuration.

Usage examples:
    config = load_config(cli_port=8420)
    config = load_config()  # all values from the environment / defaults
"""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

ENV_HOME = "CONDUCTOR_SERVICE_HOME"
ENV_HOST = "CONDUCTOR_SERVICE_HOST"
ENV_PORT = "CONDUCTOR_SERVICE_PORT"
ENV_PUBLIC_URL = "CONDUCTOR_SERVICE_PUBLIC_URL"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8420
DEFAULT_PUBLIC_URL_HOST = "127.0.0.1"


@dataclass(frozen=True)
class Config:
    """Immutable runtime settings for one service process."""

    host: str
    port: int
    home: Path
    public_url: str

    @property
    def db_path(self) -> Path:
        """SQLite database path (WAL mode)."""
        return self.home / "conductor-service.db"

    @property
    def public_origin(self) -> str:
        """The scheme://host[:port] origin used for Origin checks and absolute URLs."""
        return public_origin_of(self.public_url)


def is_loopback_host(hostname: str) -> bool:
    """The hosts plain HTTP is allowed for: the localhost name and loopback IP literals.

    The check parses the host as an IP address literal (ipaddress module), so
    a domain like ``127.example.com`` never passes as loopback: ``is_loopback``
    answers the address family question exactly and rejects every non-IP name.
    """
    if hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def public_origin_of(url: str) -> str:
    """The origin part of a URL; raises ValueError when unusable as a site origin."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"not a usable site origin: {url}")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"invalid port in site origin: {url}") from exc
    if port is None:
        return f"{parts.scheme}://{parts.hostname.lower()}"
    return f"{parts.scheme}://{parts.hostname.lower()}:{port}"


def validate_public_url(public_url: str) -> None:
    """The public URL shape and scheme rules (design doc §3, §4); raises ValueError.

    HTTPS is required for every non-loopback host because the browser
    session cookie, the device confirmation link and the app base URLs all
    flow through this origin; loopback hosts may use plain HTTP for local
    development.
    """
    parts = urlsplit(public_url)
    if parts.scheme != "https" and not is_loopback_host(parts.hostname or ""):
        raise ValueError(
            f"the public URL must use HTTPS for non-loopback hosts (got {public_url});"
            " plain HTTP is only allowed for localhost / 127.x / ::1 development"
        )


def same_origin(origin: str, site_url: str) -> bool:
    """Origin equality with default ports normalized (design doc §4).

    State-changing browser requests and WebSocket handshakes that carry the
    session cookie must come from the conductor site itself; this is the one
    implementation shared by the middleware and the proxy WebSocket handler.
    """
    origin_parts = _origin_parts(origin)
    site_parts = _origin_parts(site_url)
    return origin_parts is not None and origin_parts == site_parts


def _origin_parts(url: str) -> tuple[str, str, int] | None:
    """(scheme, lowercased host, effective port) of an origin URL; None when unusable."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    if port is None:
        port = 443 if parts.scheme == "https" else 80
    return (parts.scheme, parts.hostname.lower(), port)


def load_config(
    cli_home: str | None = None,
    cli_host: str | None = None,
    cli_port: int | None = None,
    cli_public_url: str | None = None,
) -> Config:
    """Merge CLI flags over environment variables over defaults; validates public_url."""
    home = Path(
        cli_home
        or os.environ.get(ENV_HOME)
        or Path.home() / ".local" / "share" / "conductor-service"
    )
    host = cli_host or os.environ.get(ENV_HOST) or DEFAULT_HOST
    port = cli_port
    if port is None:
        raw = os.environ.get(ENV_PORT)
        port = int(raw) if raw else DEFAULT_PORT
    port = int(port)
    public_url = cli_public_url or os.environ.get(ENV_PUBLIC_URL)
    if not public_url:
        public_url = f"http://{DEFAULT_PUBLIC_URL_HOST}:{port}"
    public_origin_of(public_url)  # fail fast on a malformed value
    validate_public_url(public_url)
    url_parts = urlsplit(public_url)
    if url_parts.path not in ("", "/") or url_parts.query or url_parts.fragment:
        raise ValueError("the public URL must not contain a path, query or fragment")
    return Config(host=host, port=port, home=home, public_url=public_url.rstrip("/"))
