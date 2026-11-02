#!/usr/bin/env bash
# bump-tag：推导下一个发布版本号并推送 git tag（发版的唯一入口）。
# 在 main 分支流水线里手动触发。
#
# 版本推导顺序（从高到低）：
#   1. 流水线变量 RELEASE_VERSION 有值（可带 v 前缀）就直接使用；
#   2. 否则查 git tag 历史取最新的 vX.Y.Z，patch 位加一；
#   3. tag 历史为空（从未发过版）时，读 podium/pyproject.toml 的版本号
#      直接作为第一个发布版本，不做加一。
# 任何路径推出目标 tag 后统一守卫：tag 已存在就报错退出。
set -euo pipefail

# git 仓库里 tag 的远程地址，用令牌推送（令牌来自 CI 变量，不写进任何文件）
REMOTE_URL="${CI_REPOSITORY_URL:-}"

if [ -z "${RELEASE_PUSH_TOKEN:-}" ]; then
    echo "错误：CI 变量 RELEASE_PUSH_TOKEN 未配置，无法推送 tag。" >&2
    exit 1
fi
if [ -z "$REMOTE_URL" ]; then
    echo "错误：拿不到仓库远程地址（CI_REPOSITORY_URL 为空）。" >&2
    exit 1
fi

# 把远程地址里的 job 令牌认证换成专用令牌认证，推送时才用得到
PUSH_URL=$(echo "$REMOTE_URL" | sed -E 's#https://[^@]+@#https://oauth2:'"${RELEASE_PUSH_TOKEN}"'@#')

# 从 podium/pyproject.toml 读 version = "x.y.z"
read_podium_version() {
    sed -n 's/^version *= *"\([^"]*\)".*/\1/p' podium/pyproject.toml | head -n 1
}

# 拉全量 tag 历史（job 默认浅克隆，需要强制刷一遍 tag）
git fetch --tags --force origin

NEXT_VERSION=""

if [ -n "${RELEASE_VERSION:-}" ]; then
    # 路径一：显式指定版本（去掉可选的 v 前缀）
    NEXT_VERSION="${RELEASE_VERSION#v}"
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

# 统一守卫：目标 tag 已存在（本地或远程）就报错退出，防止两次触发生成同一个 tag
if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
    echo "错误：目标 tag $TAG 已经存在，不能重复发同一个版本。" >&2
    exit 1
fi
if git ls-remote --tags origin "refs/tags/$TAG" | grep -q "$TAG"; then
    echo "错误：远程已存在 tag ${TAG}，不能重复发同一个版本。" >&2
    exit 1
fi

# 打 annotated tag 并推送
git config user.name "${GITLAB_USER_NAME:-ci}"
git config user.email "${GITLAB_USER_EMAIL:-ci@example.com}"
git tag -a "$TAG" -m "release $NEXT_VERSION (pipeline ${CI_PIPELINE_ID:-local})"

if git push "$PUSH_URL" "$TAG"; then
    echo "已推送 tag ${TAG}，tag 流水线将自动开始打包与发布。"
else
    echo "错误：tag 推送失败，请检查 RELEASE_PUSH_TOKEN 的权限。" >&2
    exit 1
fi
