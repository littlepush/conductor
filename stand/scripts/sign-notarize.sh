#!/bin/bash
# Conductor 的 macOS 代码签名与公证工具。
#
# build-app.sh 的全部签名公证逻辑由本脚本承载（build-app.sh 只做编排调用），
# 也可单独运行：环境体检（doctor）、查询生效模式（mode）、对现成产物补签名/公证。
#
# 凭证从哪来（一次性准备，不进仓库；完整步骤见 stand/README 的
# 「签名与公证的一次性准备」小节）：
#   - Developer ID Application 证书：走网页 CSR 路径（Xcode「Manage Certificates」
#     一键创建走旧 Sub-CA，证书 2027-02-01 起失效，不可用）——
#     生成 CSR（openssl 或钥匙串访问的「证书助理」，私钥留在登录钥匙串）→
#     developer.apple.com → Certificates → 「+」→ Developer ID Application →
#     上传 CSR，中间证书必须选 Developer ID Certification Authority (G2) →
#     下载 .cer 后 security import <cer> -k ~/Library/Keychains/login.keychain-db
#     导入登录钥匙串（不要双击 .cer，那会进系统钥匙串、与私钥分居两处）
#   - 授权非交互签名（两层都要做，缺一不可）：
#     第一层 read -s KP && security set-key-partition-list -S apple-tool:,apple: \
#       -s -k "$KP" ~/Library/Keychains/login.keychain-db（read -s 传密码，不进 shell 历史）；
#     第二层在图形界面终端对任意临时二进制执行一次真实 codesign，弹窗点「始终允许」。
#     完成两层后 SSH / CI 等无图形界面的会话才能非交互签名，
#     任一层不通过都会报 errSecInternalComponent
#   - 公证凭证：App Store Connect 生成 API 密钥后
#     xcrun notarytool store-credentials conductor-notary --key <.p8> --key-id <KeyID> --issuer <IssuerID>
#
# 临时文件（公证 zip、体检实测签名的探针）统一放 $HOME/.agents/tmp/。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAND_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${STAND_ROOT}/.." && pwd)"
: "${HOME:?HOME must be set}"
TMP_BASE="${HOME}/.agents/tmp"
NOTARY_PROFILE="${CONDUCTOR_NOTARY_PROFILE:-conductor-notary}"
LOGIN_KEYCHAIN="${HOME}/Library/Keychains/login.keychain-db"

die() {
    echo "错误：$*" >&2
    exit 1
}

usage() {
    cat <<'EOF'
用法：sign-notarize.sh <子命令> [参数]

Conductor 的 macOS 代码签名与公证工具：build-app.sh 的签名公证环节全部由本脚本承载，
也可单独运行做环境体检（doctor）、查询生效模式（mode）或对现成产物补签名/公证。

子命令：
  doctor                     环境体检：Developer ID 身份（在登录钥匙串、唯一、现行链、
                            实测签名）+ 公证工具（notarytool / stapler）+ 公证凭证，
                            逐项打印「通过/缺失」；任一缺失退出码非 0
  mode                       打印最终生效的签名模式（developer-id / ad-hoc），供
                            build-app.sh 决定后续分支；回退原因打印到 stderr
  sign-app <app目录>         Developer ID 签名 .app：包内全部 Mach-O 逐个签名（带时间戳）
                            → 最外层签名 → 自检（--deep --strict + 嵌套抽查）
  notarize-staple <app目录>  公证 .app 并装订票据：压 zip → submit --wait → 被拒拉日志
                            → staple → stapler validate
  sign-dmg <dmg路径>         签名 DMG（分离签名 + 时间戳；DMG 不需要 hardened runtime）
  notarize-dmg <dmg路径>     公证 DMG 并装订票据：submit --wait → 被拒拉日志 → staple
                            → stapler validate

环境变量：
  CONDUCTOR_SIGN_MODE       签名模式，默认 auto：
    auto                    身份与公证凭证都可用 → developer-id 完整链；任一缺失 →
                            回退临时签名（ad-hoc），原因打印一行
    developer-id            CI 用：身份或公证凭证任一缺失立即失败（不允许无签名 /
                            「签了名没公证」的产物进 Release）
    ad-hoc                  强制临时签名（本地快速构建、排查问题用）
  CONDUCTOR_SIGN_IDENTITY   签名身份；缺省自动探测钥匙串里唯一的 Developer ID
                            Application 身份（多条匹配会报错退出、不取第一个，拿错证书
                            会导致公证被拒）；可填证书全名或 SHA-1 哈希
  CONDUCTOR_NOTARY_PROFILE  notarytool 钥匙串凭证名，默认 conductor-notary

示例：
  stand/scripts/sign-notarize.sh doctor                                # 环境体检
  stand/scripts/sign-notarize.sh mode                                  # 查询生效模式
  stand/scripts/sign-notarize.sh sign-app stand/dist/Conductor.app     # 签名 .app
  stand/scripts/sign-notarize.sh notarize-staple stand/dist/Conductor.app
  stand/scripts/sign-notarize.sh sign-dmg stand/dist/Conductor-<版本>-macos-<架构>.dmg
  stand/scripts/sign-notarize.sh notarize-dmg stand/dist/Conductor-<版本>-macos-<架构>.dmg
EOF
}

# ---------------------------------------------------------------------------
# 公共：身份探测与凭证检查
# ---------------------------------------------------------------------------

# 解析签名身份。
# stdout：显式指定的 CONDUCTOR_SIGN_IDENTITY 原样返回；否则自动探测。
# 退出码：0 唯一身份可用；1 钥匙串里没有 Developer ID Application 身份（stdout 为空）；
#         2 有多张匹配（详细报错与清理指引已打印到 stderr）——多条匹配时不得取
#         第一个，同名双证书时会拿错证书、导致公证被拒；此时要么清理旧证书，
#         要么用 CONDUCTOR_SIGN_IDENTITY 显式指定。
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
        echo "错误：钥匙串里有 ${count} 张 Developer ID Application 身份，无法自动选择（取第一个会拿错证书、公证被拒）：" >&2
        printf '%s\n' "$matches" | sed 's/^/       /' >&2
        echo "请清理旧证书，或设 CONDUCTOR_SIGN_IDENTITY 显式指定（可填证书全名或 SHA-1 哈希）" >&2
        return 2
    fi
    # find-identity 输出行形如：  1) 44C6DD61… "Developer ID Application: NAME (TEAM)"
    printf '%s\n' "$matches" | sed -E 's/^ *[0-9]+\) ([0-9A-Fa-f]+) .*/\1/'
}

# 同 resolve_identity，但失败时给出人读的报错与下一步提示后退出。
# 多张（退出码 2）的报错与指引已由 resolve_identity 打印，直接以 2 退出不重复打印。
require_identity() {
    local identity rc=0
    identity="$(resolve_identity)" || rc=$?
    if [[ "$rc" -eq 2 ]]; then
        exit 2
    fi
    if [[ "$rc" -ne 0 ]]; then
        die "钥匙串里找不到 Developer ID Application 身份。下一步：developer.apple.com → Certificates → 「+」→ Developer ID Application，上传 CSR 创建（中间证书必须选 Developer ID Certification Authority (G2)；Xcode「Manage Certificates」一键创建走旧 Sub-CA，证书 2027-02-01 起失效，不可用），下载 .cer 后执行 security import <cer> -k ~/Library/Keychains/login.keychain-db 导入登录钥匙串；或设 CONDUCTOR_SIGN_IDENTITY 指定已有身份（证书全名或 SHA-1 哈希）"
    fi
    printf '%s\n' "$identity"
}

# 公证凭证可用性判定：notarytool history 探测成功即视为可用（设计定稿的口径）。
notary_profile_ok() {
    xcrun notarytool history --keychain-profile "$1" >/dev/null 2>&1
}

# 同 notary_profile_ok，但不可用时给出人读的报错与下一步提示后退出。
require_notary() {
    if ! notary_profile_ok "$NOTARY_PROFILE"; then
        die "公证凭证 ${NOTARY_PROFILE} 不可用（notarytool history 探测失败）。下一步：App Store Connect（用户和访问 → Integrations）生成 Developer 角色 API 密钥，然后执行 xcrun notarytool store-credentials ${NOTARY_PROFILE} --apple-id <AppleID> --team-id <TeamID> --password <App专用密码>（key 方式见 xcrun notarytool store-credentials --help）"
    fi
}

# 身份参数（SHA-1 哈希或全名）转成可读描述。
describe_identity() {
    local id="$1" name=""
    if [[ "$id" =~ ^[0-9A-Fa-f]{40}$ ]]; then
        # -w 按完整词匹配：只匹配完整的 40 位哈希，不碰恰好以它为前缀的长串
        name="$(security find-identity -v -p codesigning 2>/dev/null | grep -w "$id" \
            | sed -E 's/^ *[0-9]+\) [0-9A-Fa-f]+ "(.*)"$/\1/' || true)"
    fi
    if [[ -n "$name" ]]; then
        printf '%s（SHA-1 %s）\n' "$name" "$id"
    else
        printf '%s\n' "$id"
    fi
}

# ---------------------------------------------------------------------------
# 子命令：doctor——环境体检（输出给人读；任一项缺失退出码非 0）
# ---------------------------------------------------------------------------
# 「怎么建证书」的下一步指引（口径见 Issue #61 §7.2 修订版 §8.1 第 1 步）：
# 必须走网页 CSR 路径并选 G2 中间证书；Xcode「Manage Certificates」一键创建走旧
# Sub-CA，其证书 2027-02-01 起失效、不可用——出问题的人往往第一反应去点 Xcode，
# 这条指引必须把这条路明确堵死，否则会陷入「重建→还是旧链→再重建」的死循环。
hint_create_cert() {
    echo "     下一步：走网页 CSR 路径创建——生成 CSR（openssl 或钥匙串访问的「证书助理」，私钥留在登录钥匙串）→"
    echo "     developer.apple.com → Certificates → 「+」→ Developer ID Application → 上传 CSR，中间证书必须选"
    echo "     Developer ID Certification Authority (G2) → 下载 .cer 后执行 security import <cer> -k ~/Library/Keychains/login.keychain-db"
    echo "     导入登录钥匙串（不要双击 .cer，那会进系统钥匙串、与私钥分居两处）。"
    echo "     注意：Xcode「Manage Certificates」一键创建走旧 Sub-CA，证书 2027-02-01 起失效，不可用；"
    echo "     若已用 Xcode 建过旧证书，请删除本地旧证书与 Apple 后台的旧记录（上限 5 张）。"
}

# 「怎么授权非交互签名」的下一步指引（两层检查都要通过，缺一不可）：
# 只做 partition list 一层时，SSH / CI 等无图形界面的会话仍会报 errSecInternalComponent。
hint_grant_signing() {
    echo "     下一步：两层授权各做一次——"
    echo "     第一层：read -s KP && security set-key-partition-list -S apple-tool:,apple: -s -k \"\$KP\" ~/Library/Keychains/login.keychain-db（read -s 传密码，不进 shell 历史）"
    echo "     第二层：在图形界面终端对任意临时二进制执行一次真实 codesign，弹窗输入登录密码并点「始终允许」"
}

cmd_doctor() {
    [[ $# -eq 0 ]] || die "doctor 不接受参数"
    local pass_count=0 fail_count=0

    ok() {
        echo "[通过] $*"
        pass_count=$((pass_count + 1))
    }
    miss() {
        echo "[缺失] $*"
        fail_count=$((fail_count + 1))
    }

    echo "==> 签名公证环境体检（doctor）"
    echo "    公证凭证名：${NOTARY_PROFILE}（可用 CONDUCTOR_NOTARY_PROFILE 覆盖）"

    # 身份总清单：整个钥匙串搜索路径里带私钥的 Developer ID Application 身份
    local all_matches dev_id_count=0 identity_hash="" identity_name=""
    all_matches="$(security find-identity -v -p codesigning 2>/dev/null | grep 'Developer ID Application' || true)"
    if [[ -n "$all_matches" ]]; then
        dev_id_count="$(printf '%s\n' "$all_matches" | grep -c .)"
    fi
    if [[ "$dev_id_count" -eq 1 ]]; then
        identity_hash="$(printf '%s\n' "$all_matches" | sed -E 's/^ *[0-9]+\) ([0-9A-Fa-f]+) .*/\1/')"
        identity_name="$(printf '%s\n' "$all_matches" | sed -E 's/^ *[0-9]+\) [0-9A-Fa-f]+ "(.*)"$/\1/')"
    fi

    # ① 证书在登录钥匙串（本方案凭证常驻登录钥匙串，见设计文档 §4.6）
    if [[ -n "$(security find-identity -v -p codesigning "$LOGIN_KEYCHAIN" 2>/dev/null | grep 'Developer ID Application' || true)" ]]; then
        ok "① Developer ID 身份在登录钥匙串（${LOGIN_KEYCHAIN}）"
    else
        miss "① 登录钥匙串（${LOGIN_KEYCHAIN}）里没有 Developer ID 身份"
        hint_create_cert
    fi

    # ② Developer ID 身份唯一（多条时自动探测会拿错证书）
    case "$dev_id_count" in
        1)
            ok "② Developer ID 身份唯一：${identity_name}"
            ;;
        0)
            miss "② 整个钥匙串搜索路径里找不到 Developer ID Application 身份"
            hint_create_cert
            ;;
        *)
            miss "② 钥匙串里有 ${dev_id_count} 张 Developer ID Application 身份，自动探测会拿错证书："
            printf '%s\n' "$all_matches" | sed 's/^/       /'
            echo "     下一步：在「钥匙串访问」里清理过期旧证书，或设 CONDUCTOR_SIGN_IDENTITY 显式指定（证书全名或 SHA-1 哈希）"
            ;;
    esac

    # ③④ 依赖「恰好一张身份」才有明确的检查对象
    if [[ "$dev_id_count" -eq 1 ]]; then
        # ③ 现行证书链：签发者含 G2，或到期日晚于 2027-02-01（两项满足其一即通过）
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
            # -checkend 的参数是「距今多少秒内不会过期」；现在已过 2027-02-01 时退化为 1 秒
            if [[ "$checkend" -lt 1 ]]; then
                checkend=1
            fi
            if printf '%s' "$cert_pem" | openssl x509 -checkend "$checkend" -noout >/dev/null 2>&1; then
                date_ok=yes
            fi
        fi

        if [[ "$g2_ok" = yes ]]; then
            ok "③ 证书为现行链（签发者含 G2）：${issuer_line}"
        elif [[ "$date_ok" = yes ]]; then
            ok "③ 证书到期日晚于 2027-02-01，视作现行链：到期 ${enddate_line}"
        else
            miss "③ 证书不是现行链：签发者不含 G2 且到期日不晚于 2027-02-01（签发者：${issuer_line:-读取失败}；到期：${enddate_line:-读取失败}）"
            echo "     下一步：删除这张旧链证书（本地钥匙串与 Apple 后台的记录都删），再按下方指引走网页 CSR + G2 重新创建："
            hint_create_cert
        fi

        # ④ 小规模实测签名：静态检查判不了私钥授权，实测一个小二进制才算数
        local probe_dir
        mkdir -p "$TMP_BASE"
        probe_dir="$(mktemp -d "${TMP_BASE}/doctor-probe.XXXXXX")"
        if cp /usr/bin/true "${probe_dir}/probe" 2>/dev/null \
            && codesign --force --options runtime --timestamp --sign "$identity_hash" "${probe_dir}/probe" >/dev/null 2>&1 \
            && codesign --verify --strict "${probe_dir}/probe" >/dev/null 2>&1; then
            ok "④ 小规模实测签名通过（私钥可被 codesign 非交互使用，时间戳服务可达）"
        else
            miss "④ 小规模实测签名失败（私钥不可用 / 未授权 codesign 非交互访问 / 时间戳服务不可达）"
            echo "     下一步：确认证书带私钥且在登录钥匙串；若报 errSecInternalComponent，说明授权不完整——"
            hint_grant_signing
        fi
        rm -rf "$probe_dir"
    else
        echo "[跳过] ③ 证书链版本与 ④ 实测签名：身份不是恰好一张，无从测起（见 ①②）"
    fi

    # 公证工具：notarytool / stapler
    local notarytool_version
    if notarytool_version="$(xcrun notarytool --version 2>/dev/null)"; then
        ok "公证工具 notarytool 可用（${notarytool_version}）"
    else
        miss "公证工具 notarytool 不可用（xcrun notarytool --version 失败）"
        echo "     下一步：安装或更新 Xcode 命令行工具（xcode-select --install / 软件更新）"
    fi
    if xcrun -f stapler >/dev/null 2>&1; then
        ok "公证工具 stapler 可用（$(xcrun -f stapler)）"
    else
        miss "公证工具 stapler 不可用（xcrun -f stapler 失败）"
        echo "     下一步：安装或更新 Xcode 命令行工具（xcode-select --install / 软件更新）"
    fi

    # 公证凭证
    if notary_profile_ok "$NOTARY_PROFILE"; then
        ok "公证凭证 ${NOTARY_PROFILE} 可用（notarytool history 探测通过）"
    else
        miss "公证凭证 ${NOTARY_PROFILE} 不可用（notarytool history 探测失败）"
        echo "     下一步：App Store Connect（用户和访问 → Integrations）生成 Developer 角色 API 密钥后执行："
        echo "     xcrun notarytool store-credentials ${NOTARY_PROFILE} --apple-id <AppleID> --team-id <TeamID> --password <App专用密码>"
    fi

    echo "==> 体检结论：${pass_count} 项通过，${fail_count} 项缺失"
    if [[ "$fail_count" -gt 0 ]]; then
        exit 1
    fi
}

# ---------------------------------------------------------------------------
# 子命令：mode——解析并打印最终生效模式（stdout 只有一个单词，供 $( ) 捕获）
# ---------------------------------------------------------------------------
cmd_mode() {
    [[ $# -eq 0 ]] || die "mode 不接受参数"
    local mode="${CONDUCTOR_SIGN_MODE:-auto}"
    case "$mode" in
        ad-hoc)
            echo "ad-hoc"
            ;;
        developer-id)
            # CI 模式：身份与公证凭证必须同时可用，任一缺失立即失败——
            # 不允许无签名或「签了名没公证」的产物混进 Release
            require_identity >/dev/null
            require_notary
            echo "developer-id"
            ;;
        auto)
            local identity="" rc=0
            identity="$(resolve_identity)" || rc=$?
            if [[ "$rc" -eq 2 ]]; then
                # 多张 Developer ID 身份是钥匙串需要清理的异常状态，
                # 静默降级 ad-hoc 会掩盖它（报错已由 resolve_identity 打印）
                exit 2
            fi
            if [[ "$rc" -eq 0 ]] && notary_profile_ok "$NOTARY_PROFILE"; then
                echo "developer-id"
            else
                if [[ "$rc" -ne 0 ]]; then
                    echo "提示：钥匙串里没有可用的 Developer ID Application 身份，本次回退临时签名（ad-hoc），本地开发不受影响" >&2
                else
                    echo "提示：公证凭证 ${NOTARY_PROFILE} 不可用，本次回退临时签名（ad-hoc），避免产出「签了名但没公证」、被 Gatekeeper 硬阻断的半成品" >&2
                fi
                echo "ad-hoc"
            fi
            ;;
        *)
            die "CONDUCTOR_SIGN_MODE 只接受 auto / developer-id / ad-hoc，当前值：${mode}"
            ;;
    esac
}

# ---------------------------------------------------------------------------
# 子命令：sign-app——Developer ID 签名 .app（逐个签名 → 最外层 → 自检）
# ---------------------------------------------------------------------------
cmd_sign_app() {
    [[ $# -eq 1 ]] || die "用法：sign-notarize.sh sign-app <app目录>"
    local app_dir="${1%/}"
    [[ -d "${app_dir}/Contents" ]] || die "${app_dir} 不是有效的 .app 目录（缺 Contents/）"

    local identity
    identity="$(require_identity)"
    echo "==> 签名身份：$(describe_identity "$identity")"

    # 签名顺序的假设：Resources 里没有嵌套的 .app / .framework（podium / baton
    # 是普通目录，不是代码 bundle），叶子级文件逐个签 + 最外层整体签即为正确顺序；
    # 将来若 Resources 出现嵌套代码 bundle，必须改为由内向外递归签名。
    echo "==> [1/3] 枚举包内 Mach-O 文件并逐个签名"
    # find -type f 天然跳过符号链接（不加 -L 时符号链接的类型是 l）；
    # file -b 判定 Mach-O（含 universal binary / 动态库 / .so bundle 等全部形态）。
    # 按行读取的假设：文件名不含换行符——PyInstaller / Swift 构建产物的文件名
    # 不会出现换行符；若将来引入含换行符的路径，这里的逐行处理会错乱
    local macho_list total=0 i=0 f
    # 注意循环体用显式 if：`grep -q && printf` 在遇到非 Mach-O 文件时会让循环体
    # 以退出码 1 收尾，pipefail 下整个命令替换会被 set -e 直接杀掉脚本
    macho_list="$(find "$app_dir" -type f | while IFS= read -r f; do
        if file -b "$f" | grep -q 'Mach-O'; then
            printf '%s\n' "$f"
        fi
    done)"
    if [[ -n "$macho_list" ]]; then
        total="$(printf '%s\n' "$macho_list" | grep -c .)"
    fi
    echo "    共 ${total} 个 Mach-O 文件。每个都要带时间戳（公证对所有被签代码的硬性
    要求；macOS 10.14 起 Developer ID 签名默认就会加，省略反而要显式 --timestamp=none、
    会被公证服务直接拒绝）。时间戳请求是逐个发出的网络调用，请耐心等待。"
    while IFS= read -r f; do
        i=$((i + 1))
        echo "    [${i}/${total}] ${f#"${app_dir}"/}"
        codesign --force --options runtime --timestamp --sign "$identity" "$f"
    done <<< "$macho_list"

    echo "==> [2/3] 最外层 .app 签名"
    codesign --force --options runtime --timestamp --sign "$identity" "$app_dir"

    echo "==> [3/3] 自检：codesign --verify --deep --strict"
    codesign --verify --deep --strict --verbose=2 "$app_dir"
    # --deep 的局限：它只保证主程序与各级代码 bundle 的签名有效，不逐一校验
    # Resources 里普通文件 / 动态库的签名完整性。嵌套正确性以「逐个签名 + 下方抽查」
    # 为准，不能只依赖 --deep。
    echo "    --deep 校验通过，继续嵌套抽查（补 --deep 不查嵌套资源完整性的盲区）"
    nested_spot_check "$app_dir"
    echo "==> sign-app 完成：${app_dir}"
}

# 嵌套抽查：对关键嵌套 Mach-O 逐个跑 codesign -dv，确认 Developer ID 身份与
# 时间戳两行都在位；任一缺失即失败退出。抽查对象不存在时跳过（产物组成可变），
# 但 podium / baton 启动器是 Resources 三件套的固定成员，正常构建必然存在。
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
            echo "    [跳过] 文件不存在：${spot#"${app_dir}"/}"
        fi
    done

    local libpython
    libpython="$(find "$app_dir" -type f -name 'libpython*.dylib' | head -n 1 || true)"
    if [[ -n "$libpython" ]]; then
        spot_check_file "$libpython" || failures=$((failures + 1))
    else
        echo "    [跳过] 包内没有 libpython*.dylib"
    fi

    local so_count so_pick
    so_count="$(find "$app_dir" -type f -name '*.so' | grep -c . || true)"
    if [[ "$so_count" -gt 0 ]]; then
        so_pick="$(find "$app_dir" -type f -name '*.so' | awk -v n=$(( (RANDOM % so_count) + 1 )) 'NR == n')"
        spot_check_file "$so_pick" || failures=$((failures + 1))
    else
        echo "    [跳过] 包内没有 .so 文件"
    fi

    if [[ "$failures" -gt 0 ]]; then
        die "嵌套抽查未通过：${failures} 个文件的签名缺少 Developer ID 身份或安全时间戳"
    fi
    echo "    嵌套抽查全部通过（Authority 与 Timestamp 均在位）"
}

spot_check_file() {
    local f="$1" dv
    dv="$(codesign -dv --verbose=2 "$f" 2>&1 || true)"
    if ! printf '%s\n' "$dv" | grep -q 'Authority=Developer ID Application'; then
        echo "    [失败] ${f}：签名详情里没有 Authority=Developer ID Application 行（未用 Developer ID 身份签名）" >&2
        return 1
    fi
    if ! printf '%s\n' "$dv" | grep -q 'Timestamp='; then
        echo "    [失败] ${f}：签名详情里没有 Timestamp= 行（缺安全时间戳，公证服务会直接拒绝）" >&2
        return 1
    fi
    echo "    [通过] ${f}"
}

# ---------------------------------------------------------------------------
# 公证公共：提交等待、拉日志、装订重试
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

# 提交公证并等待结果。被拒时拉取 Apple 公证日志（含具体 issues）后失败退出。
submit_and_wait() {
    local target="$1" log_file="${NOTARY_STAGE}/submit.log"
    echo "==> 提交公证并等待 Apple 服务返回结果（通常需要几分钟）"
    if ! xcrun notarytool submit "$target" --keychain-profile "$NOTARY_PROFILE" --wait 2>&1 | tee "$log_file"; then
        pull_notary_log "$log_file"
        die "公证提交失败（notarytool submit 异常退出）"
    fi
    local status
    status="$(grep -oE 'status: *(Accepted|Rejected|Invalid)' "$log_file" | tail -n 1 | sed -E 's/^status: *//' || true)"
    if [[ "$status" != "Accepted" ]]; then
        pull_notary_log "$log_file"
        die "公证被 Apple 拒绝（status: ${status:-未见状态行}）；公证日志已打印在上方，按其中的 issues 修正后重新签名提交"
    fi
}

pull_notary_log() {
    local submission_id
    submission_id="$(grep -oE '(^|[[:space:]])id: *[0-9A-Fa-f-]{36}' "$1" 2>/dev/null | head -n 1 | sed -E 's/.*id: *//' || true)"
    if [[ -n "$submission_id" ]]; then
        echo "==> 拉取公证日志（submission ${submission_id}）："
        xcrun notarytool log "$submission_id" --keychain-profile "$NOTARY_PROFILE" || true
    else
        echo "（未能从提交输出里解析到 submission id，可执行 xcrun notarytool history --keychain-profile ${NOTARY_PROFILE} 查询后手动拉日志）" >&2
    fi
}

# 装订票据。公证刚通过时 Apple 的票据同步偶有延迟，首次失败等 15 秒重试一次；
# 重试仍失败则报错退出（此时无需重新公证，稍后手动 staple 即可）。
staple_with_retry() {
    local target="$1"
    if xcrun stapler staple "$target"; then
        return 0
    fi
    echo "    首次 staple 失败：票据同步可能有延迟，等 15 秒重试一次" >&2
    sleep 15
    if xcrun stapler staple "$target"; then
        return 0
    fi
    die "staple 装订失败：${target}（无需重新公证，稍后可手动执行 xcrun stapler staple '${target}'）"
}

# ---------------------------------------------------------------------------
# 子命令：notarize-staple——公证 .app 并装订票据
# ---------------------------------------------------------------------------
cmd_notarize_staple() {
    [[ $# -eq 1 ]] || die "用法：sign-notarize.sh notarize-staple <app目录>"
    local app_dir="${1%/}"
    [[ -d "${app_dir}/Contents" ]] || die "${app_dir} 不是有效的 .app 目录（缺 Contents/）"
    require_notary

    new_notary_stage
    local zip="${NOTARY_STAGE}/app.zip"
    echo "==> 压 zip 供公证提交：ditto -c -k --keepParent"
    ditto -c -k --keepParent "$app_dir" "$zip"

    submit_and_wait "$zip"

    echo "==> 装订公证票据：stapler staple"
    staple_with_retry "$app_dir"
    echo "==> 校验装订：stapler validate"
    xcrun stapler validate "$app_dir"
    echo "==> notarize-staple 完成：${app_dir}"
}

# ---------------------------------------------------------------------------
# 子命令：sign-dmg——签名 DMG（分离签名 + 时间戳，不需要 runtime 选项）
# ---------------------------------------------------------------------------
cmd_sign_dmg() {
    [[ $# -eq 1 ]] || die "用法：sign-notarize.sh sign-dmg <dmg路径>"
    local dmg="$1"
    [[ -f "$dmg" ]] || die "${dmg} 不存在"

    local identity
    identity="$(require_identity)"
    echo "==> 签名 DMG（分离签名 + 时间戳；DMG 不需要 hardened runtime）：$(describe_identity "$identity")"
    codesign --force --sign "$identity" --timestamp "$dmg"
    echo "==> sign-dmg 完成：${dmg}"
}

# ---------------------------------------------------------------------------
# 子命令：notarize-dmg——公证 DMG 并装订票据
# ---------------------------------------------------------------------------
cmd_notarize_dmg() {
    [[ $# -eq 1 ]] || die "用法：sign-notarize.sh notarize-dmg <dmg路径>"
    local dmg="$1"
    [[ -f "$dmg" ]] || die "${dmg} 不存在"
    require_notary

    new_notary_stage
    submit_and_wait "$dmg"

    echo "==> 装订公证票据：stapler staple"
    staple_with_retry "$dmg"
    echo "==> 校验装订：stapler validate"
    xcrun stapler validate "$dmg"
    echo "==> notarize-dmg 完成：${dmg}"
}

# ---------------------------------------------------------------------------
# 入口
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
            echo "错误：未知子命令 $1" >&2
            usage >&2
            exit 1
            ;;
    esac
}

main "$@"
