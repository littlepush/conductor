"""zcode 项目令牌换取链路测试（project_token）。

HTTP 全部 mock 在 urllib.request.urlopen 上（不发起真实网络请求）。钉住的
行为：换取成功路径、进程内缓存命中不重复请求、过期后重新换取、
getCustomerInfo 失败返回 None、access_tokens 404 后重建机构 / 项目定位、
OAuth token 新鲜度判定的保守语义。
"""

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
    """每个用例清空令牌缓存与定位缓存，避免用例间串结果。"""
    pt.clear_token_cache()


@pytest.fixture(autouse=True)
def _fake_origin(monkeypatch: pytest.MonkeyPatch) -> str:
    """固定 origin 为测试地址，隔离本机可能配置的 BIGMODEL_API_BASE_URL。"""
    origin = "https://api.test"
    monkeypatch.setenv("BIGMODEL_API_BASE_URL", origin)
    return origin


def make_home(tmp_path: Path, token: str = "jwt……") -> Path:
    """数据目录夹具：只放 OAuth 登录态（无 config.json / 凭据库计划 key）。"""
    home = tmp_path / "zhome"
    (home / "v2").mkdir(parents=True)
    (home / "v2" / "credentials.json").write_text(
        json.dumps({"oauth:active_provider": "bigmodel", "oauth:bigmodel:access_token": token}),
        encoding="utf-8",
    )
    return home


class _Response:
    """urlopen 的最小假应答：只实现 read 与上下文管理。"""

    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class FakeHttp:
    """按 URL 路径路由的假 HTTP 层，记录每次请求。"""

    def __init__(
        self,
        organization_id: str = "org-1",
        project_id: str = "proj-1",
        token: str = "proj-token",
        fail_customer_info: bool = False,
        not_found_once: bool = False,
        key_id_field: str = "apiKeyId",
    ) -> None:
        self.organization_id = organization_id
        self.project_id = project_id
        self.token = token
        self.fail_customer_info = fail_customer_info
        # 实测列表条目用 apiKey 作标识（没有 apiKeyId）；两种形态都要能换
        self.key_id_field = key_id_field
        # True 时 access_tokens 第一次应答 404（定位过期场景）
        self.not_found_once = not_found_once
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
                                "organizationId": self.organization_id,
                                "organizationName": "默认机构",
                                "projects": [
                                    {
                                        "projectId": self.project_id,
                                        "projectName": "默认项目",
                                        "projectType": "CODING_PLAN",
                                    }
                                ],
                            }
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
            return _Response(
                {
                    "data": {
                        "accessToken": self.token,
                        "expiresIn": 18000,
                        "expiresAt": int(time.time()) + 18000,
                    }
                }
            )
        raise AssertionError(f"未预期的请求：{method} {url}")

    @property
    def access_token_calls(self) -> int:
        return self._access_token_calls


# ---- mint_project_token ----


def test_mint_happy_path_and_cache_hit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """换取成功；第二次调用命中缓存，不再发任何 HTTP 请求。"""
    home = make_home(tmp_path)
    http = FakeHttp()
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    assert pt.mint_project_token(home, "bigmodel") == "proj-token"
    assert pt.mint_project_token(home, "bigmodel") == "proj-token"
    assert http.customer_info_calls == 1
    assert http.access_token_calls == 1


def test_mint_refreshes_after_expiry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """缓存过期后重新换取（第二次走完整 HTTP 链）。"""
    home = make_home(tmp_path)
    http = FakeHttp()
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    assert pt.mint_project_token(home, "bigmodel") == "proj-token"
    # 把缓存令牌的过期时刻拨到过去，触发重新换取
    for entry in pt._token_cache.values():
        entry.expires_at_ms = 0
    assert pt.mint_project_token(home, "bigmodel") == "proj-token"
    assert http.access_token_calls == 2


def test_mint_returns_none_when_customer_info_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """getCustomerInfo 失败 → 换取返回 None，不抛异常；失败点写 INFO 日志。"""
    home = make_home(tmp_path)
    http = FakeHttp(fail_customer_info=True)
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    with caplog.at_level(logging.INFO, logger="baton.zcode.project_token"):
        assert pt.mint_project_token(home, "bigmodel") is None
    assert any("机构 / 项目定位失败" in message for message in caplog.messages)


def test_mint_rebuilds_location_after_404(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """access_tokens 404 → 丢弃机构 / 项目定位重建，重走后换取成功。"""
    home = make_home(tmp_path)
    http = FakeHttp(not_found_once=True)
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    assert pt.mint_project_token(home, "bigmodel") == "proj-token"
    # 定位重建：getCustomerInfo 被调了两次，第二次定位进缓存后不再调
    assert http.customer_info_calls == 2
    assert http.access_token_calls == 2
    assert pt.mint_project_token(home, "bigmodel") == "proj-token"
    assert http.customer_info_calls == 2


def test_mint_accepts_api_key_field_shape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """列表条目只有 apiKey 字段（实测形态）也能换出令牌。"""
    home = make_home(tmp_path)
    http = FakeHttp(key_id_field="apiKey")
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    assert pt.mint_project_token(home, "bigmodel") == "proj-token"


def test_mint_returns_none_without_oauth_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """凭据库里没有 OAuth token → 直接返回 None，不发 HTTP；失败点写 INFO 日志。"""
    home = tmp_path / "zhome"
    (home / "v2").mkdir(parents=True)
    http = FakeHttp()
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    with caplog.at_level(logging.INFO, logger="baton.zcode.project_token"):
        assert pt.mint_project_token(home, "bigmodel") is None
    assert http.requests == []
    assert any("加密凭据库无 OAuth 登录态" in message for message in caplog.messages)


def test_mint_returns_none_for_unknown_family(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """未知 family 没有可换取的账号服务 → None，不发 HTTP；失败点写 INFO 日志。"""
    home = make_home(tmp_path)
    http = FakeHttp()
    monkeypatch.setattr(pt.urllib.request, "urlopen", http)

    with caplog.at_level(logging.INFO, logger="baton.zcode.project_token"):
        assert pt.mint_project_token(home, "unknown") is None
    assert http.requests == []
    assert any("family 无对应站点" in message for message in caplog.messages)


# ---- oauth_token_fresh ----


def _jwt_with_exp(exp: int) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode("utf-8")).decode("utf-8")
    return f"header.{payload}.sig"


def test_oauth_token_fresh_future_exp(tmp_path: Path) -> None:
    """exp 在未来 → 新鲜。"""
    home = make_home(tmp_path, token=_jwt_with_exp(int(time.time()) + 3600))
    assert pt.oauth_token_fresh(home, "bigmodel") is True


def test_oauth_token_fresh_expired(tmp_path: Path) -> None:
    """exp 已过 → 不新鲜。"""
    home = make_home(tmp_path, token=_jwt_with_exp(int(time.time()) - 1000))
    assert pt.oauth_token_fresh(home, "bigmodel") is False


def test_oauth_token_fresh_undecodable_is_conservative(tmp_path: Path) -> None:
    """解不开 / 没有 exp → 保守返回 True（有 token 就值得尝试换取）。"""
    home = make_home(tmp_path, token="jwt……")
    assert pt.oauth_token_fresh(home, "bigmodel") is True
    home2 = make_home(tmp_path / "other", token="not-a-jwt")
    assert pt.oauth_token_fresh(home2, "bigmodel") is True


def test_oauth_token_fresh_missing_token(tmp_path: Path) -> None:
    """凭据库里没有 token → False。"""
    home = tmp_path / "zhome"
    (home / "v2").mkdir(parents=True)
    assert pt.oauth_token_fresh(home, "bigmodel") is False


# ---- active_oauth_family ----


def test_active_oauth_family_reads_store(tmp_path: Path) -> None:
    """oauth:active_provider 非空即返回；缺失返回 None。"""
    home = make_home(tmp_path)
    assert pt.active_oauth_family(home) == "bigmodel"
    empty = tmp_path / "empty"
    (empty / "v2").mkdir(parents=True)
    assert pt.active_oauth_family(empty) is None
