#!/bin/bash
# 组装 Conductor.app：Swift 编译 release → 拼装 .app 目录结构 → 临时签名。
# 输出位置：stand/dist/Conductor.app（dist/ 已被 .gitignore 忽略）。
# P1 暂不内嵌 podium / baton（P2 接入），也不产出 DMG（P5 接入）。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAND_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
APP_NAME="Conductor"
BUNDLE_ID="cc.impush.stand"
VERSION="0.1.0"
MIN_MACOS="13.0"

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
mkdir -p "${APP_DIR}/Contents/MacOS"

cp "${BINARY}" "${APP_DIR}/Contents/MacOS/${APP_NAME}"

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
