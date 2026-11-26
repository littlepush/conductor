"""Disk models module."""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

from baton.metadata.model import ModelEntry, ThoughtLevelEntry


def _read_json(path: Path) -> object:
    """Read json."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _default_home() -> str:
    """Default home."""
    return os.environ.get("ZCODE_HOME") or str(Path.home() / ".zcode")


def latest_version_dir(plugin_dir: Path) -> Path | None:
    """Latest version dir."""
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
    """Version key."""
    parts = name.split(".")
    try:
        return tuple(int(part) for part in parts)
    except ValueError:
        return None


def _rule_thought_levels(rule_config: object) -> list[str]:
    """Rule thought levels."""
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
    """Disk models."""
    models: dict[str, ModelEntry] = {}
    all_levels: set[str] = set()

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
    """Merge model entry."""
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
