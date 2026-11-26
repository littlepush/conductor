#!/bin/bash
# macOS code-signing and notarization tool for Conductor.
#
# build-app.sh delegates all signing and notarization work to this script. This
# script can also check the environment (doctor), resolve the effective mode
# (mode), or sign and notarize existing artifacts.
#
# Credential setup is performed once and nothing is stored in the repository.
# See the signing and notarization setup section in stand/README for full steps.
#   - Developer ID Application certificate: use the web CSR process. Xcode's
#     Manage Certificates action uses the old Sub-CA, whose certificates stop
#     working on 2027-02-01. Generate a CSR with openssl or Keychain Access and
#     keep the private key in the login keychain. On developer.apple.com, open
#     Certificates, select + and Developer ID Application, upload the CSR, and
#     select Developer ID Certification Authority (G2). Download the .cer and
#     import it with:
#       security import <cer> -k ~/Library/Keychains/login.keychain-db
#     Do not double-click the .cer because that imports it into the system
#     keychain separately from its private key.
#   - Noninteractive signing authorization requires both steps below:
#     1. read -s KP && security set-key-partition-list -S apple-tool:,apple: \
#          -s -k "$KP" ~/Library/Keychains/login.keychain-db
#        read -s keeps the password out of shell history.
#     2. In an interactive terminal, codesign any temporary binary and select
#        Always Allow in the prompt.
#     SSH and CI sessions can sign noninteractively only after both steps. A
#     failure in either step produces errSecInternalComponent.
#   - Notarization credentials: after creating an API key in App Store Connect:
#     xcrun notarytool store-credentials conductor-notary --key <.p8> --key-id <KeyID> --issuer <IssuerID>
#
# Store temporary notarization archives and doctor probes in $HOME/.agents/tmp/.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAND_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${STAND_ROOT}/.." && pwd)"
: "${HOME:?HOME must be set}"
TMP_BASE="${HOME}/.agents/tmp"
NOTARY_PROFILE="${CONDUCTOR_NOTARY_PROFILE:-conductor-notary}"
LOGIN_KEYCHAIN="${HOME}/Library/Keychains/login.keychain-db"

die() {
    echo "Error: $*" >&2
    exit 1
}

usage() {
    cat <<'EOF'
Usage: sign-notarize.sh <command> [arguments]

Code-sign and notarize Conductor for macOS. build-app.sh delegates its signing
and notarization stages to this script. The commands can also run independently.

Commands:
  doctor                     Check the Developer ID identity (login keychain,
                             uniqueness, current chain, and a real signing
                             test), notarization tools, and credentials. Print
                             PASS or MISSING for each item and return nonzero
                             when any item is missing.
  mode                       Print the effective signing mode (developer-id or
                             ad-hoc) for build-app.sh. Print the reason for an
                             automatic fallback to stderr.
  sign-app <app-directory>   Sign every Mach-O in the .app with Developer ID
                             and a timestamp, sign the outer bundle, then run
                             --deep --strict verification and nested checks.
  notarize-staple <app-directory>
                             Zip and submit the .app, print the log if rejected,
                             staple the ticket, and run stapler validate.
  sign-dmg <dmg-path>        Sign a DMG with a detached signature and timestamp.
                             A DMG does not require hardened runtime.
  notarize-dmg <dmg-path>    Submit the DMG, print the log if rejected, staple
                             the ticket, and run stapler validate.

Environment variables:
  CONDUCTOR_SIGN_MODE       Signing mode. Default: auto.
    auto                    Use the complete developer-id process when the
                            identity and notarization credentials are available;
                            otherwise use ad-hoc signing and print the reason.
    developer-id            Intended for CI. Fail immediately if the identity
                            or notarization credentials are missing. An unsigned
                            or signed-but-not-notarized artifact cannot enter a
                            release.
    ad-hoc                  Force ad-hoc signing for local builds and debugging.
  CONDUCTOR_SIGN_IDENTITY   Signing identity. By default, detect the only
                            Developer ID Application identity in the keychain.
                            Multiple matches are an error because choosing the
                            wrong certificate causes notarization to fail. A
                            full certificate name or SHA-1 hash is accepted.
  CONDUCTOR_NOTARY_PROFILE  notarytool keychain profile. Default: conductor-notary.

Examples:
  stand/scripts/sign-notarize.sh doctor                                # check the environment
  stand/scripts/sign-notarize.sh mode                                  # print the effective mode
  stand/scripts/sign-notarize.sh sign-app stand/dist/Conductor.app     # sign the .app
  stand/scripts/sign-notarize.sh notarize-staple stand/dist/Conductor.app
  stand/scripts/sign-notarize.sh sign-dmg stand/dist/Conductor-<version>-macos-<arch>.dmg
  stand/scripts/sign-notarize.sh notarize-dmg stand/dist/Conductor-<version>-macos-<arch>.dmg
EOF
}

# ---------------------------------------------------------------------------
# Shared identity detection and credential checks
# ---------------------------------------------------------------------------

# Resolve the signing identity. Return an explicitly set CONDUCTOR_SIGN_IDENTITY
# unchanged; otherwise detect it. Exit status 0 means one identity is available,
# 1 means no Developer ID Application identity was found and stdout is empty,
# and 2 means multiple identities matched. In the last case, print cleanup
# instructions to stderr instead of selecting the first certificate.
resolve_identity() {
    if [[ -n "${CONDUCTOR_SIGN_IDENTITY:-}" ]]; then
        printf '%s\n' "${CONDUCTOR_SIGN_IDENTITY}"
        return 0
    fi
    local matches count
    matches="$(security find-identity -v -p codesigning 2>/dev/null | grep 'Developer ID Application' || true)"
    if [[ -z "$matches" ]]; then
        return 1
    fi
    count="$(printf '%s\n' "$matches" | grep -c .)"
    if [[ "$count" -gt 1 ]]; then
        echo "Error: the keychain contains ${count} Developer ID Application identities. Automatic selection is unsafe because choosing the first may select the wrong certificate and cause notarization to fail:" >&2
        printf '%s\n' "$matches" | sed 's/^/       /' >&2
        echo "Remove old certificates or set CONDUCTOR_SIGN_IDENTITY to a full certificate name or SHA-1 hash." >&2
        return 2
    fi
    # A find-identity line looks like: 1) 44C6DD61… "Developer ID Application: NAME (TEAM)"
    printf '%s\n' "$matches" | sed -E 's/^ *[0-9]+\) ([0-9A-Fa-f]+) .*/\1/'
}

# Like resolve_identity, but print an actionable error and exit on failure.
# resolve_identity already reports multiple matches, so preserve exit status 2.
require_identity() {
    local identity rc=0
    identity="$(resolve_identity)" || rc=$?
    if [[ "$rc" -eq 2 ]]; then
        exit 2
    fi
    if [[ "$rc" -ne 0 ]]; then
        die "No Developer ID Application identity was found in the keychain. Create one by uploading a CSR at developer.apple.com > Certificates > + > Developer ID Application and select Developer ID Certification Authority (G2). Xcode Manage Certificates uses the old Sub-CA, whose certificates stop working on 2027-02-01. Download the .cer and run security import <cer> -k ~/Library/Keychains/login.keychain-db, or set CONDUCTOR_SIGN_IDENTITY to an existing certificate name or SHA-1 hash."
    fi
    printf '%s\n' "$identity"
}

# Treat a successful notarytool history request as proof that a profile works.
notary_profile_ok() {
    xcrun notarytool history --keychain-profile "$1" >/dev/null 2>&1
}

# Like notary_profile_ok, but report the next action and exit on failure.
require_notary() {
    if ! notary_profile_ok "$NOTARY_PROFILE"; then
        die "Notarization profile ${NOTARY_PROFILE} is unavailable because notarytool history failed. Create a Developer API key in App Store Connect under Users and Access > Integrations, then run xcrun notarytool store-credentials ${NOTARY_PROFILE} --apple-id <AppleID> --team-id <TeamID> --password <app-specific-password>. See xcrun notarytool store-credentials --help for API-key authentication."
    fi
}

# Convert an identity argument (SHA-1 hash or full name) to a readable label.
describe_identity() {
    local id="$1" name=""
    if [[ "$id" =~ ^[0-9A-Fa-f]{40}$ ]]; then
        # -w matches the complete 40-character hash, not a longer value with
        # the same prefix.
        name="$(security find-identity -v -p codesigning 2>/dev/null | grep -w "$id" \
            | sed -E 's/^ *[0-9]+\) [0-9A-Fa-f]+ "(.*)"$/\1/' || true)"
    fi
    if [[ -n "$name" ]]; then
        printf '%s (SHA-1 %s)\n' "$name" "$id"
    else
        printf '%s\n' "$id"
    fi
}

# ---------------------------------------------------------------------------
# doctor: inspect the environment and return nonzero when anything is missing.
# ---------------------------------------------------------------------------
# Certificate creation instructions from Issue #61 section 7.2 revision,
# section 8.1 step 1: use the web CSR process and select the G2 intermediate.
# Xcode Manage Certificates uses the old Sub-CA, whose certificates stop
# working on 2027-02-01, so the instructions explicitly exclude that method.
hint_create_cert() {
    echo "     Next: create the certificate through the web CSR process. Generate a CSR with openssl or Keychain Access"
    echo "     Certificate Assistant and keep the private key in the login keychain. Open developer.apple.com > Certificates"
    echo "     > + > Developer ID Application, upload the CSR, and select Developer ID Certification Authority (G2)."
    echo "     Download the .cer and run security import <cer> -k ~/Library/Keychains/login.keychain-db. Do not double-click"
    echo "     the .cer because that imports it into the system keychain separately from its private key."
    echo "     Xcode Manage Certificates uses the old Sub-CA, whose certificates stop working on 2027-02-01. If you created"
    echo "     an old certificate with Xcode, remove both the local certificate and its Apple record (limit: five)."
}

# Noninteractive signing requires both authorization steps. Setting only the
# partition list still causes errSecInternalComponent in SSH and CI sessions.
hint_grant_signing() {
    echo "     Next: complete both authorization steps once."
    echo "     Step 1: read -s KP && security set-key-partition-list -S apple-tool:,apple: -s -k \"\$KP\" ~/Library/Keychains/login.keychain-db"
    echo "             read -s keeps the password out of shell history."
    echo "     Step 2: in an interactive terminal, codesign any temporary binary, enter the login password, and select Always Allow."
}

cmd_doctor() {
    [[ $# -eq 0 ]] || die "doctor does not accept arguments."
    local pass_count=0 fail_count=0

    ok() {
        echo "[PASS] $*"
        pass_count=$((pass_count + 1))
    }
    miss() {
        echo "[MISSING] $*"
        fail_count=$((fail_count + 1))
    }

    echo "==> Checking the signing and notarization environment (doctor)"
    echo "    Notarization profile: ${NOTARY_PROFILE} (override with CONDUCTOR_NOTARY_PROFILE)"

    # List Developer ID Application identities with private keys across the
    # complete keychain search path.
    local all_matches dev_id_count=0 identity_hash="" identity_name=""
    all_matches="$(security find-identity -v -p codesigning 2>/dev/null | grep 'Developer ID Application' || true)"
    if [[ -n "$all_matches" ]]; then
        dev_id_count="$(printf '%s\n' "$all_matches" | grep -c .)"
    fi
    if [[ "$dev_id_count" -eq 1 ]]; then
        identity_hash="$(printf '%s\n' "$all_matches" | sed -E 's/^ *[0-9]+\) ([0-9A-Fa-f]+) .*/\1/')"
        identity_name="$(printf '%s\n' "$all_matches" | sed -E 's/^ *[0-9]+\) [0-9A-Fa-f]+ "(.*)"$/\1/')"
    fi

    # 1. The certificate is in the login keychain as required by design section 4.6.
    if [[ -n "$(security find-identity -v -p codesigning "$LOGIN_KEYCHAIN" 2>/dev/null | grep 'Developer ID Application' || true)" ]]; then
        ok "1. Developer ID identity is in the login keychain (${LOGIN_KEYCHAIN})"
    else
        miss "1. No Developer ID identity was found in the login keychain (${LOGIN_KEYCHAIN})"
        hint_create_cert
    fi

    # 2. The Developer ID identity must be unique for safe automatic detection.
    case "$dev_id_count" in
        1)
            ok "2. Developer ID identity is unique: ${identity_name}"
            ;;
        0)
            miss "2. No Developer ID Application identity was found in the keychain search path"
            hint_create_cert
            ;;
        *)
            miss "2. The keychain contains ${dev_id_count} Developer ID Application identities; automatic detection may select the wrong certificate:"
            printf '%s\n' "$all_matches" | sed 's/^/       /'
            echo "     Next: remove expired certificates in Keychain Access, or set CONDUCTOR_SIGN_IDENTITY to a full certificate name or SHA-1 hash."
            ;;
    esac

    # Checks 3 and 4 require exactly one identity.
    if [[ "$dev_id_count" -eq 1 ]]; then
        # 3. The current certificate chain has a G2 issuer or expires after
        # 2027-02-01. Either condition passes this check.
        local cert_pem issuer_line enddate_line
        cert_pem="$(security find-certificate -a -Z -p -c 'Developer ID Application' 2>/dev/null \
            | awk -v want="$identity_hash" '/^SHA-1 hash:/ { keep = ($3 == want); next } keep { print }' || true)"
        issuer_line="$(printf '%s' "$cert_pem" | openssl x509 -noout -issuer 2>/dev/null | sed 's/^issuer=//' || true)"
        enddate_line="$(printf '%s' "$cert_pem" | openssl x509 -noout -enddate 2>/dev/null | sed 's/^notAfter=//' || true)"

        local g2_ok=no date_ok=no checkend=1 target_epoch
        [[ "$issuer_line" == *G2* ]] && g2_ok=yes
        if [[ -n "$cert_pem" ]]; then
            target_epoch="$(date -j -f '%Y-%m-%d %H:%M:%S' '2027-02-01 00:00:00' '+%s' 2>/dev/null || echo 0)"
            checkend=$(( target_epoch - $(date +%s) ))
            # -checkend accepts the number of seconds for which the certificate
            # must remain valid. Use one second after 2027-02-01.
            if [[ "$checkend" -lt 1 ]]; then
                checkend=1
            fi
            if printf '%s' "$cert_pem" | openssl x509 -checkend "$checkend" -noout >/dev/null 2>&1; then
                date_ok=yes
            fi
        fi

        if [[ "$g2_ok" = yes ]]; then
            ok "3. Certificate uses the current chain (issuer contains G2): ${issuer_line}"
        elif [[ "$date_ok" = yes ]]; then
            ok "3. Certificate expires after 2027-02-01 and is treated as current: ${enddate_line}"
        else
            miss "3. Certificate is not current: the issuer does not contain G2 and the expiration is not after 2027-02-01 (issuer: ${issuer_line:-unavailable}; expiration: ${enddate_line:-unavailable})"
            echo "     Next: remove this old-chain certificate from the local keychain and Apple records, then recreate it with the web CSR and G2 process below:"
            hint_create_cert
        fi

        # 4. Sign a small binary because static checks cannot verify private-key
        # access or noninteractive authorization.
        local probe_dir
        mkdir -p "$TMP_BASE"
        probe_dir="$(mktemp -d "${TMP_BASE}/doctor-probe.XXXXXX")"
        if cp /usr/bin/true "${probe_dir}/probe" 2>/dev/null \
            && codesign --force --options runtime --timestamp --sign "$identity_hash" "${probe_dir}/probe" >/dev/null 2>&1 \
            && codesign --verify --strict "${probe_dir}/probe" >/dev/null 2>&1; then
            ok "4. Signing probe passed (codesign can use the private key noninteractively and the timestamp service is reachable)"
        else
            miss "4. Signing probe failed (private key unavailable, noninteractive codesign access not authorized, or timestamp service unreachable)"
            echo "     Next: confirm that the certificate includes its private key and is in the login keychain. errSecInternalComponent means authorization is incomplete."
            hint_grant_signing
        fi
        rm -rf "$probe_dir"
    else
        echo "[SKIPPED] 3. Certificate chain and 4. signing probe: exactly one identity is required (see checks 1 and 2)"
    fi

    # Notarization tools: notarytool and stapler.
    local notarytool_version
    if notarytool_version="$(xcrun notarytool --version 2>/dev/null)"; then
        ok "notarytool is available (${notarytool_version})"
    else
        miss "notarytool is unavailable (xcrun notarytool --version failed)"
        echo "     Next: install or update the Xcode command-line tools with xcode-select --install or Software Update."
    fi
    if xcrun -f stapler >/dev/null 2>&1; then
        ok "stapler is available ($(xcrun -f stapler))"
    else
        miss "stapler is unavailable (xcrun -f stapler failed)"
        echo "     Next: install or update the Xcode command-line tools with xcode-select --install or Software Update."
    fi

    # Notarization credentials.
    if notary_profile_ok "$NOTARY_PROFILE"; then
        ok "Notarization profile ${NOTARY_PROFILE} is available (notarytool history passed)"
    else
        miss "Notarization profile ${NOTARY_PROFILE} is unavailable (notarytool history failed)"
        echo "     Next: create a Developer API key in App Store Connect under Users and Access > Integrations, then run:"
        echo "     xcrun notarytool store-credentials ${NOTARY_PROFILE} --apple-id <AppleID> --team-id <TeamID> --password <app-specific-password>"
    fi

    echo "==> Doctor result: ${pass_count} passed, ${fail_count} missing"
    if [[ "$fail_count" -gt 0 ]]; then
        exit 1
    fi
}

# ---------------------------------------------------------------------------
# mode: resolve and print the effective mode as one word for command substitution.
# ---------------------------------------------------------------------------
cmd_mode() {
    [[ $# -eq 0 ]] || die "mode does not accept arguments."
    local mode="${CONDUCTOR_SIGN_MODE:-auto}"
    case "$mode" in
        ad-hoc)
            echo "ad-hoc"
            ;;
        developer-id)
            # CI mode requires both the identity and notarization credentials.
            # Do not allow unsigned or signed-but-not-notarized release artifacts.
            require_identity >/dev/null
            require_notary
            echo "developer-id"
            ;;
        auto)
            local identity="" rc=0
            identity="$(resolve_identity)" || rc=$?
            if [[ "$rc" -eq 2 ]]; then
                # Multiple Developer ID identities require keychain cleanup.
                # Do not hide this state by falling back to ad-hoc signing.
                exit 2
            fi
            if [[ "$rc" -eq 0 ]] && notary_profile_ok "$NOTARY_PROFILE"; then
                echo "developer-id"
            else
                if [[ "$rc" -ne 0 ]]; then
                    echo "Notice: no usable Developer ID Application identity was found in the keychain. Using ad-hoc signing for this local build." >&2
                else
                    echo "Notice: notarization profile ${NOTARY_PROFILE} is unavailable. Using ad-hoc signing to avoid producing a signed but unnotarized artifact that Gatekeeper blocks." >&2
                fi
                echo "ad-hoc"
            fi
            ;;
        *)
            die "CONDUCTOR_SIGN_MODE accepts only auto, developer-id, or ad-hoc; received: ${mode}"
            ;;
    esac
}

# ---------------------------------------------------------------------------
# sign-app: sign each Mach-O, sign the outer .app, and verify the result.
# ---------------------------------------------------------------------------
cmd_sign_app() {
    [[ $# -eq 1 ]] || die "Usage: sign-notarize.sh sign-app <app-directory>"
    local app_dir="${1%/}"
    [[ -d "${app_dir}/Contents" ]] || die "${app_dir} is not a valid .app directory because Contents/ is missing."

    local identity
    identity="$(require_identity)"
    echo "==> Signing identity: $(describe_identity "$identity")"

    # Resources must not contain nested .app or .framework bundles. podium and
    # baton are ordinary directories, not code bundles, so signing each leaf
    # file before the outer application is the correct order. If nested code
    # bundles are added later, sign recursively from the inside out.
    echo "==> [1/3] Finding and signing each Mach-O file in the application"
    # Without -L, find -type f skips symbolic links. file -b detects all Mach-O
    # forms, including universal binaries, dynamic libraries, and .so bundles.
    # The line-based loop assumes PyInstaller and Swift outputs do not contain
    # newline characters in file names.
    local macho_list total=0 i=0 f
    # Use an explicit if in the loop. `grep -q && printf` would end an iteration
    # with status 1 for a non-Mach-O file, and pipefail plus set -e would stop
    # the command substitution and the script.
    macho_list="$(find "$app_dir" -type f | while IFS= read -r f; do
        if file -b "$f" | grep -q 'Mach-O'; then
            printf '%s\n' "$f"
        fi
    done)"
    if [[ -n "$macho_list" ]]; then
        total="$(printf '%s\n' "$macho_list" | grep -c .)"
    fi
    echo "    Found ${total} Mach-O files. Every file requires a timestamp for notarization.
    Developer ID signing adds timestamps by default on macOS 10.14 and later; disabling them
    requires an explicit --timestamp=none and causes notarization to reject the artifact.
    Each timestamp is a separate network request, so this step may take time."
    while IFS= read -r f; do
        i=$((i + 1))
        echo "    [${i}/${total}] ${f#"${app_dir}"/}"
        codesign --force --options runtime --timestamp --sign "$identity" "$f"
    done <<< "$macho_list"

    echo "==> [2/3] Signing the outer .app bundle"
    codesign --force --options runtime --timestamp --sign "$identity" "$app_dir"

    echo "==> [3/3] Verifying with codesign --verify --deep --strict"
    codesign --verify --deep --strict --verbose=2 "$app_dir"
    # --deep verifies the main program and nested code bundles but does not
    # verify every ordinary file or dynamic library in Resources. Check selected
    # nested Mach-O files after signing each one instead of relying only on --deep.
    echo "    --deep verification passed; checking selected nested Mach-O files"
    nested_spot_check "$app_dir"
    echo "==> sign-app completed: ${app_dir}"
}

# Run codesign -dv on selected nested Mach-O files and require both Developer ID
# authority and a timestamp. Skip optional targets when absent. The podium and
# baton launchers are fixed members of a normal application build.
nested_spot_check() {
    local app_dir="$1" failures=0

    local spot
    for spot in \
        "${app_dir}/Contents/Resources/podium/podium" \
        "${app_dir}/Contents/Resources/baton/baton" \
        "${app_dir}/Contents/MacOS/Conductor"; do
        if [[ -e "$spot" ]]; then
            spot_check_file "$spot" || failures=$((failures + 1))
        else
            echo "    [SKIPPED] File does not exist: ${spot#"${app_dir}"/}"
        fi
    done

    local libpython
    libpython="$(find "$app_dir" -type f -name 'libpython*.dylib' | head -n 1 || true)"
    if [[ -n "$libpython" ]]; then
        spot_check_file "$libpython" || failures=$((failures + 1))
    else
        echo "    [SKIPPED] No libpython*.dylib file in the application"
    fi

    local so_count so_pick
    so_count="$(find "$app_dir" -type f -name '*.so' | grep -c . || true)"
    if [[ "$so_count" -gt 0 ]]; then
        so_pick="$(find "$app_dir" -type f -name '*.so' | awk -v n=$(( (RANDOM % so_count) + 1 )) 'NR == n')"
        spot_check_file "$so_pick" || failures=$((failures + 1))
    else
        echo "    [SKIPPED] No .so file in the application"
    fi

    if [[ "$failures" -gt 0 ]]; then
        die "Nested signature checks failed: ${failures} files lack a Developer ID authority or secure timestamp."
    fi
    echo "    All nested signature checks passed (Authority and Timestamp are present)"
}

spot_check_file() {
    local f="$1" dv
    dv="$(codesign -dv --verbose=2 "$f" 2>&1 || true)"
    if ! printf '%s\n' "$dv" | grep -q 'Authority=Developer ID Application'; then
        echo "    [FAIL] ${f}: signature details do not contain Authority=Developer ID Application; the file was not signed with Developer ID." >&2
        return 1
    fi
    if ! printf '%s\n' "$dv" | grep -q 'Timestamp='; then
        echo "    [FAIL] ${f}: signature details do not contain Timestamp=; notarization rejects files without a secure timestamp." >&2
        return 1
    fi
    echo "    [PASS] ${f}"
}

# ---------------------------------------------------------------------------
# Shared notarization submission, log retrieval, and staple retry helpers
# ---------------------------------------------------------------------------
NOTARY_STAGE=""
cleanup_stage() {
    if [[ -n "$NOTARY_STAGE" ]]; then
        rm -rf "$NOTARY_STAGE" || true
    fi
}
trap cleanup_stage EXIT

new_notary_stage() {
    mkdir -p "$TMP_BASE"
    NOTARY_STAGE="$(mktemp -d "${TMP_BASE}/notarize.XXXXXX")"
}

# Submit for notarization and wait. On rejection, retrieve Apple's issue log.
submit_and_wait() {
    local target="$1" log_file="${NOTARY_STAGE}/submit.log"
    echo "==> Submitting for notarization and waiting for Apple (usually several minutes)"
    if ! xcrun notarytool submit "$target" --keychain-profile "$NOTARY_PROFILE" --wait 2>&1 | tee "$log_file"; then
        pull_notary_log "$log_file"
        die "Notarization submission failed because notarytool submit returned an error."
    fi
    local status
    status="$(grep -oE 'status: *(Accepted|Rejected|Invalid)' "$log_file" | tail -n 1 | sed -E 's/^status: *//' || true)"
    if [[ "$status" != "Accepted" ]]; then
        pull_notary_log "$log_file"
        die "Apple rejected notarization (status: ${status:-status line not found}). The notarization log is printed above; fix its issues, sign again, and resubmit."
    fi
}

pull_notary_log() {
    local submission_id
    submission_id="$(grep -oE '(^|[[:space:]])id: *[0-9A-Fa-f-]{36}' "$1" 2>/dev/null | head -n 1 | sed -E 's/.*id: *//' || true)"
    if [[ -n "$submission_id" ]]; then
        echo "==> Retrieving notarization log for submission ${submission_id}:"
        xcrun notarytool log "$submission_id" --keychain-profile "$NOTARY_PROFILE" || true
    else
        echo "Could not parse a submission ID from the output. Run xcrun notarytool history --keychain-profile ${NOTARY_PROFILE}, then retrieve the log manually." >&2
    fi
}

# Staple the ticket. Apple ticket synchronization can lag just after approval,
# so wait 15 seconds and retry once. A second failure does not require another
# notarization submission; stapler can be run manually later.
staple_with_retry() {
    local target="$1"
    if xcrun stapler staple "$target"; then
        return 0
    fi
    echo "    First staple attempt failed. Ticket synchronization may be delayed; retrying in 15 seconds." >&2
    sleep 15
    if xcrun stapler staple "$target"; then
        return 0
    fi
    die "Failed to staple ${target}. Notarization does not need to be repeated; run xcrun stapler staple '${target}' later."
}

# ---------------------------------------------------------------------------
# notarize-staple: notarize an .app and staple its ticket.
# ---------------------------------------------------------------------------
cmd_notarize_staple() {
    [[ $# -eq 1 ]] || die "Usage: sign-notarize.sh notarize-staple <app-directory>"
    local app_dir="${1%/}"
    [[ -d "${app_dir}/Contents" ]] || die "${app_dir} is not a valid .app directory because Contents/ is missing."
    require_notary

    new_notary_stage
    local zip="${NOTARY_STAGE}/app.zip"
    echo "==> Creating notarization zip with ditto -c -k --keepParent"
    ditto -c -k --keepParent "$app_dir" "$zip"

    submit_and_wait "$zip"

    echo "==> Stapling notarization ticket with stapler staple"
    staple_with_retry "$app_dir"
    echo "==> Validating stapled ticket with stapler validate"
    xcrun stapler validate "$app_dir"
    echo "==> notarize-staple completed: ${app_dir}"
}

# ---------------------------------------------------------------------------
# sign-dmg: sign a DMG with a detached signature and timestamp.
# ---------------------------------------------------------------------------
cmd_sign_dmg() {
    [[ $# -eq 1 ]] || die "Usage: sign-notarize.sh sign-dmg <dmg-path>"
    local dmg="$1"
    [[ -f "$dmg" ]] || die "${dmg} does not exist."

    local identity
    identity="$(require_identity)"
    echo "==> Signing DMG with a detached signature and timestamp; hardened runtime is not required: $(describe_identity "$identity")"
    codesign --force --sign "$identity" --timestamp "$dmg"
    echo "==> sign-dmg completed: ${dmg}"
}

# ---------------------------------------------------------------------------
# notarize-dmg: notarize a DMG and staple its ticket.
# ---------------------------------------------------------------------------
cmd_notarize_dmg() {
    [[ $# -eq 1 ]] || die "Usage: sign-notarize.sh notarize-dmg <dmg-path>"
    local dmg="$1"
    [[ -f "$dmg" ]] || die "${dmg} does not exist."
    require_notary

    new_notary_stage
    submit_and_wait "$dmg"

    echo "==> Stapling notarization ticket with stapler staple"
    staple_with_retry "$dmg"
    echo "==> Validating stapled ticket with stapler validate"
    xcrun stapler validate "$dmg"
    echo "==> notarize-dmg completed: ${dmg}"
}

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
main() {
    if [[ $# -lt 1 ]]; then
        usage >&2
        exit 1
    fi
    case "$1" in
        doctor)          shift; cmd_doctor "$@" ;;
        mode)            shift; cmd_mode "$@" ;;
        sign-app)        shift; cmd_sign_app "$@" ;;
        notarize-staple) shift; cmd_notarize_staple "$@" ;;
        sign-dmg)        shift; cmd_sign_dmg "$@" ;;
        notarize-dmg)    shift; cmd_notarize_dmg "$@" ;;
        -h|--help)       usage ;;
        *)
            echo "Error: unknown command: $1" >&2
            usage >&2
            exit 1
            ;;
    esac
}

main "$@"
