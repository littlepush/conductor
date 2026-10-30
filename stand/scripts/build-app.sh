#!/bin/bash
# 组装 Conductor.app：Swift 编译 release → 内嵌 podium / baton 的 PyInstaller 产物 → 临时签名。
# 输出位置：stand/dist/Conductor.app（dist/ 已被 .gitignore 忽略）。
#
# 用法：
#   stand/scripts/build-app.sh                              # 内嵌仓库 dist/podium、dist/baton
#   stand/scripts/build-app.sh --podium-dir <dir> --baton-dir <dir>
#
# podium / baton 的 PyInstaller 产物由 installer/make-release.sh 的既有流程构建
# （见 installer/make-release.sh 头部说明），本脚本只负责把它们拷进 .app。
# 不产出 DMG（P5 接入）。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAND_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${STAND_ROOT}/.." && pwd)"
APP_NAME="Conductor"
BUNDLE_ID="cc.impush.stand"
VERSION="0.1.0"
MIN_MACOS="13.0"

PODIUM_DIR=""
BATON_DIR=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --podium-dir)
            PODIUM_DIR="$2"; shift 2 ;;
        --baton-dir)
            BATON_DIR="$2"; shift 2 ;;
        *)
            echo "错误：未知参数 $1" >&2
            echo "用法：build-app.sh [--podium-dir <dir>] [--baton-dir <dir>]" >&2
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

DIST_DIR="${STAND_ROOT}/dist"
APP_DIR="${DIST_DIR}/${APP_NAME}.app"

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

echo "==> 内嵌 podium / baton 产物"
cp -R "${PODIUM_DIR}" "${APP_DIR}/Contents/Resources/podium"
cp -R "${BATON_DIR}" "${APP_DIR}/Contents/Resources/baton"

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
