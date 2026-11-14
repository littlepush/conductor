"""zcode 项目令牌换取链路：OAuth 登录态换出可供给后端的计划 API key。

桌面宿主的能力：用户在 GUI 里 OAuth 登录后，宿主每次模型请求前都能供给计划
API key——磁盘上并不现成存着，而是现场换取的。逆向 zcode.cjs 得到的换取协议
（本机逐步实测通过）：

1. 从加密凭据库解密 oauth:{family}:access_token（解密复用 account.py 的实现）；
2. GET {origin}/api/biz/customer/getCustomerInfo（Authorization: Bearer <oauth token>）
   → 机构与项目树；机构优先选名字含「默认机构」的，否则第一个；项目优先选
   名字含「默认项目」的，否则第一个；
3. GET {origin}/api/biz/v1/organization/{org}/projects/{proj}/api_keys 找
   name=="zcode-api-key" 的 key，找不到就 POST 同路径创建
   {name:"zcode-api-key",usageScene:1}（1 = CODING_PLAN）；
4. POST .../api_keys/{apiKeyId}/access_tokens，body
   {clientType:"zcode",clientVersion:"0.0.0-dev"}
   → {data:{accessToken,expiresIn,expiresAt}}；这一步 404 说明机构 / 项目定位
   已过期，丢弃定位缓存从第 2 步重走一遍；
5. origin：family=bigmodel → 环境变量 BIGMODEL_API_BASE_URL 或
   https://bigmodel.cn；family=zai → https://api.z.ai。

令牌缓存语义（照桌面端 bundle 的 ProjectAccessTokenCache）：进程内缓存，缓存键
(origin, family)；expiresAt 取 min(expiresAt*1000, now+expiresIn*1000)，提前
刷新点 = expiresAt - 120 秒 - 再随机 0~60 秒（错开多台机器同一时刻刷新）。

瞬时失败重试（Issue #112）：换取链走的是 HTTPS 网络请求，账号服务偶发抖动
（连接失败 / 超时 / 5xx / 429）曾把整条换取链打断，会话建立失败后模板整体
作废。这类失败秒级退避后重试一次即可恢复，所以换取请求按失败类别标记：
只有网络类瞬时失败（_TRANSIENT）才整体重走一次，应答形态问题与本地条件缺失
（重试也不会变）如实失败；重试还有总时长预算——会话建立回调的等待方有超时，
拖久了重试也没有意义。

敏感红线：access token / API key / 项目令牌只活在进程内存与 HTTPS 请求头里，
不写日志、不进异常信息；机构 / 项目定位缓存同样只在进程内，不写任何文件。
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

# 单个 HTTP 请求的超时上限
_TIMEOUT_SECONDS = 20.0
# 令牌提前刷新的提前量：固定 120 秒 + 随机 0~60 秒
_REFRESH_LEAD_MS = 120_000
_REFRESH_JITTER_MS = 60_000

# 项目 key 的固定名字（bundle 里写死；usageScene=1 表示 CODING_PLAN）
_KEY_NAME = "zcode-api-key"
_USAGE_SCENE_CODING_PLAN = 1

_ORIGIN_BIGMODEL_DEFAULT = "https://bigmodel.cn"
_ORIGIN_ZAI = "https://api.z.ai"

# 瞬时失败重试：只重试一次，退避固定 1.5 秒；自第一次尝试起计时，已耗时间
# 超过预算就不再重试（等待这个同步回调的后端有自己的超时，拖久了重试无效）
_TRANSIENT_RETRY_BACKOFF_SECONDS = 1.5
_TRANSIENT_RETRY_BUDGET_SECONDS = 30.0


class _NotFound:
    """access_tokens 应答 404 的哨兵：机构 / 项目定位过期，需要重建。"""


_NOT_FOUND = _NotFound()


class _Transient:
    """网络类瞬时失败的哨兵：连接失败 / 超时 / 5xx / 429，退避后重试一次值得。"""


_TRANSIENT = _Transient()


@dataclass
class _TokenEntry:
    """缓存的项目令牌与过期时刻（毫秒时间戳）。"""

    token: str
    expires_at_ms: float


# 令牌缓存与机构 / 项目定位缓存：进程内，键 (origin, family)。
_token_cache: dict[tuple[str, str], _TokenEntry] = {}
_location_cache: dict[tuple[str, str], tuple[str, str]] = {}
_cache_lock = threading.Lock()


def clear_token_cache() -> None:
    """清空令牌缓存与定位缓存（测试用）。"""
    with _cache_lock:
        _token_cache.clear()
        _location_cache.clear()


def origin_for_family(family: str) -> str | None:
    """family → 账号服务 origin；未知 family 没有可换取的服务，返回 None。"""
    if family == "bigmodel":
        configured = os.environ.get("BIGMODEL_API_BASE_URL", "").strip()
        return configured or _ORIGIN_BIGMODEL_DEFAULT
    if family == "zai":
        return _ORIGIN_ZAI
    return None


def active_oauth_family(home: Path) -> str | None:
    """凭据库 oauth:active_provider 记录的登录 family（如 "bigmodel"）；无登录返回 None。"""
    active = read_credential_store(home).get("oauth:active_provider", "").strip()
    return active or None


def oauth_token_fresh(home: Path, family: str) -> bool:
    """OAuth access token 是否没过期的保守判定。

    JWT 形态按 . 分段取 payload 解 base64url JSON，exp > now+60 秒才算新鲜；
    解不开或没有 exp 时保守返回 True——有 token 就值得尝试换取，换不动由换取
    链如实失败。凭据库里没有 token 返回 False。
    """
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
    """OAuth 登录态 → 项目令牌；任何一步失败返回 None，不抛异常。

    网络类瞬时失败（_TRANSIENT）退避后整体重走一次，只此一次；自第一次尝试
    起计时，已耗时间超过预算就如实失败。缓存命中且未到提前刷新点直接返回
    缓存令牌；换取成功后写缓存。
    """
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
    """单轮换取：成功返回令牌；重试也不会变的失败返回 None；瞬时网络失败返回 _TRANSIENT。

    机构 / 项目定位在 access_tokens 一步 404 时丢弃重建、整条链重走一次
    （这一层仍是原有语义，与瞬时重试相互独立）。
    """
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
            # 定位过期：丢弃缓存，重建定位重走一遍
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


# ---- HTTP 基础 ----


def _is_transient_status(code: int) -> bool:
    """HTTP 状态码是否属于瞬时失败：429（限流）与 5xx（服务端故障）。"""
    return code == 429 or 500 <= code <= 599


def _http_json(
    method: str, url: str, oauth_token: str, body: dict | None = None
) -> dict | None | _Transient:
    """发一个带 Bearer 头的 JSON 请求并解析应答。

    网络类瞬时失败（连接失败 / 超时 / 5xx / 429）返回 _TRANSIENT 哨兵；
    其余失败（4xx、应答不是 JSON、应答不是对象）返回 None。
    """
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
        # HTTPError 是 URLError 的子类，必须先于 URLError 捕获才能按状态码分类
        return _TRANSIENT if _is_transient_status(exc.code) else None
    except (OSError, TimeoutError, urllib.error.URLError):
        return _TRANSIENT
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


# ---- 换取链各步 ----


def _locate_organization_project(
    origin: str, oauth_token: str
) -> tuple[str, str] | None | _Transient:
    """getCustomerInfo → (organizationId, projectId)；机构 / 项目各优先选名字
    含「默认机构」「默认项目」的，否则取第一个。"""
    parsed = _http_json("GET", f"{origin}/api/biz/customer/getCustomerInfo", oauth_token)
    if parsed is None or isinstance(parsed, _Transient):
        return parsed
    data = parsed.get("data")
    organizations = data.get("organizations") if isinstance(data, dict) else None
    if not isinstance(organizations, list) or not organizations:
        return None
    org = _prefer_named(organizations, "organizationName", "默认机构")
    if org is None:
        return None
    org_id = org.get("organizationId")
    if not isinstance(org_id, str) or not org_id:
        return None
    projects = org.get("projects")
    if not isinstance(projects, list) or not projects:
        return None
    project = _prefer_named(projects, "projectName", "默认项目")
    if project is None:
        return None
    project_id = project.get("projectId")
    if not isinstance(project_id, str) or not project_id:
        return None
    return org_id, project_id


def _prefer_named(items: list, name_key: str, keyword: str) -> dict | None:
    """优先取名字含关键词的条目，否则第一个字典条目。"""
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
    """找（或创建）name=="zcode-api-key" 的项目 key，返回它的 id。"""
    base = f"{origin}/api/biz/v1/organization/{org_id}/projects/{project_id}/api_keys"
    parsed = _http_json("GET", base, oauth_token)
    # 只有瞬时失败才短路（整体重走由外层负责）；GET 其余失败维持原语义，
    # 继续走 POST 创建（原来 GET 拿不到列表时就是直接尝试创建）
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
    """POST access_tokens → (项目令牌, expires_at_ms)。

    404 返回 _NOT_FOUND（定位过期，调用方重建定位重走）；网络类瞬时失败返回
    _TRANSIENT（调用方整体重走一次）；其余失败返回 None。启用字段实测叫
    enabled（个别形态叫 enable）：缺省按可用处理，显式 false 视为不可用。
    """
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
        # HTTPError 是 URLError 的子类，必须先于 URLError 捕获才能按状态码分类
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
    # 实测应答字段是 enabled；两个名字都认，缺省按可用处理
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
        # 应答里没有过期信息：形态不认识，如实失败而不是拿个不确定的令牌
        return None
    return token, min(candidates)
