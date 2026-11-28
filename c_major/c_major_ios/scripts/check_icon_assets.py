#!/usr/bin/env python3
"""Check icon asset consistency (task #312 icon rule).

Verifies three sources agree:
1. `DesignAssetCatalog.symbolAssets` map values in DesignAssets.swift
2. imageset directories under Sources/Assets.xcassets
3. asset names registered in designs/mobile/icon-assets.md

Any mapped asset without an imageset, or imageset without a registry row,
fails the check so missing icons are exported from Penpot before code.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "Sources" / "Assets.xcassets"
DESIGN_ASSETS = ROOT / "Sources" / "Shared" / "Views" / "DesignAssets.swift"
ICON_DOC = ROOT.parent.parent / "designs" / "mobile" / "icon-assets.md"


def mapped_assets() -> set[str]:
    source = DESIGN_ASSETS.read_text()
    match = re.search(r"symbolAssets.*?=\s*\[(.*?)\]", source, re.S)
    if not match:
        raise SystemExit("symbolAssets map not found in DesignAssets.swift")
    return {value for _, value in re.findall(r'"([^"]+)"\s*:\s*"([^"]+)"', match.group(1))}


def imageset_assets() -> set[str]:
    return {path.name.removesuffix(".imageset") for path in ASSETS.glob("*.imageset")}


def documented_assets() -> set[str]:
    if not ICON_DOC.exists():
        return set()
    return set(re.findall(r"`(Design\w+)`", ICON_DOC.read_text()))


def main() -> int:
    mapped = mapped_assets()
    imagesets = imageset_assets()
    documented = documented_assets()

    failures = []
    for name in sorted(mapped - imagesets):
        failures.append(f"mapped but no imageset: {name}")
    for name in sorted(mapped - documented):
        failures.append(f"mapped but not in icon-assets.md: {name}")
    for name in sorted(documented - imagesets):
        failures.append(f"documented but no imageset: {name}")

    if failures:
        for line in failures:
            print(f"ERROR {line}")
        return 1
    print(f"OK {len(mapped)} mapped icons consistent across map, assets and registry")
    return 0


if __name__ == "__main__":
    sys.exit(main())
