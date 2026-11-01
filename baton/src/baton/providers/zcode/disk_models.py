"""zcode 磁盘模型清单与档位词表（session 层与 metadata 补充通道共用的唯一来源）。

两层磁盘来源的模型并集——语义都是「用户自己配置的第三方 provider」，后端
会自行加载：
1. v2/config.json：provider.<pid>.models 键集（传统层，无档位信息）；
2. v2/provider_config.json：modelConfigRules 的个人自定义规则层。

内置静态套餐目录（runtime 内置表的 builtinProviderModelRules）是所有可能
套餐的全量超集，不代表当前登录账号可用（enabled 只是目录默认值），不并入
（Issue #38）；模型清单的权威来源是主通道账号快照推送后的 session/create
应答（settings.model.available）。

敏感红线：apiKey / baseURL / options 等字段不读不进输出。
"""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

from baton.metadata.model import ModelEntry, ThoughtLevelEntry


def _read_json(path: Path) -> object:
    """读一个 JSON 配置文件；不存在 / 解析失败返回 None（尽力而为的发现）。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _default_home() -> str:
    """zcode 数据根目录：ZCODE_HOME 优先，缺省 ~/.zcode。"""
    return os.environ.get("ZCODE_HOME") or str(Path.home() / ".zcode")


def latest_version_dir(plugin_dir: Path) -> Path | None:
    """插件目录下版本号最大的子目录（按点分段数值比较）；没有返回 None。"""
    if not plugin_dir.is_dir():
        return None
    best: tuple[tuple[int, ...], str] | None = None
    try:
        entries = list(plugin_dir.iterdir())
    except OSError:
        return None
    for item in entries:
        if not item.is_dir():
            continue
        key = _version_key(item.name)
        if key is None:
            continue
        if best is None or key > best[0]:
            best = (key, item.name)
    return plugin_dir / best[1] if best is not None else None


def _version_key(name: str) -> tuple[int, ...] | None:
    """版本目录名 → 可比较的数值元组（非数字段报错返回 None）。"""
    parts = name.split(".")
    try:
        return tuple(int(part) for part in parts)
    except ValueError:
        return None


def _rule_thought_levels(rule_config: object) -> list[str]:
    """规则条目 config.optionSpecs.reasoningLevel.values 的档位值列表。"""
    if not isinstance(rule_config, dict):
        return []
    option_specs = rule_config.get("optionSpecs")
    if not isinstance(option_specs, dict):
        return []
    reasoning = option_specs.get("reasoningLevel")
    if not isinstance(reasoning, dict):
        return []
    values = reasoning.get("values")
    if not isinstance(values, list):
        return []
    return [value for value in values if isinstance(value, str) and value]


def disk_models(home: Path) -> tuple[list[ModelEntry], list[ThoughtLevelEntry]]:
    """两层磁盘来源的模型并集 + 档位词表（thought_levels 并集，不标默认档）。

    层次见模块注释；同 id 以先到者为准，档位为空时用后来者的档位补齐。
    """
    models: dict[str, ModelEntry] = {}
    all_levels: set[str] = set()

    # 1. 传统层：v2/config.json 的 provider.<pid>.models 键集
    config = _read_json(home / "v2" / "config.json")
    if isinstance(config, dict):
        providers = config.get("provider")
        if isinstance(providers, dict):
            for provider_id, provider in providers.items():
                if not isinstance(provider_id, str) or not isinstance(provider, dict):
                    continue
                if provider.get("enabled") is False:
                    continue
                models_map = provider.get("models")
                if not isinstance(models_map, dict):
                    continue
                for model_id in models_map:
                    if not isinstance(model_id, str) or not model_id:
                        continue
                    models.setdefault(
                        f"{provider_id}/{model_id}",
                        ModelEntry(
                            id=f"{provider_id}/{model_id}",
                            provider_id=provider_id,
                            model_id=model_id,
                            name=model_id,
                        ),
                    )

    # 2. 个人自定义层：v2/provider_config.json 的 modelConfigRules
    personal = _read_json(home / "v2" / "provider_config.json")
    if isinstance(personal, dict):
        config_body = personal.get("config")
        rules_root = config_body if isinstance(config_body, dict) else personal
        model_rules = rules_root.get("modelConfigRules")
        if isinstance(model_rules, dict):
            rule_lists = (
                model_rules.get("providerModelRules"),
                model_rules.get("manualProviderModelRules"),
            )
            for rule_list in rule_lists:
                if not isinstance(rule_list, list):
                    continue
                for rule in rule_list:
                    if not isinstance(rule, dict):
                        continue
                    rule_config = rule.get("config")
                    if isinstance(rule_config, dict) and rule_config.get("enabled") is False:
                        continue
                    provider_id = rule.get("providerId")
                    model_id = rule.get("modelId")
                    if not isinstance(provider_id, str) or not provider_id:
                        continue
                    if not isinstance(model_id, str) or not model_id:
                        continue
                    levels = _rule_thought_levels(rule_config)
                    _merge_model_entry(models, provider_id, model_id, levels, all_levels)

    thought_levels = [ThoughtLevelEntry(value=value, name=value) for value in sorted(all_levels)]
    return list(models.values()), thought_levels


def _merge_model_entry(
    models: dict[str, ModelEntry],
    provider_id: str,
    model_id: str,
    levels: list[str],
    all_levels: set[str],
) -> None:
    """并入一个模型条目：同 id 先到者优先，档位为空时用后来者补齐。"""
    entry = ModelEntry(
        id=f"{provider_id}/{model_id}",
        provider_id=provider_id,
        model_id=model_id,
        name=model_id,
        variants=levels,
    )
    existing = models.get(entry.id)
    if existing is None:
        models[entry.id] = entry
    elif not existing.variants and levels:
        models[entry.id] = dataclasses.replace(existing, variants=levels)
    all_levels.update(levels)
