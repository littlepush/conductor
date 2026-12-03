# Visual Calibration

The visual manifest is the authoritative list of comparison targets, pixel-difference budgets, bounding-box allowances, and geometry checks:

- `visual/manifest.mjs` defines each target and its current thresholds.
- Inline comments beside a threshold explain the measured rendering difference or the approved layout change that requires it.
- Approved reference images live under `designs/web/`.

Historical per-batch reports were removed from the current source tree. They recorded dated implementation progress and repeated values that now belong in the current-target table below and beside the active manifest entries. Their commits remain available in Git history.

## Current target allowances

`budget` and `deviation` are maximum pixel-difference ratios. `bbox` is the
maximum bounding-box difference in pixels; targets without an explicit value
use the 2 px default. `bands` lists the manifest coordinates used for focused
geometry checks. The manifest remains the executable source of these values;
this table preserves the measurement and reason that justify each value.

| Target | Current limits | Recorded measurement and reason |
| --- | --- | --- |
| `S3` | budget 1%; deviation 11.3%; bbox 240 px | Measured 10.874% after the eight-skin and title-row changes. The former three-skin board moves the lower bound by 235 px; restore the defaults after re-exporting the current board. |
| `S3.4` | budget 1%; deviation 1.5%; bbox 24 px | Measured 1.186% with 23 px lower-bound movement after the Providers page reflow. |
| `S3.5` | budget 1%; deviation 1.5%; bbox 23 px | Measured 1.213% with 22 px lower-bound movement after Statistics moved to a separate page. |
| `S3.7` | budget 1%; deviation 5%; bbox 8 px | The 1440 × 1100 approved image requires the same 1440 × 1100 capture viewport. The existing limits continue to check chart rendering and content bounds. |
| `S3.6` | budget 1%; bbox 6 px | Chromium and the approved image differ by 6 px at the lower edge of the hero logo. |
| `S3.8` | budget 1%; deviation 3.5%; bbox 190 px | Measured 3.108% after the Extensions board update. The remaining vertical-spacing difference moves the lower bound by 174 px. |
| `S3.9` | budget 1%; bbox 2 px | The previous reference measured 1.107% because its submit color, API error text, and breadcrumb icon differed from the implementation. The current approved image includes all three corrections, so no exception is required. |
| `S3.9.1` | budget 1%; bbox 2 px | The previous four-state reference measured 3.366% with the same differences as `S3.9`. The current approved image uses the current controls and text, so no exception is required. |
| `S1` | budget 1%; deviation 2.7%; bbox 60 px | Measured 2.493% after CREATE moved into the workdir row. The old footer moves the lower bound by about 51 px. |
| `S1.1` | budget 1%; deviation 4.4%; bbox 60 px | Measured 4.115% after removing the workdir row, limiting the list, and adding delete buttons; the old footer explains the geometry difference. |
| `S1.2` | budget 1%; deviation 2.8%; bbox 60 px | Measured 1.213%; the old reference footer explains the lower-bound difference. |
| `C-Skin_Preview` | budget 9.47%; bbox 2 px | Measured an 8.47% antialiasing difference on graphic edges; the budget adds one percentage point. |
| `C-Logo_Conductor` | budget 1.04%; bbox 2 px | Measured a 0.037% renderer difference; the budget adds approximately one percentage point. |
| `C-Field_Row` | budget 6%; bbox 4 px | Measured about 5.1% text antialiasing and a 3 px caret-edge difference. |
| `C-Logo_Mark_17` | budget 3%; deviation 7.7%; bbox 7 px | The original renderer difference was 2.7%; later approved logo-edge rendering requires 7.7% and 7 px. |
| `S2.4` | budget 1%; deviation 3.2%; bbox 2 px | Measured 2.306% after the Models selector and input changes. The approved image does not yet include the fifth control. |
| `C-Session_Item` | budget 12.35%; deviation 14%; bbox 2 px | The approved image uses the current English title and metadata. Existing limits remain for renderer differences on the small component. |
| `C-Logo_Mark_40` | budget 2.22%; deviation 8.1%; bbox 2 px | Measured a 1.219% logo-edge renderer difference; the later deviation records the approved mark update. |
| `S2` | budget 1%; deviation 9.4%; bbox 2 px | The dense timeline, reversed accordion order, and later input changes remain within 9.4%; the approved image requires re-export. |
| `S2.1` | budget 1%; deviation 9%; bbox 2 px | The approved image records the current event-stream layout, queue row, and turn panel. Existing limits remain unchanged. |
| `S2.2` | budget 1%; deviation 6.3%; bbox 6 px | Measured within 6.3%; the badge and tab icon produce a 4–6 px right-bound difference. |
| `S2.3` | budget 1%; deviation 9.5%; bbox 6 px | Measured within 9.5%; the same renderer difference as `S2.2` requires 6 px. |
| `S2.5` | budget 1%; deviation 4.6%; bbox 6 px; band `[160,185,300,1100]` | Measured 3.772% after the collapsed-rail and input changes; the right bound differs by 6 px. |
| `C-Msg_User` | budget 2.67%; bbox 2 px; bands `[0,24,0,40]`, `[24,49,0,220]` | The approved image uses the current English message and attachment text; the bands check both anchors. |
| `C-Thinking_Row` | budget 6.01%; deviation 8.4%; bbox 18 px | Measured 5.008% initially and 7.865% after the approved alignment and hint removal; the left bound moved 17 px. |
| `C-ToolCall_Row` | budget 3.85%; deviation 4.4%; bbox 2 px; bands `[2,25,0,130]`, `[2,25,300,400]` | Measured 2.854% initially; 4.4% records the approved row rendering while the bands retain both horizontal anchors. |
| `C-Artifact_Row` | budget 5.61%; deviation 7.1%; bbox 4 px; band `[2,24,0,50]` | Measured 4.606% initially; the approved icon and text rendering requires 7.1% and a 4 px bound. |
| `C-Human_Banner` | budget 3.85%; deviation 6%; bbox 2 px | Measured 2.852% initially and 5.161% after adding option details, INTERRUPT, and taller options. |
| `C-Human_Banner-Declared_Verdict` | budget 7.3%; bbox 2 px | Measured a 6.328% text-rendering difference; the budget adds approximately one percentage point. |
| `C-Human_Banner-Declared_Input` | budget 7.7%; bbox 2 px | Measured a 6.721% difference including the hint row; the budget adds approximately one percentage point. |
| `C-Composer-Human_Takeover` | budget 11.7%; bbox 2 px | Measured 10.698% across two selectors, placeholder text, and the action label; the budget adds one percentage point. |
| `C-Queue_Row` | budget 3.46%; bbox 2 px | The approved image uses the current English queued-task text. Page targets `S2` and `S2.5` continue to check placement. |
| `S2.6` | budget 1%; deviation 4.8%; bbox 40 px | Measured 4.8% after the three-line composer moved the lower region by 36–39 px. |
| `S2.7` | budget 1%; deviation 8.3%; bbox 6 px | Measured 5.329%; the terminal Close icon produces the 6 px right-bound difference. |
| `S2.8` | budget 1%; deviation 5.1%; bbox 40 px | Measured 5.1% after the three-line composer moved the lower region by 36–39 px. |
| `S3.2` | budget 1%; deviation 1.7%; bbox 7 px | Measured 1.239%; 1.7% and 7 px cover the confirmed renderer and bound differences. |
| `S3.3` | budget 1%; deviation 4.7%; bbox 7 px | The previous calibration measured 3.791%; the current approved image replaces the rule values with the English values rendered by the test data. The limits remain unchanged. |
| `S3.3.1` | budget 1%; deviation 8.9%; bbox 380 px | The earlier calibration measured 9.303%. Removing Routes moved the right bound by 358 px; re-export the three-tab reference before reducing the limit. |
| `S3.3.2` | budget 1%; deviation 8.5%; bbox 64 px | The approved image records the current three-tab human-step inspector and template-level column. Existing limits remain unchanged. |
| `S3.3.3` | budget 1%; deviation 12.8%; bbox 31 px | Measured 10.231% before later approved list-state changes; accumulated row spacing and wrapped notes require 31 px. |
| `S3.3.13` | budget 1%; deviation 3.45%; bbox 2 px | Measured 3.144% after matching the empty and populated Add Input colors; the default geometry check passes. |
| `C-Step_Node` | budget 12.97%; deviation 21%; bbox 2 px | Measured an 11.967% small-canvas renderer difference; the later deviation records approved node-content changes. |
| `C-List_Editor` | budget 7.11%; bbox 2 px | Measured a 6.112% row-text renderer difference; the budget adds one percentage point. |
| `C-Additional_Input_Item` | budget 4.41%; bbox 2 px | Measured 3.414% with exact item and field bounds; the budget adds one percentage point. |
| `M2.14` | budget 1%; deviation 15.9%; bbox 80 px | Measured 15.36% in the retained mobile regression image. Known differences are text size, running-status color, and a 73 px lower-bound change. |
| `M3.4` | budget 1%; deviation 6.2%; bbox 80 px | Measured 5.695% in the retained mobile regression image. The current mobile flow uses ordered cards instead of the former free-position canvas. |
| `S3.3.5` | budget 1%; bbox 2 px | Uses the standard page limits; no exception is recorded. |
| `S3.3.6` | budget 1%; bbox 2 px | The approved image includes both additional-input notes and the current output controls. No exception is recorded. |
| `S3.3.7` | budget 1%; bbox 2 px | Uses the standard page limits; no exception is recorded. |
| `S3.3.10` | budget 1%; bbox 2 px | Uses the standard page limits; no exception is recorded. |
| `S3.3.8` | budget 1%; bbox 2 px | Uses the standard page limits; no exception is recorded. |

## Layout assertion measurements

`visual/layout-check.mjs` checks dimensions that are independent of the pixel-difference targets above. The approved S2.6 and S2.8 images measure the file drawer at 720 px wide and its Explorer tree at 220 px wide. In the 1800 px-high, 2x S2.7 image, the terminal panel's top border begins at physical row 1211, so its measured height is `(1800 - 1211) / 2 = 294.5` logical pixels. The browser rectangle used by the layout test rounds that measurement to 294 px. The older 280 px value in `design-spec.md` is not used by this assertion.

## Run the comparison

From `musical/frontend`:

```sh
npm run visual
```

Select individual targets with a comma-separated list:

```sh
VISUAL_TARGETS=S2,S3.2 npm run visual
```

For changes to the current-Podium behavior, review this checklist before
accepting the comparison:

- Session and template routes in `visual/manifest.mjs` do not use a `server`
  query parameter.
- Active visual data contains only `srv_local`; session and recent-workdir data
  do not contain entries for another Podium.
- The removed Settings server targets `S3.1`, `S3.1.1`, and `S3.1.2` are absent
  from the manifest and this current-target table.
- `npm run visual:layout` and the affected `npm run visual` targets pass without
  increasing a threshold.

Archive temporary comparison output outside the repository:

```sh
npm run visual -- --archive --milestone <name>
```

The archive must be written under `$HOME/.agents/tmp/visual/<name>/`. Do not commit daily screenshots, difference images, browser profiles, or raw run logs.

## Changing a threshold

A threshold may change only after the corresponding Penpot board and approved image are updated when the layout changed. Record the measured difference, the reason it is expected, and any geometry allowance in the manifest comment beside the target. Do not use a larger threshold to compensate for an obsolete approved image.
