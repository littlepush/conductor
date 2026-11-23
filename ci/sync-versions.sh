#!/usr/bin/env bash
# sync-versions：统一版本号——把仓库里所有版本定义点改写成同一个版本号。
# 统一版本方案见 VERSION.md：四个包（conductor / baton / podium / musical）的版本
# 永远等于发布 tag 版本，本脚本就是把这个等式写进文件的那只手。
#
# 用法（在仓库根目录执行）：
#   ci/sync-versions.sh 0.3.0            # 改写全部版本定义点
#   ci/sync-versions.sh 0.3.0 --dry-run  # 只展示将产生的改动（git diff），随后恢复文件
#
# 改写点一览：
#   1-4. 四个包 __init__.py 的 __version__（四个 pyproject 均为 dynamic version，
#        版本从 __init__.py 读，所以 pyproject 本身无需改）
#   5.   musical/frontend/src/python-template/__init__.py（生成给用户项目的模板，跟随 musical）
#   6.   musical/frontend/package.json 的顶层 version 字段
#   7.   musical/frontend/package-lock.json 的两处根版本字段
#   8.   uv.lock（跑一次 uv lock 保持锁文件与 dynamic version 配置一致；
#        成员改为 dynamic 后锁里不再记成员版本，正常情况下是无改动，属一致性检查）
#
# 本脚本只改文件、不提交；提交与打 tag 由 bump-tag.sh 编排（发版提交）。
set -euo pipefail

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "${SCRIPT_DIR}/.." && pwd)

DRY_RUN=0
VERSION=""
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=1 ;;
        -*) echo "错误：未知参数 ${arg}，支持的参数：--dry-run。" >&2; exit 1 ;;
        *)
            if [ -n "$VERSION" ]; then
                echo "错误：只能指定一个版本号，收到：${VERSION} 和 ${arg}。" >&2
                exit 1
            fi
            VERSION="${arg#v}"
            ;;
    esac
done

if ! echo "$VERSION" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
    echo "错误：版本号格式应为 X.Y.Z（如 0.3.0），收到：${VERSION:-<空>}。" >&2
    exit 1
fi

# __version__ 形式的版本定义点（相对仓库根）
INIT_FILES=(
    "src/conductor/__init__.py"
    "baton/src/baton/__init__.py"
    "podium/src/podium/__init__.py"
    "musical/src/conductor/musical/__init__.py"
    "conductor/src/conductor_service/__init__.py"
    "musical/frontend/src/python-template/__init__.py"
)

cd "$REPO_ROOT"

TOUCHED=("${INIT_FILES[@]}" "musical/frontend/package.json" "musical/frontend/package-lock.json")

# 干跑前先把将要改写的文件备份到临时目录，干跑结束后用备份恢复。
# 不用 git checkout 恢复：它恢复到的是 git 索引里的内容，若工作区里有未提交的
# 版本改动（比如手动跑过一次本脚本），会被悄悄冲掉。
BACKUP_DIR=""
if [ "$DRY_RUN" = "1" ]; then
    : "${HOME:?HOME must be set}"
    mkdir -p "${HOME}/.agents/tmp"
    BACKUP_DIR=$(mktemp -d "${HOME}/.agents/tmp/sync-versions.XXXXXX")
    for f in "${TOUCHED[@]}"; do
        mkdir -p "${BACKUP_DIR}/$(dirname "$f")"
        cp "$f" "${BACKUP_DIR}/$f"
    done
fi

# 改写全部版本定义点。改写用 python3 做正则替换（避免 sed 在 macOS / Linux 间
# 的 -i 参数差异）；任何一个文件里的版本行不是恰好一行都直接失败，防止悄悄漏改。
python3 - "$VERSION" "${INIT_FILES[@]}" <<'PY'
import re
import sys

version = sys.argv[1]
init_files = sys.argv[2:]

for rel in init_files:
    with open(rel, encoding="utf-8") as f:
        text = f.read()
    new_text, n = re.subn(
        r'(__version__\s*=\s*")[^"]*(")',
        rf"\g<1>{version}\g<2>",
        text,
    )
    if n != 1:
        sys.exit(f"错误：{rel} 里 __version__ 赋值行不是恰好一行（找到 {n} 行），拒绝改写。")
    with open(rel, "w", encoding="utf-8") as f:
        f.write(new_text)
    print(f"已改写 {rel} -> {version}")

# package.json：只改顶层 version 字段。它是文件里第一处 "version": 键
# （npm 的键序固定 name → version → ...，依赖项里不会再出现这个键名），
# 用 count=1 的正则替换，保证 diff 只有这一行。
pkg_path = "musical/frontend/package.json"
with open(pkg_path, encoding="utf-8") as f:
    text = f.read()
new_text, n = re.subn(
    r'("version"\s*:\s*")[^"]*(")',
    rf"\g<1>{version}\g<2>",
    text,
    count=1,
)
if n != 1:
    sys.exit(f"错误：{pkg_path} 里找不到顶层 version 字段，拒绝改写。")
with open(pkg_path, "w", encoding="utf-8") as f:
    f.write(new_text)
print(f"已改写 {pkg_path} -> {version}")

# package-lock.json：顶层 version 与 packages[""].version 两处根版本字段。
# 整文件 JSON 重写（json.dump 的 2 空格缩进格式与 npm 写出的逐字节一致，已验证），
# 解析后按结构改这两处，不依赖文本顺序。
lock_path = "musical/frontend/package-lock.json"
import json

with open(lock_path, encoding="utf-8") as f:
    lock = json.load(f)
lock["version"] = version
if isinstance(lock.get("packages"), dict) and "" in lock["packages"]:
    lock["packages"][""]["version"] = version
with open(lock_path, "w", encoding="utf-8") as f:
    json.dump(lock, f, indent=2, ensure_ascii=False)
    f.write("\n")
print(f"已改写 {lock_path} -> {version}")
PY

if [ "$DRY_RUN" = "1" ]; then
    echo ""
    echo "== 以下是将产生的版本号改动（干跑展示，随后恢复改写前的文件内容）=="
    git diff -- "${TOUCHED[@]}" || true
    for f in "${TOUCHED[@]}"; do
        cp "${BACKUP_DIR}/$f" "$f"
    done
    rm -rf "${BACKUP_DIR}"
    echo ""
    echo "（干跑）已恢复改写前的文件内容；uv.lock 的检查在实跑时进行（uv lock），此处跳过。"
    echo "（干跑）实跑时这些改动由 bump-tag.sh 以发版提交（chore(release): vX.Y.Z）提交。"
    exit 0
fi

# uv.lock 一致性检查：成员改为 dynamic version 后锁文件不再记录成员版本，
# 正常情况下这里没有任何改动；若 pyproject 的 dynamic 配置有问题，这一步会大声失败
echo "检查 uv.lock ..."
uv lock

echo ""
echo "版本号已统一为 ${VERSION}。涉及文件："
printf '  %s\n' "${TOUCHED[@]}" "  uv.lock"
