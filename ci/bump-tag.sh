#!/usr/bin/env bash
# bump-tag：本地发版工具——推导下一个发布版本号并推送 git tag。
# 在本地 main 分支运行；tag 一推送，tag 流水线自动开始打包并发布 Release。
#
# 用法：
#   ./ci/bump-tag.sh            # 自动推导下一个版本（规则见下）
#   ./ci/bump-tag.sh 0.2.0      # 显式指定版本（升 minor / major 时用）
#
# 版本推导顺序（从高到低）：
#   1. 命令行参数有值（可带 v 前缀）就直接使用；
#   2. 否则查 git tag 历史取最新的 vX.Y.Z，patch 位加一；
#   3. tag 历史为空（从未发过版）时，读 podium/pyproject.toml 的版本号
#      直接作为第一个发布版本，不做加一。
# 任何路径推出目标 tag 后统一守卫：tag 已存在就报错退出。
set -euo pipefail

# 前置检查一：必须在 main 分支（发版 tag 只打在 main 上）
CURRENT_BRANCH=$(git branch --show-current)
if [ "$CURRENT_BRANCH" != "main" ]; then
    echo "错误：当前分支是 ${CURRENT_BRANCH}，发版必须在 main 分支上执行。" >&2
    exit 1
fi

# 前置检查二：工作区必须干净（不允许带着未提交的改动发版）
if [ -n "$(git status --porcelain)" ]; then
    echo "错误：工作区有未提交的改动，请先提交或暂存后再发版。" >&2
    git status --short >&2
    exit 1
fi

# 前置检查三：本地 main 必须与 origin/main 一致（不允许在过期代码上发版）
git fetch origin main
LOCAL_HEAD=$(git rev-parse HEAD)
REMOTE_HEAD=$(git rev-parse origin/main)
if [ "$LOCAL_HEAD" != "$REMOTE_HEAD" ]; then
    echo "错误：本地 main（${LOCAL_HEAD:0:12}）与 origin/main（${REMOTE_HEAD:0:12}）不一致，请先 pull 或 push。" >&2
    exit 1
fi

# 从 podium/pyproject.toml 读 version = "x.y.z"
read_podium_version() {
    sed -n 's/^version *= *"\([^"]*\)".*/\1/p' podium/pyproject.toml | head -n 1
}

# 拉全量 tag 历史，保证推导基于完整历史
git fetch --tags --force origin

NEXT_VERSION=""

if [ -n "${1:-}" ]; then
    # 路径一：命令行参数显式指定版本（去掉可选的 v 前缀）
    NEXT_VERSION="${1#v}"
    echo "使用显式指定的版本：$NEXT_VERSION"
else
    # 路径二：tag 历史里取最新的 vX.Y.Z，patch 位加一
    LATEST_TAG=$(git tag -l 'v*' --sort=-v:refname | head -n 1 || true)
    if [ -n "$LATEST_TAG" ]; then
        BASE="${LATEST_TAG#v}"
        MAJOR=$(echo "$BASE" | cut -d. -f1)
        MINOR=$(echo "$BASE" | cut -d. -f2)
        PATCH=$(echo "$BASE" | cut -d. -f3)
        NEXT_VERSION="$MAJOR.$MINOR.$((PATCH + 1))"
        echo "tag 历史最新版本是 ${LATEST_TAG}，patch 位加一得：${NEXT_VERSION}"
    else
        # 路径三：没有历史 tag，回退用 podium 的版本号当第一个发布版本，不做加一
        NEXT_VERSION=$(read_podium_version)
        if [ -z "$NEXT_VERSION" ]; then
            echo "错误：tag 历史为空，且 podium/pyproject.toml 里读不到版本号。" >&2
            exit 1
        fi
        echo "tag 历史为空，回退使用 podium/pyproject.toml 的版本号：$NEXT_VERSION"
    fi
fi

TAG="v$NEXT_VERSION"

# 统一守卫：目标 tag 已存在（本地或远程）就报错退出，防止重复发同一个版本
if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
    echo "错误：目标 tag $TAG 已经存在，不能重复发同一个版本。" >&2
    exit 1
fi
if git ls-remote --tags origin "refs/tags/$TAG" | grep -q "$TAG"; then
    echo "错误：远程已存在 tag ${TAG}，不能重复发同一个版本。" >&2
    exit 1
fi

# 打 annotated tag 并用当前用户自己的 git 凭据推送
git tag -a "$TAG" -m "release $NEXT_VERSION"

if git push origin "$TAG"; then
    echo "已推送 tag ${TAG}，tag 流水线将自动开始打包与发布。"
else
    echo "错误：tag 推送失败，请检查本地 git 凭据。" >&2
    exit 1
fi
