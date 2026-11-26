#!/bin/bash
# Generate two icon artifacts from conductor-mark.svg: the menu bar template
# image (MenuBarMark.pdf) and the application icon (AppIcon.icns). The SVG is
# the source of record. Generated files are committed so the application can be
# built without cairosvg. Run this script only after changing the SVG.
#
# Usage:
#   stand/scripts/make-icons.sh            # regenerate and overwrite committed artifacts
#   stand/scripts/make-icons.sh --check    # regenerate in a temporary directory and compare
#
# Dependencies:
#   - uv downloads cairosvg when needed without adding it to the project:
#     uv run --with cairosvg
#   - cairosvg requires the system cairo library. If the Python environment
#     cannot find it, this script checks common Homebrew locations.
#   - macOS provides iconutil, which packages the PNG files into an icns file.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAND_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${STAND_ROOT}/.." && pwd)"
LOGO_DIR="${STAND_ROOT}/Resources/logo"
SVG="${LOGO_DIR}/conductor-mark.svg"

CHECK="no"
[[ "${1:-}" = "--check" ]] && CHECK="yes"

if [[ ! -f "${SVG}" ]]; then
    echo "Error: source SVG not found: ${SVG}" >&2
    exit 1
fi

# Store temporary files under $HOME/.agents/tmp as required by the project.
: "${HOME:?HOME must be set}"
TMP_BASE="${HOME}/.agents/tmp"
mkdir -p "${TMP_BASE}"
WORK="$(mktemp -d "${TMP_BASE}/make-icons.XXXXXX")"
cleanup() {
    rm -rf "${WORK}"
}
trap cleanup EXIT

# With --check, write outputs to the temporary directory for comparison.
# Otherwise, overwrite the committed artifacts. MenuBarMark.pdf belongs in the
# Stand target Resources directory so SwiftPM exposes it through Bundle.module.
# The source SVG and AppIcon.icns belong in stand/Resources/logo/.
if [[ "${CHECK}" = "yes" ]]; then
    OUT_PDF="${WORK}/MenuBarMark.pdf"
    OUT_ICONSET="${WORK}/AppIcon.iconset"
    OUT_ICNS="${WORK}/AppIcon.icns"
else
    OUT_PDF="${STAND_ROOT}/Sources/Stand/Resources/MenuBarMark.pdf"
    OUT_ICONSET="${WORK}/AppIcon.iconset"
    OUT_ICNS="${LOGO_DIR}/AppIcon.icns"
fi

uv run --with cairosvg python - "${SVG}" "${WORK}" "${OUT_PDF}" "${OUT_ICONSET}" <<'PY'
# Both outputs are rendered from conductor-mark.svg.
#   1. MenuBarMark.pdf is a black vector template image with an 18pt root
#      canvas for the macOS menu bar.
#   2. AppIcon.icns starts from a 1024px SVG with a dark rounded rectangle
#      (bg-panel #0E140E) and an accent-green (#4AFF8A) mark occupying about
#      80% of the canvas. Render the 10 PNG sizes required by iconset, then let
#      iconutil package them.
import os
import sys

svg_path, work, out_pdf, out_iconset = sys.argv[1:5]

# cairosvg uses cairocffi. Python installed by uv may not find Homebrew's cairo
# library, so try a normal import first and then check common library paths.
try:
    import cairosvg
except OSError:
    import cffi

    _orig_dlopen = cffi.FFI.dlopen

    def _dlopen(self, name, *args, **kwargs):
        try:
            return _orig_dlopen(self, name, *args, **kwargs)
        except OSError:
            if isinstance(name, str) and "cairo" in name.lower():
                for candidate in (
                    "/opt/homebrew/lib/libcairo.2.dylib",
                    "/usr/local/lib/libcairo.2.dylib",
                ):
                    if os.path.exists(candidate):
                        return _orig_dlopen(self, candidate, *args, **kwargs)
            raise

    cffi.FFI.dlopen = _dlopen  # type: ignore[assignment]
    import cairosvg

svg = open(svg_path, encoding="utf-8").read()

# Extract the inner drawing. The outer SVG supplies the 18-unit canvas and the
# centered 0.5 translation. It also supplies the group fill and stroke because
# those attributes remain on the opening tag excluded from this slice.
# The README requires these structural properties when editing the SVG:
#   - exactly one root <g> has a transform, translate(0.5 0.5);
#   - every other <g> is nested inside the root group, and its closing tag
#     occurs before the root group's closing tag;
#   - the slice starts after the root group's opening tag and ends before the
#     final </g>, which closes the root group.
# Fail directly when the structure changes instead of guessing a new slice.
assert svg.count("<g transform") == 1, "conductor-mark.svg must contain exactly one transformed root <g>"
assert svg.count('translate(0.5 0.5)') == 1, "the root <g> must contain exactly one centered translation"
_open_end = svg.index(">", svg.index("<g transform")) + 1
_inner_end = svg.rindex("</g>")
assert _inner_end > _open_end, "the root <g> is missing its closing tag"
inner = svg[_open_end:_inner_end]
GROUP_ATTRS = ' fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"'

# ---- Menu bar template PDF: black with root units in points ----
pdf_svg = svg.replace('width="18" height="18"', 'width="18pt" height="18pt"', 1)
pdf_svg = pdf_svg.replace("currentColor", "#000000")
cairosvg.svg2pdf(bytestring=pdf_svg.encode(), write_to=out_pdf)

# ---- Application icon: green mark on a dark rounded rectangle ----
# Before stroke extension, the content occupies approximately x 5.21–12.56
# and y 2.11–14.56 in the 17-unit canvas. Scale its 12.45-unit height to 80%
# of the output canvas and center it.
SIZE = 1024
CONTENT_H = 12.45
CX, CY = (5.21 + 12.56) / 2, (2.11 + 14.56) / 2
scale = SIZE * 0.8 / CONTENT_H
tx, ty = SIZE / 2 - CX * scale, SIZE / 2 - CY * scale

icon_svg = (
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIZE} {SIZE}" '
    f'width="{SIZE}" height="{SIZE}">'
    f'<rect width="{SIZE}" height="{SIZE}" rx="229" fill="#0E140E"/>'
    f'<g transform="translate({tx:.2f} {ty:.2f}) scale({scale:.4f})"{GROUP_ATTRS}>'
    + inner
    + "</g></svg>"
).replace("currentColor", "#4AFF8A")

os.makedirs(out_iconset, exist_ok=True)
# macOS icon specification: five base sizes at 1x and 2x.
for base in (16, 32, 128, 256, 512):
    for suffix, pixels in (("", base), ("@2x", base * 2)):
        cairosvg.svg2png(
            bytestring=icon_svg.encode(),
            write_to=os.path.join(out_iconset, f"icon_{base}x{base}{suffix}.png"),
            output_width=pixels,
            output_height=pixels,
        )

print(f"Generated {out_pdf} and an iconset with 10 PNG files")
PY

# iconutil accepts an .iconset directory and writes an icns file.
iconutil -c icns "${OUT_ICONSET}" -o "${OUT_ICNS}"

if [[ "${CHECK}" = "yes" ]]; then
    echo "==> Comparing regenerated and committed artifacts"
    # PNG data in the icns file is deterministic, so compare bytes directly.
    # cairosvg embeds a generation time in the PDF, so render both PDFs to BMP
    # with sips and compare hashes instead.
    a="$(shasum -a 256 "${LOGO_DIR}/AppIcon.icns" | awk '{print $1}')"
    b="$(shasum -a 256 "${OUT_ICNS}" | awk '{print $1}')"
    if [[ "${a}" != "${b}" ]]; then
        echo "Mismatch: AppIcon.icns" >&2
        echo "  Committed artifact: ${a}" >&2
        echo "  Regenerated artifact: ${b}" >&2
        exit 1
    fi
    echo "Match: AppIcon.icns  ${a}"
    sips -s format bmp "${STAND_ROOT}/Sources/Stand/Resources/MenuBarMark.pdf" \
        --out "${WORK}/committed.bmp" >/dev/null
    sips -s format bmp "${OUT_PDF}" --out "${WORK}/regenerated.bmp" >/dev/null
    a="$(shasum -a 256 "${WORK}/committed.bmp" | awk '{print $1}')"
    b="$(shasum -a 256 "${WORK}/regenerated.bmp" | awk '{print $1}')"
    if [[ "${a}" != "${b}" ]]; then
        echo "Mismatch: the rendered MenuBarMark.pdf differs from the committed artifact" >&2
        exit 1
    fi
    echo "Match: MenuBarMark.pdf (rendered hash ${a})"
    echo "All artifacts match and can be regenerated from conductor-mark.svg"
else
    echo "Completed: ${OUT_PDF}"
    echo "Completed: ${OUT_ICNS}"
fi
