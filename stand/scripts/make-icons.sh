#!/bin/bash
# 从 conductor-mark.svg 再生两份图标产物：菜单栏 template 图（MenuBarMark.pdf）
# 与应用图标（AppIcon.icns）。SVG 是唯一权威源，产物随仓库提交，没有 cairosvg
# 也能正常构建 .app；改了 SVG 之后才需要跑本脚本。
#
# 用法：
#   stand/scripts/make-icons.sh            # 再生并覆盖提交产物
#   stand/scripts/make-icons.sh --check    # 再生成到临时目录，与提交产物逐字节比对
#
# 依赖：
#   - cairosvg 用 uv 按需拉取（不进依赖树）：uv run --with cairosvg
#   - cairosvg 需要系统 cairo 动态库。uv 装的 Python 找库路径时会被环境限制挡住，
#     脚本里对常见的 homebrew 安装位置（/opt/homebrew、/usr/local）做了兜底加载。
#   - iconutil 是 macOS 自带，负责 PNG 组包成 icns。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAND_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${STAND_ROOT}/.." && pwd)"
LOGO_DIR="${STAND_ROOT}/Resources/logo"
SVG="${LOGO_DIR}/conductor-mark.svg"

CHECK="no"
[[ "${1:-}" = "--check" ]] && CHECK="yes"

if [[ ! -f "${SVG}" ]]; then
    echo "错误：找不到权威源 ${SVG}" >&2
    exit 1
fi

# 临时目录按项目规范放 $HOME/.agents/tmp
: "${HOME:?HOME must be set}"
TMP_BASE="${HOME}/.agents/tmp"
mkdir -p "${TMP_BASE}"
WORK="$(mktemp -d "${TMP_BASE}/make-icons.XXXXXX")"
cleanup() {
    rm -rf "${WORK}"
}
trap cleanup EXIT

# 输出位置：--check 时落到临时目录（后面做比对），否则直接覆盖提交产物。
# MenuBarMark.pdf 放在 Stand 目标的 Resources 下（SwiftPM 资源必须随目标目录走，
# 运行时经 Bundle.module 读取）；权威源 SVG 与 AppIcon.icns 放在 stand/Resources/logo/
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
# 渲染逻辑：两份产物都来自 conductor-mark.svg。
#   1. MenuBarMark.pdf：纯黑 template 图的矢量导出，根画布单位换成 pt（18pt），
#      macOS 菜单栏按 18pt 显示。
#   2. AppIcon.icns：1024 基底 SVG = 暗底圆角矩形（bg-panel #0E140E）+ accent 绿
#      （#4AFF8A）剪影，剪影内容区约占画布 80%；按 iconset 要求的 10 个尺寸渲染
#      PNG，剩下的 iconutil 组包。
import os
import sys

svg_path, work, out_pdf, out_iconset = sys.argv[1:5]

# cairosvg 走 cairocffi，uv 装的 Python 默认找不到 homebrew 的 cairo 动态库，
# 这里对常见安装位置做兜底（先正常导入，失败再补加载）。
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

# 内层图形（18 画布与 0.5 居中平移由外层重新给；组的填充/描边属性一并接管，
# 因为切片会把原组的这些属性留在开标签里）。
# 结构假设（README 约定「改图形只改这个 SVG」，改的时候必须保持这些结构）：
#   - 全文件只有一个带 transform 的根 <g>，做的是 translate(0.5 0.5) 居中平移；
#   - 其余 <g> 只允许作为根 <g> 内部的嵌套组（如透明度 0.12 的两条动线），
#     其闭合标签必须出现在根的闭合标签之前；
#   - 切片 = 根 <g> 开标签结束之后、最后一个 </g>（即根的闭合标签）之前的内容。
# 任何一条不满足都说明 SVG 结构变了，直接断言失败，不猜着切。
assert svg.count("<g transform") == 1, "conductor-mark.svg 应只有一个 transform 根 <g>"
assert svg.count('translate(0.5 0.5)') == 1, "根 <g> 的居中平移应只有一处"
_open_end = svg.index(">", svg.index("<g transform")) + 1
_inner_end = svg.rindex("</g>")
assert _inner_end > _open_end, "根 <g> 缺少闭合标签"
inner = svg[_open_end:_inner_end]
GROUP_ATTRS = ' fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"'

# ---- 菜单栏 template PDF：纯黑、根单位 pt ----
pdf_svg = svg.replace('width="18" height="18"', 'width="18pt" height="18pt"', 1)
pdf_svg = pdf_svg.replace("currentColor", "#000000")
cairosvg.svg2pdf(bytestring=pdf_svg.encode(), write_to=out_pdf)

# ---- 应用图标：暗底圆角矩形 + 绿剪影 ----
# 内容区（不含描边外延）在 17 画布坐标里约 x 5.21~12.56、y 2.11~14.56，
# 按高 12.45 缩到画布 80%、居中放置。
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
# macOS 图标规格：5 档尺寸各 1x / 2x
for base in (16, 32, 128, 256, 512):
    for suffix, pixels in (("", base), ("@2x", base * 2)):
        cairosvg.svg2png(
            bytestring=icon_svg.encode(),
            write_to=os.path.join(out_iconset, f"icon_{base}x{base}{suffix}.png"),
            output_width=pixels,
            output_height=pixels,
        )

print(f"已生成 {out_pdf} 与 iconset（10 个 PNG）")
PY

# iconutil 只认 .iconset 目录，输出 icns
iconutil -c icns "${OUT_ICONSET}" -o "${OUT_ICNS}"

if [[ "${CHECK}" = "yes" ]]; then
    echo "==> 比对再生产物与提交产物"
    # icns 里的 PNG 是确定性的，直接比字节；PDF 里 cairosvg 会嵌入生成时间，
    # 字节每次不同，改用 sips 渲染成 BMP 后比哈希（渲染结果一致即可）
    a="$(shasum -a 256 "${LOGO_DIR}/AppIcon.icns" | awk '{print $1}')"
    b="$(shasum -a 256 "${OUT_ICNS}" | awk '{print $1}')"
    if [[ "${a}" != "${b}" ]]; then
        echo "不一致：AppIcon.icns" >&2
        echo "  提交产物：${a}" >&2
        echo "  再生产物：${b}" >&2
        exit 1
    fi
    echo "一致：AppIcon.icns  ${a}"
    sips -s format bmp "${STAND_ROOT}/Sources/Stand/Resources/MenuBarMark.pdf" \
        --out "${WORK}/committed.bmp" >/dev/null
    sips -s format bmp "${OUT_PDF}" --out "${WORK}/regenerated.bmp" >/dev/null
    a="$(shasum -a 256 "${WORK}/committed.bmp" | awk '{print $1}')"
    b="$(shasum -a 256 "${WORK}/regenerated.bmp" | awk '{print $1}')"
    if [[ "${a}" != "${b}" ]]; then
        echo "不一致：MenuBarMark.pdf（渲染结果与提交产物不同）" >&2
        exit 1
    fi
    echo "一致：MenuBarMark.pdf（渲染哈希 ${a}）"
    echo "全部一致：提交产物可由 conductor-mark.svg 再生"
else
    echo "完成：${OUT_PDF}"
    echo "完成：${OUT_ICNS}"
fi
