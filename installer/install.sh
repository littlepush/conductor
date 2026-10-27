#!/bin/sh
# install.sh — podium / baton 用户级安装脚本（macOS / Linux 通用）
#
# 用法（在发布包解压后的目录里执行，包内应有 podium、baton、web/ 与本脚本）：
#     ./install.sh                          # 全新安装（无凭证时输出警告）
#     ./install.sh --auth-user alice --auth-password *** --api-token tok123
#     ./install.sh --home ~/.conductor/podium --port 4099
#     ./install.sh --append-path            # 自动把 ~/.local/bin 写进 shell 配置
#
# 说明：
# - 全程不需要管理员权限：二进制装到 ~/.local/bin，数据放 $PODIUM_HOME，
#   服务注册为用户级服务（macOS LaunchAgent / Linux systemd 用户单元）；
# - 幂等：重复执行会先停掉旧服务再覆盖安装（升级场景），不会产生重复服务；
# - 凭证（Basic / API Token）只写进权限受限的服务配置，不出现在进程命令行里；
# - 安装即验证：脚本会轮询 /api/health（最多 30 秒）确认服务真正起来了。
#
# 本脚本按 POSIX 子集编写（不用 bash 扩展语法），macOS 自带 bash 3.2 可直接执行。

set -eu

# ---------------------------------------------------------------------------
# 常量（服务名、安装位置在三平台上保持一致，文档与卸载脚本都依赖这些名字）
# ---------------------------------------------------------------------------

LABEL="cc.impush.podium"          # macOS LaunchAgent 标签
UNIT_NAME="podium.service"        # Linux systemd 用户单元名
BIN_DIR="$HOME/.local/bin"        # 用户级程序目录（三平台统一）
DEFAULT_HOME="$HOME/.conductor/podium"
DEFAULT_PORT=4099

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

# ---------------------------------------------------------------------------
# 命令行参数解析
# ---------------------------------------------------------------------------

HOME_DIR=""
PORT=""
AUTH_USER=""
AUTH_PASSWORD=""
API_TOKEN=""
APPEND_PATH="no"

usage() {
    sed -n '2,16p' "$0"
    exit "${1:-0}"
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --home)
            [ "$#" -ge 2 ] || { echo "错误：--home 缺少参数值" >&2; exit 2; }
            HOME_DIR=$2
            shift 2
            ;;
        --port)
            [ "$#" -ge 2 ] || { echo "错误：--port 缺少参数值" >&2; exit 2; }
            PORT=$2
            shift 2
            ;;
        --auth-user)
            [ "$#" -ge 2 ] || { echo "错误：--auth-user 缺少参数值" >&2; exit 2; }
            AUTH_USER=$2
            shift 2
            ;;
        --auth-password)
            [ "$#" -ge 2 ] || { echo "错误：--auth-password 缺少参数值" >&2; exit 2; }
            AUTH_PASSWORD=$2
            shift 2
            ;;
        --api-token)
            [ "$#" -ge 2 ] || { echo "错误：--api-token 缺少参数值" >&2; exit 2; }
            API_TOKEN=$2
            shift 2
            ;;
        --append-path)
            APPEND_PATH="yes"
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

# ---------------------------------------------------------------------------
# 小工具函数
# ---------------------------------------------------------------------------

step() {
    echo ""
    echo "==> $1"
}

die() {
    echo "错误：$1" >&2
    exit 1
}

# 把文本转成可以安全写进 XML 文本节点的形式（& < > 三个字符必须转义）
xml_escape() {
    printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'
}

# 把文本转成可以安全写进 systemd EnvironmentFile 的双引号字符串
env_escape() {
    printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}

health_ok() {
    # /api/health 永不鉴权，返回 200 且带 status 才算本服务在应答
    body=$(curl -fsS -m 2 "http://127.0.0.1:${PORT}/api/health" 2>/dev/null) || return 1
    printf '%s' "$body" | grep -q '"status"'
}

port_busy() {
    nc -z 127.0.0.1 "$PORT" >/dev/null 2>&1
}

# ---------------------------------------------------------------------------
# 平台判断与平台相关函数
# ---------------------------------------------------------------------------

PLATFORM=$(uname -s)
case "$PLATFORM" in
    Darwin|Linux) ;;
    *)
        echo "错误：install.sh 只支持 macOS（Darwin）与 Linux，当前是 $PLATFORM。" >&2
        echo "Windows 请使用发布包里的 install.ps1。" >&2
        exit 1
        ;;
esac

PLIST=""       # macOS 服务配置文件路径
UNIT_FILE=""   # Linux 单元文件路径

if [ "$PLATFORM" = "Darwin" ]; then
    PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
else
    UNIT_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$UNIT_NAME"
fi

# 本脚本管理的服务是否「已注册且正在运行」
own_service_running() {
    if [ "$PLATFORM" = "Darwin" ]; then
        # launchctl list <标签> 只有注册过才会输出；运行中才有 "PID" = 数字
        launchctl list "$LABEL" 2>/dev/null | grep -Eq '"PID" = [0-9]+'
    else
        [ -f "$UNIT_FILE" ] || return 1
        systemctl --user is-active --quiet "$UNIT_NAME" 2>/dev/null
    fi
}

stop_own_service() {
    if [ "$PLATFORM" = "Darwin" ]; then
        # bootout 会同时停掉进程并注销服务；没注册过时忽略报错
        launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    else
        systemctl --user disable --now "$UNIT_NAME" >/dev/null 2>&1 || true
    fi
}

register_and_start() {
    if [ "$PLATFORM" = "Darwin" ]; then
        if launchctl help 2>&1 | grep -qw bootout; then
            # 先注销再注册，保证重复执行（升级 / 重跑）结果一致
            launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
            launchctl bootstrap "gui/$(id -u)" "$PLIST" \
                || die "launchctl bootstrap 失败，可以用 launchctl print gui/$(id -u)/$LABEL 查看原因"
        else
            # 旧系统（10.10 之前）没有 bootstrap/bootout，退回 load/unload
            launchctl unload "$PLIST" 2>/dev/null || true
            launchctl load -w "$PLIST" \
                || die "launchctl load 失败"
        fi
    else
        systemctl --user daemon-reload \
            || die "systemctl --user 不可用（需要在登录会话里执行，如经 SSH 登录请先确认 XDG_RUNTIME_DIR）"
        systemctl --user enable --now "$UNIT_NAME" \
            || die "服务启动失败，可以用 systemctl --user status $UNIT_NAME 查看原因"
    fi
}

# ---------------------------------------------------------------------------
# 步骤 1：环境检查（平台、发布包完整性、端口占用与身份判定、交互式询问凭证）
# ---------------------------------------------------------------------------

step "1/8 环境检查"

[ -n "$HOME" ] || die "HOME 环境变量未设置"
command -v curl >/dev/null 2>&1 || die "找不到 curl"
command -v nc >/dev/null 2>&1 || die "找不到 nc"

PORT=${PORT:-$DEFAULT_PORT}
case "$PORT" in
    *[!0-9]*) die "--port 必须是数字，收到：$PORT" ;;
esac
[ "$PORT" -ge 1 ] && [ "$PORT" -le 65535 ] || die "--port 超出范围（1-65535）：$PORT"

HOME_DIR=${HOME_DIR:-$DEFAULT_HOME}
# 数据目录统一用绝对路径（服务配置里写相对路径会在不同工作目录下失效）
case "$HOME_DIR" in
    ~*) HOME_DIR="$HOME${HOME_DIR#\~}" ;;
esac
case "$HOME_DIR" in
    /*) ;;
    *) HOME_DIR="$PWD/$HOME_DIR" ;;
esac

# 发布包完整性：podium、baton、web/ 缺一不可
[ -f "$SCRIPT_DIR/podium" ] || die "发布包里找不到 podium 二进制（本脚本应与 podium 同目录）"
[ -f "$SCRIPT_DIR/baton" ] || die "发布包里找不到 baton 二进制（本脚本应与 baton 同目录）"
[ -f "$SCRIPT_DIR/web/index.html" ] || die "发布包里找不到 web/index.html，包不完整"

# 端口身份判定：/api/health 有应答时，先分清是「自己管理的旧实例」还是「别人占了端口」
OLD_VERSION=""
if health_ok; then
    if own_service_running; then
        echo "检测到本脚本管理的旧实例正在运行（升级 / 重跑场景），先停止旧服务再继续安装"
        OLD_VERSION=$(curl -fsS -m 2 "http://127.0.0.1:${PORT}/api/health" 2>/dev/null \
            | sed -n 's/.*"version": *"\([^"]*\)".*/\1/p')
        stop_own_service
        sleep 1
        if health_ok; then
            die "旧服务已停止但端口仍被应答，请人工确认 127.0.0.1:$PORT 上的进程"
        fi
    else
        die "127.0.0.1:$PORT 已有其他服务在运行且不是本脚本安装的，安装已阻断。
请先处理占用端口的进程（例如换个端口用 --port 安装，或停止对方服务后重试）。
本脚本不会动外来进程。"
    fi
elif port_busy; then
    die "127.0.0.1:$PORT 已被占用且没有 podium 的健康应答，疑似外来进程。
请先释放端口，或换个端口用 --port 安装。"
fi
echo "端口 $PORT 可用"

# 凭证：命令行没给全且是交互式终端时，逐个询问（均可回车跳过）
if [ -t 0 ]; then
    if [ -z "$AUTH_USER" ] && [ -z "$AUTH_PASSWORD" ] && [ -z "$API_TOKEN" ]; then
        printf '可选：Basic 鉴权账号（回车跳过）：'
        read -r AUTH_USER || true
    fi
    if [ -n "$AUTH_USER" ] && [ -z "$AUTH_PASSWORD" ]; then
        printf 'Basic 鉴权密码（输入时不显示）：'
        stty -echo
        read -r AUTH_PASSWORD || true
        stty echo
        printf '\n'
    fi
    if [ -z "$API_TOKEN" ]; then
        printf '可选：API Token（回车跳过）：'
        read -r API_TOKEN || true
    fi
fi
[ -n "$AUTH_USER" ] && [ -z "$AUTH_PASSWORD" ] && die "已提供 --auth-user 但未提供 --auth-password，且无法交互输入"
[ -z "$AUTH_USER" ] && [ -n "$AUTH_PASSWORD" ] && die "已提供 --auth-password 但未提供 --auth-user"
if [ -n "$AUTH_USER" ]; then
    echo "凭证：Basic 鉴权已配置"
elif [ -n "$API_TOKEN" ]; then
    echo "凭证：API Token 已配置"
else
    echo "凭证：未配置（安装完成后会打印风险提示）"
fi

# ---------------------------------------------------------------------------
# 步骤 2：部署二进制到 ~/.local/bin（覆盖前留 .old 供回退；macOS 移除 quarantine）
# ---------------------------------------------------------------------------

step "2/8 部署二进制到 $BIN_DIR"
mkdir -p "$BIN_DIR"
for name in podium baton; do
    target="$BIN_DIR/$name"
    if [ -f "$target" ]; then
        rm -f "$target.old"
        mv "$target" "$target.old"
        echo "已保留旧版 $name 为 $target.old（回退时手动改回即可）"
    fi
    cp -f "$SCRIPT_DIR/$name" "$target"
    chmod +x "$target"
    if [ "$PLATFORM" = "Darwin" ]; then
        # 浏览器下载来的包会带 quarantine 属性，不移除的话首次运行会被系统拦截
        xattr -d com.apple.quarantine "$target" 2>/dev/null || true
    fi
done

# ---------------------------------------------------------------------------
# 步骤 3：初始化数据目录
# ---------------------------------------------------------------------------

step "3/8 初始化数据目录 $HOME_DIR"
mkdir -p "$HOME_DIR/logs" "$HOME_DIR/uploads" "$HOME_DIR/share"

# ---------------------------------------------------------------------------
# 步骤 4：复制 web 资产到 share/web（清空重建 = 覆盖式刷新），写版本标记
# ---------------------------------------------------------------------------

step "4/8 复制 web 资产到 $HOME_DIR/share/web"
rm -rf "$HOME_DIR/share/web"
mkdir -p "$HOME_DIR/share/web"
cp -R "$SCRIPT_DIR/web/." "$HOME_DIR/share/web/"

PODIUM_NEW_VERSION=$("$BIN_DIR/podium" --version 2>/dev/null | awk '{print $NF}')
PODIUM_NEW_VERSION=${PODIUM_NEW_VERSION:-unknown}
MUSICAL_VERSION=unknown
if [ -f "$SCRIPT_DIR/web/.musical-version" ]; then
    MUSICAL_VERSION=$(head -n 1 "$SCRIPT_DIR/web/.musical-version")
fi
{
    echo "podium $PODIUM_NEW_VERSION"
    echo "musical $MUSICAL_VERSION"
} > "$HOME_DIR/share/web/.podium-web-version"
echo "版本标记：podium $PODIUM_NEW_VERSION / musical $MUSICAL_VERSION"

# ---------------------------------------------------------------------------
# 步骤 5：生成凭证载体（macOS 进 plist 的环境变量；Linux 写 podium.env 0600）
# ---------------------------------------------------------------------------

step "5/8 生成凭证载体"
ENV_FILE="$HOME_DIR/podium.env"
rm -f "$ENV_FILE"
if [ -n "$AUTH_USER" ] || [ -n "$API_TOKEN" ]; then
    if [ "$PLATFORM" = "Linux" ]; then
        {
            [ -n "$AUTH_USER" ] && printf 'PODIUM_AUTH_USER="%s"\n' "$(env_escape "$AUTH_USER")"
            [ -n "$AUTH_PASSWORD" ] && printf 'PODIUM_AUTH_PASSWORD="%s"\n' "$(env_escape "$AUTH_PASSWORD")"
            [ -n "$API_TOKEN" ] && printf 'PODIUM_API_TOKEN="%s"\n' "$(env_escape "$API_TOKEN")"
        } > "$ENV_FILE"
        chmod 600 "$ENV_FILE"
        echo "凭证已写入 $ENV_FILE（权限 600）"
    else
        echo "凭证将内嵌到 plist 的 EnvironmentVariables（plist 权限 600）"
    fi
else
    # 本次没给凭证：清掉旧的凭证文件，避免残留旧凭证被服务继续读取
    echo "未提供凭证（旧的凭证文件如有也已清除）"
fi

# ---------------------------------------------------------------------------
# 步骤 6：生成服务配置（显式传 --home / --webroot / --port；PATH 取安装时快照）
# ---------------------------------------------------------------------------

step "6/8 生成服务配置"

# PATH 快照：launchd / systemd 用户服务不读 ~/.profile，必须用安装时的 PATH，
# 服务里的 baton 子进程要靠它找用户装的 agent 命令行程序。
# 把 ~ 换成绝对路径，并保证 ~/.local/bin 在快照里。
PATH_SNAPSHOT=$(printf '%s' "$PATH" | sed "s|~|$HOME|g")
case ":$PATH_SNAPSHOT:" in
    *":$BIN_DIR:"*) ;;
    *) PATH_SNAPSHOT="$PATH_SNAPSHOT:$BIN_DIR" ;;
esac

if [ "$PLATFORM" = "Darwin" ]; then
    mkdir -p "$HOME/Library/LaunchAgents"
    # 凭证逐个转成 plist 的 key/value 片段
    CREDS_XML=""
    if [ -n "$AUTH_USER" ]; then
        CREDS_XML="$CREDS_XML
    <key>PODIUM_AUTH_USER</key>
    <string>$(xml_escape "$AUTH_USER")</string>"
    fi
    if [ -n "$AUTH_PASSWORD" ]; then
        CREDS_XML="$CREDS_XML
    <key>PODIUM_AUTH_PASSWORD</key>
    <string>$(xml_escape "$AUTH_PASSWORD")</string>"
    fi
    if [ -n "$API_TOKEN" ]; then
        CREDS_XML="$CREDS_XML
    <key>PODIUM_API_TOKEN</key>
    <string>$(xml_escape "$API_TOKEN")</string>"
    fi
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$BIN_DIR/podium</string>
        <string>serve</string>
        <string>--home</string>
        <string>$HOME_DIR</string>
        <string>--webroot</string>
        <string>$HOME_DIR/share/web</string>
        <string>--port</string>
        <string>$PORT</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <dict>
        <key>SuccessfulExit</key>
        <false/>
    </dict>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>$PATH_SNAPSHOT</string>
        <key>PODIUM_BATON_EXEC</key>
        <string>$BIN_DIR/baton</string>$CREDS_XML
    </dict>
    <key>WorkingDirectory</key>
    <string>$HOME_DIR</string>
    <key>StandardOutPath</key>
    <string>$HOME_DIR/logs/launchd.out.log</string>
    <key>StandardErrorPath</key>
    <string>$HOME_DIR/logs/launchd.err.log</string>
</dict>
</plist>
EOF
    chmod 600 "$PLIST"
    echo "服务配置已写入 $PLIST（权限 600）"
else
    mkdir -p "$(dirname "$UNIT_FILE")"
    ENV_LINE=""
    [ -f "$ENV_FILE" ] && ENV_LINE="EnvironmentFile=$ENV_FILE"
    cat > "$UNIT_FILE" <<EOF
[Unit]
Description=podium — conductor 的本地服务端（讲台）

[Service]
Type=exec
ExecStart=$BIN_DIR/podium serve --home $HOME_DIR --webroot $HOME_DIR/share/web --port $PORT
Restart=on-failure
RestartSec=3
$ENV_LINE
Environment=PATH=$PATH_SNAPSHOT
Environment=PODIUM_BATON_EXEC=$BIN_DIR/baton

[Install]
WantedBy=default.target
EOF
    echo "服务配置已写入 $UNIT_FILE"
fi

# ---------------------------------------------------------------------------
# 步骤 7：注册并启动服务
# ---------------------------------------------------------------------------

step "7/8 注册并启动服务"
register_and_start

# ---------------------------------------------------------------------------
# 步骤 8：安装即验证（轮询 /api/health 最多 30 秒），输出结果
# ---------------------------------------------------------------------------

step "8/8 验证服务"
VERIFIED="no"
i=0
while [ "$i" -lt 30 ]; do
    if health_ok; then
        VERIFIED="yes"
        break
    fi
    sleep 1
    i=$((i + 1))
done

if [ "$VERIFIED" != "yes" ]; then
    echo "错误：服务已注册但 30 秒内健康检查无应答。" >&2
    if [ "$PLATFORM" = "Darwin" ]; then
        echo "排查：launchctl print gui/$(id -u)/$LABEL；日志 $HOME_DIR/logs/launchd.err.log" >&2
    else
        echo "排查：systemctl --user status $UNIT_NAME；日志 $HOME_DIR/logs/podium.log" >&2
    fi
    exit 1
fi

echo ""
echo "安装完成："
echo "  服务：$LABEL（launchctl list | grep podium 查看）"
echo "  界面：http://127.0.0.1:$PORT/web/"
echo "  数据目录：$HOME_DIR"
if [ -n "$OLD_VERSION" ]; then
    echo "  版本：$OLD_VERSION -> $PODIUM_NEW_VERSION"
else
    echo "  版本：$PODIUM_NEW_VERSION"
fi

if [ -z "$AUTH_USER" ] && [ -z "$API_TOKEN" ]; then
    echo ""
    echo "=========================================="
    echo "警告：本次安装未配置任何凭证（Basic / API Token）"
    echo "  服务将对监听地址 0.0.0.0:$PORT 放行所有请求，"
    echo "  终端通道 /ws/terminal 允许任何能连上的人执行命令。"
    echo "  如需补配凭证，重新执行本脚本并带上"
    echo "  --auth-user / --auth-password / --api-token 即可。"
    echo "=========================================="
fi

# ---------------------------------------------------------------------------
# 可选：把 ~/.local/bin 追加进 shell 配置（macOS 默认 PATH 不含它）
# ---------------------------------------------------------------------------

if [ "$APPEND_PATH" = "yes" ]; then
    case "${SHELL:-}" in
        */zsh) RC_FILE="$HOME/.zshrc" ;;
        */bash) RC_FILE="$HOME/.bash_profile" ;;
        *) RC_FILE="$HOME/.profile" ;;
    esac
    LINE="export PATH=\"\$HOME/.local/bin:\$PATH\""
    if grep -qsF "$LINE" "$RC_FILE" 2>/dev/null; then
        echo "$RC_FILE 已包含 ~/.local/bin，跳过追加"
    else
        printf '%s\n' "$LINE" >> "$RC_FILE"
        echo "已把 ~/.local/bin 追加到 $RC_FILE（重开终端后生效）"
    fi
elif ! printf '%s' ":$PATH:" | grep -qs ":$BIN_DIR:"; then
    echo "提示：当前 PATH 不含 $BIN_DIR，建议加 --append-path 参数，"
    echo "      或手动在 shell 配置里追加：export PATH=\"\$HOME/.local/bin:\$PATH\""
fi
