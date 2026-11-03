#!/usr/bin/env bash
# preflight-macos：macOS 打包前的工具链预检。
# 逐个检查打包全链需要的工具，缺哪个就明确报哪个，方便机器维护者补装。
# 工具链装在 runner 机器上，缺失属于外部依赖，脚本本身不负责安装。
# 签名公证凭证（Developer ID 身份、notarytool 钥匙串凭证）缺失时预检失败：
# 在耗时约十分钟的全链构建开始之前就给出明确报错，排查更快。
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

FAILED=0

check_cmd() {
    local name="$1"
    if command -v "$name" >/dev/null 2>&1; then
        echo "[通过] ${name}：$(command -v "$name")"
    else
        echo "[缺失] ${name}：找不到该命令，请在 runner 机器上补装。" >&2
        FAILED=1
    fi
}

# Node 版本必须 >= 20.19（Vite 7 的最低要求）
check_node_version() {
    if ! command -v node >/dev/null 2>&1; then
        return
    fi
    local major minor
    major=$(node -p 'process.versions.node.split(".")[0]')
    minor=$(node -p 'process.versions.node.split(".")[1]')
    if [ "$major" -gt 20 ] || { [ "$major" -eq 20 ] && [ "$minor" -ge 19 ]; }; then
        echo "[通过] node 版本满足要求：$(node --version)（需要 >= 20.19）"
    else
        echo "[缺失] node 版本过低：$(node --version)，需要 >= 20.19，请升级。" >&2
        FAILED=1
    fi
}

# 公证工具是 xcrun 的子命令（不走 command -v），按 check_cmd 风格单独探测
check_notarytool() {
    if xcrun notarytool --version >/dev/null 2>&1; then
        echo "[通过] xcrun notarytool：$(xcrun notarytool --version 2>/dev/null | head -n 1)"
    else
        echo "[缺失] xcrun notarytool：不可用，请在 runner 机器上安装/更新 Xcode 命令行工具。" >&2
        FAILED=1
    fi
}

check_stapler() {
    if xcrun -f stapler >/dev/null 2>&1; then
        echo "[通过] xcrun stapler：$(xcrun -f stapler 2>/dev/null)"
    else
        echo "[缺失] xcrun stapler：不可用，请在 runner 机器上安装/更新 Xcode 命令行工具。" >&2
        FAILED=1
    fi
}

echo "== macOS 打包工具链预检 =="
check_cmd swift
check_cmd uv
check_cmd node
check_cmd npm
check_cmd hdiutil
check_cmd codesign
check_cmd python3
check_node_version
check_notarytool
check_stapler

# 签名公证环境体检：Developer ID 身份、公证凭证等（输出给人读），
# 任一项缺失即 FAILED=1——CI 会在全链构建前失败，避免十分钟后才发现没签名资格
if ! "${REPO_ROOT}/stand/scripts/sign-notarize.sh" doctor; then
    FAILED=1
fi

if command -v swift >/dev/null 2>&1; then
    echo "-- swift 版本：$(swift --version 2>&1 | head -n 1)"
fi
if command -v uv >/dev/null 2>&1; then
    echo "-- uv 版本：$(uv --version)"
fi

if [ "$FAILED" -ne 0 ]; then
    echo "预检未通过：上面的缺失项需要先在 runner 机器上补装。" >&2
    exit 1
fi
echo "预检通过。"
