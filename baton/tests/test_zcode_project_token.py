"""Test zcode project token module."""

import base64
import json
import logging
import time
import urllib.error
from pathlib import Path

import pytest

from baton.providers.zcode import project_token as pt


@pytest.fixture(autouse=True)
def _clean_caches() -> None:
    """Clean caches."""
    pt.clear_token_cache()


@pytest.fixture(autouse=True)
def _no_retry_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """No retry sleep."""
    monkeypatch.setattr(pt, "_TRANSIENT_RETRY_BACKOFF_SECONDS", 0.0)


@pytest.fixture(autouse=True)
def _fake_origin(monkeypatch: pytest.MonkeyPatch) -> str:
    """Fake origin."""
    origin = "https://api.test"
    monkeypatch.setenv("BIGMODEL_API_BASE_URL", origin)
    return origin


def make_home(tmp_path: Path, token: str = "jwt……") -> Path:
    """Make home."""
    home = tmp_path / "zhome"
    (home / "v2").mkdir(parents=True)
    (home / "v2" / "credentials.json").write_text(
        json.dumps({"oauth:active_provider": "bigmodel", "oauth:bigmodel:access_token": token}),
        encoding="utf-8",
    )
    return home


class _Response:
    """Response."""

    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class FakeHttp:
    """Fake Http."""

    def __init__(
        self,
        organization_id: str = "org-1",
        project_id: str = "proj-1",
        token: str = "proj-token",
        fail_customer_info: bool = False,
        not_found_once: bool = False,
        key_id_field: str = "apiKeyId",
        access_token_failures: list[object] | None = None,
        bad_expiry_shape: bool = False,
    ) -> None:
        self.organization_id = organization_id
        self.project_id = project_id
        self.token = token
        self.fail_customer_info = fail_customer_info

        self.key_id_field = key_id_field

        self.not_found_once = not_found_once

        self.access_token_failures = list(access_token_failures or [])

        self.bad_expiry_shape = bad_expiry_shape
        self._access_token_calls = 0
        self.customer_info_calls = 0
        self.requests: list[tuple[str, str]] = []

    def __call__(self, request: object, timeout: float = 0) -> _Response:
        assert isinstance(request, urllib.request.Request)
        url = request.full_url
        method = request.get_method()
        self.requests.append((method, url))
        if url.endswith("/api/biz/customer/getCustomerInfo"):
            self.customer_info_calls += 1
            if self.fail_customer_info:
                raise urllib.error.HTTPError(url, 500, "server error", hdrs=None, fp=None)
            return _Response(
                {
                    "data": {
                        "organizations": [
                            {
                                "organizationId": "org-other",
                                "organizationName": "Other Organization",
                                "projects": [
                                    {
                                        "projectId": "proj-other-org",
                                        "projectName": "Other Project",
                                        "projectType": "CODING_PLAN",
                                    }
                                ],
                            },
                            {
                                "organizationId": self.organization_id,
                                "organizationName": "\u9ed8\u8ba4\u673a\u6784",
                                "projects": [
                                    {
                                        "projectId": "proj-other",
                                        "projectName": "Other Project",
                                        "projectType": "CODING_PLAN",
                                    },
                                    {
                                        "projectId": self.project_id,
                                        "projectName": "\u9ed8\u8ba4\u9879\u76ee",
                                        "projectType": "CODING_PLAN",
                                    },
                                ],
                            },
                        ]
                    }
                }
            )
        if url.endswith("/api_keys") and method == "GET":
            return _Response(
                {"data": [{self.key_id_field: "key-1", "name": "zcode-api-key", "enabled": True}]}
            )
        if url.endswith("/access_tokens") and method == "POST":
            self._access_token_calls += 1
            if self.not_found_once and self._access_token_calls == 1:
                raise urllib.error.HTTPError(url, 404, "not found", hdrs=None, fp=None)
            if self.access_token_failures:
                failure = self.access_token_failures.pop(0)
                if isinstance(failure, int):
                    raise urllib.error.HTTPError(url, failure, "error", hdrs=None, fp=None)
                raise urllib.error.URLError("connection refused")
            if self.bad_expiry_shape:
                return _Response({"data": {"accessToken": self.token}})
            return _Response(
                {
                    "data": {
                        "accessToken": self.token,
                        "expiresIn": 18000,
                        "expiresAt": int(time.time()) + 18000,
                    }
                }
            )
        raise AssertionError(f"fir pine fog field expected of request:{method} {url}")

    @property
    def access_token_calls(self) -> int:
        return self._access_token_calls


# ---- mint_project_token ----


def test_mint_happy_path_and_cache_hit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that mint happy path and cache hit."""
    home = make_home(tmp_path)
    http = FakeHttp()
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    assert pt.mint_project_token(home, "bigmodel") == "proj-token"
    assert pt.mint_project_token(home, "bigmodel") == "proj-token"
    assert http.customer_info_calls == 1
    assert http.access_token_calls == 1
    api_key_url = "https://api.test/api/biz/v1/organization/org-1/projects/proj-1/api_keys"
    assert http.requests == [
        ("GET", "https://api.test/api/biz/customer/getCustomerInfo"),
        ("GET", api_key_url),
        ("POST", f"{api_key_url}/key-1/access_tokens"),
    ]


def test_mint_refreshes_after_expiry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that mint refreshes after expiry."""
    home = make_home(tmp_path)
    http = FakeHttp()
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    assert pt.mint_project_token(home, "bigmodel") == "proj-token"

    for entry in pt._token_cache.values():
        entry.expires_at_ms = 0
    assert pt.mint_project_token(home, "bigmodel") == "proj-token"
    assert http.access_token_calls == 2


def test_mint_customer_info_500_is_transient_and_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that mint customer info 500 is transient and retried."""
    home = make_home(tmp_path)
    http = FakeHttp(fail_customer_info=True)
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    with caplog.at_level(logging.INFO, logger="baton.zcode.project_token"):
        assert pt.mint_project_token(home, "bigmodel") is None
    assert http.customer_info_calls == 2
    assert any("transient" in message for message in caplog.messages)
    assert any("backoff" in message for message in caplog.messages)


def test_mint_transient_network_error_retried_then_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that mint transient network error retried then succeeds."""
    home = make_home(tmp_path)
    http = FakeHttp(access_token_failures=["net"])
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    assert pt.mint_project_token(home, "bigmodel") == "proj-token"
    assert http.access_token_calls == 2

    assert http.customer_info_calls == 1


@pytest.mark.parametrize("status_code", [429, 500, 503])
def test_mint_transient_status_retried_then_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status_code: int
) -> None:
    """Test that mint transient status retried then succeeds."""
    home = make_home(tmp_path)
    http = FakeHttp(access_token_failures=[status_code])
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    assert pt.mint_project_token(home, "bigmodel") == "proj-token"
    assert http.access_token_calls == 2


def test_mint_transient_backoff_applied_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that mint transient backoff applied once."""
    home = make_home(tmp_path)
    http = FakeHttp(access_token_failures=["net"])
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)
    sleeps: list[float] = []
    monkeypatch.setattr(pt.time, "sleep", lambda seconds: sleeps.append(seconds))

    assert pt.mint_project_token(home, "bigmodel") == "proj-token"
    assert sleeps == [pt._TRANSIENT_RETRY_BACKOFF_SECONDS]


def test_mint_permanent_4xx_not_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that mint permanent 4xx not retried."""
    home = make_home(tmp_path)
    http = FakeHttp(access_token_failures=[400, 400])
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    with caplog.at_level(logging.INFO, logger="baton.zcode.project_token"):
        assert pt.mint_project_token(home, "bigmodel") is None
    assert http.access_token_calls == 1
    assert not any("backoff" in message for message in caplog.messages)


def test_mint_shape_failure_not_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that mint shape failure not retried."""
    home = make_home(tmp_path)
    http = FakeHttp(bad_expiry_shape=True)
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    assert pt.mint_project_token(home, "bigmodel") is None
    assert http.access_token_calls == 1


def test_mint_no_retry_when_budget_exhausted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that mint no retry when budget exhausted."""
    home = make_home(tmp_path)
    http = FakeHttp(access_token_failures=["net"])
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)
    monkeypatch.setattr(pt, "_TRANSIENT_RETRY_BUDGET_SECONDS", 0.0)

    with caplog.at_level(logging.INFO, logger="baton.zcode.project_token"):
        assert pt.mint_project_token(home, "bigmodel") is None
    assert http.access_token_calls == 1
    assert any("retry budget" in message for message in caplog.messages)


def test_mint_rebuilds_location_after_404(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that mint rebuilds location after 404."""
    home = make_home(tmp_path)
    http = FakeHttp(not_found_once=True)
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    assert pt.mint_project_token(home, "bigmodel") == "proj-token"

    assert http.customer_info_calls == 2
    assert http.access_token_calls == 2
    assert pt.mint_project_token(home, "bigmodel") == "proj-token"
    assert http.customer_info_calls == 2


def test_mint_accepts_api_key_field_shape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that mint accepts api key field shape."""
    home = make_home(tmp_path)
    http = FakeHttp(key_id_field="apiKey")
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    assert pt.mint_project_token(home, "bigmodel") == "proj-token"


def test_mint_returns_none_without_oauth_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that mint returns none without oauth token."""
    home = tmp_path / "zhome"
    (home / "v2").mkdir(parents=True)
    http = FakeHttp()
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    with caplog.at_level(logging.INFO, logger="baton.zcode.project_token"):
        assert pt.mint_project_token(home, "bigmodel") is None
    assert http.requests == []
    assert any(
        "the encrypted credential store has no OAuth login" in message
        for message in caplog.messages
    )


def test_mint_returns_none_for_unknown_family(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that mint returns none for unknown family."""
    home = make_home(tmp_path)
    http = FakeHttp()
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    with caplog.at_level(logging.INFO, logger="baton.zcode.project_token"):
        assert pt.mint_project_token(home, "unknown") is None
    assert http.requests == []
    assert any("the family has no site" in message for message in caplog.messages)


# ---- oauth_token_fresh ----


def _jwt_with_exp(exp: int) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode("utf-8")).decode("utf-8")
    return f"header.{payload}.sig"


def test_oauth_token_fresh_future_exp(tmp_path: Path) -> None:
    """Test that oauth token fresh future exp."""
    home = make_home(tmp_path, token=_jwt_with_exp(int(time.time()) + 3600))
    assert pt.oauth_token_fresh(home, "bigmodel") is True


def test_oauth_token_fresh_expired(tmp_path: Path) -> None:
    """Test that oauth token fresh expired."""
    home = make_home(tmp_path, token=_jwt_with_exp(int(time.time()) - 1000))
    assert pt.oauth_token_fresh(home, "bigmodel") is False


def test_oauth_token_fresh_undecodable_is_conservative(tmp_path: Path) -> None:
    """Test that oauth token fresh undecodable is conservative."""
    home = make_home(tmp_path, token="jwt……")
    assert pt.oauth_token_fresh(home, "bigmodel") is True
    home2 = make_home(tmp_path / "other", token="not-a-jwt")
    assert pt.oauth_token_fresh(home2, "bigmodel") is True


def test_oauth_token_fresh_missing_token(tmp_path: Path) -> None:
    """Test that oauth token fresh missing token."""
    home = tmp_path / "zhome"
    (home / "v2").mkdir(parents=True)
    assert pt.oauth_token_fresh(home, "bigmodel") is False


# ---- active_oauth_family ----


def test_active_oauth_family_reads_store(tmp_path: Path) -> None:
    """Test that active oauth family reads store."""
    home = make_home(tmp_path)
    assert pt.active_oauth_family(home) == "bigmodel"
    empty = tmp_path / "empty"
    (empty / "v2").mkdir(parents=True)
    assert pt.active_oauth_family(empty) is None
