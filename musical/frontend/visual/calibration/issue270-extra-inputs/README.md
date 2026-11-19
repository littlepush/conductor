# Issue #270 visual calibration

Date: 2026-11-19.

## Results

| Target | Measured difference | Limit | Structure check |
| --- | ---: | ---: | --- |
| S3.3.13 | 3.144% | 3.45% | Default 2px bounding-box check passed |
| C-Additional_Input_Item | 3.414% | 4.41% | Default 2px bounding-box check passed |

The page keeps the standard 1% page limit and uses a 3.45% reviewed-difference
limit. The component limit follows the component calibration rule: measured
difference plus 0.996 percentage points.

## Geometry checks

The final page comparison uses no `bboxTolerance` override. Expected and actual
ink bounds are both `x=40..1399, y=28..789`.

The component uses these matching CSS and benchmark bounds:

- item cards: `x=24/376`, `y=98/298`, `320 x 150`;
- title fields: `x=36/388`, `y=193/393`, `296 x 27`;
- header action controls: `24 x 22`, with 4px gaps;
- first and second item rows use the same 200px vertical step.

The Add input fills were checked at matching points in the 1x benchmark and
the 2x browser screenshot:

- the empty list uses `bg-inset`, RGBA `7,10,7,255`, in both images;
- populated lists use `accent-soft`, RGBA `22,48,31,255`, in both images.

The archived overlays show no displaced section, card, field, or control. The
remaining highlighted pixels follow text strokes and one-pixel rounded control
edges. They come from comparing the 1x Penpot SVG rasterization with the 2x
browser screenshot reduced to the 1x benchmark size.

## Reproduction

Run from `musical/frontend` with the isolated browser profile:

```bash
CONDUCTOR_BROWSER_PROFILE="$HOME/.codex/chrome" \
VISUAL_TARGETS="S3.3.13,C-Additional_Input_Item" \
npm run visual -- --milestone issue270-extra-inputs --archive
```

The command writes the working report to
`$HOME/.agents/tmp/visual/issue270-extra-inputs/` and refreshes the archived
JSON results and diff overlays in this directory.
