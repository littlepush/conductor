"""Exchange zcode OAuth credentials for an in-memory project access token.

The protocol was checked against the desktop bundle and live responses:
1. Decrypt oauth:{family}:access_token using account.py.
2. GET /api/biz/customer/getCustomerInfo with the OAuth bearer token. Prefer
   the external default organization/project names, otherwise use the first.
3. Find or create the project key named zcode-api-key (usageScene=1, CODING_PLAN).
4. POST api_keys/{apiKeyId}/access_tokens with clientType=zcode and
   clientVersion=0.0.0-dev. A 404 invalidates the organization/project cache
   and repeats discovery once.
5. BigModel uses BIGMODEL_API_BASE_URL or https://bigmodel.cn; ZAI uses
   https://api.z.ai.

Caches are process-local and keyed by (origin, family). Expiry is the earlier
of expiresAt and now + expiresIn. Refresh 120 seconds plus 0-60 seconds of
random jitter early, so clients do not all refresh simultaneously.

Transient network errors, timeouts, HTTP 429 and 5xx permit one retry after a
short backoff within the total connection budget. Malformed responses and
missing local credentials do not benefit from a retry.

Tokens, API keys and location caches remain in memory. Never log credentials,
include them in exceptions, or persist them to files.

Example:
    token = mint_project_token(Path.home(), "bigmodel")
    # Pass the token to the backend without printing or persisting it.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import random
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from baton.providers.zcode.account import read_credential_store

logger = logging.getLogger("baton.zcode.project_token")

# Per-request HTTP timeout.
_TIMEOUT_SECONDS = 20.0
# Refresh 120 seconds plus 0-60 seconds of random jitter early.
_REFRESH_LEAD_MS = 120_000
_REFRESH_JITTER_MS = 60_000

# Fixed key name from the desktop bundle; usageScene=1 means CODING_PLAN.
_KEY_NAME = "zcode-api-key"
_USAGE_SCENE_CODING_PLAN = 1

_ORIGIN_BIGMODEL_DEFAULT = "https://bigmodel.cn"
_ORIGIN_ZAI = "https://api.z.ai"

# Retry transient failures once after 1.5 seconds, within the total budget.
# The backend waiting on this synchronous callback has its own timeout.
_TRANSIENT_RETRY_BACKOFF_SECONDS = 1.5
_TRANSIENT_RETRY_BUDGET_SECONDS = 30.0


class _NotFound:
    """A 404 from access_tokens requires organization/project rediscovery."""


_NOT_FOUND = _NotFound()


class _Transient:
    """A transient network failure permits one retry after backoff."""


_TRANSIENT = _Transient()


@dataclass
class _TokenEntry:
    """Cached project token and its expiry timestamp in milliseconds."""

    token: str
    expires_at_ms: float


# Process-local token and location caches, keyed by (origin, family).
_token_cache: dict[tuple[str, str], _TokenEntry] = {}
_location_cache: dict[tuple[str, str], tuple[str, str]] = {}
_cache_lock = threading.Lock()


def clear_token_cache() -> None:
    """Clear both in-memory caches, for example between tests."""
    with _cache_lock:
        _token_cache.clear()
        _location_cache.clear()


def origin_for_family(family: str) -> str | None:
    """Return the account service origin, or None for an unknown family."""
    if family == "bigmodel":
        configured = os.environ.get("BIGMODEL_API_BASE_URL", "").strip()
        return configured or _ORIGIN_BIGMODEL_DEFAULT
    if family == "zai":
        return _ORIGIN_ZAI
    return None


def active_oauth_family(home: Path) -> str | None:
    """Read oauth:active_provider from the credential store; return None if absent."""
    active = read_credential_store(home).get("oauth:active_provider", "").strip()
    return active or None


def oauth_token_fresh(home: Path, family: str) -> bool:
    """Check whether the saved OAuth token has enough lifetime remaining.

    Decode JWT payloads and require exp > now + 60 seconds. If decoding fails
    or exp is absent, allow an exchange attempt and let its result decide.
    A missing token returns False."""
    token = read_credential_store(home).get(f"oauth:{family}:access_token", "").strip()
    if not token:
        return False
    parts = token.split(".")
    if len(parts) < 2:
        return True
    try:
        payload = base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4))
        claims = json.loads(payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return True
    exp = claims.get("exp") if isinstance(claims, dict) else None
    if not isinstance(exp, (int, float)):
        return True
    return exp > time.time() + 60


def mint_project_token(home: Path, family: str) -> str | None:
    """Return a cached or freshly exchanged project token, or None on failure.

    Retry transient network failures once within the total time budget.
    Reuse cached tokens until their early refresh time, and cache successful
    exchanges. Example: mint_project_token(Path.home(), "bigmodel")."""
    started = time.monotonic()
    result = _mint_once(home, family)
    if not isinstance(result, _Transient):
        return result
    elapsed = time.monotonic() - started
    if elapsed >= _TRANSIENT_RETRY_BUDGET_SECONDS:
        logger.info(
            "project token mint failed: the network failure is transient, but %.0f s "
            "elapsed already exceeds the %.0f s retry budget; not retrying",
            elapsed,
            _TRANSIENT_RETRY_BUDGET_SECONDS,
        )
        return None
    logger.info(
        "project token mint: transient network failure; retrying the whole mint once "
        "after a %.1f s backoff",
        _TRANSIENT_RETRY_BACKOFF_SECONDS,
    )
    time.sleep(_TRANSIENT_RETRY_BACKOFF_SECONDS)
    result = _mint_once(home, family)
    return None if isinstance(result, _Transient) else result


def _mint_once(home: Path, family: str) -> str | None | _Transient:
    """Attempt one exchange; return a token, None, or the transient-failure marker.

    A 404 from access_tokens clears the location cache and repeats discovery
    once. This recovery is independent of the outer transient-network retry."""
    origin = origin_for_family(family)
    if origin is None:
        logger.info("project token mint failed: the family has no site (family=%s)", family)
        return None
    cache_key = (origin, family)

    with _cache_lock:
        entry = _token_cache.get(cache_key)
    if entry is not None:
        refresh_at = entry.expires_at_ms - _REFRESH_LEAD_MS - random.uniform(0, _REFRESH_JITTER_MS)
        if time.time() * 1000 < refresh_at:
            return entry.token

    oauth_token = read_credential_store(home).get(f"oauth:{family}:access_token", "").strip()
    if not oauth_token:
        logger.info(
            "project token mint failed: the encrypted credential store has no OAuth "
            "login (family=%s, credential key=oauth:%s:access_token)",
            family,
            family,
        )
        return None

    for _attempt in range(2):
        with _cache_lock:
            location = _location_cache.get(cache_key)
        if location is None:
            location = _locate_organization_project(origin, oauth_token)
            if location is _TRANSIENT:
                logger.info(
                    "project token mint failed: the organization/project lookup request "
                    "failed transiently (family=%s, attempt %d)",
                    family,
                    _attempt + 1,
                )
                return _TRANSIENT
            if location is None:
                logger.info(
                    "project token mint failed: the organization/project lookup failed "
                    "(family=%s, attempt %d)",
                    family,
                    _attempt + 1,
                )
                return None
            with _cache_lock:
                _location_cache[cache_key] = location
        org_id, project_id = location

        key_id = _ensure_api_key(origin, oauth_token, org_id, project_id)
        if key_id is _TRANSIENT:
            logger.info(
                "project token mint failed: the ensure-API-key request failed "
                "transiently (family=%s, org=%s, project=%s)",
                family,
                org_id,
                project_id,
            )
            return _TRANSIENT
        if key_id is None:
            logger.info(
                "project token mint failed: ensuring the API key failed "
                "(family=%s, org=%s, project=%s)",
                family,
                org_id,
                project_id,
            )
            return None
        result = _request_access_token(origin, oauth_token, org_id, project_id, key_id)
        if result is _NOT_FOUND:
            # The location expired; clear it and repeat discovery once.
            with _cache_lock:
                _location_cache.pop(cache_key, None)
            continue
        if result is _TRANSIENT:
            logger.info(
                "project token mint failed: the access-token request failed transiently "
                "(family=%s, org=%s, project=%s)",
                family,
                org_id,
                project_id,
            )
            return _TRANSIENT
        if result is None:
            logger.info(
                "project token mint failed: the access-token request did not succeed "
                "(family=%s, org=%s, project=%s)",
                family,
                org_id,
                project_id,
            )
            return None
        token, expires_at_ms = result
        with _cache_lock:
            _token_cache[cache_key] = _TokenEntry(token=token, expires_at_ms=expires_at_ms)
        return token
    logger.info(
        "project token mint failed: still failing after rebuilding the stale lookup (family=%s)",
        family,
    )
    return None


# ---- HTTP helpers ----


def _is_transient_status(code: int) -> bool:
    """HTTP 429 and 5xx responses represent transient failures."""
    return code == 429 or 500 <= code <= 599


def _http_json(
    method: str, url: str, oauth_token: str, body: dict | None = None
) -> dict | None | _Transient:
    """Send a JSON request with bearer authentication and parse its response.

    Connection failures, timeouts, HTTP 429 and 5xx return _TRANSIENT.
    Other failures, including non-object JSON responses, return None."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {oauth_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        # Catch HTTPError before its URLError base class to inspect the status.
        return _TRANSIENT if _is_transient_status(exc.code) else None
    except (OSError, TimeoutError, urllib.error.URLError):
        return _TRANSIENT
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


# ---- Token exchange steps ----


def _locate_organization_project(
    origin: str, oauth_token: str
) -> tuple[str, str] | None | _Transient:
    """Resolve organization/project IDs from getCustomerInfo.

    Prefer the external default-name substrings; otherwise use the first
    object in each list. The two matching literals are intentionally unchanged."""
    parsed = _http_json("GET", f"{origin}/api/biz/customer/getCustomerInfo", oauth_token)
    if parsed is None or isinstance(parsed, _Transient):
        return parsed
    data = parsed.get("data")
    organizations = data.get("organizations") if isinstance(data, dict) else None
    if not isinstance(organizations, list) or not organizations:
        return None
    org = _prefer_named(organizations, "organizationName", "\u9ed8\u8ba4\u673a\u6784")
    if org is None:
        return None
    org_id = org.get("organizationId")
    if not isinstance(org_id, str) or not org_id:
        return None
    projects = org.get("projects")
    if not isinstance(projects, list) or not projects:
        return None
    project = _prefer_named(projects, "projectName", "\u9ed8\u8ba4\u9879\u76ee")
    if project is None:
        return None
    project_id = project.get("projectId")
    if not isinstance(project_id, str) or not project_id:
        return None
    return org_id, project_id


def _prefer_named(items: list, name_key: str, keyword: str) -> dict | None:
    """Prefer a name containing the keyword, otherwise the first object."""
    for item in items:
        if isinstance(item, dict) and keyword in str(item.get(name_key, "")):
            return item
    for item in items:
        if isinstance(item, dict):
            return item
    return None


def _ensure_api_key(
    origin: str, oauth_token: str, org_id: str, project_id: str
) -> str | None | _Transient:
    """Find or create the project key named zcode-api-key and return its ID."""
    base = f"{origin}/api/biz/v1/organization/{org_id}/projects/{project_id}/api_keys"
    parsed = _http_json("GET", base, oauth_token)
    # Stop on transient failures so the outer function can retry the exchange.
    # Other GET failures retain the existing behavior: try creating the key.
    if isinstance(parsed, _Transient):
        return parsed
    data = parsed.get("data") if isinstance(parsed, dict) else None
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("name") == _KEY_NAME:
                key_id = item.get("apiKeyId") or item.get("apiKey")
                if isinstance(key_id, str) and key_id:
                    return key_id
    created = _http_json(
        "POST", base, oauth_token, {"name": _KEY_NAME, "usageScene": _USAGE_SCENE_CODING_PLAN}
    )
    if isinstance(created, _Transient):
        return created
    created_data = created.get("data") if isinstance(created, dict) else None
    if isinstance(created_data, dict):
        key_id = created_data.get("apiKeyId") or created_data.get("apiKey")
        if isinstance(key_id, str) and key_id:
            return key_id
    return None


def _request_access_token(
    origin: str, oauth_token: str, org_id: str, project_id: str, key_id: str
) -> tuple[str, float] | None | _NotFound | _Transient:
    """POST access_tokens and return (token, expires_at_ms).

    A 404 returns _NOT_FOUND for rediscovery; transient network failures
    return _TRANSIENT for the outer retry; other failures return None.
    Both enabled and enable have been observed. Missing means enabled;
    only an explicit false disables the token."""
    url = (
        f"{origin}/api/biz/v1/organization/{org_id}/projects/{project_id}"
        f"/api_keys/{key_id}/access_tokens"
    )
    request = urllib.request.Request(
        url,
        data=json.dumps({"clientType": "zcode", "clientVersion": "0.0.0-dev"}).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {oauth_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        # Catch HTTPError before its URLError base class to inspect the status.
        if exc.code == 404:
            return _NOT_FOUND
        return _TRANSIENT if _is_transient_status(exc.code) else None
    except (OSError, TimeoutError, urllib.error.URLError):
        return _TRANSIENT
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    data = parsed.get("data") if isinstance(parsed, dict) else None
    if not isinstance(data, dict):
        return None
    # Accept both observed spellings and treat missing flags as enabled.
    enabled = data.get("enabled", data.get("enable", True))
    if enabled is False:
        return None
    token = data.get("accessToken")
    if not isinstance(token, str) or not token:
        return None
    expires_in = data.get("expiresIn")
    expires_at = data.get("expiresAt")
    now_ms = time.time() * 1000
    candidates: list[float] = []
    if isinstance(expires_at, (int, float)):
        candidates.append(expires_at * 1000)
    if isinstance(expires_in, (int, float)):
        candidates.append(now_ms + expires_in * 1000)
    if not candidates:
        # Without expiry information, the token cannot be cached safely.
        return None
    return token, min(candidates)
