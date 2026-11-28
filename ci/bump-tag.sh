#!/usr/bin/env bash
# bump-tag: the local release tool. It derives the next release version, syncs every version
# definition point, commits on a dedicated release branch, merges into main through an MR, then creates the tag with glab.
# After the tag is created GitLab automatically starts the tag pipeline that packages and publishes the Release.
# The whole release chain runs no check pipelines: release branches named chore/release-
# are excluded from merge request pipelines by the .gitlab-ci.yml workflow rules, and the merge into main
# creates none (main pushes never do); only the tag triggers packaging and publishing.
# Tags are never pushed with git here; everything goes through glab (glab is configured on this machine,
# GitLab at https://code.impush.cc), so creating the tag and later pipeline queries
# share one credential set and the pipeline link comes back directly.
#
# Usage:
#   ./ci/bump-tag.sh                 # derive: latest GitLab release with the patch part bumped
#   ./ci/bump-tag.sh --minor         # derive: latest release with the minor part bumped (patch reset)
#   ./ci/bump-tag.sh 0.2.0           # use an explicitly given version
#   ./ci/bump-tag.sh --dry-run       # dry run: prechecks, version derivation and sync preview only; no commit, no tag
#   ./ci/bump-tag.sh --dry-run 0.2.0
#
# Version derivation, highest priority first:
#   1. an explicit CLI argument (optional v prefix) wins;
#   2. otherwise the latest GitLab release, bumping the part chosen by --major / --minor / --patch
#      (patch by default) and zeroing the lower parts;
#   3. with no releases at all (first release), read the root package's src/conductor/__init__.py
#      __version__ and ship it as the first release without bumping.
# One guard for every derivation path: abort when the target tag already exists.
#
# The unified version scheme (see VERSION.md): the four packages conductor / baton / podium / musical
# always carry exactly the release tag's version. After deriving the target version this script cuts the release branch from main
# chore/release-vX.Y.Z, run ci/sync-versions.sh to sync every version definition point and create the release commit
# (chore(release): vX.Y.Z), pushes it, opens the MR and squash-merges into main — the release commit and every other
# change goes through an MR, never straight onto main; the tag points at the squash merge commit.
set -euo pipefail

# Dry-run switch and bump part: --dry-run only checks and derives; --major / --minor / --patch
# pick which part of the latest release to bump (patch by default).
DRY_RUN=0
BUMP_PART="patch"
POSITIONAL=()
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=1 ;;
        --major|--minor|--patch) BUMP_PART="${arg#--}" ;;
        -*) echo "Error: unknown argument ${arg}; supported: --dry-run, --major, --minor, --patch." >&2; exit 1 ;;
        *) POSITIONAL+=("$arg") ;;
    esac
done

# Confirm glab exists and is signed in so a fully checked run cannot die at the tag step.
if ! command -v glab >/dev/null 2>&1; then
    echo "Error: glab not found; install it and sign in first." >&2
    exit 1
fi
if ! glab auth status >/dev/null 2>&1; then
    echo "Error: glab is not signed in or its credentials are invalid; run glab auth login first." >&2
    exit 1
fi

# Version syncing and the uv.lock check both need uv; verify it up front.
if ! command -v uv >/dev/null 2>&1; then
    echo "Error: uv not found (needed by ci/sync-versions.sh); install uv first." >&2
    exit 1
fi

# Parse the GitLab project path (like pushlab/conductor) from the origin remote URL,
# then encode it for the API (slashes become %2F).
REMOTE_URL=$(git remote get-url origin)
PROJECT_PATH=$(echo "$REMOTE_URL" | sed -E 's#.*[:/]([^/:]+/[^/]+)(\.git)?$#\1#; s#\.git$##')
if [ -z "$PROJECT_PATH" ]; then
    echo "Error: cannot parse the project path from the remote URL: ${REMOTE_URL}." >&2
    exit 1
fi
PROJECT_ID_ENC=$(echo "$PROJECT_PATH" | sed 's#/#%2F#g')

# Precheck 1: must be on main (the release branch is cut from main's latest commit).
CURRENT_BRANCH=$(git branch --show-current)
if [ "$CURRENT_BRANCH" != "main" ]; then
    echo "Error: current branch is ${CURRENT_BRANCH}; releases must run on main." >&2
    exit 1
fi

# Precheck 2: the working tree must be clean (no releasing on top of uncommitted changes).
if [ -n "$(git status --porcelain)" ]; then
    echo "Error: the working tree has uncommitted changes; commit or stash them before releasing." >&2
    git status --short >&2
    exit 1
fi

# Precheck 3: local main must equal origin/main (no releasing from stale code).
git fetch origin main
LOCAL_HEAD=$(git rev-parse HEAD)
REMOTE_HEAD=$(git rev-parse origin/main)
if [ "$LOCAL_HEAD" != "$REMOTE_HEAD" ]; then
    echo "Error: local main (${LOCAL_HEAD:0:12}) differs from origin/main (${REMOTE_HEAD:0:12}); pull or push first." >&2
    exit 1
fi

# Read the root package's __version__ (the root pyproject uses a dynamic version; the value lives in __init__.py).
read_root_version() {
    sed -n 's/^__version__ *= *"\([^"]*\)".*/\1/p' src/conductor/__init__.py | head -n 1
}

# Fetch the full tag history so existence guards see the real state.
git fetch --tags --force origin

NEXT_VERSION=""

if [ -n "${POSITIONAL[0]:-}" ]; then
    # Path 1: the version given explicitly on the command line (optional v prefix stripped).
    NEXT_VERSION="${POSITIONAL[0]#v}"
    if ! echo "$NEXT_VERSION" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
        echo "Error: the version must look like X.Y.Z (e.g. 0.2.0); got: ${NEXT_VERSION}." >&2
        exit 1
    fi
    echo "Using the explicitly given version: $NEXT_VERSION"
else
    # Path 2: the latest GitLab release with the chosen part bumped.
    # (the releases endpoint sorts newest first; the first entry is the latest).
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
        echo "Latest GitLab release is ${LATEST_RELEASE}; bumping the ${BUMP_PART} part gives ${NEXT_VERSION}"
    else
        # Path 3: no releases at all; fall back to the root package version as the first release, no bump.
        NEXT_VERSION=$(read_root_version)
        if [ -z "$NEXT_VERSION" ]; then
            echo "Error: GitLab has no releases and __version__ is unreadable from src/conductor/__init__.py." >&2
            exit 1
        fi
        echo "No GitLab releases yet; falling back to the root package __version__: $NEXT_VERSION"
    fi
fi

TAG="v$NEXT_VERSION"

# Guard: an existing target tag (local or remote) aborts the run; a version ships exactly once.
if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
    echo "Error: target tag $TAG already exists; a version ships exactly once." >&2
    exit 1
fi
if git ls-remote --tags origin "refs/tags/$TAG" | grep -q "$TAG"; then
    echo "Error: the remote already has tag ${TAG}; a version ships exactly once." >&2
    exit 1
fi

RELEASE_BRANCH="chore/release-$NEXT_VERSION"

# Guard: a same-named release branch on the remote means the previous release never finished; clean it up first,
# so the leftover version commit never merges into this release.
if git ls-remote --heads origin "refs/heads/$RELEASE_BRANCH" | grep -q "$RELEASE_BRANCH"; then
    echo "Error: the release branch ${RELEASE_BRANCH} already exists on the remote; the previous release may be unfinished." >&2
    echo "Delete that branch and its merge request on GitLab, then retry." >&2
    exit 1
fi

# ---- version sync + release commit + MR merge ----
if [ "$DRY_RUN" = "1" ]; then
    echo ""
    echo "(dry run) All prechecks passed; target version: ${TAG}."
    echo "(dry run) A real run would, in order:"
    echo "(dry run) 1. cut the release branch ${RELEASE_BRANCH} from main;"
    echo "(dry run) 2. run ci/sync-versions.sh, commit as chore(release): ${TAG} and push the release branch;"
    echo "(dry run) 3. open the release MR and squash-merge into main (message chore(release): ${TAG};"
    echo "          release branches skip the check pipeline and the merge into main triggers none);"
    echo "(dry run) 4. tag the merged commit ${TAG}, starting the tag pipeline."
    echo ""
    echo "(dry run) Preview of the version-sync diff (files are restored afterwards, nothing is committed):"
    ./ci/sync-versions.sh "$NEXT_VERSION" --dry-run
    exit 0
fi

git checkout -b "$RELEASE_BRANCH"
./ci/sync-versions.sh "$NEXT_VERSION"

# Guard: the prechecks guaranteed a clean tree, so any change here can only come from sync-versions;
# untracked files (?? entries) mean something unexpected; stop for a human look.
# Zero changes after the sync is equally unexpected (someone hand-edited a definition point); stop too.
if [ -z "$(git status --porcelain)" ]; then
    echo "Error: version sync produced no changes; every definition point may already be ${NEXT_VERSION}; verify manually." >&2
    git checkout main
    exit 1
fi
if git status --porcelain | grep -q '^??'; then
    echo "Error: version sync left untracked files, which this script never creates; inspect manually:" >&2
    git status --short >&2
    exit 1
fi

echo "Creating the release commit chore(release): ${TAG} and pushing the release branch ..."
git add -u
git commit -m "chore(release): ${TAG}"
git push -u origin "$RELEASE_BRANCH"

# Open the release MR. Its title becomes the squash commit message; the release branch is
# excluded from check pipelines; once created it has no pipeline and can merge directly.
echo "Opening the release merge request (${RELEASE_BRANCH} -> main) ..."
glab mr create \
    --source-branch "$RELEASE_BRANCH" \
    --target-branch main \
    --title "chore(release): ${TAG}" \
    --description "Automated release: sync every version definition point to ${NEXT_VERSION}; generated by ci/bump-tag.sh (see VERSION.md)." \
    --yes

# Look up the MR's iid through the API; the merge and status polls all use it.
MR_IID=$(glab api "projects/$PROJECT_ID_ENC/merge_requests?source_branch=$RELEASE_BRANCH&state=opened&order_by=created_at&sort=desc" \
    | sed -n 's/.*"iid" *: *\([0-9]*\).*/\1/p' | head -n 1)
if [ -z "$MR_IID" ]; then
    echo "Error: the merge request was created but its iid is unknown; check GitLab manually:" >&2
    echo "  https://code.impush.cc/${PROJECT_PATH}/-/merge_requests" >&2
    exit 1
fi

# GitLab computes mergeability asynchronously; for the first seconds merge_status is
# checking and the merge endpoint returns 422 "Branch cannot be merged"; poll until it settles.
for _ in $(seq 1 24); do
    MERGE_STATUS=$(glab api "projects/$PROJECT_ID_ENC/merge_requests/$MR_IID" \
        | grep -oE '"merge_status" *: *"[a-z_]+"' | head -n 1 | sed 's/.*: *"//; s/"$//')
    if [ -n "$MERGE_STATUS" ] && [ "$MERGE_STATUS" != "checking" ] && [ "$MERGE_STATUS" != "unset" ]; then
        break
    fi
    sleep 5
done

# Merge: retry the occasional 422 a few times (10 seconds apart); only a final failure aborts and keeps the scene.
echo "Squash-merging release merge request !${MR_IID} ..."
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
    echo "Error: the merge failed after 5 retries; last output:" >&2
    echo "${MERGE_OUTPUT}" >&2
    echo "The release branch ${RELEASE_BRANCH} is kept for manual recovery:" >&2
    echo "  https://code.impush.cc/${PROJECT_PATH}/-/merge_requests/${MR_IID}" >&2
    exit 1
fi

# The squash merge completes asynchronously; poll for the outcome (up to 2 minutes).
# Take the JSON's first "state": the MR's own state comes first while nested objects
# (reviewers and the like) carry their own state fields; a greedy tail match grabs a nested "active"
# and reports a merged MR as unmerged (actually seen in !198).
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
    echo "Error: the release merge request did not merge (state: ${MR_STATE:-unknown}); check manually:" >&2
    echo "  https://code.impush.cc/${PROJECT_PATH}/-/merge_requests/${MR_IID}" >&2
    exit 1
fi
echo "The release merge request is merged into main."

# After the merge, fast-forward local main to the squash commit and delete the local release branch;
# The tag points at the merge commit (version and code share one commit, readable straight from git log).
git checkout main
git pull --ff-only origin main
LOCAL_HEAD=$(git rev-parse HEAD)
git branch -D "$RELEASE_BRANCH"

# Create the tag on GitLab through glab, pointing at the squash merge commit,
# so the tag's content exactly matches the checked, version-synced code.
echo "Creating tag ${TAG} through glab (pointing at ${LOCAL_HEAD:0:12}) ..."
CREATE_RESPONSE=$(glab api \
    --method POST \
    -f "tag_name=$TAG" \
    -f "ref=$LOCAL_HEAD" \
    -f "message=release $NEXT_VERSION" \
    "projects/$PROJECT_ID_ENC/repository/tags")

# Parse the returned commit id and confirm the tag landed on the intended commit.
CREATED_COMMIT=$(echo "$CREATE_RESPONSE" | sed -n 's/.*"commit"[^{]*{.*"id" *: *"\([0-9a-f]\{40\}\)".*/\1/p')
if [ -n "$CREATED_COMMIT" ] && [ "$CREATED_COMMIT" != "$LOCAL_HEAD" ]; then
    echo "Error: tag ${TAG} landed on ${CREATED_COMMIT:0:12}, expected ${LOCAL_HEAD:0:12}; check manually." >&2
    exit 1
fi
echo "Tag ${TAG} created."

# Poll until GitLab starts this tag's pipeline; wait at most 2 minutes.
echo "Waiting for the tag pipeline to start ..."
PIPELINE_JSON=""
for _ in $(seq 1 24); do
    PIPELINE_JSON=$(glab api "projects/$PROJECT_ID_ENC/pipelines?ref=$TAG" || true)
    if [ -n "$PIPELINE_JSON" ] && [ "$PIPELINE_JSON" != "[]" ]; then
        break
    fi
    sleep 5
done

if [ -z "$PIPELINE_JSON" ] || [ "$PIPELINE_JSON" = "[]" ]; then
    echo "Warning: the tag pipeline did not start within 2 minutes; check the GitLab tags page."
    exit 0
fi

PIPELINE_ID=$(echo "$PIPELINE_JSON" | sed -n 's/.*"id" *: *\([0-9]*\).*/\1/p' | head -n 1)
PIPELINE_URL=$(echo "$PIPELINE_JSON" | sed -n 's/.*"web_url" *: *"\([^"]*\)".*/\1/p' | head -n 1)
echo "Tag pipeline started: $PIPELINE_URL"

# Keep printing the pipeline status until it ends (watched for at most 30 minutes).
STATUS=""
for _ in $(seq 1 120); do
    STATUS=$(glab api "projects/$PROJECT_ID_ENC/pipelines/$PIPELINE_ID" \
        | sed -n 's/.*"status" *: *"\([a-z_]*\)".*/\1/p' | head -n 1)
    echo "Pipeline status: ${STATUS:-unknown}"
    case "$STATUS" in
        success|failed|canceled|skipped) break ;;
    esac
    sleep 15
done

if [ "$STATUS" = "success" ]; then
    echo "The ${TAG} pipeline fully passed; the release is published."
else
    echo "The ${TAG} pipeline did not succeed (status: ${STATUS:-unknown}); open the link for the failure: $PIPELINE_URL" >&2
    exit 1
fi
