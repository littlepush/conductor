"""Single-use download credentials for browsers without custom request headers.

Example: issue_download_grant(app, resolved_path) returns a credential for one GET.
"""

from __future__ import annotations

import secrets
import time
from pathlib import Path

from aiohttp import web

from podium.appkeys import KEY_DOWNLOAD_GRANTS

DOWNLOAD_GRANT_SECONDS = 60
MAX_DOWNLOAD_GRANTS = 1024


def issue_download_grant(app: web.Application, path: Path) -> str:
    """Authorize one file download for 60 seconds without retaining file data."""
    grants = app[KEY_DOWNLOAD_GRANTS]
    now = time.monotonic()
    for token, (expires, _) in list(grants.items()):
        if expires <= now:
            del grants[token]
    if len(grants) >= MAX_DOWNLOAD_GRANTS:
        del grants[next(iter(grants))]
    token = secrets.token_urlsafe(32)
    grants[token] = (now + DOWNLOAD_GRANT_SECONDS, path)
    return token


def consume_download_grant(app: web.Application, token: str) -> Path | None:
    """Consume a valid credential; an expired or reused credential returns None."""
    grant = app[KEY_DOWNLOAD_GRANTS].pop(token, None)
    if grant is None or grant[0] <= time.monotonic():
        return None
    return grant[1]
