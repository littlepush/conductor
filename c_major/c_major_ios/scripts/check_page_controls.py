#!/usr/bin/env python3
"""Page control rule (task #312 follow-up): pages must stack the shared
Campus components; raw controls must not be written in page code.

Checked patterns outside the component files:
  - Image(systemName:)            -> use DesignIcon / Penpot assets
  - TextField( / SecureTextField( -> use CampusTextField / CampusSearchField
  - Toggle(                       -> use CampusToggle
  - Picker(                       -> use CampusSelect / CampusSegmentedControl

The baseline JSON records the current per-file counts (a ratchet): no file
may grow and no new file may introduce raw controls. Migrating a page
lowers its count; run with --update-baseline after a migration lands.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "Sources"
BASELINE = Path(__file__).resolve().parent / "page_control_baseline.json"

# Files that implement the shared components themselves.
COMPONENT_FILES = {
    "Shared/Views/GlassControls.swift",
    "Shared/Views/CampusInputs.swift",
    "Shared/Views/CampusMenus.swift",
    "Shared/Views/CampusContentMedia.swift",
    "Shared/Views/CampusLayout.swift",
    "Shared/Views/DesignAssets.swift",
    "Shared/Views/WebFont.swift",
}

PATTERNS = {
    "system_icon": re.compile(r"Image\(systemName:"),
    "raw_textfield": re.compile(r"(?<![A-Za-z])(?:Secure)?TextField\("),
    "raw_toggle": re.compile(r"(?<![A-Za-z])Toggle\("),
    "raw_picker": re.compile(r"(?<![A-Za-z])Picker\("),
}


def collect() -> dict[str, int]:
    counts: dict[str, int] = {}
    for path in sorted(SOURCES.rglob("*.swift")):
        rel = path.relative_to(SOURCES).as_posix()
        if rel in COMPONENT_FILES:
            continue
        total = sum(len(p.findall(path.read_text())) for p in PATTERNS.values())
        if total:
            counts[rel] = total
    return counts


def main() -> int:
    if "--update-baseline" in sys.argv:
        BASELINE.write_text(json.dumps(collect(), indent=2, sort_keys=True) + "\n")
        print(f"baseline updated: {BASELINE.name}")
        return 0

    current = collect()
    baseline: dict[str, int] = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}

    failures = []
    for rel, count in current.items():
        allowed = baseline.get(rel, 0)
        if count > allowed:
            failures.append(
                f"{rel}: {count} raw controls (baseline {allowed}) — use the shared components"
            )
    for rel in sorted(set(baseline) - set(current)):
        print(f"note: {rel} dropped to 0 — shrink the baseline with --update-baseline")

    if failures:
        for line in failures:
            print(f"ERROR {line}")
        return 1
    print(
        f"OK {sum(current.values())} raw controls across {len(current)} files, none above baseline"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
