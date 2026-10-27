#!/bin/sh
# make-release.sh — 从构建产物组装自包含发布包（conductor-<版本>-<平台>-<架构>）
#
# 用法（在仓库根目录或任意位置执行）：
#     installer/make-release.sh                       # 组装当前平台的 tar.gz
#     installer/make-release.sh --platform windows    # 交叉组装 Windows 的 zip
#     installer/make-release.sh --output-dir dist
#
# 输入（缺失时给出明确报错，不会替你构建）：
# - dist/podium、dist/baton            本机平台的二进制（先跑 pyinstaller，见下）
# - dist/windows/podium.exe、baton.exe 仅 --platform windows 时需要
#   （二进制在 Windows 机器上构建后放这里，目录可用 WINDOWS_DIST_DIR 环境变量改）
# - musical/src/conductor/musical/     web 构建产物（musical 前端构建的输出目录）
#
# 缺失二进制的构建方法（在仓库根目录、构建机上执行）：
#     PODIUM_WEBROOT=musical/src/conductor/musical uv run pyinstaller podium.spec
#     uv run pyinstaller baton.spec
#
# 输出：
# - macOS / Linux：dist/conductor-<版本>-<平台>-<架构>.tar.gz
# - Windows：      dist/conductor-<版本>-<平台>-<架构>.zip
#
# 包内结构（Windows 包把 install.sh / uninstall.sh 换成 install.ps1 /
# uninstall.ps1 / podium-start.ps1）：
#     conductor-<版本>-<平台>-<架构>/
#     ├── podium                 # 单文件二进制（Windows 为 podium.exe）
#     ├── baton
#     ├── web/                   # musical 构建产物（与二进制内置内容一致）
#     │   └── .musical-version   # musical 版本号（install 脚本读它写版本标记）
#     ├── install.sh / uninstall.sh
#     └── README.txt             # 三步上手说明
#
# 本脚本按 POSIX 子集编写（不用 bash 扩展语法），macOS 自带 bash 3.2 可直接执行。
# 版本号取自 podium/pyproject.toml 与 musical/pyproject.toml，可用 --version 覆盖。

set -eu

# ---------------------------------------------------------------------------
# 路径与常量
# ---------------------------------------------------------------------------

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)

MUSICAL_WEB_SRC="$REPO_ROOT/musical/src/conductor/musical"
PODIUM_PYPROJECT="$REPO_ROOT/podium/pyproject.toml"
MUSICAL_PYPROJECT="$REPO_ROOT/musical/pyproject.toml"

# 临时组装目录统一放仓库的 .opencode/tmp（开发规范要求临时文件只写这里；
# .opencode/ 不进版本库，全新 clone / CI 环境下可能不存在，必须先建目录）
WORK_BASE="$REPO_ROOT/.opencode/tmp"
mkdir -p "$WORK_BASE"
STAGE=$(mktemp -d "$WORK_BASE/make-release.XXXXXX")
cleanup() {
    rm -rf "$STAGE"
}
trap cleanup EXIT INT TERM

# ---------------------------------------------------------------------------
# 命令行参数解析
# ---------------------------------------------------------------------------

PLATFORM_ARG=""
ARCH_ARG=""
OUTPUT_DIR=""
VERSION_OVERRIDE=""

usage() {
    sed -n '2,27p' "$0"
    exit "${1:-0}"
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --platform)
            [ "$#" -ge 2 ] || { echo "错误：--platform 缺少参数值" >&2; exit 2; }
            PLATFORM_ARG=$2
            shift 2
            ;;
        --arch)
            [ "$#" -ge 2 ] || { echo "错误：--arch 缺少参数值" >&2; exit 2; }
            ARCH_ARG=$2
            shift 2
            ;;
        --output-dir)
            [ "$#" -ge 2 ] || { echo "错误：--output-dir 缺少参数值" >&2; exit 2; }
            OUTPUT_DIR=$2
            shift 2
            ;;
        --version)
            [ "$#" -ge 2 ] || { echo "错误：--version 缺少参数值" >&2; exit 2; }
            VERSION_OVERRIDE=$2
            shift 2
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

die() {
    echo "错误：$1" >&2
    exit 1
}

# ---------------------------------------------------------------------------
# 平台与架构判断
# ---------------------------------------------------------------------------

# 当前机器平台（uname 结果映射成发布包命名用的短名）
CURRENT_PLATFORM=$(uname -s)
case "$CURRENT_PLATFORM" in
    Darwin) CURRENT_PLATFORM="macos" ;;
    Linux)  CURRENT_PLATFORM="linux" ;;
    *)      CURRENT_PLATFORM=$(printf '%s' "$CURRENT_PLATFORM" | tr '[:upper:]' '[:lower:]') ;;
esac

PLATFORM=${PLATFORM_ARG:-$CURRENT_PLATFORM}
case "$PLATFORM" in
    macos|linux|windows) ;;
    *)
        die "--platform 只支持 macos / linux / windows，收到：$PLATFORM"
        ;;
esac

# 架构统一成 arm64 / x86_64 两种写法，其余架构保留 uname 原值
CURRENT_ARCH=$(uname -m)
case "$CURRENT_ARCH" in
    aarch64|arm64)  CURRENT_ARCH="arm64" ;;
    x86_64|amd64)   CURRENT_ARCH="x86_64" ;;
esac
ARCH=${ARCH_ARG:-$CURRENT_ARCH}

# Windows 包在本机（macOS / Linux）无法产出 Windows 二进制：
# 只能做「交叉组装」——脚本与 web 资产在这里打包，二进制需要在 Windows
# 构建机上跑 pyinstaller 后放入 dist/windows/（可用 WINDOWS_DIST_DIR 改路径）。
WINDOWS_DIST_DIR=${WINDOWS_DIST_DIR:-$REPO_ROOT/dist/windows}

# ---------------------------------------------------------------------------
# 前置检查：版本号、二进制、web 产物
# ---------------------------------------------------------------------------

# 从 pyproject.toml 读 version = "x.y.z" 一行
read_toml_version() {
    sed -n 's/^version *= *"\([^"]*\)".*/\1/p' "$1" | head -n 1
}

[ -f "$PODIUM_PYPROJECT" ] || die "找不到 $PODIUM_PYPROJECT（应在仓库根目录下执行）"
[ -f "$MUSICAL_PYPROJECT" ] || die "找不到 $MUSICAL_PYPROJECT（应在仓库根目录下执行）"

PODIUM_VERSION=$(read_toml_version "$PODIUM_PYPROJECT")
MUSICAL_VERSION=$(read_toml_version "$MUSICAL_PYPROJECT")
[ -n "$PODIUM_VERSION" ] || die "从 $PODIUM_PYPROJECT 读不到版本号"
[ -n "$MUSICAL_VERSION" ] || die "从 $MUSICAL_PYPROJECT 读不到版本号"

# 发布包版本以 podium 为准（整个发布包跟着服务端走），可用 --version 覆盖
VERSION=${VERSION_OVERRIDE:-$PODIUM_VERSION}

# 二进制来源按平台区分
if [ "$PLATFORM" = "windows" ]; then
    PODIUM_BIN="$WINDOWS_DIST_DIR/podium.exe"
    BATON_BIN="$WINDOWS_DIST_DIR/baton.exe"
    PODIUM_BIN_NAME="podium.exe"
    BATON_BIN_NAME="baton.exe"
else
    PODIUM_BIN="$REPO_ROOT/dist/podium"
    BATON_BIN="$REPO_ROOT/dist/baton"
    PODIUM_BIN_NAME="podium"
    BATON_BIN_NAME="baton"
fi

[ -f "$PODIUM_BIN" ] || die "找不到 $PODIUM_BIN。
二进制需要先在构建机上跑 pyinstaller：
    PODIUM_WEBROOT=musical/src/conductor/musical uv run pyinstaller podium.spec
    uv run pyinstaller baton.spec"
[ -f "$BATON_BIN" ] || die "找不到 $BATON_BIN。
二进制需要先在构建机上跑 pyinstaller：
    uv run pyinstaller baton.spec"

# web 产物：musical 前端构建的输出目录，发布包要外置复制一份
[ -f "$MUSICAL_WEB_SRC/index.html" ] || die "找不到 $MUSICAL_WEB_SRC/index.html。
web 产物缺失，请先在 musical/ 下构建前端（见 musical/README.md）。"

OUTPUT_DIR=${OUTPUT_DIR:-$REPO_ROOT/dist}
mkdir -p "$OUTPUT_DIR"
# 统一转成绝对路径：打 zip 时会先 cd 进临时目录，相对路径会失效
OUTPUT_DIR=$(CDPATH= cd -- "$OUTPUT_DIR" && pwd)

# ---------------------------------------------------------------------------
# 组装包内容
# ---------------------------------------------------------------------------

PKG="conductor-$VERSION-$PLATFORM-$ARCH"
PKG_DIR="$STAGE/$PKG"
mkdir -p "$PKG_DIR/web"

# 1) 二进制（保持可执行权限）
cp -f "$PODIUM_BIN" "$PKG_DIR/$PODIUM_BIN_NAME"
cp -f "$BATON_BIN" "$PKG_DIR/$BATON_BIN_NAME"
chmod +x "$PKG_DIR/$PODIUM_BIN_NAME" "$PKG_DIR/$BATON_BIN_NAME"

# 2) web 资产：musical 构建产物原样复制，内容与二进制内置的那份一致；
#    .musical-version 由本脚本生成，install 脚本读它写 share/web 的版本标记
cp -R "$MUSICAL_WEB_SRC/." "$PKG_DIR/web/"
printf '%s\n' "$MUSICAL_VERSION" > "$PKG_DIR/web/.musical-version"

# 3) 安装脚本：macOS / Linux 用 shell 脚本，Windows 用 PowerShell 脚本
if [ "$PLATFORM" = "windows" ]; then
    cp "$REPO_ROOT/installer/install.ps1" "$REPO_ROOT/installer/uninstall.ps1" \
        "$REPO_ROOT/installer/podium-start.ps1" "$PKG_DIR/"
else
    cp "$REPO_ROOT/installer/install.sh" "$REPO_ROOT/installer/uninstall.sh" "$PKG_DIR/"
    chmod +x "$PKG_DIR/install.sh" "$PKG_DIR/uninstall.sh"
fi

# 4) README.txt：三步上手
if [ "$PLATFORM" = "windows" ]; then
    INSTALL_HINT="2. 右键 install.ps1，选择「使用 PowerShell 运行」"
    OPEN_HINT="  （如被执行策略拦截，先在本机执行：Set-ExecutionPolicy -Scope CurrentUser RemoteSigned）"
else
    INSTALL_HINT="2. 进入目录执行安装：./install.sh"
    OPEN_HINT=""
fi
cat > "$PKG_DIR/README.txt" <<EOF
conductor $VERSION（podium $PODIUM_VERSION / musical $MUSICAL_VERSION）
适用平台：$PLATFORM-$ARCH

三步上手：
  1. 解压本包
  $INSTALL_HINT$OPEN_HINT
  3. 浏览器打开：http://127.0.0.1:4099/web/

说明：
  - 安装不需要管理员权限：二进制装到 ~/.local/bin，数据放 ~/.conductor/podium；
  - 安装脚本会注册用户级服务并开机自启（macOS LaunchAgent /
    Linux systemd 用户单元 / Windows 登录时计划任务）；
  - 卸载执行包里的卸载脚本（数据默认保留，可用参数彻底清除）；
  - 升级：拿到新发布包重新执行安装脚本即可；
  - 安装参数（数据目录、端口、访问凭证等）见安装脚本的 --help。
EOF

# ---------------------------------------------------------------------------
# 打压缩包
# ---------------------------------------------------------------------------

if [ "$PLATFORM" = "windows" ]; then
    ARCHIVE="$OUTPUT_DIR/$PKG.zip"
    rm -f "$ARCHIVE"
    if command -v zip >/dev/null 2>&1; then
        (cd "$STAGE" && zip -qr "$ARCHIVE" "$PKG")
    elif command -v python3 >/dev/null 2>&1; then
        # 个别 Linux 构建机没装 zip，用 python 标准库兜底
        AR="$ARCHIVE" PG="$PKG" ST="$STAGE" python3 - <<'PY'
import os, zipfile
with zipfile.ZipFile(os.environ["AR"], "w", zipfile.ZIP_DEFLATED) as z:
    for root, _, files in os.walk(os.path.join(os.environ["ST"], os.environ["PG"])):
        for f in files:
            full = os.path.join(root, f)
            z.write(full, os.path.relpath(full, os.environ["ST"]))
PY
    else
        die "找不到 zip 也没有 python3，无法产出 zip 包"
    fi
else
    ARCHIVE="$OUTPUT_DIR/$PKG.tar.gz"
    rm -f "$ARCHIVE"
    tar -C "$STAGE" -czf "$ARCHIVE" "$PKG"
fi

echo ""
echo "发布包已生成：$ARCHIVE"
echo "  版本：podium $PODIUM_VERSION / musical $MUSICAL_VERSION"
echo "  平台：$PLATFORM-$ARCH"
echo "  内容：$PODIUM_BIN_NAME、$BATON_BIN_NAME、web/（含 .musical-version）、安装脚本、README.txt"
