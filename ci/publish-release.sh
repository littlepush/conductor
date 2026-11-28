#!/usr/bin/env bash
# publish-release: the tail of the tag pipeline; publishes the two installers as a GitLab Release (the final deliverable).
# Precondition: needs already downloaded both packaging jobs' artifacts; dist/ holds the DMG and tar.gz.
# Three steps: upload the installers (project uploads, permanent), create the Release, then attach the installers as asset links.
# The whole script is idempotent: an existing Release skips creation, an existing link skips attaching; after a fix the job can simply re-run.
set -euo pipefail

if [ -z "${RELEASE_PUSH_TOKEN:-}" ]; then
    echo "Error: the CI variable RELEASE_PUSH_TOKEN is unset; the GitLab API cannot be called." >&2
    exit 1
fi
if [ -z "${CI_COMMIT_TAG:-}" ] || [ -z "${CI_PROJECT_ID:-}" ]; then
    echo "Error: this script only runs inside a tag pipeline (CI_COMMIT_TAG or CI_PROJECT_ID missing)." >&2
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
    echo "Error: no packages under dist/ (expected one DMG and one tar.gz)." >&2
    exit 1
fi

# Parse the relative path from the upload response. Prefer jq; when the runner has no jq
# fall back to sed anchored at [,{] so the greedy match cannot hit the substring inside
# a nested "path":" value.
# The relative path always comes from the full_path field (shaped /-/project/<id>/uploads/<secret>/<name>).
# Measured on this instance (Issue #43): browsers download from the site root plus full_path; the response's
# url field is relative to the project web root and 404s, so it cannot serve as a download URL.
extract_rel_path() {
    local resp="$1" field="$2"
    if command -v jq >/dev/null 2>&1; then
        printf '%s' "$resp" | jq -r --arg f "$field" '.[$f] // empty'
    else
        printf '%s' "$resp" | sed -n "s/.*[,{]\"$field\":\"\\([^\"]*\\)\".*/\\1/p"
    fi
}

# Unified version scheme (VERSION.md): all four packages always carry the release tag version, and the Release
# component pyprojects are no longer read one by one (that step once copied stale component versions onto the Release page);
# the description is simply the tag version in one line.

api_post() {
    # Usage: api_post <endpoint> <curl args...>; prints the response body then the status code.
    curl -sS -w '\n%{http_code}' -H "$AUTH_HEADER" "$@"
}

api_post_check() {
    # Usage: api_post_check <success code> <skippable code ('-' for none)> <error description>
    #       <all api_post arguments...>
    # A skippable status prints an empty line; the caller decides what skipping means (e.g. Release already exists).
    local ok_code="$1" skip_code="$2" what="$3"
    shift 3
    local resp code body
    resp=$(api_post "$@")
    code=$(echo "$resp" | tail -n 1)
    body=$(echo "$resp" | sed '$d')
    if [ "$code" = "$skip_code" ]; then
        echo ""
        return 0
    fi
    if [ "$code" != "$ok_code" ]; then
        echo "Error: ${what} failed (HTTP ${code}):" >&2
        echo "$body" >&2
        exit 1
    fi
    echo "$body"
}

# ---- Step 1: upload the installers to project uploads (permanent, never expires like artifacts) ----
# Upload, parse the response and assemble the permanent download URL (site root plus the response's full_path).
upload_asset() {
    local file="$1"
    local resp rel_path asset_url
    resp=$(api_post_check 201 - "upload $file" \
        -F "file=@${file}" \
        "$API/projects/${CI_PROJECT_ID}/uploads")
    rel_path=$(extract_rel_path "$resp" "full_path")
    if [ -n "$rel_path" ]; then
        asset_url="${CI_SERVER_URL}${rel_path}"
    fi
    if [ -z "$asset_url" ]; then
        echo "Error: uploading $file failed without a relative path; raw response follows:" >&2
        echo "$resp" >&2
        exit 1
    fi
    echo "$asset_url"
}

echo "== upload $DMG =="
DMG_URL=$(upload_asset "$DMG")
echo "Uploaded: $DMG_URL"
echo "== upload $TARGZ =="
TARGZ_URL=$(upload_asset "$TARGZ")
echo "Uploaded: $TARGZ_URL"

# ---- Step 2: create the Release (skip quietly when it already exists) ----
DESCRIPTION=$(cat <<EOF
Conductor ${VERSION} release.

This version ships podium, baton and musical with every version definition point
synced to ${VERSION} by ci/sync-versions.sh at release time (see VERSION.md).

Installers:
- macOS (Apple Silicon): $(basename "$DMG")
- Linux (x86_64): $(basename "$TARGZ")

See the installer README or the install section of the project README.md.
EOF
)

echo "== create Release $TAG =="
CREATE_RESP=$(api_post_check 201 409 "create Release" \
    -X POST "$API/projects/${CI_PROJECT_ID}/releases" \
    --data-urlencode "tag_name=${TAG}" \
    --data-urlencode "name=${TAG}" \
    --data-urlencode "description=${DESCRIPTION}")
# 409 means the Release already exists; skip creation so the script re-runs idempotently.
if [ -z "$CREATE_RESP" ]; then
    echo "Release $TAG already exists; skipping creation."
else
    echo "Release $TAG created."
fi

# ---- Step 3: attach the installers as Release asset links (skip links that already exist) ----
link_exists() {
    local url="$1"
    curl -sS -H "$AUTH_HEADER" "$API/projects/${CI_PROJECT_ID}/releases/${TAG}/assets/links" \
        | grep -qF "\"url\":\"$url\""
}

add_link() {
    local name="$1" url="$2"
    if link_exists "$url"; then
        echo "link already exists; skipping: $name"
    else
        api_post_check 201 - "attach link ${name}" \
            -X POST "$API/projects/${CI_PROJECT_ID}/releases/${TAG}/assets/links" \
            --data-urlencode "name=${name}" \
            --data-urlencode "url=${url}" >/dev/null
        echo "link attached: $name"
    fi
}

echo "== attach asset links =="
add_link "$(basename "$DMG")" "$DMG_URL"
add_link "$(basename "$TARGZ")" "$TARGZ_URL"

echo "Release $TAG is published; the installers stay downloadable from the project Releases page."
