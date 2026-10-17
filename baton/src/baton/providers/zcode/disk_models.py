"""zcode 磁盘模型清单与档位词表（session 层与 metadata 补充通道共用的唯一来源）。

三层磁盘来源的模型并集：
1. v2/config.json：provider.<pid>.models 键集（传统层，无档位信息）；
2. v2/provider_config.json：modelConfigRules 的个人自定义规则层；
3. v2/runtime/provider/<平台>/<版本>/endpoint-*/zcode-builtin.json：
   内置 provider 表（真机权威层，模型清单与档位值域的实际来源；
   档位按 modelRules 的 modelMatch 正则匹配，文件顺序后者覆盖前者）。

真机实测（3.12+ 桌面端）：session/create 应答的 settings.model.available
常为空、settings.model.current 为 None，模型清单与档位实际由本层承担。
敏感红线：apiKey / baseURL / options 等字段不读不进输出。
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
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


def _builtin_table_path(home: Path) -> Path | None:
    """runtime 内置 provider 表的路径（真机权威来源）。

    布局：v2/runtime/provider/<平台>/<版本>/endpoint-<hash>/zcode-builtin.json。
    版本目录取最新（数值比较），endpoint 目录有多个时取名字序最后一个。
    """
    runtime_root = home / "v2" / "runtime" / "provider"
    if not runtime_root.is_dir():
        return None
    try:
        platform_dirs = sorted(d for d in runtime_root.iterdir() if d.is_dir())
    except OSError:
        return None
    for platform_dir in reversed(platform_dirs):
        version = latest_version_dir(platform_dir)
        if version is None:
            continue
        try:
            endpoints = sorted(
                d for d in version.iterdir() if d.is_dir() and d.name.startswith("endpoint-")
            )
        except OSError:
            continue
        if endpoints:
            candidate = endpoints[-1] / "zcode-builtin.json"
            if candidate.is_file():
                return candidate
    return None


def _builtin_model_rules(home: Path) -> list[dict]:
    """内置表 builtinProviderModelRules 列表（模型清单权威来源）。"""
    table = _read_json(_builtin_table_path(home) or Path("/nonexistent"))
    if not isinstance(table, dict):
        return []
    config_body = table.get("config")
    if not isinstance(config_body, dict):
        return []
    model_rules = config_body.get("modelConfigRules")
    if not isinstance(model_rules, dict):
        return []
    rules = model_rules.get("builtinProviderModelRules")
    if not isinstance(rules, list):
        return []
    return [rule for rule in rules if isinstance(rule, dict)]


def _model_level_rules(home: Path) -> list[tuple[object, list[str]]]:
    """内置表 modelRules → (编译后的 modelMatch, 档位值) 列表（文件顺序）。

    编译失败（非法正则）的条目跳过；调用方按顺序应用、后者覆盖前者。
    """
    table = _read_json(_builtin_table_path(home) or Path("/nonexistent"))
    if not isinstance(table, dict):
        return []
    config_body = table.get("config")
    if not isinstance(config_body, dict):
        return []
    model_rules = config_body.get("modelConfigRules")
    if not isinstance(model_rules, dict):
        return []
    entries = model_rules.get("modelRules")
    if not isinstance(entries, list):
        return []
    result: list[tuple[object, list[str]]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        pattern = entry.get("modelMatch")
        if not isinstance(pattern, str) or not pattern:
            continue
        try:
            compiled = re.compile(pattern, re.IGNORECASE)
        except re.error:
            continue
        levels = _rule_thought_levels(entry.get("config"))
        result.append((compiled, levels))
    return result


def _match_model_levels(model_id: str, level_rules: list[tuple[object, list[str]]]) -> list[str]:
    """按顺序应用 modelMatch 规则，后面的覆盖前面的，返回最终档位。"""
    levels: list[str] = []
    for compiled, values in level_rules:
        if hasattr(compiled, "match"):
            try:
                if compiled.match(model_id) and values:
                    levels = values
            except (TypeError, ValueError):
                continue
    return levels


def disk_models(home: Path) -> tuple[list[ModelEntry], list[ThoughtLevelEntry]]:
    """三层磁盘来源的模型并集 + 档位词表（thought_levels 并集，不标默认档）。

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

    # 3. 真机权威层：runtime 内置 provider 表
    level_rules = _model_level_rules(home)
    for rule in _builtin_model_rules(home):
        model_id = rule.get("modelId")
        provider_id = rule.get("providerId")
        if not isinstance(model_id, str) or not model_id:
            continue
        if not isinstance(provider_id, str) or not provider_id:
            continue
        rule_config = rule.get("config")
        if isinstance(rule_config, dict) and rule_config.get("enabled") is False:
            continue
        levels = _match_model_levels(model_id, level_rules)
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
