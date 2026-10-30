#!/bin/bash
# 组装 Conductor.app 并打出 DMG 发布镜像。
#
# 流程：Swift 编译 release → 内嵌 podium / baton 的 PyInstaller 产物 → 临时签名
# → hdiutil 打 DMG（UDZO 压缩，卷内含 Conductor.app 与「应用程序」文件夹替身，
# 用户拖进应用程序即完成安装）。
#
# 用法：
#   stand/scripts/build-app.sh                              # 内嵌仓库 dist/podium、dist/baton
#   stand/scripts/build-app.sh --podium-dir <dir> --baton-dir <dir>
#   stand/scripts/build-app.sh --app-only                   # 只组 .app，不打 DMG（开发调试用）
#   stand/scripts/build-app.sh --output <dmg路径>           # 指定 DMG 输出位置
#   stand/scripts/build-app.sh --version <版本号>           # 覆盖版本号（默认读 podium/pyproject.toml）
#
# 产物：
#   stand/dist/Conductor.app                                # 可直接运行的 .app
#   stand/dist/Conductor-<版本>-macos-<架构>.dmg            # 发布镜像（--app-only 时不产出）
#
# 版本号单一来源：podium/pyproject.toml 的 version 字段——与 make-release.sh
# 的发布包版本同源（根 pyproject.toml 只是 workspace 元数据，podium 才是发布版本源）。
#
# podium / baton 的 PyInstaller 产物由 installer/make-release.sh 的既有流程构建
# （见 installer/make-release.sh 头部说明），本脚本只负责把它们拷进 .app。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAND_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${STAND_ROOT}/.." && pwd)"
APP_NAME="Conductor"
BUNDLE_ID="cc.impush.stand"
MIN_MACOS="13.0"

# 版本号从 podium/pyproject.toml 读取（与 make-release.sh 同源），--version 可覆盖
read_toml_version() {
    sed -n 's/^version *= *"\([^"]*\)".*/\1/p' "$1" | head -n 1
}
PODIUM_PYPROJECT="${REPO_ROOT}/podium/pyproject.toml"
VERSION="$(read_toml_version "${PODIUM_PYPROJECT}")"
[ -n "${VERSION}" ] || { echo "错误：${PODIUM_PYPROJECT} 里读不到 version" >&2; exit 1; }

PODIUM_DIR=""
BATON_DIR=""
DMG_OUTPUT=""
APP_ONLY="no"

usage() {
    echo "用法：build-app.sh [--podium-dir <dir>] [--baton-dir <dir>] [--app-only] [--output <dmg路径>] [--version <版本号>]" >&2
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --podium-dir)
            PODIUM_DIR="$2"; shift 2 ;;
        --baton-dir)
            BATON_DIR="$2"; shift 2 ;;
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

PODIUM_DIR="${PODIUM_DIR:-${REPO_ROOT}/dist/podium}"
BATON_DIR="${BATON_DIR:-${REPO_ROOT}/dist/baton}"

for pair in "podium:${PODIUM_DIR}" "baton:${BATON_DIR}"; do
    name="${pair%%:*}"
    dir="${pair#*:}"
    if [[ ! -x "${dir}/${name}" ]]; then
        echo "错误：找不到 ${name} 的可执行产物 ${dir}/${name}" >&2
        echo "请先用 PyInstaller 构建（见 installer/make-release.sh 头部说明），或用 --${name}-dir 指定产物目录" >&2
        exit 1
    fi
done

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

echo "==> 编译 Swift release"
swift build --package-path "${STAND_ROOT}" -c release

BINARY="${STAND_ROOT}/.build/release/Stand"
if [[ ! -x "${BINARY}" ]]; then
    echo "错误：找不到编译产物 ${BINARY}" >&2
    exit 1
fi

echo "==> 组装 ${APP_DIR}"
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

echo "==> 内嵌 podium / baton 产物"
cp -R "${PODIUM_DIR}" "${APP_DIR}/Contents/Resources/podium"
cp -R "${BATON_DIR}" "${APP_DIR}/Contents/Resources/baton"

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

# ---- DMG：staging 放 .app + 「应用程序」替身，hdiutil 压成 UDZO ----
# 临时目录按项目规范放 .opencode/tmp（不存在时先创建，脚本可能被拷贝到别处单独跑）
TMP_BASE="${REPO_ROOT}/.opencode/tmp"
mkdir -p "${TMP_BASE}"
DMG_STAGE="$(mktemp -d "${TMP_BASE}/build-app-dmg.XXXXXX")"
cleanup() {
    rm -rf "${DMG_STAGE}"
}
trap cleanup EXIT

echo "==> 打 DMG：${DMG_NAME}"
cp -R "${APP_DIR}" "${DMG_STAGE}/"
ln -s /Applications "${DMG_STAGE}/Applications"

mkdir -p "$(dirname "${DMG_PATH}")"
rm -f "${DMG_PATH}"
hdiutil create -volname "${APP_NAME}" -srcfolder "${DMG_STAGE}" \
    -ov -format UDZO -fs APFS -o "${DMG_PATH}"

echo "完成：${DMG_PATH}"
