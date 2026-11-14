"""zcode 账号凭据可用性探测测试（probe_credential_availability）。

钉住的行为：账号计划凭据（config.json / 加密凭据库 / 桌面可用性判定 /
OAuth 登录态换取项目令牌）命中即可用；第三方 provider 配置（后端自行加载）
即可用；什么都没有时报不可用，让启动自检以退出码 2 失败，而不是跑到 turn
中段才报错。probe 的 OAuth 分支是离线判定（不发网络请求），换取本身由
project_token 模块测试覆盖。
"""

import json
import logging
from pathlib import Path

import pytest

from baton.providers.zcode.account import (
    _individual_plan_context,
    coding_plan_request_auth,
    probe_credential_availability,
)

# 内置表最小夹具：一个 zhipu 账号计划 provider（individual coding plan）
BUILTIN_TABLE = {
    "revision": 31,
    "config": {
        "providerConfigRules": {
            "providerRules": [
                {
                    "providerId": "account:bigmodel-individual-coding-plan",
                    "providerName": "BigModel Individual Coding Plan",
                    "config": {
                        "access": {
                            "type": "zhipu-account",
                            "mode": "individual-coding-plan",
                            "accountType": "bigmodel",
                        },
                        "builtinModelIds": ["GLM-5.3"],
                    },
                }
            ]
        }
    },
}


def make_home(tmp_path: Path) -> Path:
    home = tmp_path / "zhome"
    (home / "v2").mkdir(parents=True)
    return home


def write_table(tmp_path: Path) -> str:
    table_file = tmp_path / "zcode-builtin.json"
    table_file.write_text(json.dumps(BUILTIN_TABLE), encoding="utf-8")
    return str(table_file)


def test_probe_available_via_config_json_key(tmp_path: Path) -> None:
    """config.json 里 builtin 计划 enabled+apiKey → 可用。"""
    tmp = tmp_path
    table_path = write_table(tmp)
    home = make_home(tmp)
    (home / "v2" / "config.json").write_text(
        json.dumps(
            {
                "provider": {
                    "builtin:bigmodel-coding-plan": {
                        "enabled": True,
                        "options": {"apiKey": "sk-config"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    ok, detail = probe_credential_availability(table_path, home)
    assert ok is True
    assert "account:bigmodel-individual-coding-plan" in detail


def test_probe_available_via_credential_store_key(tmp_path: Path) -> None:
    """加密凭据库的 individual 计划 key（明文条目形态）→ 可用。"""
    tmp = tmp_path
    table_path = write_table(tmp)
    home = make_home(tmp)
    store_key = (
        "account-provider:coding-plan:account:bigmodel-individual-coding-plan:account:u123:api-key"
    )
    (home / "v2" / "credentials.json").write_text(
        json.dumps({store_key: "sk-store"}), encoding="utf-8"
    )
    ok, detail = probe_credential_availability(table_path, home)
    assert ok is True
    # 凭据应答真的能取出 key（运行时反向请求的供给来源）
    auth = coding_plan_request_auth("account:bigmodel-individual-coding-plan", table_path, home)
    assert auth == {"apiKey": "sk-store"}


def test_probe_available_via_oauth_login(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """只有 OAuth 登录态、token 新鲜 → 可用（登录态可换取项目令牌）。"""
    from baton.providers.zcode import project_token

    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    (home / "v2" / "credentials.json").write_text(
        json.dumps({"oauth:active_provider": "bigmodel", "oauth:bigmodel:access_token": "jwt……"}),
        encoding="utf-8",
    )
    # 离线判定：换取本身不发起（probe 保持离线可用），换取链路由 project_token 测试覆盖
    monkeypatch.setattr(project_token, "mint_project_token", lambda home, family: None)
    ok, detail = probe_credential_availability(table_path, home)
    assert ok is True
    assert "the OAuth login (bigmodel) can mint a project token" in detail
    assert "sk-" not in detail  # 红线：详情不含密钥值


def test_probe_unavailable_when_oauth_token_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OAuth token 已过期 → 登录态不可用（换取了也过不了后端校验）。"""
    import base64
    import json as json_mod
    import time

    from baton.providers.zcode import project_token

    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    payload = base64.urlsafe_b64encode(
        json_mod.dumps({"exp": int(time.time()) - 1000}).encode("utf-8")
    ).decode("utf-8")
    stale_token = f"header.{payload}.sig"
    (home / "v2" / "credentials.json").write_text(
        json.dumps(
            {"oauth:active_provider": "bigmodel", "oauth:bigmodel:access_token": stale_token}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(project_token, "mint_project_token", lambda home, family: None)
    ok, detail = probe_credential_availability(table_path, home)
    assert ok is False
    assert "no usable model credentials" in detail


def test_request_auth_falls_back_to_project_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """磁盘 key 都没有时，凭据应答改用 OAuth 登录态换取项目令牌。"""
    from baton.providers.zcode import project_token

    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    (home / "v2" / "credentials.json").write_text(
        json.dumps({"oauth:active_provider": "bigmodel", "oauth:bigmodel:access_token": "jwt……"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(project_token, "mint_project_token", lambda home, family: "proj-token")
    auth = coding_plan_request_auth("account:bigmodel-individual-coding-plan", table_path, home)
    assert auth == {"apiKey": "proj-token"}


def test_request_auth_returns_none_when_mint_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """换取也失败 → 凭据应答如实返回 None（后端走失败路径），拒绝写 WARNING 日志。"""
    from baton.providers.zcode import project_token

    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    (home / "v2" / "credentials.json").write_text(
        json.dumps({"oauth:active_provider": "bigmodel", "oauth:bigmodel:access_token": "jwt……"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(project_token, "mint_project_token", lambda home, family: None)
    with caplog.at_level(logging.INFO, logger="baton.zcode.account"):
        auth = coding_plan_request_auth("account:bigmodel-individual-coding-plan", table_path, home)
    assert auth is None
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert any(
        "runtime credentials cannot be supplied" in r.getMessage()
        and "account:bigmodel-individual-coding-plan" in r.getMessage()
        for r in warnings
    )


def test_request_auth_non_account_prefix_logs_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """provider_id 非 account 前缀：拒绝并写 WARNING（带原 provider_id）。"""
    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    with caplog.at_level(logging.INFO, logger="baton.zcode.account"):
        auth = coding_plan_request_auth("thirdparty:some-provider", table_path, home)
    assert auth is None
    assert any(
        "has no account: prefix" in r.getMessage() and "thirdparty:some-provider" in r.getMessage()
        for r in caplog.records
    )


def test_individual_plan_context_rejection_logs_sub_reason(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """individual plan 判定不通过时写 INFO 日志，能看出卡在哪一个子判定。"""
    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    # 内置表里没有这个 provider：规则未命中，走 id 后缀形态兜底，推导出 legacy id
    # 后卡在 entitled 列表（不在本机可供给清单里）
    with caplog.at_level(logging.INFO, logger="baton.zcode.account"):
        context = _individual_plan_context("account:foo-individual-coding-plan", table_path, home)
    assert context is None
    assert any(
        "is not in the entitled list" in r.getMessage()
        and "account:foo-individual-coding-plan" in r.getMessage()
        for r in caplog.records
    )


def test_probe_available_via_third_party_provider(tmp_path: Path) -> None:
    """个人配置里的第三方 provider（带 api 配置，后端自行加载）→ 可用。"""
    tmp = tmp_path
    table_path = write_table(tmp)
    home = make_home(tmp)
    (home / "v2" / "provider_config.json").write_text(
        json.dumps(
            {
                "config": {
                    "providerConfigRules": {
                        "providerRules": [
                            {
                                "providerId": "custom:mine",
                                "providerName": "Mine",
                                "config": {
                                    "api": {"type": "openai", "baseUrl": "https://x.example"}
                                },
                            }
                        ]
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    ok, detail = probe_credential_availability(table_path, home)
    assert ok is True
    assert "custom:mine" in detail


def test_probe_unavailable_when_nothing_configured(tmp_path: Path) -> None:
    """空数据目录 → 不可用，详情说明判据。"""
    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    ok, detail = probe_credential_availability(table_path, home)
    assert ok is False
    assert "no usable model credentials" in detail


def test_probe_unavailable_when_table_absent_and_nothing_else(tmp_path: Path) -> None:
    """内置表缺失（老 CLI）+ 无第三方配置 → 不可用。"""
    home = make_home(tmp_path)
    ok, detail = probe_credential_availability(None, home)
    assert ok is False


# ---- 账号快照推送（push_account_config，run 链路与 metadata 主通道共用）----


class FakeRpc:
    """记录请求的假 RpcConnection：应答脚本由 calls 逐项给出。"""

    def __init__(self, outcomes: list[object]) -> None:
        self.calls: list[tuple[str, dict]] = []
        self._outcomes = outcomes

    async def request(self, method: str, params: dict) -> object:
        self.calls.append((method, params))
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.mark.asyncio
async def test_push_account_config_sends_snapshot(tmp_path: Path) -> None:
    """推送成功：方法与快照载荷正确，返回 True。"""
    from baton.providers.zcode.account import push_account_config

    home = make_home(tmp_path)
    table_path = write_table(tmp_path)
    (home / "v2" / "config.json").write_text(
        json.dumps(
            {
                "provider": {
                    "builtin:bigmodel-coding-plan": {
                        "enabled": True,
                        "options": {"apiKey": "PLAN-API-KEY"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    rpc = FakeRpc([{"status": "received"}])
    ok = await push_account_config(rpc, table_path, home)

    assert ok is True
    assert [method for method, _ in rpc.calls] == ["provider/updateAccountConfig"]
    payload = rpc.calls[0][1]
    assert payload["providers"]["account:bigmodel-individual-coding-plan"]["builtinModelIds"] == [
        "GLM-5.3"
    ]
    assert payload["providers"]["account:bigmodel-individual-coding-plan"]["access"] == {
        "type": "zhipu-account",
        "entitled": True,
    }
    # 敏感红线：快照载荷不含任何密钥值
    assert "PLAN-API-KEY" not in json.dumps(payload)


@pytest.mark.asyncio
async def test_push_account_config_rejected_is_quietly_skipped(tmp_path: Path) -> None:
    """推送被拒（老 CLI 回 -32601）：安静返回 False，不抛异常。"""
    from baton.providers.acp.rpc import RpcError
    from baton.providers.zcode.account import push_account_config

    home = make_home(tmp_path)
    table_path = write_table(tmp_path)
    rpc = FakeRpc([RpcError(-32601, "method not found")])
    assert await push_account_config(rpc, table_path, home) is False


@pytest.mark.asyncio
async def test_push_account_config_no_payload_skips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """内置表缺失（无可推内容）：不发请求，返回 False。"""
    from baton.providers.zcode import account as zcode_account
    from baton.providers.zcode.account import push_account_config

    # 打桩隔离：不回退到真机安装包固定位置（机器相关）
    monkeypatch.setattr(zcode_account, "read_builtin_table", lambda injected: None)
    home = make_home(tmp_path)
    rpc = FakeRpc([])
    assert await push_account_config(rpc, None, home) is False
    assert rpc.calls == []
