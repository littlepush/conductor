"""Account module."""

from __future__ import annotations

import base64
import getpass
import json
import logging
import os
import re
import sys
from hashlib import sha256
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.zcode.credential_key import (
    CredentialKey,
    CredentialKeyError,
    key_fingerprint,
    resolve_credential_key,
)
from baton.providers.zcode.disk_models import _read_json

logger = logging.getLogger("baton.zcode.account")


_ENCRYPTED_PREFIX = "enc:v1:"

_ENCRYPTED_V2_PREFIX = "enc:v2:"


_PROVIDER_CONFIG_NAME = "zcode-builtin.json"


def credential_secret(env: dict[str, str] | None = None) -> str:
    """Credential secret."""
    env = env if env is not None else os.environ
    configured = env.get("ZCODE_CREDENTIAL_SECRET", "").strip()
    if configured:
        return configured
    username = getpass.getuser()
    return f"zcode-credential-fallback:{sys.platform}:{Path.home()}:{username}"


def decrypt_credential(value: str, secret: str, v2_key: CredentialKey | None = None) -> str:
    """Decrypt one credential value.

    Plaintext values pass through unchanged. ``enc:v1`` values use the legacy
    secret; ``enc:v2`` values use the resolved 4.x key. Values that cannot be
    decrypted return an empty string.

    Example:
        decrypt_credential("enc:v1:...", secret)
    """
    if value.startswith(_ENCRYPTED_V2_PREFIX):
        return _decrypt_v2_credential(value, v2_key)
    if value.startswith("enc:") and not value.startswith(_ENCRYPTED_PREFIX):
        return ""
    if not value.startswith(_ENCRYPTED_PREFIX):
        return value
    try:
        iv_raw, tag_raw, cipher_raw = value[len(_ENCRYPTED_PREFIX) :].split(".")
        padding = "=" * (-len(iv_raw) % 4)
        iv = base64.urlsafe_b64decode(iv_raw + padding)
        auth_tag = base64.urlsafe_b64decode(tag_raw + "==")
        ciphertext = base64.urlsafe_b64decode(cipher_raw + "==")
        key = sha256(secret.encode("utf-8")).digest()
        plain = AESGCM(key).decrypt(iv, ciphertext + auth_tag, None)
        return plain.decode("utf-8")
    except Exception:
        return ""


def _decrypt_v2_credential(value: str, v2_key: CredentialKey | None) -> str:
    """Decrypt one enc:v2 value with the resolved 4.x key."""
    if v2_key is None:
        return ""
    parts = value.split(":")
    if len(parts) != 5:
        return ""
    _, _, source, key_id, triple = parts
    if source != v2_key.source or key_id != key_fingerprint(v2_key.key):
        return ""
    segments = triple.split(".")
    if len(segments) != 3:
        return ""
    try:
        iv, auth_tag, ciphertext = (
            base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)) for segment in segments
        )
        if len(iv) != 12 or len(auth_tag) != 16:
            return ""
        plain = AESGCM(v2_key.key).decrypt(iv, ciphertext + auth_tag, None)
        return plain.decode("utf-8")
    except Exception:
        return ""


def credentials_path(home: Path, env: dict[str, str] | None = None) -> Path:
    """Return the credentials file path, honoring ZCODE_CREDENTIALS_FILE."""
    env = env if env is not None else os.environ
    override = env.get("ZCODE_CREDENTIALS_FILE", "").strip()
    if override:
        return Path(override)
    return home / "v2" / "credentials.json"


def read_credential_store(home: Path, env: dict[str, str] | None = None) -> dict[str, str]:
    """Read credential store.

    Raises CredentialKeyError when the store holds enc:v2 values but the 4.x
    key cannot be resolved (for example when keychain access was denied).
    """
    secret = credential_secret(env)
    out: dict[str, str] = {}
    try:
        parsed = json.loads(credentials_path(home, env).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if not isinstance(parsed, dict):
        return out
    raw = {
        key: value
        for key, value in parsed.items()
        if isinstance(key, str) and isinstance(value, str)
    }
    v2_key = None
    if any(value.startswith(_ENCRYPTED_V2_PREFIX) for value in raw.values()):
        v2_key = resolve_credential_key(home, env, values=raw)
    for key, value in raw.items():
        out[key] = decrypt_credential(value, secret, v2_key)
    return out


def builtin_revision(file: str, revision: object) -> str:
    """Builtin revision."""
    resolved = sha256(str(Path(file).resolve()).encode("utf-8")).hexdigest()
    rev = revision if isinstance(revision, int) else 0
    return f"zcode-builtin:{rev}:{resolved}"


def read_builtin_table(injected_path: str | None) -> tuple[dict, str] | None:
    """Read builtin table."""
    candidates = [
        injected_path,
        "/Applications/ZCode.app/Contents/Resources/config/provider/" + _PROVIDER_CONFIG_NAME,
        str(
            Path.home()
            / ("Applications/ZCode.app/Contents/Resources/config/provider/" + _PROVIDER_CONFIG_NAME)
        ),
    ]
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        if not path.is_file():
            continue
        try:
            table = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if isinstance(table, dict):
            return table, str(path)
    return None


def zhipu_account_rules(table: dict) -> list[dict]:
    """Zhipu account rules."""
    config_body = table.get("config")
    if not isinstance(config_body, dict):
        return []
    provider_rules = config_body.get("providerConfigRules")
    if not isinstance(provider_rules, dict):
        return []
    rules = provider_rules.get("providerRules")
    if not isinstance(rules, list):
        return []
    return [
        rule
        for rule in rules
        if isinstance(rule, dict)
        and isinstance(rule.get("config"), dict)
        and rule["config"].get("access", {}).get("type") == "zhipu-account"
    ]


def account_provider_id_for(provider_id: str, table: dict | None) -> str:
    """Account provider id for."""
    if table is None or not provider_id.startswith("builtin:"):
        return provider_id
    slug = provider_id[len("builtin:") :]
    dash = slug.find("-")
    if dash <= 0:
        return provider_id
    family = slug[:dash]
    plan = slug[dash + 1 :]
    if plan == "coding-plan":
        plan = "individual-coding-plan"
    for rule in zhipu_account_rules(table):
        access = rule.get("config", {}).get("access", {})
        if access.get("accountType") == family and access.get("mode") == plan:
            return str(rule.get("providerId", provider_id))
    return provider_id


def config_provider_id_for(provider_id: str, table: dict | None) -> str:
    """Config provider id for."""
    if not provider_id.startswith("account:"):
        return provider_id
    if table is not None:
        for rule in zhipu_account_rules(table):
            if rule.get("providerId") == provider_id:
                access = rule.get("config", {}).get("access", {})
                family = access.get("accountType")
                mode = access.get("mode")
                if family and mode:
                    plan = "coding-plan" if mode == "individual-coding-plan" else mode
                    return f"builtin:{family}-{plan}"
    match = re.fullmatch(
        r"account:([a-z0-9]+)-(start-plan|(?:individual-|team-)?coding-plan)", provider_id
    )
    if match:
        family, plan = match.group(1), match.group(2)
        return f"builtin:{family}-{'start-plan' if plan == 'start-plan' else 'coding-plan'}"
    return provider_id


def entitled_builtin_providers(home: Path, table: dict | None) -> set[str]:
    """Entitled builtin providers."""
    out: set[str] = set()
    v2 = home / "v2"
    saw_verdict = False

    try:
        cache = json.loads((v2 / "coding-plan-cache.json").read_text(encoding="utf-8"))
        items = cache.get("entryStatus", {}).get("items", {})
        if isinstance(items, dict) and items:
            saw_verdict = True
            for pid, entry in items.items():
                if isinstance(entry, dict) and entry.get("status") == "available":
                    out.add(str(pid))
    except (OSError, ValueError, AttributeError):
        pass

    if not out:
        try:
            cfg = json.loads((v2 / "config.json").read_text(encoding="utf-8"))
            providers = cfg.get("provider", {})
            builtin_entries = 0
            if isinstance(providers, dict):
                for pid, provider in providers.items():
                    if not isinstance(pid, str) or not pid.startswith("builtin:"):
                        continue
                    builtin_entries += 1
                    if (
                        isinstance(provider, dict)
                        and provider.get("enabled") is True
                        and isinstance(provider.get("options"), dict)
                        and provider["options"].get("apiKey")
                    ):
                        out.add(pid)
            if builtin_entries > 0:
                saw_verdict = True
        except (OSError, ValueError, AttributeError):
            pass

    if not out and not saw_verdict:
        try:
            store = read_credential_store(home)
        except CredentialKeyError as exc:
            logger.warning("the credential store cannot be decrypted: %s", exc)
            store = {}
        for rule in zhipu_account_rules(table or {}):
            access = rule.get("config", {}).get("access", {})
            if access.get("mode") != "individual-coding-plan":
                continue
            rule_pid = str(rule.get("providerId", ""))
            if store_individual_coding_plan_key(store, rule_pid):
                out.add(config_provider_id_for(rule_pid, table))

    if not out:
        from baton.providers.zcode import project_token

        try:
            family = project_token.active_oauth_family(home)
        except CredentialKeyError as exc:
            logger.warning("the OAuth login state cannot be read: %s", exc)
            family = None
        if family:
            out.add(f"builtin:{family}-coding-plan")

    if not out:
        try:
            setting = json.loads((v2 / "setting.json").read_text(encoding="utf-8"))
            selected = setting.get("modelProviderFamilySelectedKeys", {})
            for value in selected.values() if isinstance(selected, dict) else []:
                match = re.search(r"(builtin:[a-z0-9-]+)", str(value))
                if match:
                    out.add(match.group(1))
            selections = setting.get("providerFamilyConnectionSelections", {})
            if isinstance(selections, dict):
                for family, selection in selections.items():
                    kind = selection.get("kind") if isinstance(selection, dict) else None
                    if isinstance(family, str) and family and isinstance(kind, str) and kind:
                        plan = "coding-plan" if kind == "individual-coding-plan" else kind
                        out.add(f"builtin:{family}-{plan}")
        except (OSError, ValueError, AttributeError):
            pass
    return out


def store_individual_coding_plan_key(store: dict[str, str], account_provider_id: str) -> str | None:
    """Store individual coding plan key."""
    slug = account_provider_id.removeprefix("account:")
    if not slug.endswith("-individual-coding-plan"):
        return None
    prefix = f"account-provider:coding-plan:account:{slug}:account:"
    for key, value in store.items():
        if key.startswith(prefix) and key.endswith(":api-key"):
            api_key = value.strip()
            return api_key or None
    return None


def build_account_provider_config(injected_path: str | None, home: Path) -> dict | None:
    """Build account provider config."""
    found = read_builtin_table(injected_path)
    if found is None:
        return None
    table, file = found
    rules = zhipu_account_rules(table)
    if not rules:
        return None
    enabled = entitled_builtin_providers(home, table)
    providers: dict[str, dict] = {}
    states: dict[str, dict] = {}
    for rule in rules:
        rule_pid = str(rule.get("providerId", ""))
        if not rule_pid:
            continue
        rule_config = rule.get("config", {})
        entitled = config_provider_id_for(rule_pid, table) in enabled
        model_ids = rule_config.get("builtinModelIds")
        providers[rule_pid] = {
            "builtinModelIds": model_ids if isinstance(model_ids, list) else [],
            "access": {"type": "zhipu-account", "entitled": entitled},
        }
        states[rule_pid] = {
            "availability": "available" if entitled else "unavailable",
            "entitled": entitled,
            "current": entitled,
        }
    return {
        "revision": "account:baton:0",
        "basedOnZCodeBuiltinRevision": builtin_revision(file, table.get("revision")),
        "providers": providers,
        "states": states,
    }


async def push_account_config(rpc: RpcConnection, builtin_env_path: str | None, home: Path) -> bool:
    """Push account config."""
    payload = build_account_provider_config(builtin_env_path, home)
    if payload is None:
        return False
    try:
        await rpc.request("provider/updateAccountConfig", payload)
    except RpcError:
        return False
    except ConnectionError:
        raise
    return True


def coding_plan_request_auth(
    provider_id: str | None, injected_path: str | None, home: Path
) -> dict | None:
    """Coding plan request auth."""
    if not provider_id or not provider_id.startswith("account:"):
        logger.warning(
            "runtime credentials cannot be supplied: provider_id is missing or has no "
            "account: prefix (provider_id=%r)",
            provider_id,
        )
        return None
    context = _individual_plan_context(provider_id, injected_path, home)
    if context is None:
        logger.warning(
            "runtime credentials cannot be supplied: the provider did not pass the "
            "individual coding plan check (provider_id=%r; sub-check details are in the "
            "account logs from the same run)",
            provider_id,
        )
        return None
    family, table = context
    try:
        key_auth = coding_plan_key_auth(provider_id, table, home)
    except CredentialKeyError as exc:
        logger.warning(
            "runtime credentials: the credential store key cannot be resolved: %s",
            exc,
        )
        key_auth = None
    if key_auth is not None:
        return key_auth

    from baton.providers.zcode import project_token

    try:
        token = project_token.mint_project_token(home, family)
    except Exception as exc:
        logger.warning(
            "runtime credentials cannot be supplied: minting the OAuth project token "
            "raised an exception (provider_id=%r, family=%s, exception=%r)",
            provider_id,
            family,
            exc,
        )
        return None
    if not token:
        logger.warning(
            "runtime credentials cannot be supplied: there is no key on disk (neither "
            "config.json nor the encrypted store has one), and minting an OAuth project "
            "token returned no token (provider_id=%r, family=%s; each step of the mint "
            "chain is in the project_token logs from the same run)",
            provider_id,
            family,
        )
        return None
    return {"apiKey": token}


def _individual_plan_context(
    provider_id: str, injected_path: str | None, home: Path
) -> tuple[str, dict | None] | None:
    """Individual plan context."""
    found = read_builtin_table(injected_path)
    table = found[0] if found else None
    rule_mode = None
    family: str | None = None
    for rule in zhipu_account_rules(table or {}):
        if rule.get("providerId") == provider_id:
            access = rule.get("config", {}).get("access", {})
            rule_mode = access.get("mode")
            account_type = access.get("accountType")
            family = account_type if isinstance(account_type, str) else None
            break
    individual = rule_mode == "individual-coding-plan" or (
        rule_mode is None and provider_id.endswith("-individual-coding-plan")
    )
    if not individual:
        logger.info(
            "individual plan check failed: access.mode is not individual-coding-plan and "
            "the id shape does not match (provider_id=%r, access.mode=%r)",
            provider_id,
            rule_mode,
        )
        return None
    legacy_id = config_provider_id_for(provider_id, table)
    if legacy_id == provider_id:
        logger.info(
            "individual plan check failed: the legacy provider id from config.json is "
            "not configured (provider_id=%r)",
            provider_id,
        )
        return None
    if legacy_id not in entitled_builtin_providers(home, table):
        logger.info(
            "individual plan check failed: the provider is not in the entitled list "
            "(provider_id=%r, legacy_id=%r)",
            provider_id,
            legacy_id,
        )
        return None
    if not family:
        slug = provider_id.removeprefix("account:").removesuffix("-individual-coding-plan")
        family = slug or None
    if family is None:
        logger.info(
            "individual plan check failed: family cannot be derived (provider_id=%r)", provider_id
        )
        return None
    return family, table


def coding_plan_key_auth(provider_id: str, table: dict | None, home: Path) -> dict | None:
    """Coding plan key auth."""
    legacy_id = config_provider_id_for(provider_id, table)
    if legacy_id == provider_id:
        return None
    try:
        cfg = json.loads((home / "v2" / "config.json").read_text(encoding="utf-8"))
        api_key = (
            cfg.get("provider", {}).get(legacy_id, {}).get("options", {}).get("apiKey", "").strip()
        )
        if api_key:
            return {"apiKey": api_key}
    except (OSError, ValueError, AttributeError):
        pass
    stored = store_individual_coding_plan_key(read_credential_store(home), provider_id)
    return {"apiKey": stored} if stored else None


def probe_credential_availability(injected_path: str | None, home: Path) -> tuple[bool, str]:
    """Probe credential availability.

    Returns (False, reason) instead of raising when the 4.x credential key
    cannot be resolved, so the caller can show the corrective action.
    """
    try:
        return _probe_credential_availability(injected_path, home)
    except CredentialKeyError as exc:
        return False, str(exc)


def _probe_credential_availability(injected_path: str | None, home: Path) -> tuple[bool, str]:
    """Run every credential evidence check in order."""

    found = read_builtin_table(injected_path)
    if found is not None:
        table, _ = found
        for rule in zhipu_account_rules(table):
            provider_id = str(rule.get("providerId", ""))
            if not provider_id:
                continue
            context = _individual_plan_context(provider_id, injected_path, home)
            if (
                context is not None
                and coding_plan_key_auth(provider_id, context[1], home) is not None
            ):
                return True, f"plan credentials available ({provider_id})"

        from baton.providers.zcode import project_token

        family = project_token.active_oauth_family(home)
        if family and project_token.oauth_token_fresh(home, family):
            return True, f"the OAuth login ({family}) can mint a project token"

    personal = _read_json(home / "v2" / "provider_config.json")
    if isinstance(personal, dict):
        config_body = personal.get("config")
        rules_root = config_body if isinstance(config_body, dict) else personal
        provider_rules_root = rules_root.get("providerConfigRules")
        provider_rules = (
            provider_rules_root.get("providerRules")
            if isinstance(provider_rules_root, dict)
            else None
        )
        if isinstance(provider_rules, list):
            for rule in provider_rules:
                if not isinstance(rule, dict):
                    continue
                provider_id = str(rule.get("providerId", ""))
                if not provider_id or provider_id.startswith("account:"):
                    continue
                rule_config = rule.get("config")
                if isinstance(rule_config, dict) and rule_config.get("enabled") is False:
                    continue
                if isinstance(rule_config, dict) and (
                    rule_config.get("api") or rule_config.get("access")
                ):
                    return True, (
                        f"a third-party provider config is available ({provider_id}; "
                        "the backend loads it itself)"
                    )

    return False, (
        "the zcode CLI can start, but there are no usable model credentials "
        "(no evidence of an account plan desktop-availability check, config.json, "
        "a plan API key, or a usable OAuth login, and no third-party provider is "
        "configured); baton has no credentials to supply"
    )
