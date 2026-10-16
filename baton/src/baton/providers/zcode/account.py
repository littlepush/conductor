"""zcode 账号 provider 的注册表快照与运行时凭据应答。

3.12+ 的 app-server 从三个来源构建 provider 注册表：内置 zcode-builtin.json、
个人 provider_config.json、以及一份账号快照。账号快照由桌面宿主经
`provider/updateAccountConfig` 推送——headless 启动没有宿主，所有
account:* provider 保持 entitled:false，账号模型从模型清单里消失，
session/setModel 以「Provider Registry 中不存在 Model」失败。

baton 照搬 zcode-acp 验证过的做法恢复桌面平齐：会话建立后自己把账号快照
推给后端（尽力而为；老 CLI 不认识该方法是安静的空操作）。此后端在每次
账号模型的模型请求前还会反向请求 `interaction/requestProviderRuntimeHeaders`
索取计划 API key，这里一并应答（仅 individual coding plan；start-plan 需要
阿里云验证码，诚实地拒绝）。

敏感红线：API key 只在进程内存与后端 stdio 之间流转，不写日志、不进
metadata 输出。加密凭据库的解密规则照搬 ZCode 自己的 cipher（AES-256-GCM，
密钥 = sha256(机器绑定 fallback 串) 或 ZCODE_CREDENTIAL_SECRET）。
"""

from __future__ import annotations

import base64
import getpass
import json
import os
import re
import sys
from hashlib import sha256
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# 加密凭据值的线格式前缀（无此前缀的条目是明文，原样返回）
_ENCRYPTED_PREFIX = "enc:v1:"

# 内置 provider 表文件名（与 resolve.py 的注入查找共用同一个名字）
_PROVIDER_CONFIG_NAME = "zcode-builtin.json"


def credential_secret(env: dict[str, str] | None = None) -> str:
    """凭据加密密钥的原始串：环境变量优先，缺省机器绑定的 fallback 串。

    用户名的取法用 getpass.getuser()（先查 LOGNAME/USER/USERNAME 再查口令
    库），与上游 os.userInfo().username 一致；os.getlogin() 在无控制台的
    进程里会返回别的东西（实测返回 root），密钥就对不上了。
    """
    env = env if env is not None else os.environ
    configured = env.get("ZCODE_CREDENTIAL_SECRET", "").strip()
    if configured:
        return configured
    username = getpass.getuser()
    return f"zcode-credential-fallback:{sys.platform}:{Path.home()}:{username}"


def decrypt_credential(value: str, secret: str) -> str:
    """解一个 enc:v1:<iv>.<authTag>.<ciphertext> 凭据值（全部 base64url）。

    解密失败（密钥不符 / 条目损坏 / base64 形态坏）返回空串——调用方把
    空值当作不存在。
    """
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
    except Exception:  # noqa: BLE001 - 任何解密失败都按条目不存在处理
        return ""


def credentials_path(home: Path) -> Path:
    return home / "v2" / "credentials.json"


def read_credential_store(home: Path, env: dict[str, str] | None = None) -> dict[str, str]:
    """读加密凭据库并解密全部条目；文件缺失 / 解析失败返回空表。"""
    secret = credential_secret(env)
    out: dict[str, str] = {}
    try:
        parsed = json.loads(credentials_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if not isinstance(parsed, dict):
        return out
    for key, value in parsed.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        out[key] = decrypt_credential(value, secret)
    return out


def builtin_revision(file: str, revision: object) -> str:
    """后端为内置表推导的 revision 串：哈希覆盖解析后的 PATH，不是内容。"""
    resolved = sha256(str(Path(file).resolve()).encode("utf-8")).hexdigest()
    rev = revision if isinstance(revision, int) else 0
    return f"zcode-builtin:{rev}:{resolved}"


def read_builtin_table(injected_path: str | None) -> tuple[dict, str] | None:
    """读内置表：baton 注入给 CLI 的路径优先（它就是 CLI 启动时解析的路径，
    revision 哈希必须对同一个路径算），其次安装包固定位置。"""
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
    """内置表里 access.type=zhipu-account 的 provider 规则（账号计划的声明）。"""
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
    """config.json 的 builtin:<family>-coding-plan 拼法 → 注册表的 account: 拼法。"""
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
    """注册表 account: 拼法 → config.json 的 builtin: 拼法（反向映射）。

    表缺失时用上游冻结的拼写规则兜底（offpeak 与未知形态原样返回）。
    """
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
    """用户实际持有的计划（builtin: 拼法的键集合），按证据强度分层。

    1. coding-plan-cache.json：桌面端的可用性裁决（权威，桌面机才有）；
    2. config.json：builtin:* 且 enabled+apiKey（3.12 前的启用层）；
    3. 加密凭据库：前两层都没说话时，individual 计划的 key 存在算证据
       （弱证据：库里可能留着当前不持有的计划 key，故只认 individual）；
    4. setting.json：设置界面记住的选择（只是选择记录，最后手段）。
    """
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
        store = read_credential_store(home)
        for rule in zhipu_account_rules(table or {}):
            access = rule.get("config", {}).get("access", {})
            if access.get("mode") != "individual-coding-plan":
                continue
            rule_pid = str(rule.get("providerId", ""))
            if store_individual_coding_plan_key(store, rule_pid):
                out.add(config_provider_id_for(rule_pid, table))
        # 本机实测补充层：OAuth 登录态。凭据库没有计划 key（账号模型走后端
        # OAuth JWT 签名）时，oauth:active_provider 记录的登录 family 就是
        # 该家族账号计划可用的证据（有登录态才有 access_token 可签）。
        active = store.get("oauth:active_provider", "").strip()
        if active:
            out.add(f"builtin:{active}-coding-plan")

    if not out:
        try:
            setting = json.loads((v2 / "setting.json").read_text(encoding="utf-8"))
            selected = setting.get("modelProviderFamilySelectedKeys", {})
            for value in selected.values() if isinstance(selected, dict) else []:
                match = re.search(r"(builtin:[a-z0-9-]+)", str(value))
                if match:
                    out.add(match.group(1))
        except (OSError, ValueError, AttributeError):
            pass
    return out


def store_individual_coding_plan_key(store: dict[str, str], account_provider_id: str) -> str | None:
    """加密凭据库里 individual coding plan 的 API key；团队 key 刻意不认。"""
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
    """构造 provider/updateAccountConfig 的快照；没有可推的内容返回 None。"""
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


def coding_plan_request_auth(
    provider_id: str | None, injected_path: str | None, home: Path
) -> dict | None:
    """账号 coding-plan 模型运行时凭据应答；无法服务返回 None。

    仅 individual coding plan：key 优先取 config.json（3.12 前的内置层写法），
    其次加密凭据库。start-plan 需要阿里云验证码，baton 无法服务（诚实拒绝）。
    """
    if not provider_id or not provider_id.startswith("account:"):
        return None
    found = read_builtin_table(injected_path)
    table = found[0] if found else None
    rule_mode = None
    for rule in zhipu_account_rules(table or {}):
        if rule.get("providerId") == provider_id:
            rule_mode = rule.get("config", {}).get("access", {}).get("mode")
            break
    individual = rule_mode == "individual-coding-plan" or (
        rule_mode is None and provider_id.endswith("-individual-coding-plan")
    )
    if not individual:
        return None
    legacy_id = config_provider_id_for(provider_id, table)
    if legacy_id == provider_id:
        return None
    if legacy_id not in entitled_builtin_providers(home, table):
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
