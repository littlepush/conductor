#!/bin/sh
# uninstall.sh — podium / baton 用户级卸载脚本（macOS / Linux 通用）
#
# 用法：
#     ./uninstall.sh                      # 停服务、删服务配置，数据目录保留
#     ./uninstall.sh --remove-binaries    # 连同删除 ~/.local/bin 下的 podium / baton
#     ./uninstall.sh --purge              # 删除整个数据目录（执行前二次确认）
#
# 说明：
# - 默认只清服务与配置，数据库、日志、share/web 一律保留，防止误删数据；
# - 数据目录的位置优先从现有服务配置里反查（自定义 --home 安装也能正确卸载），
#   查不到时退回默认值 ~/.conductor/podium；
# - 本脚本按 POSIX 子集编写（不用 bash 扩展语法），macOS 自带 bash 3.2 可直接执行。

set -eu

LABEL="cc.impush.podium"
UNIT_NAME="podium.service"
BIN_DIR="$HOME/.local/bin"
DEFAULT_HOME="$HOME/.conductor/podium"

REMOVE_BINARIES="no"
PURGE="no"

usage() {
    sed -n '2,13p' "$0"
    exit "${1:-0}"
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --remove-binaries)
            REMOVE_BINARIES="yes"
            shift
            ;;
        --purge)
            PURGE="yes"
            shift
            ;;
        -h|--help)
            usage 0
            ;;
        *)
            echo "错误：未知参数 $1（用 --help 查看用法）" >&2
            exit 2
            ;;
    esac
done

PLATFORM=$(uname -s)
case "$PLATFORM" in
    Darwin|Linux) ;;
    *)
        echo "错误：uninstall.sh 只支持 macOS（Darwin）与 Linux，当前是 $PLATFORM。" >&2
        echo "Windows 请使用发布包里的 uninstall.ps1。" >&2
        exit 1
        ;;
esac

PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
UNIT_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$UNIT_NAME"

die() {
    echo "错误：$1" >&2
    exit 1
}

# 从现有服务配置反查数据目录（安装时 --home 自定义过也能找到）
detect_home() {
    if [ "$PLATFORM" = "Darwin" ] && [ -f "$PLIST" ]; then
        # ProgramArguments 转成一行一个参数，取 --home 后面的值
        #（plutil 输出的 JSON 会把 / 转义成 \/，先还原）
        home=$(plutil -extract ProgramArguments json -o - "$PLIST" 2>/dev/null \
            | sed -e 's|\\/|/|g' | tr -d '[]"' | tr ',' '\n' \
            | sed -n 's/^ *//;s/ *$//;/^--home$/{n;p;q;}')
        if [ -n "$home" ]; then
            printf '%s' "$home"
            return 0
        fi
    fi
    if [ "$PLATFORM" = "Linux" ] && [ -f "$UNIT_FILE" ]; then
        home=$(sed -n 's/.*--home[= ]\([^ ]*\).*/\1/p' "$UNIT_FILE" | head -n 1)
        if [ -n "$home" ]; then
            printf '%s' "$home"
            return 0
        fi
    fi
    printf '%s' "$DEFAULT_HOME"
}

HOME_DIR=$(detect_home)

echo "==> 停止并注销服务（$LABEL）"
if [ "$PLATFORM" = "Darwin" ]; then
    if launchctl help 2>&1 | grep -qw bootout; then
        launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    else
        launchctl unload "$PLIST" 2>/dev/null || true
    fi
    if [ -f "$PLIST" ]; then
        rm -f "$PLIST"
        echo "已删除服务配置 $PLIST"
    fi
else
    systemctl --user disable --now "$UNIT_NAME" >/dev/null 2>&1 || true
    if [ -f "$UNIT_FILE" ]; then
        rm -f "$UNIT_FILE"
        systemctl --user daemon-reload >/dev/null 2>&1 || true
        echo "已删除服务配置 $UNIT_FILE"
    fi
fi

if [ "$REMOVE_BINARIES" = "yes" ]; then
    echo "==> 删除二进制（--remove-binaries）"
    for f in "$BIN_DIR/podium" "$BIN_DIR/podium.old" "$BIN_DIR/baton" "$BIN_DIR/baton.old"; do
        if [ -f "$f" ]; then
            rm -f "$f"
            echo "已删除 $f"
        fi
    done
else
    echo "==> 保留二进制（默认）：$BIN_DIR 下的 podium / baton 未删除，如不需要请手动清理"
fi

if [ "$PURGE" = "yes" ]; then
    echo "==> 删除数据目录（--purge）"
    printf '确认删除整个数据目录 %s ？该操作不可恢复，输入 yes 继续：' "$HOME_DIR"
    read -r answer || true
    if [ "$answer" != "yes" ]; then
        echo "已取消删除，数据目录保留。"
    else
        rm -rf "$HOME_DIR"
        echo "已删除 $HOME_DIR"
    fi
else
    echo "==> 数据目录保留（默认）：$HOME_DIR（含数据库、日志、share/web）"
    echo "    如确认不再需要，加 --purge 参数删除"
fi

echo ""
echo "卸载完成。"
