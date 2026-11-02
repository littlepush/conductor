#!/usr/bin/env bash
# publish-release：tag 流水线末段，把两份安装包发布成 GitLab Release（最终交付物）。
# 前置：本 job 通过 needs 已自动下载两个打包 job 的 artifacts，dist/ 下有 DMG 与 tar.gz。
# 三步：上传安装包（项目 uploads，永久保存）→ 创建 Release → 把安装包挂为 assets links。
# 整个脚本幂等：Release 已存在就跳过创建，link 已存在就跳过挂载，修好后可直接重跑本 job。
set -euo pipefail

if [ -z "${RELEASE_PUSH_TOKEN:-}" ]; then
    echo "错误：CI 变量 RELEASE_PUSH_TOKEN 未配置，无法调用 GitLab API。" >&2
    exit 1
fi
if [ -z "${CI_COMMIT_TAG:-}" ] || [ -z "${CI_PROJECT_ID:-}" ]; then
    echo "错误：本脚本只能在 tag 流水线里运行（缺 CI_COMMIT_TAG 或 CI_PROJECT_ID）。" >&2
    exit 1
fi

API="https://code.impush.cc/api/v4"
AUTH_HEADER="PRIVATE-TOKEN: ${RELEASE_PUSH_TOKEN}"
TAG="$CI_COMMIT_TAG"
VERSION="${TAG#v}"

ls dist/ || true
DMG=$(ls dist/Conductor-*-macos-*.dmg 2>/dev/null | head -n 1 || true)
TARGZ=$(ls dist/conductor-*-linux-*.tar.gz 2>/dev/null | head -n 1 || true)
if [ -z "$DMG" ] || [ -z "$TARGZ" ]; then
    echo "错误：dist/ 下找不到安装包（需要 DMG 与 tar.gz 各一份）。" >&2
    exit 1
fi

# 从各组件的 pyproject.toml 读版本号，写进 Release 描述
read_version() {
    sed -n 's/^version *= *"\([^"]*\)".*/\1/p' "$1" | head -n 1
}
PODIUM_V=$(read_version podium/pyproject.toml)
BATON_V=$(read_version baton/pyproject.toml)
MUSICAL_V=$(read_version musical/pyproject.toml)

# ---- 第一步：上传安装包到项目 uploads（永久保存，不随 artifacts 过期） ----
upload_asset() {
    local file="$1"
    local rel_path
    rel_path=$(curl -sS --fail-with-body -H "$AUTH_HEADER" \
        -F "file=@${file}" \
        "$API/projects/${CI_PROJECT_ID}/uploads" | sed -n 's/.*"path":"\([^"]*\)".*/\1/p')
    if [ -z "$rel_path" ]; then
        echo "错误：上传 $file 失败，拿不到相对路径。" >&2
        exit 1
    fi
    echo "https://code.impush.cc/pushlab/conductor/${rel_path}"
}

echo "== 上传 $DMG =="
DMG_URL=$(upload_asset "$DMG")
echo "上传完成：$DMG_URL"
echo "== 上传 $TARGZ =="
TARGZ_URL=$(upload_asset "$TARGZ")
echo "上传完成：$TARGZ_URL"

# ---- 第二步：创建 Release（已存在则跳过，不报错） ----
DESCRIPTION=$(cat <<EOF
Conductor ${VERSION} 发布。

组件版本：
- podium：${PODIUM_V}
- baton：${BATON_V}
- musical：${MUSICAL_V}

安装包：
- macOS（Apple Silicon）：$(basename "$DMG")
- Linux（x86_64）：$(basename "$TARGZ")

安装方式见安装包内 README，或项目 README.md 的安装说明。
EOF
)

echo "== 创建 Release $TAG =="
CREATE_BODY=$(curl -sS -w '\n%{http_code}' -H "$AUTH_HEADER" \
    -X POST "$API/projects/${CI_PROJECT_ID}/releases" \
    --data-urlencode "tag_name=${TAG}" \
    --data-urlencode "name=${TAG}" \
    --data-urlencode "description=${DESCRIPTION}")
CREATE_CODE=$(echo "$CREATE_BODY" | tail -n 1)
CREATE_RESP=$(echo "$CREATE_BODY" | head -n -1)
if [ "$CREATE_CODE" = "201" ]; then
    echo "Release $TAG 创建成功。"
elif [ "$CREATE_CODE" = "409" ] || echo "$CREATE_RESP" | grep -q 'already exists'; then
    echo "Release $TAG 已存在，跳过创建。"
else
    echo "错误：创建 Release 失败（HTTP ${CREATE_CODE}）：" >&2
    echo "$CREATE_RESP" >&2
    exit 1
fi

# ---- 第三步：把安装包挂为 Release assets links（已存在同地址的 link 就跳过） ----
link_exists() {
    local url="$1"
    curl -sS -H "$AUTH_HEADER" "$API/projects/${CI_PROJECT_ID}/releases/${TAG}/assets/links" \
        | grep -qF "\"url\":\"$url\""
}

add_link() {
    local name="$1" url="$2"
    if link_exists "$url"; then
        echo "link 已存在，跳过：$name"
    else
        curl -sS --fail-with-body -H "$AUTH_HEADER" \
            -X POST "$API/projects/${CI_PROJECT_ID}/releases/${TAG}/assets/links" \
            --data-urlencode "name=${name}" \
            --data-urlencode "url=${url}" >/dev/null
        echo "link 已挂载：$name"
    fi
}

echo "== 挂载 assets links =="
add_link "$(basename "$DMG")" "$DMG_URL"
add_link "$(basename "$TARGZ")" "$TARGZ_URL"

echo "Release $TAG 发布完成，安装包可从项目 Releases 页长期下载。"
