# Visual Calibration

The visual manifest is the authoritative list of comparison targets, pixel-difference budgets, bounding-box allowances, and geometry checks:

- `visual/manifest.mjs` defines each target and its current thresholds.
- Inline comments beside a threshold explain the measured rendering difference or the approved layout change that requires it.
- Approved reference images live under `designs/web/`.

Historical per-batch reports were removed from the current source tree. They recorded dated implementation progress and repeated values that now belong beside the active manifest entries. Their commits remain available in Git history.

## Run the comparison

From `musical/frontend`:

```sh
npm run visual
```

Select individual targets with a comma-separated list:

```sh
VISUAL_TARGETS=S2,S3.1 npm run visual
```

Archive temporary comparison output outside the repository:

```sh
npm run visual -- --archive --milestone <name>
```

The archive must be written under `$HOME/.agents/tmp/visual/<name>/`. Do not commit daily screenshots, difference images, browser profiles, or raw run logs.

## Changing a threshold

A threshold may change only after the corresponding Penpot board and approved image are updated when the layout changed. Record the measured difference, the reason it is expected, and any geometry allowance in the manifest comment beside the target. Do not use a larger threshold to compensate for an obsolete approved image.
