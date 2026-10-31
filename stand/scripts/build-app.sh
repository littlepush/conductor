#!/bin/bash
# 一条命令从源码产出 Conductor.app / DMG 的全链构建编排。
#
# 流程（缺省全链；每个构建阶段都可用 --*-dir 复用现成产物跳过）：
#   ① baton    uv run pyinstaller baton.spec          → dist/baton
#   ② podium   uv run pyinstaller podium.spec         → dist/podium
#              （显式撤掉 PODIUM_WEBROOT：musical 独立进 Resources，
#                podium onedir 里不允许内嵌 musical，保证无双份）
#   ③ musical  musical/frontend: npm ci + npm run build → musical/src/conductor/musical
#   ④ 组装     Swift release 编译 + Resources 三件套（podium / baton / musical）
#              + .musical-version 版本标记 + 图标 + Info.plist
#   ⑤ 临时签名 → hdiutil 打 DMG（UDZO 压缩，卷内含 Conductor.app 与
#              「应用程序」文件夹替身，用户拖进应用程序即完成安装）
#
# 用法：
#   stand/scripts/build-app.sh                          # 全链：baton → podium → musical → 组装 → DMG
#   stand/scripts/build-app.sh --podium-dir <dir> --baton-dir <dir> --musical-dir <dir>
#                                                       # 复用现成产物目录，跳过对应构建
#                                                       # （只改 Swift 时可全部复用，秒级重组装）
#   stand/scripts/build-app.sh --app-only               # 只组 .app，不打 DMG（开发调试用）
#   stand/scripts/build-app.sh --output <dmg路径>       # 指定 DMG 输出位置
#   stand/scripts/build-app.sh --version <版本号>       # 覆盖版本号（默认读 podium/pyproject.toml）
#
# 前置（缺失时给出明确报错）：
#   - macOS 13+，Xcode 15+ 命令行工具（swift / codesign / hdiutil）
#   - uv（baton / podium 的 PyInstaller 构建；PATH 里找不到时报错）
#   - Node ≥ 20.19 或 ≥ 22.12（Vite 7 的硬性要求，仅 musical 前端构建需要；
#     用 --musical-dir 复用产物时可没有 Node）
#
# 产物：
#   stand/dist/Conductor.app                            # 可直接运行的 .app（Resources 三件套自包含）
#   stand/dist/Conductor-<版本>-macos-<架构>.dmg        # 发布镜像（--app-only 时不产出）
#
# 版本号单一来源：podium/pyproject.toml 的 version 字段——与 make-release.sh
# 的发布包版本同源（根 pyproject.toml 只是 workspace 元数据，podium 才是发布版本源）。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAND_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${STAND_ROOT}/.." && pwd)"
APP_NAME="Conductor"
BUNDLE_ID="cc.impush.stand"
MIN_MACOS="13.0"

# ---------------------------------------------------------------------------
# 命令行参数
# ---------------------------------------------------------------------------

PODIUM_DIR=""
BATON_DIR=""
MUSICAL_DIR=""
DMG_OUTPUT=""
APP_ONLY="no"

usage() {
    echo "用法：build-app.sh [--podium-dir <dir>] [--baton-dir <dir>] [--musical-dir <dir>] [--app-only] [--output <dmg路径>] [--version <版本号>]" >&2
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --podium-dir)
            PODIUM_DIR="$2"; shift 2 ;;
        --baton-dir)
            BATON_DIR="$2"; shift 2 ;;
        --musical-dir)
            MUSICAL_DIR="$2"; shift 2 ;;
        --app-only)
            APP_ONLY="yes"; shift ;;
        --output)
            DMG_OUTPUT="$2"; shift 2 ;;
        --version)
            VERSION="$2"; shift 2 ;;
        -h|--help)
            usage; exit 0 ;;
        *)
            echo "错误：未知参数 $1" >&2
            usage
            exit 1 ;;
    esac
done

# ---------------------------------------------------------------------------
# 版本号：发布版本读 podium/pyproject.toml（与 make-release.sh 同源），
# 各构建阶段打印自己的组件版本（baton / musical 各读各的 pyproject.toml）
# ---------------------------------------------------------------------------

read_toml_version() {
    sed -n 's/^version *= *"\([^"]*\)".*/\1/p' "$1" | head -n 1
}

PODIUM_PYPROJECT="${REPO_ROOT}/podium/pyproject.toml"
BATON_PYPROJECT="${REPO_ROOT}/baton/pyproject.toml"
MUSICAL_PYPROJECT="${REPO_ROOT}/musical/pyproject.toml"
VERSION="${VERSION:-$(read_toml_version "${PODIUM_PYPROJECT}")}"
[ -n "${VERSION}" ] || { echo "错误：${PODIUM_PYPROJECT} 里读不到 version" >&2; exit 1; }
PODIUM_VERSION="$(read_toml_version "${PODIUM_PYPROJECT}")"
BATON_VERSION="$(read_toml_version "${BATON_PYPROJECT}")"
MUSICAL_VERSION="$(read_toml_version "${MUSICAL_PYPROJECT}")"

# ---------------------------------------------------------------------------
# 前置检查：构建工具链（musical 复用产物时不查 Node）
# ---------------------------------------------------------------------------

# Vite 7 的 Node 要求：20.19+ 或 22.12+（与 musical/frontend/package.json
# 的 engines 字段同源）。版本号形如 v20.19.0 / v24.21.0，取前两位比较。
node_meets_vite7() {
    local version_text major minor rest
    version_text="$(node --version 2>/dev/null)" || return 1
    version_text="${version_text#v}"
    version_text="${version_text%%-*}"
    major="${version_text%%.*}"
    rest="${version_text#*.}"
    minor="${rest%%.*}"
    [ "$major" -gt 22 ] && return 0
    { [ "$major" -eq 22 ] && [ "$minor" -ge 12 ]; } && return 0
    { [ "$major" -eq 20 ] && [ "$minor" -ge 19 ]; } && return 0
    return 1
}

# Swift 编译与 codesign / hdiutil 都靠 Xcode 命令行工具，直接查 swift
command -v swift >/dev/null 2>&1 \
    || { echo "错误：找不到 swift，请先安装 Xcode 命令行工具（xcode-select --install）" >&2; exit 1; }

# 只要有一个 Python 组件要走 PyInstaller 构建，就需要 uv
if [[ -z "${PODIUM_DIR}" || -z "${BATON_DIR}" ]]; then
    command -v uv >/dev/null 2>&1 \
        || { echo "错误：构建 baton / podium 需要 uv（https://docs.astral.sh/uv/），当前 PATH 里找不到" >&2; exit 1; }
fi

# 只有 musical 要现场构建时才需要 Node（复用 --musical-dir 可跳过）
if [[ -z "${MUSICAL_DIR}" ]]; then
    if ! command -v node >/dev/null 2>&1; then
        echo "错误：构建 musical 前端需要 Node.js（20.19+ 或 22.12+，Vite 7 的硬性要求），当前 PATH 里找不到 node" >&2
        echo "装好后重跑本脚本，或用 --musical-dir <dir> 复用现成构建产物跳过这一步" >&2
        exit 1
    fi
    node_meets_vite7 \
        || { echo "错误：Node $(node --version) 不满足 musical 前端构建要求（需要 20.19+ 或 22.12+，见 musical/frontend/package.json 的 engines）" >&2; exit 1; }
fi

# ---------------------------------------------------------------------------
# 阶段 ①：baton（PyInstaller onedir）
# ---------------------------------------------------------------------------

if [[ -n "${BATON_DIR}" ]]; then
    echo "==> [1/5] baton ${BATON_VERSION}：复用现成产物 ${BATON_DIR}（跳过构建）"
    [[ -x "${BATON_DIR}/baton" ]] || { echo "错误：${BATON_DIR}/baton 不存在或不可执行" >&2; exit 1; }
else
    echo "==> [1/5] 构建 baton ${BATON_VERSION}（uv run pyinstaller baton.spec）"
    # 清掉旧的 onedir 产物：PyInstaller 拒绝覆盖非空输出目录，陈旧产物也不该残留
    rm -rf "${REPO_ROOT}/dist/baton"
    (cd "${REPO_ROOT}" && uv run pyinstaller baton.spec)
    BATON_DIR="${REPO_ROOT}/dist/baton"
fi

# ---------------------------------------------------------------------------
# 阶段 ②：podium（PyInstaller onedir，musical 不再内嵌进 onedir）
# ---------------------------------------------------------------------------

if [[ -n "${PODIUM_DIR}" ]]; then
    echo "==> [2/5] podium ${PODIUM_VERSION}：复用现成产物 ${PODIUM_DIR}（跳过构建）"
    [[ -x "${PODIUM_DIR}/podium" ]] || { echo "错误：${PODIUM_DIR}/podium 不存在或不可执行" >&2; exit 1; }
else
    echo "==> [2/5] 构建 podium ${PODIUM_VERSION}（uv run pyinstaller podium.spec，不设 PODIUM_WEBROOT）"
    # 清掉旧的 onedir 产物：PyInstaller 拒绝覆盖非空输出目录，陈旧产物也不该残留
    rm -rf "${REPO_ROOT}/dist/podium"
    # env -u 显式撤掉 PODIUM_WEBROOT：musical 独立进 .app 的 Resources，
    # podium onedir 里不允许再内嵌一份 musical（无双份是硬约束）
    (cd "${REPO_ROOT}" && env -u PODIUM_WEBROOT uv run pyinstaller podium.spec)
    PODIUM_DIR="${REPO_ROOT}/dist/podium"
fi

# ---------------------------------------------------------------------------
# 阶段 ③：musical（npm ci + npm run build，产物落在 musical/src/conductor/musical）
# ---------------------------------------------------------------------------

MUSICAL_SRC="${REPO_ROOT}/musical/src/conductor/musical"
if [[ -n "${MUSICAL_DIR}" ]]; then
    echo "==> [3/5] musical ${MUSICAL_VERSION}：复用现成产物 ${MUSICAL_DIR}（跳过构建）"
    [[ -f "${MUSICAL_DIR}/index.html" ]] || { echo "错误：${MUSICAL_DIR}/index.html 不存在，不是有效的 musical 构建产物" >&2; exit 1; }
else
    echo "==> [3/5] 构建 musical ${MUSICAL_VERSION}（npm ci + npm run build）"
    (cd "${REPO_ROOT}/musical/frontend" && npm ci && npm run build)
    MUSICAL_DIR="${MUSICAL_SRC}"
fi
[[ -f "${MUSICAL_DIR}/index.html" ]] || { echo "错误：musical 构建产物 ${MUSICAL_DIR} 里没有 index.html" >&2; exit 1; }

# ---------------------------------------------------------------------------
# 阶段 ④：组装 Conductor.app
# ---------------------------------------------------------------------------

# 架构跟随构建机（与 installer/make-release.sh 的命名规则一致）
ARCH="$(uname -m)"
case "${ARCH}" in
    aarch64|arm64)  ARCH="arm64" ;;
    x86_64|amd64)   ARCH="x86_64" ;;
esac

DIST_DIR="${STAND_ROOT}/dist"
APP_DIR="${DIST_DIR}/${APP_NAME}.app"
DMG_NAME="${APP_NAME}-${VERSION}-macos-${ARCH}.dmg"
DMG_PATH="${DMG_OUTPUT:-${DIST_DIR}/${DMG_NAME}}"

echo "==> [4/5] 组装 ${APP_DIR}（Swift release + Resources 三件套）"
swift build --package-path "${STAND_ROOT}" -c release

BINARY="${STAND_ROOT}/.build/release/Stand"
if [[ ! -x "${BINARY}" ]]; then
    echo "错误：找不到编译产物 ${BINARY}" >&2
    exit 1
fi

rm -rf "${APP_DIR}"
mkdir -p "${APP_DIR}/Contents/MacOS" "${APP_DIR}/Contents/Resources"

cp "${BINARY}" "${APP_DIR}/Contents/MacOS/${APP_NAME}"

# SwiftPM 资源包：菜单栏剪影矢量图（MenuBarMark.pdf）经 Bundle.module 读取。
# 资产不在时 MenuBarMark.loadMark() 会 fatalError（菜单栏无图标属于打包事故，
# 必须大声失败），所以这份资源是必须产物
RESOURCE_BUNDLE="${STAND_ROOT}/.build/release/Stand_Stand.bundle"
if [[ ! -d "${RESOURCE_BUNDLE}" ]]; then
    echo "错误：找不到 SwiftPM 资源包 ${RESOURCE_BUNDLE}" >&2
    exit 1
fi
cp -R "${RESOURCE_BUNDLE}" "${APP_DIR}/Contents/Resources/Stand_Stand.bundle"

# Resources 三件套：podium / baton / musical，.app 完全自包含
cp -R "${PODIUM_DIR}" "${APP_DIR}/Contents/Resources/podium"
cp -R "${BATON_DIR}" "${APP_DIR}/Contents/Resources/baton"
cp -R "${MUSICAL_DIR}" "${APP_DIR}/Contents/Resources/musical"
# 版本标记：取 musical/pyproject.toml 的版本，供排查与将来诊断展示
printf '%s\n' "${MUSICAL_VERSION}" > "${APP_DIR}/Contents/Resources/musical/.musical-version"

# 无双份守卫：musical 已独立进 Resources，podium onedir 里不允许再出现
# 内嵌的 conductor/musical（那是旧打包方式留下的双份，会让 webroot 判定混乱）
if [[ -e "${APP_DIR}/Contents/Resources/podium/_internal/conductor/musical" ]]; then
    echo "错误：podium onedir 内嵌了 conductor/musical（${APP_DIR}/Contents/Resources/podium/_internal/conductor/musical）" >&2
    echo "musical 独立成包后不允许双份：请不传 --podium-dir 重新构建 podium（脚本会自动撤掉 PODIUM_WEBROOT），" >&2
    echo "或换一个不带内嵌 musical 的产物目录" >&2
    exit 1
fi

# 应用图标：由 conductor-mark.svg 经 make-icons.sh 再生的 icns
ICON_SRC="${STAND_ROOT}/Resources/logo/AppIcon.icns"
if [[ ! -f "${ICON_SRC}" ]]; then
    echo "错误：找不到 ${ICON_SRC}" >&2
    echo "请先运行 stand/scripts/make-icons.sh 生成应用图标" >&2
    exit 1
fi
cp "${ICON_SRC}" "${APP_DIR}/Contents/Resources/AppIcon.icns"

cat > "${APP_DIR}/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>en</string>
    <key>CFBundleExecutable</key>
    <string>${APP_NAME}</string>
    <key>CFBundleIdentifier</key>
    <string>${BUNDLE_ID}</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>${APP_NAME}</string>
    <key>CFBundleDisplayName</key>
    <string>Conductor</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>${VERSION}</string>
    <key>CFBundleVersion</key>
    <string>1</string>
    <!-- 应用图标（make-icons.sh 从 conductor-mark.svg 再生的 AppIcon.icns） -->
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>LSMinimumSystemVersion</key>
    <string>${MIN_MACOS}</string>
    <!-- 常驻菜单栏应用：不在 Dock 显示图标 -->
    <key>LSUIElement</key>
    <true/>
</dict>
</plist>
EOF

echo "==> 临时签名（无 Apple 开发者账号的过渡方案，将来换正式签名 + 公证）"
codesign --force --sign - "${APP_DIR}"

echo "完成：${APP_DIR}"

if [[ "${APP_ONLY}" = "yes" ]]; then
    exit 0
fi

# ---------------------------------------------------------------------------
# 阶段 ⑤：DMG——staging 放 .app + 「应用程序」替身，hdiutil 压成 UDZO
# ---------------------------------------------------------------------------
# 临时目录按项目规范放 .opencode/tmp（不存在时先创建，脚本可能被拷贝到别处单独跑）
TMP_BASE="${REPO_ROOT}/.opencode/tmp"
mkdir -p "${TMP_BASE}"
DMG_STAGE="$(mktemp -d "${TMP_BASE}/build-app-dmg.XXXXXX")"
cleanup() {
    rm -rf "${DMG_STAGE}"
}
trap cleanup EXIT

echo "==> [5/5] 打 DMG：${DMG_NAME}"
cp -R "${APP_DIR}" "${DMG_STAGE}/"
ln -s /Applications "${DMG_STAGE}/Applications"

mkdir -p "$(dirname "${DMG_PATH}")"
rm -f "${DMG_PATH}"
hdiutil create -volname "${APP_NAME}" -srcfolder "${DMG_STAGE}" \
    -ov -format UDZO -fs APFS -o "${DMG_PATH}"

echo "完成：${DMG_PATH}"
