# Documentation Inventory

This inventory records the disposition of every repository-owned Markdown document in the public-candidate baseline commit `a4926c73`. The baseline contains 64 documents.

Current repository documentation must be written in formal English. Historical commits are not rewritten solely to change language. External text, user input, and agent output may remain in their original language only when a repository test registers the exact value and explains why it must be preserved.

The retained Baton README, provider reference, architecture, metadata protocol, and report protocol include the Pi native RPC provider. No additional repository document was created for that provider.

The root `README.md` is also the operator entry point for the official managed runtime base image contract. It defines immutable-digest selection, protected runtime paths, Token handling, enterprise image inheritance, and the related image and provider errors. Detailed Podium and provider behavior remains in the retained Podium architecture and Baton provider documents.

## Baseline disposition

| Baseline path | Destination and treatment |
| --- | --- |
| `AGENTS.md` | Retained at `AGENTS.md` and rewritten in formal English. |
| `README.md` | Retained at `README.md` and rewritten in formal English. |
| `VERSION.md` | Retained at `VERSION.md` and rewritten in formal English. |
| `baton/README.md` | Retained at `baton/README.md` and rewritten in formal English. |
| `baton/docs/acceptance-v1.md` | Removed from the current tree; the dated acceptance record remains available only in Git history. |
| `baton/docs/architecture.md` | Retained at `baton/docs/architecture.md` and rewritten in formal English. |
| `baton/docs/metadata.md` | Retained at `baton/docs/metadata.md` and rewritten in formal English. |
| `baton/docs/providers.md` | Retained at `baton/docs/providers.md` and rewritten in formal English. |
| `baton/docs/provisioning.md` | Retained at `baton/docs/provisioning.md` and rewritten in formal English. |
| `baton/docs/report-protocol-v1.md` | Retained at `baton/docs/report-protocol-v1.md` and rewritten in formal English. |
| `c_major/c_major_ios/README.md` | Removed from the current tree; its maintained replacement is `README.md` in the standalone `conductor-cmajor` repository. |
| `conductor/README.md` | Removed from the current tree; its maintained replacement is `README.md` in the standalone `conductor-site` repository. |
| `conductor/docs/api.md` | Removed from the current tree; its maintained replacement is `docs/api.md` in the standalone `conductor-site` repository. |
| `designs/mobile/README.md` | Removed from the current tree; the exported design images are no longer acceptance references. |
| `designs/mobile/screens/campus/README.md` | Removed from the current tree; the exported design images are no longer acceptance references. |
| `designs/stand/README.md` | Retained at `designs/stand/README.md` and rewritten in formal English. |
| `designs/web/README.md` | Retained at `designs/web/README.md` and rewritten in formal English. |
| `designs/web/components.md` | Retained at `designs/web/components.md` and rewritten in formal English. |
| `designs/web/design-spec.md` | Retained at `designs/web/design-spec.md` and rewritten in formal English. |
| `designs/web/design-tokens.md` | Retained at `designs/web/design-tokens.md` and rewritten in formal English. |
| `designs/web/navigation.md` | Retained at `designs/web/navigation.md` and rewritten in formal English. |
| `installer/README.md` | Retained at `installer/README.md` and rewritten in formal English. |
| `musical/README.md` | Retained at `musical/README.md` and rewritten in formal English. |
| `musical/frontend/public/conductor-api/SKILL.md` | Retained at `musical/frontend/public/conductor-api/SKILL.md` and rewritten in formal English. |
| `musical/frontend/public/conductor-template/SKILL.md` | Retained at `musical/frontend/public/conductor-template/SKILL.md` and rewritten in formal English. |
| `musical/frontend/visual/calibration/README.md` | Retained at `musical/frontend/visual/calibration/README.md` and rewritten in formal English. |
| `musical/frontend/visual/calibration/batch-c/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/batch-d/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/batch-e/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/batch-f/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/batch-g-p4/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/batch-g/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/issue121/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/issue124-baseline-reexport/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/issue204-takeover/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/issue270-extra-inputs/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/multi-instance-p1/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/multi-instance-p2/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/multi-instance-p3/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/multi-instance-p4/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/routes-tab-removal/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/s37-mixed-window/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/s38-cjk-raster/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/s38-issue65-rework/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/s39-debug/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/stage-d/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/statistics-charts/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/sub-template/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/thinking-row-align/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/u10/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/u11/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/u12/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/u3/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/u4/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/u5/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/u6/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/u7/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `musical/frontend/visual/calibration/u8/README.md` | Removed from the current tree; current thresholds and reproducible commands are consolidated in `musical/frontend/visual/calibration/README.md`, while the dated report remains in Git history. |
| `podium/README.md` | Retained at `podium/README.md` and rewritten in formal English. |
| `podium/docs/api.md` | Retained at `podium/docs/api.md` and rewritten in formal English. |
| `podium/docs/architecture.md` | Retained at `podium/docs/architecture.md` and rewritten in formal English. |
| `podium/docs/templates.md` | Retained at `podium/docs/templates.md` and rewritten in formal English. |
| `stand/README.md` | Retained at `stand/README.md` and rewritten in formal English. |
| `stand/docs/architecture.md` | Retained at `stand/docs/architecture.md` and rewritten in formal English. |

## Documents added after the baseline

| Path | Purpose |
| --- | --- |
| `docs/documentation-inventory.md` | Records the disposition of all baseline documents and the rule for later additions. |
| `CONTRIBUTING.md` | Explains the fork and pull request flow, the public check jobs, and how approved changes merge through the internal repository and the mirror. |

Every later repository-owned Markdown document must be added to this section. The repository language test verifies this list, checks that retained and removed baseline documents match the current tree, and rejects unexplained non-English project text before a documentation change is accepted.

Automated character and word checks are screening tools. They cannot determine the language of every short sentence, table cell, or Latin-script phrase. After manually reviewing all tracked Markdown, update the SHA-256 digest in `tests/documentation_language_review.json`. The test computes that digest from each path and its complete content, so any later documentation change requires another manual English review and a new digest.
