"""Test zcode account module."""

import base64
import hashlib
import json
import logging
import os
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from baton.providers.zcode import os_keychain
from baton.providers.zcode.account import (
    _individual_plan_context,
    coding_plan_request_auth,
    decrypt_credential,
    probe_credential_availability,
    read_credential_store,
)
from baton.providers.zcode.credential_key import (
    CredentialKey,
    CredentialKeyError,
    clear_credential_key_cache,
    key_fingerprint,
    keychain_account,
)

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
    """Test that probe available via config json key."""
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
    """Test that probe available via credential store key."""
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

    auth = coding_plan_request_auth("account:bigmodel-individual-coding-plan", table_path, home)
    assert auth == {"apiKey": "sk-store"}


def test_probe_available_via_oauth_login(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that probe available via oauth login."""
    from baton.providers.zcode import project_token

    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    (home / "v2" / "credentials.json").write_text(
        json.dumps({"oauth:active_provider": "bigmodel", "oauth:bigmodel:access_token": "jwt……"}),
        encoding="utf-8",
    )

    monkeypatch.setattr(project_token, "mint_project_token", lambda home, family: None)
    ok, detail = probe_credential_availability(table_path, home)
    assert ok is True
    assert "the OAuth login (bigmodel) can mint a project token" in detail
    assert "sk-" not in detail


def test_probe_unavailable_when_oauth_token_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that probe unavailable when oauth token stale."""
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
    """Test that request auth falls back to project token."""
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
    """Test that request auth returns none when mint fails."""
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
    """Test that request auth non account prefix logs warning."""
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
    """Test that individual plan context rejection logs sub reason."""
    table_path = write_table(tmp_path)
    home = make_home(tmp_path)

    with caplog.at_level(logging.INFO, logger="baton.zcode.account"):
        context = _individual_plan_context("account:foo-individual-coding-plan", table_path, home)
    assert context is None
    assert any(
        "is not in the entitled list" in r.getMessage()
        and "account:foo-individual-coding-plan" in r.getMessage()
        for r in caplog.records
    )


def test_probe_available_via_third_party_provider(tmp_path: Path) -> None:
    """Test that probe available via third party provider."""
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
    """Test that probe unavailable when nothing configured."""
    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    ok, detail = probe_credential_availability(table_path, home)
    assert ok is False
    assert "no usable model credentials" in detail


def test_probe_unavailable_when_table_absent_and_nothing_else(tmp_path: Path) -> None:
    """Test that probe unavailable when table absent and nothing else."""
    home = make_home(tmp_path)
    ok, detail = probe_credential_availability(None, home)
    assert ok is False


class FakeRpc:
    """Fake Rpc."""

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
    """Test that push account config sends snapshot."""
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

    assert "PLAN-API-KEY" not in json.dumps(payload)


@pytest.mark.asyncio
async def test_push_account_config_rejected_is_quietly_skipped(tmp_path: Path) -> None:
    """Test that push account config rejected is quietly skipped."""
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
    """Test that push account config no payload skips."""
    from baton.providers.zcode import account as zcode_account
    from baton.providers.zcode.account import push_account_config

    monkeypatch.setattr(zcode_account, "read_builtin_table", lambda injected: None)
    home = make_home(tmp_path)
    rpc = FakeRpc([])
    assert await push_account_config(rpc, None, home) is False
    assert rpc.calls == []


# ---- enc:v2 credential store (zcode 4.x) ----

V2_TEST_KEY = bytes(range(32))
V2_TEST_KEY_B64 = base64.urlsafe_b64encode(V2_TEST_KEY).decode("ascii").rstrip("=")


def encrypt_v2(plaintext: str, key: bytes = V2_TEST_KEY, source: str = "os") -> str:
    """Build one enc:v2 value the way the zcode 4.x CLI writes it."""
    iv = os.urandom(12)
    sealed = AESGCM(key).encrypt(iv, plaintext.encode("utf-8"), None)
    segments = [
        base64.urlsafe_b64encode(part).decode("ascii").rstrip("=")
        for part in (iv, sealed[-16:], sealed[:-16])
    ]
    return f"enc:v2:{source}:{key_fingerprint(key)}:{'.'.join(segments)}"


def write_v2_store(home: Path, values: dict[str, str]) -> None:
    (home / "v2" / "credentials.json").write_text(json.dumps(values), encoding="utf-8")


def fake_keychain(monkeypatch: pytest.MonkeyPatch, encoded: str = V2_TEST_KEY_B64) -> None:
    monkeypatch.setattr(os_keychain, "read_generic_password", lambda service, account: encoded)
    clear_credential_key_cache()


def test_probe_available_via_oauth_login_enc_v2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that probe passes with an enc:v2 OAuth login."""
    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    write_v2_store(
        home,
        {
            "oauth:active_provider": encrypt_v2("bigmodel"),
            "oauth:bigmodel:access_token": encrypt_v2("jwt-token"),
        },
    )
    fake_keychain(monkeypatch)
    ok, detail = probe_credential_availability(table_path, home)
    assert ok is True
    assert "the OAuth login (bigmodel) can mint a project token" in detail


def test_probe_reports_keychain_denial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that a keychain denial becomes an actionable probe failure."""
    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    write_v2_store(home, {"oauth:active_provider": encrypt_v2("bigmodel")})

    def denied(service: str, account: str) -> str:
        raise os_keychain.KeychainAccessDenied("macOS refused keychain access")

    monkeypatch.setattr(os_keychain, "read_generic_password", denied)
    clear_credential_key_cache()
    ok, detail = probe_credential_availability(table_path, home)
    assert ok is False
    assert "refused keychain access" in detail


def test_probe_unavailable_when_key_id_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that values encrypted with another key do not count as evidence."""
    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    write_v2_store(home, {"oauth:active_provider": encrypt_v2("bigmodel")})
    other_key = bytes(reversed(range(32)))
    fake_keychain(monkeypatch, encoded=base64.urlsafe_b64encode(other_key).decode("ascii"))
    ok, detail = probe_credential_availability(table_path, home)
    assert ok is False
    assert "no usable model credentials" in detail


def test_probe_available_via_selection_and_store_key_enc_v2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that probe passes with the 4.x plan selection and an enc:v2 plan key."""
    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    (home / "v2" / "setting.json").write_text(
        json.dumps(
            {"providerFamilyConnectionSelections": {"bigmodel": {"kind": "individual-coding-plan"}}}
        ),
        encoding="utf-8",
    )
    store_key = (
        "account-provider:coding-plan:account:bigmodel-individual-coding-plan:account:u123:api-key"
    )
    write_v2_store(home, {store_key: encrypt_v2("sk-store-v2")})
    fake_keychain(monkeypatch)
    ok, detail = probe_credential_availability(table_path, home)
    assert ok is True
    assert "account:bigmodel-individual-coding-plan" in detail

    auth = coding_plan_request_auth("account:bigmodel-individual-coding-plan", table_path, home)
    assert auth == {"apiKey": "sk-store-v2"}


def test_entitled_via_provider_family_connection_selections(tmp_path: Path) -> None:
    """Test that the 4.x selection record marks the builtin provider entitled."""
    from baton.providers.zcode.account import entitled_builtin_providers

    home = make_home(tmp_path)
    (home / "v2" / "setting.json").write_text(
        json.dumps(
            {"providerFamilyConnectionSelections": {"bigmodel": {"kind": "individual-coding-plan"}}}
        ),
        encoding="utf-8",
    )
    entitled = entitled_builtin_providers(home, BUILTIN_TABLE)
    assert "builtin:bigmodel-coding-plan" in entitled


def test_read_credential_store_raises_when_key_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that read_credential_store raises when the 4.x key is unavailable."""
    home = make_home(tmp_path)
    write_v2_store(home, {"oauth:active_provider": encrypt_v2("bigmodel")})

    def denied(service: str, account: str) -> str:
        raise os_keychain.KeychainAccessDenied("macOS refused keychain access")

    monkeypatch.setattr(os_keychain, "read_generic_password", denied)
    clear_credential_key_cache()
    with pytest.raises(CredentialKeyError, match="refused keychain access"):
        read_credential_store(home)


def test_request_auth_with_enc_v2_oauth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that runtime credentials work with an enc:v2 OAuth login."""
    from baton.providers.zcode import project_token

    table_path = write_table(tmp_path)
    home = make_home(tmp_path)
    write_v2_store(
        home,
        {
            "oauth:active_provider": encrypt_v2("bigmodel"),
            "oauth:bigmodel:access_token": encrypt_v2("jwt-token"),
        },
    )
    fake_keychain(monkeypatch)
    monkeypatch.setattr(project_token, "mint_project_token", lambda home, family: "proj-token")
    auth = coding_plan_request_auth("account:bigmodel-individual-coding-plan", table_path, home)
    assert auth == {"apiKey": "proj-token"}


def test_decrypt_credential_unknown_enc_prefix_returns_empty() -> None:
    """Test that an unknown enc prefix is not mistaken for plaintext."""
    assert decrypt_credential("enc:v9:whatever", "secret") == ""


def test_decrypt_credential_plaintext_passthrough() -> None:
    """Test that plaintext values still pass through unchanged."""
    assert decrypt_credential("bigmodel", "secret") == "bigmodel"


def test_decrypt_v2_wrong_source_returns_empty() -> None:
    """Test that an enc:v2 value from another source does not decrypt."""
    value = encrypt_v2("bigmodel", source="env")
    key = CredentialKey(key=V2_TEST_KEY, source="os")
    assert decrypt_credential(value, "secret", key) == ""


def test_keychain_account_uses_credentials_file(tmp_path: Path) -> None:
    """Test that the keychain account hashes the store path."""
    credentials_file = tmp_path / "zhome" / "v2" / "credentials.json"
    expected = hashlib.sha256(os.path.abspath(str(credentials_file)).encode("utf-8")).hexdigest()
    assert keychain_account(credentials_file) == expected
