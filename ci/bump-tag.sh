#!/usr/bin/env bash
# bump-tag：本地发版工具——推导下一个发布版本号，统一仓库全部版本定义点，
# 在独立发版分支上生成发版提交、经 MR 合入 main，然后用 glab 在 GitLab 上创建 tag。
# tag 创建成功后，GitLab 会自动启动 tag 流水线打包并发布 Release。
# 整条发版链路不触发任何检查流水线：chore/release- 开头的发版分支在
# .gitlab-ci.yml 的 workflow 规则里被排除在合并请求流水线之外，合入 main 也不
# 创建流水线（main 的 push 本来就不创建流水线），只有创建 tag 才触发打包发布。
# 本脚本不直接用 git push 推 tag，统一走 glab（本机已配置 glab，
# GitLab 地址 https://code.impush.cc），这样 tag 的创建与后续流水线查询
# 都用同一套凭据，也方便直接拿到流水线链接。
#
# 用法：
#   ./ci/bump-tag.sh                 # 自动推导：GitLab 最新 release 的 patch 位加一
#   ./ci/bump-tag.sh --minor         # 自动推导：最新 release 的 minor 位加一（patch 归零）
#   ./ci/bump-tag.sh 0.2.0           # 显式指定版本
#   ./ci/bump-tag.sh --dry-run       # 干跑：只做前置检查、版本推导与版本统一预览，不提交不打 tag
#   ./ci/bump-tag.sh --dry-run 0.2.0
#
# 版本推导顺序（从高到低）：
#   1. 命令行参数有值（可带 v 前缀）就直接使用；
#   2. 否则取 GitLab releases 里最新的版本，按 --major / --minor / --patch
#      （默认 patch）指定的位加一，更低的位归零；
#   3. 一个 release 都没有（首次发版）时，读根包 src/conductor/__init__.py 的
#      __version__ 直接作为第一个发布版本，不做加一。
# 任何路径推出目标 tag 后统一守卫：tag 已存在就报错退出。
#
# 统一版本方案（详见 VERSION.md）：conductor / baton / podium / musical 四个包的
# 版本号永远等于发布 tag 版本。本脚本推出目标版本后，从 main 拉发版分支
# chore/release-vX.Y.Z，调 ci/sync-versions.sh 统一全部版本定义点并生成发版提交
# （chore(release): vX.Y.Z），推送后创建 MR 并 squash 合入 main——发版提交和其他
# 变更一样走 MR，不直接落在 main；tag 打在 squash 合入后的提交上。
set -euo pipefail

# 干跑开关与升级位：--dry-run 只做检查和推导；--major / --minor / --patch
# 指定从最新 release 起加哪一位（默认 patch）
DRY_RUN=0
BUMP_PART="patch"
POSITIONAL=()
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=1 ;;
        --major|--minor|--patch) BUMP_PART="${arg#--}" ;;
        -*) echo "错误：未知参数 ${arg}，支持的参数：--dry-run、--major、--minor、--patch。" >&2; exit 1 ;;
        *) POSITIONAL+=("$arg") ;;
    esac
done

# 确认 glab 可用且已登录，避免检查全过之后才在创建 tag 这一步失败
if ! command -v glab >/dev/null 2>&1; then
    echo "错误：找不到 glab 命令，请先安装并登录 glab。" >&2
    exit 1
fi
if ! glab auth status >/dev/null 2>&1; then
    echo "错误：glab 未登录或凭据无效，请先执行 glab auth login。" >&2
    exit 1
fi

# 版本统一与 uv.lock 检查都要用 uv，提前确认
if ! command -v uv >/dev/null 2>&1; then
    echo "错误：找不到 uv 命令（ci/sync-versions.sh 需要），请先安装 uv。" >&2
    exit 1
fi

# 从 origin 的远端地址解析 GitLab 项目路径（形如 pushlab/conductor），
# 再转成 API 需要的编码形式（斜杠转 %2F）
REMOTE_URL=$(git remote get-url origin)
PROJECT_PATH=$(echo "$REMOTE_URL" | sed -E 's#.*[:/]([^/:]+/[^/]+)(\.git)?$#\1#; s#\.git$##')
if [ -z "$PROJECT_PATH" ]; then
    echo "错误：无法从远端地址解析出项目路径：${REMOTE_URL}。" >&2
    exit 1
fi
PROJECT_ID_ENC=$(echo "$PROJECT_PATH" | sed 's#/#%2F#g')

# 前置检查一：必须在 main 分支（发版从 main 的最新提交拉发版分支）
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

# 读根包的 __version__（根 pyproject 是 dynamic version，版本只写在 __init__.py）
read_root_version() {
    sed -n 's/^__version__ *= *"\([^"]*\)".*/\1/p' src/conductor/__init__.py | head -n 1
}

# 拉全量 tag 历史，保证 tag 已存在等守卫基于完整历史
git fetch --tags --force origin

NEXT_VERSION=""

if [ -n "${POSITIONAL[0]:-}" ]; then
    # 路径一：命令行参数显式指定版本（去掉可选的 v 前缀）
    NEXT_VERSION="${POSITIONAL[0]#v}"
    if ! echo "$NEXT_VERSION" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
        echo "错误：版本号格式应为 X.Y.Z（如 0.2.0），收到：${NEXT_VERSION}。" >&2
        exit 1
    fi
    echo "使用显式指定的版本：$NEXT_VERSION"
else
    # 路径二：查 GitLab releases 取最新的版本号，按指定升级位加一
    # （releases 接口默认按发布时间倒序，第一条就是最新）
    LATEST_RELEASE=$(glab api "projects/$PROJECT_ID_ENC/releases?per_page=1" \
        | sed -n 's/.*"tag_name" *: *"\([^"]*\)".*/\1/p' | head -n 1)
    if [ -n "$LATEST_RELEASE" ]; then
        BASE="${LATEST_RELEASE#v}"
        MAJOR=$(echo "$BASE" | cut -d. -f1)
        MINOR=$(echo "$BASE" | cut -d. -f2)
        PATCH=$(echo "$BASE" | cut -d. -f3)
        case "$BUMP_PART" in
            major) NEXT_VERSION="$((MAJOR + 1)).0.0" ;;
            minor) NEXT_VERSION="$MAJOR.$((MINOR + 1)).0" ;;
            patch) NEXT_VERSION="$MAJOR.$MINOR.$((PATCH + 1))" ;;
        esac
        echo "GitLab 最新 release 是 ${LATEST_RELEASE}，${BUMP_PART} 位加一得：${NEXT_VERSION}"
    else
        # 路径三：没有任何 release，回退用根包版本号当第一个发布版本，不做加一
        NEXT_VERSION=$(read_root_version)
        if [ -z "$NEXT_VERSION" ]; then
            echo "错误：GitLab 上没有任何 release，且 src/conductor/__init__.py 里读不到 __version__。" >&2
            exit 1
        fi
        echo "GitLab 上没有任何 release，回退使用根包 __version__：$NEXT_VERSION"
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

RELEASE_BRANCH="chore/release-$NEXT_VERSION"

# 守卫：远端已有同名发版分支，说明上一次发版没走完，先人工清理再重试，
# 避免把上一次残留的版本提交合进这一次的发版
if git ls-remote --heads origin "refs/heads/$RELEASE_BRANCH" | grep -q "$RELEASE_BRANCH"; then
    echo "错误：远端已存在发版分支 ${RELEASE_BRANCH}，上一次发版可能没有走完。" >&2
    echo "请先在 GitLab 上删除该分支与对应的 MR，确认无误后再重试。" >&2
    exit 1
fi

# ---- 版本统一 + 发版提交 + MR 合入 ----
if [ "$DRY_RUN" = "1" ]; then
    echo ""
    echo "（干跑）前置检查全部通过，目标版本：${TAG}。"
    echo "（干跑）实际执行时将依次："
    echo "（干跑）1. 从 main 拉发版分支 ${RELEASE_BRANCH}；"
    echo "（干跑）2. 调 ci/sync-versions.sh 统一版本，以 chore(release): ${TAG} 提交并推送发版分支；"
    echo "（干跑）3. 创建发版 MR 并 squash 合入 main（合入信息 chore(release): ${TAG}；"
    echo "        发版分支不触发检查流水线，合入 main 也不触发流水线）；"
    echo "（干跑）4. 在合入提交上创建 tag ${TAG}，触发 tag 流水线。"
    echo ""
    echo "（干跑）下面预览版本统一将产生的改动（展示后恢复文件，不提交）："
    ./ci/sync-versions.sh "$NEXT_VERSION" --dry-run
    exit 0
fi

git checkout -b "$RELEASE_BRANCH"
./ci/sync-versions.sh "$NEXT_VERSION"

# 守卫：前置检查已保证工作区干净，这里出现的改动只能来自 sync-versions；
# 出现未跟踪文件（?? 开头）说明有预料外的情况，停下人工看；
# 版本统一后没有任何改动也不符合预期（说明版本定义点被手动改过），同样停下
if [ -z "$(git status --porcelain)" ]; then
    echo "错误：版本统一后没有任何改动，版本定义点可能已经全部是 ${NEXT_VERSION}，请人工确认。" >&2
    git checkout main
    exit 1
fi
if git status --porcelain | grep -q '^??'; then
    echo "错误：版本统一后出现了未跟踪文件，不是本脚本预期的改动，请人工检查：" >&2
    git status --short >&2
    exit 1
fi

echo "正在生成发版提交 chore(release): ${TAG} 并推送到发版分支 ..."
git add -u
git commit -m "chore(release): ${TAG}"
git push -u origin "$RELEASE_BRANCH"

# 创建发版 MR。标题就是 squash 合入后的提交信息；发版分支被 .gitlab-ci.yml
# 排除在检查流水线之外，创建后没有任何流水线，可以直接合入
echo "正在创建发版 MR（${RELEASE_BRANCH} -> main）..."
glab mr create \
    --source-branch "$RELEASE_BRANCH" \
    --target-branch main \
    --title "chore(release): ${TAG}" \
    --description "自动发版：统一全部版本定义点到 ${NEXT_VERSION}，由 ci/bump-tag.sh 生成（方案见 VERSION.md）。" \
    --yes

# 从 API 查出这个 MR 的 iid，后续合入与状态轮询都用它
MR_IID=$(glab api "projects/$PROJECT_ID_ENC/merge_requests?source_branch=$RELEASE_BRANCH&state=opened&order_by=created_at&sort=desc" \
    | sed -n 's/.*"iid" *: *\([0-9]*\).*/\1/p' | head -n 1)
if [ -z "$MR_IID" ]; then
    echo "错误：MR 已创建但查不到 iid，请到 GitLab 上人工确认：" >&2
    echo "  https://code.impush.cc/${PROJECT_PATH}/-/merge_requests" >&2
    exit 1
fi

# GitLab 在 MR 创建后异步计算可合入状态，刚创建的头几秒里 merge_status 是
# checking，此时调合入接口会返回 422 "Branch cannot be merged"，先轮询等它算完
for _ in $(seq 1 24); do
    MERGE_STATUS=$(glab api "projects/$PROJECT_ID_ENC/merge_requests/$MR_IID" \
        | grep -oE '"merge_status" *: *"[a-z_]+"' | head -n 1 | sed 's/.*: *"//; s/"$//')
    if [ -n "$MERGE_STATUS" ] && [ "$MERGE_STATUS" != "checking" ] && [ "$MERGE_STATUS" != "unset" ]; then
        break
    fi
    sleep 5
done

# 合入：偶发的 422 做几次重试（每次间隔 10 秒），仍失败才报错保留现场
echo "正在 squash 合入发版 MR !${MR_IID} ..."
MERGE_OUTPUT=""
MERGED_OK=0
for _ in $(seq 1 5); do
    if MERGE_OUTPUT=$(glab mr merge "$MR_IID" --squash --remove-source-branch \
            -m "chore(release): ${TAG}" --yes 2>&1); then
        MERGED_OK=1
        break
    fi
    sleep 10
done
if [ "$MERGED_OK" != "1" ]; then
    echo "错误：MR 合入失败（重试 5 次仍失败），最后输出：" >&2
    echo "${MERGE_OUTPUT}" >&2
    echo "发版分支 ${RELEASE_BRANCH} 已保留，请人工处理：" >&2
    echo "  https://code.impush.cc/${PROJECT_PATH}/-/merge_requests/${MR_IID}" >&2
    exit 1
fi

# squash 合入是异步完成的，轮询确认合入结果（最多 2 分钟）。
# 注意必须取 JSON 里第一个 "state"：MR 自己的 state 排在最前，后面嵌套对象
# （reviewer 等）还带别的 state 字段；用贪婪匹配取尾部会抓到嵌套的 "active"，
# 明明已合入也误报成没合入（!198 实际发生）
MR_STATE=""
for _ in $(seq 1 12); do
    MR_STATE=$(glab api "projects/$PROJECT_ID_ENC/merge_requests/$MR_IID" \
        | grep -oE '"state" *: *"[a-z_]+"' | head -n 1 | sed 's/.*: *"//; s/"$//')
    if [ "$MR_STATE" = "merged" ]; then
        break
    fi
    sleep 10
done
if [ "$MR_STATE" != "merged" ]; then
    echo "错误：发版 MR 没有合入（状态：${MR_STATE:-未知}），请人工检查：" >&2
    echo "  https://code.impush.cc/${PROJECT_PATH}/-/merge_requests/${MR_IID}" >&2
    exit 1
fi
echo "发版 MR 已合入 main。"

# 合入后把本地 main 更新到 squash 合入提交，删除本地发版分支；
# tag 打在这个合入提交上（版本号与对应代码在同一个提交里，git log 直接可读）
git checkout main
git pull --ff-only origin main
LOCAL_HEAD=$(git rev-parse HEAD)
git branch -D "$RELEASE_BRANCH"

# 用 glab 在 GitLab 上创建 tag：挂在 squash 合入提交上，
# 保证 tag 内容与刚检查过、刚统一过版本的代码完全一致
echo "正在通过 glab 创建 tag ${TAG}（指向 ${LOCAL_HEAD:0:12}）..."
CREATE_RESPONSE=$(glab api \
    --method POST \
    -f "tag_name=$TAG" \
    -f "ref=$LOCAL_HEAD" \
    -f "message=release $NEXT_VERSION" \
    "projects/$PROJECT_ID_ENC/repository/tags")

# 解析返回里的 commit id，确认 tag 确实打在了目标提交上
CREATED_COMMIT=$(echo "$CREATE_RESPONSE" | sed -n 's/.*"commit"[^{]*{.*"id" *: *"\([0-9a-f]\{40\}\)".*/\1/p')
if [ -n "$CREATED_COMMIT" ] && [ "$CREATED_COMMIT" != "$LOCAL_HEAD" ]; then
    echo "错误：tag ${TAG} 创建在了 ${CREATED_COMMIT:0:12}，与预期的 ${LOCAL_HEAD:0:12} 不一致，请人工检查。" >&2
    exit 1
fi
echo "tag ${TAG} 创建成功。"

# 轮询等待 GitLab 为这个 tag 启动流水线，最多等 2 分钟
echo "等待 tag 流水线启动..."
PIPELINE_JSON=""
for _ in $(seq 1 24); do
    PIPELINE_JSON=$(glab api "projects/$PROJECT_ID_ENC/pipelines?ref=$TAG" || true)
    if [ -n "$PIPELINE_JSON" ] && [ "$PIPELINE_JSON" != "[]" ]; then
        break
    fi
    sleep 5
done

if [ -z "$PIPELINE_JSON" ] || [ "$PIPELINE_JSON" = "[]" ]; then
    echo "警告：2 分钟内没有等到 tag 流水线，请去 GitLab 的 tags 页面确认。"
    exit 0
fi

PIPELINE_ID=$(echo "$PIPELINE_JSON" | sed -n 's/.*"id" *: *\([0-9]*\).*/\1/p' | head -n 1)
PIPELINE_URL=$(echo "$PIPELINE_JSON" | sed -n 's/.*"web_url" *: *"\([^"]*\)".*/\1/p' | head -n 1)
echo "tag 流水线已启动：$PIPELINE_URL"

# 持续打印流水线状态，直到结束（最多盯 30 分钟）
STATUS=""
for _ in $(seq 1 120); do
    STATUS=$(glab api "projects/$PROJECT_ID_ENC/pipelines/$PIPELINE_ID" \
        | sed -n 's/.*"status" *: *"\([a-z_]*\)".*/\1/p' | head -n 1)
    echo "流水线状态：${STATUS:-未知}"
    case "$STATUS" in
        success|failed|canceled|skipped) break ;;
    esac
    sleep 15
done

if [ "$STATUS" = "success" ]; then
    echo "tag ${TAG} 流水线全部通过，Release 已发布。"
else
    echo "tag ${TAG} 流水线未成功（状态：${STATUS:-未知}），请打开链接查看失败原因：$PIPELINE_URL" >&2
    exit 1
fi
