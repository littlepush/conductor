# stand（谱架）

conductor 的 macOS 菜单栏应用，对外名称 **Conductor（Conductor.app）**。常驻菜单栏，负责托管 podium 子进程（开机自启、环境解析、崩溃重启）、提供 Web 控制台入口与统计 / 实时状态查看。

设计文档：`.opencode/plans/req-macos-menubar-stand-design.md`；内部架构详见 [docs/architecture.md](docs/architecture.md)。

## 与其他子项目的关系

- 独立 Swift Package，**不参与 uv workspace**，构建走自身的 `scripts/build-app.sh`；
- 通过 podium 的 HTTP API 交互（conductor 账号与远程开关使用 podium 新增的本机管理接口，见 [podium/docs/api.md §22](../podium/docs/api.md)）；
- macOS 的正式发布形态是 **DMG 镜像**（`Conductor-<版本>-macos-<架构>.dmg`），由 `installer/make-release.sh` 在 macOS 构建机上产出；Linux / Windows 发布流程不受影响；
- 本目录只放源码与构建脚本，打包产物（.app / DMG）输出到 `dist/`（已被 `.gitignore` 忽略）。

## 安装（用户视角）

1. 下载对应架构的 DMG（arm64 或 x86_64，发布页面标注）；
2. 双击挂载，把 **Conductor.app 拖进「应用程序」文件夹**（卷内有替身，拖一下即完成安装）；
3. 首次打开：双击 Conductor.app，弹一次常规确认框（系统提示「已从互联网下载」），点「打开」即运行；安装包已签名并公证，无需右键放行；
4. 菜单栏出现 Conductor 图标，podium 由应用自动托管启动；**首次启动会自动注册开机自启**（「系统设置 → 通用 → 登录项」里出现 Conductor，可在此移除；移除后应用检测到并记住，不再反复注册）。

卸载：菜单栏退出 Conductor → 删除「应用程序」里的 Conductor.app →（可选）删除数据目录 `~/.conductor/podium`。

系统要求：macOS 13 Ventura 及以上（MenuBarExtra 与 SMAppService 的最低版本要求）；Xcode 15+ 命令行工具仅为**构建**要求，使用安装不需要。

## 构建（开发者视角）

前置：macOS 13+，Xcode 15+ 命令行工具（`xcode-select --install`）；**uv**（baton / podium 的 PyInstaller 构建）；**Node ≥ 20.19 或 ≥ 22.12**（Vite 7 的硬性要求，仅 musical 前端构建需要，可用 `--musical-dir` 跳过）。

`build-app.sh` 是**全链编排**：一条命令从源码产出 .app / DMG，产物永远新鲜（这正是「web console 不是最新 musical」的流程性根治）。

```bash
stand/scripts/build-app.sh                              # 全链：baton → podium → musical → 组装 → DMG
stand/scripts/build-app.sh --app-only                   # 只组 .app，不打 DMG（开发调试用）
stand/scripts/build-app.sh --podium-dir <dir> --baton-dir <dir> --musical-dir <dir>
                                                        # 复用现成产物目录，跳过对应构建
                                                        # （只改 Swift 时可全部复用，秒级重组装）
stand/scripts/build-app.sh --output <dmg路径>           # 指定 DMG 输出位置
stand/scripts/build-app.sh --version <版本号>           # 覆盖版本号（默认读根包 __init__.py 的 __version__，与 make-release.sh 同源）
```

五个阶段按序执行，各阶段打印统一版本号（四个包共用一个版本，见根目录 VERSION.md）：

1. **baton**：`uv run pyinstaller baton.spec` → `dist/baton`；
2. **podium**：`uv run pyinstaller podium.spec` → `dist/podium`。**不设 `PODIUM_WEBROOT`**（脚本会显式撤掉该环境变量）：musical 独立进 .app 的 Resources，podium onedir 里不允许内嵌 musical（无双份是硬约束，组装时校验）；
3. **musical**：`musical/frontend` 里 `npm ci + npm run build` → `musical/src/conductor/musical`；
4. **组装**：Swift release 编译 + Resources 三件套 + 图标 + Info.plist；
5. **签名与公证**：嵌套二进制逐个签名 → .app 签名 → 公证装订 → DMG → 签名 DMG → 公证装订（证书/凭证缺失时回退临时签名并提示；CI tag 流水线强制完整链）。

发布走 `installer/make-release.sh`（macOS 分支直接调用上面的全链脚本，不需要任何预构建产物）：

```bash
installer/make-release.sh    # 产出 dist/Conductor-<版本>-macos-<架构>.dmg
```

正式发版走 CI 的自动打包与 Release 发布（入口与版本规则见根目录 `VERSION.md`）；
本地随时仍可手动执行上面的命令打包。

产出：

- `stand/dist/Conductor.app`——可直接运行的 .app（Resources 三件套自包含，见下节）；直接跑 `build-app.sh` 时 DMG 默认也输出到 `stand/dist/`（make-release.sh 显式指定到仓库根 `dist/`）；
- `Conductor-<版本>-macos-<架构>.dmg`——发布镜像（`--app-only` 时不产出）；卷内含 Conductor.app 与「应用程序」文件夹替身，UDZO 压缩。版本号与文件名中的架构跟随构建机。

### 打包结构：Resources 三件套 + 显式 webroot

.app 完全自包含，不依赖本机任何已安装版本（不查 PATH、不读数据目录里的旧界面）：

```
Conductor.app/Contents/Resources/
├── podium/      # PyInstaller onedir（无内嵌 musical）
├── baton/       # PyInstaller onedir
└── musical/     # musical 构建产物（index.html + assets + .musical-version 版本标记）
```

- **web console 永远来自 app 内嵌 musical**：Supervisor 拉起 podium 时经 `PODIUM_WEBROOT=<app>/Contents/Resources/musical` 显式注入绝对路径。podium 的 webroot 推导顺序是「显式配置 > `$PODIUM_HOME/share/web` > sys.path 探测」，显式配置优先级最高——数据目录里残留的旧 `share/web`（install.sh 时代复制的旧界面）被绕开，「web console 不是最新 musical」的根因就此消除；
- **完整性守卫**：Supervisor 启动前校验 `Resources/musical/index.html` 存在（连同 podium / baton 可执行文件），缺失即进入错误状态，状态行显示 `app bundle incomplete (missing musical)`——绝不静默降级到别的 webroot；
- **`.musical-version`**：构建时取 `musical/pyproject.toml` 的版本写入 `Resources/musical/`，供排查与将来诊断展示；
- **进阶用法**：命令行直接跑 `Resources/podium/podium serve` 时不设 `PODIUM_WEBROOT`，webroot 会回落到 `$PODIUM_HOME/share/web`（有残留旧界面就会用到它）或 sys.path 探测；要界面就自行设 `PODIUM_WEBROOT=<app>/Contents/Resources/musical`。

构建脚本对 .app 做 Developer ID 正式签名并完成 Apple 公证与装订（凭证常驻构建机登录钥匙串，一次性准备见下节）；签名不含 App Sandbox entitlement（有意不启用，公证不要求沙盒，见下文已知限制）；本机无凭证时自动回退临时签名（`codesign -`）供开发调试。

### 签名与公证的一次性准备

构建机需要两样凭证：Developer ID Application 证书（签名用）与 notarytool 钥匙串凭证（公证用）。全部一次性准备、常驻登录钥匙串，不进仓库。四步：

1. **创建证书（网页 CSR 路径，中间证书必须选 G2）**：生成 CSR（openssl 生成 RSA 2048 私钥与 CSR，私钥立即 `security import` 导入登录钥匙串、明文私钥文件随即删除；也可用钥匙串访问的「证书助理」，私钥自动留在登录钥匙串）→ developer.apple.com → Certificates → 「+」→ Developer ID Application → 上传 CSR，中间证书选 **Developer ID Certification Authority (G2)** → 下载 .cer 后 `security import <cer> -k ~/Library/Keychains/login.keychain-db` 导入登录钥匙串（**不要双击 .cer**，那会进系统钥匙串、与私钥分居两处）。注意：Xcode「Manage Certificates」一键创建走旧 Sub-CA，其证书 2027-02-01 起失效，**不可用**；已建过旧证书的，删除本地旧证书与 Apple 后台的旧记录（上限 5 张）。验证：`security find-identity -v -p codesigning | grep "Developer ID Application"` 应恰好一行；
2. **授权非交互签名（两层都要做，缺一不可）**：第一层 `read -s KP && security set-key-partition-list -S apple-tool:,apple: -s -k "$KP" ~/Library/Keychains/login.keychain-db`（`read -s` 传密码，不回显、不进 shell 历史）；第二层在**图形界面终端**对任意临时二进制执行一次真实 `codesign --force --sign <身份>`，弹窗输入登录密码并点「**始终允许**」——完成两层后，SSH / CI 等无图形界面的会话才能非交互签名，任一层不通过都会报 `errSecInternalComponent`；
3. **创建公证凭证**：appstoreconnect.apple.com → 用户和访问 → App Store Connect API → 生成密钥（角色 Developer 及以上），下载 .p8，记下 Key ID 与 Issuer ID；执行 `xcrun notarytool store-credentials conductor-notary --key <p8路径> --key-id <KeyID> --issuer <IssuerID>`；.p8 原文件导入成功后立即删除（或移入个人加密存储），不进仓库；
4. **验证**：`stand/scripts/sign-notarize.sh doctor`——四项证书检查（在登录钥匙串、唯一、现行链 G2、实测签名）+ 公证工具与凭证，全部「通过」即就绪（退出码非 0 时按提示补齐再跑）。

证书有效期约一年（G2 政策，实测 395 天，以实际签发为准），到期前一个月重做第 1、2 步。

构建与签名相关的三个环境变量：

| 变量 | 默认 | 说明 |
|---|---|---|
| `CONDUCTOR_SIGN_MODE` | `auto` | `auto`：身份与公证凭证齐备走完整链，缺任一回退临时签名（原因打印一行）；`developer-id`：CI 用，缺任一立即失败（不允许无签名产物进 Release）；`ad-hoc`：强制临时签名（本地快速构建、排查问题用） |
| `CONDUCTOR_SIGN_IDENTITY` | 自动探测 | 签名身份，缺省取钥匙串里唯一的 Developer ID Application 身份（多条匹配时报错退出，需清理旧证书或显式指定）；可填证书全名或 SHA-1 哈希 |
| `CONDUCTOR_NOTARY_PROFILE` | `conductor-notary` | notarytool 钥匙串凭证名 |

签名公证的全部实现与 `--help` 用法见 `stand/scripts/sign-notarize.sh`，`build-app.sh` 只做编排调用。`--app-only` 只签名不公证（公证要等 Apple 服务往返，开发迭代不承担这个等待）；developer-id 模式下的产物已签名未装订，仅供本机调试，不可对外分发（构建输出有明确提示）。

测试（纯逻辑单元测试，不依赖界面）：

```bash
cd stand && swift test
```

## 工作原理（当前已实现）

- 应用启动后按 `stand.json` 配置（`~/.conductor/podium/stand.json`，首次启动自动生成，权限 0600）托管 podium 子进程；
- **菜单**：点开菜单栏图标是系统原生下拉菜单（固定结构）：头行（剪影 logo + Conductor + 版本）→ 状态行（Running — 127.0.0.1:4099 等，六种状态各有文案）→ Turns in 7 days → Tokens in 7 days → Conductor 账号状态行（Not signed in / Connected / Disconnected 三态，见下）→ Open Web Console → Operator（运行中 = Stop + Restart；已停止 / 错误 = Start + Restart 禁用；只观察模式不出现）→ Sign in… / Sign out（按登录状态二选一显隐）→ Settings… → Quit Conductor。取不到统计时显示「—」；
- **登录环境解析**：每次启动 podium 前执行一次登录 shell（`$SHELL -il -c printenv`，5 秒超时）拿到用户终端的完整环境（PATH、API Key 等）注入子进程。用户新装 agent 命令行程序后，重启 podium 即生效；
- **端口身份判定**：启动前探测 `/api/health`——已有 podium 在跑则进入只观察模式（不重复启动、不做托管操作）；端口被外来进程占用则进入错误状态，绝不去动那个进程；
- **崩溃自动重启**：子进程意外退出按 1 → 2 → 5 → 10 秒间隔逐次加长重启，稳定运行满 60 秒计数清零；运行中每 5 秒健康轮询，连续 3 次失败判定卡死并按崩溃处理；
- **退出清理链**：菜单「Quit Conductor」、Cmd+Q、直接对应用发 `kill -TERM` / `kill -INT` 都走同一条链——先向 podium 发 SIGTERM（最多等 10 秒，仍在则 SIGKILL），再退出应用，不留孤儿进程；
- **统计与实时**：轮询 `/api/stats`（30 秒）与 `/api/sessions?limit=1000`（15 秒）驱动菜单两行统计与「等待人工输入」系统通知，点击通知直达对应会话页；实时状态的出口是菜单栏图标角标（等待人工 / 错误）与系统通知，详情在 Web 控制台查看；
- **Conductor 账号与远程访问**（work item 288；远程连接默认关闭，启用是设置里的独立项）：
  - 菜单账号状态行三态——`Conductor: Not signed in`（podium 未登录，或取不到快照）、`Conductor: Connected`（出站隧道就绪）、`Conductor: Disconnected`（已登录但隧道未接通，含未启用远程）；数据来自与本机统计同节奏（30 秒）的 `GET /api/conductor/account` 轮询，设置窗口打开时立即补查一次；
  - `Sign in…`：调 podium 本机接口 `POST /api/conductor/account/login`（设备名取 Mac 本机名称），podium 发起浏览器设备授权（8 位确认码），stand 打开返回的 `verification_url`，用户在已登录 conductor 账号的浏览器确认后登录完成；**登录成功不自动启用远程连接**；
  - `Sign out`：调 `DELETE /api/conductor/account`，podium 先由 conductor 删除设备与服务，再清除本机授权；
  - 设置窗口「Conductor Remote Access」区块：`Conductor URL (https)` 文本框 + `Connect to Conductor (remote access)` 开关，保存走 `PUT /api/conductor/remote`（填了地址才有意义，启用后 podium 主动向 conductor 发起出站连接）；
  - 无 stand 的平台由 podium CLI 承担同一流程：`podium account login / status / logout`（见 podium/docs/api.md §22）；
- **设置窗口**（菜单「Settings…」）：可视化编辑 stand.json 全部字段（监听地址 / 端口、Basic 与 API Token 凭证、行为开关、Session Title LLM 三字段），行内校验（阻断性的只剩端口范围、Basic 用户名与密码成对、LLM 的 URL 与模型配齐及 http(s) 形态三类）；host 填非回环地址且未配置任一凭证时，Service 分组下方显示一条**不阻断**的提示行（Will listen on <host> without credentials — everyone on the network can access this podium, including the terminal channel，将来时——表单未保存时 podium 还在听旧地址），「应用」照常可用，配置任一凭证后提示行消失（§3.10 修订：移除了原先的「非回环地址必须已配凭证」阻断校验，与 podium 行为对齐——podium 无凭证启动也从不阻断、只在启动日志打警告），「应用」保存后按运行状态分别处理——只改行为开关不重启；托管运行中先查在途任务、有在途任务先弹中断确认；已停止只保存；只观察 / 错误状态对新地址重新判定端口；崩溃退避等待中取消排队立即重启。密码与 token 用安全输入框，不回显明文；
- **Session Title LLM 区块**（2026-11-06 新增）：Endpoint URL / API Key / Model 三个字段，配置 podium 给每个**新建会话**用自建 LLM 端点生成简短标题（请求为 OpenAI 兼容 `/chat/completions` 形态；三字段全空 = 关闭，标题保持首条消息截断的 50 个字符；api_key 可留空 = 免鉴权网关）。应用时同步写入数据目录的 `llm.json`（podium 每次创建会话时重新读取，**保存即对下一个新会话生效，不需要重启 podium**；三字段全空则删除文件关闭生成）；这些字段不触发任何重启，与行为开关同属「只保存」层；文件权限 0600（api_key 在里面）。配置语义与生成失败时的行为见 podium/README「会话标题 LLM 生成」一节；
- **打开 Web 控制台**：按凭证状态构建 URL——无凭证 / 仅 Basic 直接开 `/web/`（Basic 由浏览器原生密码框处理）；配置了 api_token 时拼 `?token=` 放在 `#` 之前（musical 启动引导消费并清除地址栏，见 musical/README「启动时 `?token=` 引导」）；
- **开机自启**：登录项同步由 `LoginItemSync` 每次启动决策（Issue #181 后由「一次性注册」改为「同步对齐」）：首次启动注册 SMAppService 登录项（注册失败只发一条系统通知，不打断启动）；登录项生效中时每次启动幂等重注册，把记录拉回当前 .app 位置（自愈被开发构建污染或在标准位置内移动导致的记录漂移）；在「系统设置 → 通用 → 登录项」移除后，应用下次启动检测到「上次生效这次消失」即置位 `stand.json` 的 `login_item_user_disabled`，尊重选择、此后不再注册。应用内没有任何自启开关。**仅标准安装位置（`/Applications`、`~/Applications` 根目录）参与登录项管理**——项目目录里的开发构建完全不碰登录项（注册会把开发路径写进系统登录项、注销会误删正式版的记录）；.app 移出标准位置后登录项不会再被自动纠正，在系统设置里重新添加即可；
- **单实例**：启动时对 `stand.lock` 加排他文件锁，拿不到说明已有实例在跑——弹提示（"Conductor is already running."）后退出；锁随进程退出自动释放，不留残留；
- 开发调试可用 `STAND_PODIUM_EXEC` / `STAND_BATON_EXEC` / `STAND_MUSICAL_DIR` 环境变量覆盖内嵌产物路径（musical 覆盖目录里必须有 index.html 才算数）。

## 界面文案

stand 的**用户可见文案一律英文**：菜单（M-2）、设置窗口（标题 "Conductor Settings"）、系统通知、在途任务中断确认框、单实例提示、打包事故 fatalError 文案（M-3 清场）。代码注释与仓库文档（含本文件）仍按仓库现行中文规范，不在英文化范围。验证用 grep 断言：`grep -rn "[一-龥]" stand/Sources` 仅命中注释（macOS grep 的多字节区间会把 em-dash / 省略号误判为命中，权威检查用 perl 按 U+4E00–U+9FFF 扫字符串字面量，见 M-3 提交说明）。

## 当前进度

- [x] P1 工程初始结构：Swift Package 骨架、MenuBarExtra（window 样式）面板、三态状态模型、`build-app.sh` 组装可运行的 .app
- [x] P2 子进程托管：ShellEnv 登录环境解析、SettingsStore（stand.json 读写）、Supervisor（启动 / 停止 / 崩溃重启 / 健康轮询 / 端口身份判定 / 只观察模式）、信号清理链、.app 内嵌 podium + baton、面板托管操作与控制台打开
- [x] P3 统计与实时：统计摘要与在途任务轮询（`/api/stats`、 `/api/sessions?limit=1000`）、点击直达会话页、等待人工输入与崩溃重启两类系统通知、musical 启动时 `?token=` 引导（§4.12）
- [x] P4 设置窗口与自启：独立设置窗口（全字段表单 + 行内校验 + 应用 / 还原 + 按运行状态分别处理）、SMAppService 开机自启开关、单实例文件锁、首次保存修复（SettingsStore.save 目标不存在时改走移动）
- [x] P5 发布与文档：build-app.sh 版本号改读根 pyproject.toml 并产出 DMG、make-release.sh 的 macOS 产物改 DMG、install.sh / uninstall.sh 移除 Darwin 支持、stand 文档（本文件 + docs/architecture.md）、根 README / installer 文档 / AGENTS.md 同步
- [x] UI-1 图标资产与管线：conductor-mark.svg 权威源（musical LogoMark17 坐标合并，与真实组件渲染逐像素一致）、make-icons.sh 再生脚本（cairosvg 按需拉取）、AppIcon.icns（暗底绿剪影）与 MenuBarMark.pdf（template 矢量图）随仓库提交、菜单栏图标换为剪影六状态合成（透明度 + 角标，template 自动适配明暗）、build-app.sh 拷 icns 并写 CFBundleIconFile
- [x] UI-2 面板重设计：Palette 令牌（NSColor dynamicProvider 明暗映射，取值对齐 designs/web/design-tokens.md 的 paper / terminal 皮肤）、面板按 §4.4 重写（360pt；头部品牌 + 版本、状态条状态色圆点、主操作唯一 prominent、统计三列数字卡片 monospacedDigit、在途任务行 provider 胶囊 + 悬停高亮、启动 / 停止 / 重启紧凑三等分、底部文字按钮含数据目录 / 日志目录、空态剪影）、MenuBarMark 六状态合成参数断言测试与 plainImage 缓存
- [x] UI-3 设置窗口统一与走查收口：设置窗口与面板共用 Palette（区块标题 caption secondary、「应用」accent tint、校验错误 err 色，§4.5）、swift test 全量复验通过、build-app.sh --app-only 组装通过、make-icons.sh --check 产物与 SVG 再生一致；无录屏权限无法自动化的视觉走查项登记在下方「遗留项」
- [x] M-1 podium tokens_7d：`/api/stats` 新增 7 天窗口 token 聚合，api.md §14 登记，7 天内/外构造数据对比测试
- [x] M-2 菜单重写：MenuBarExtra 切 `.menu` 系统原生样式，8 项固定结构（头行 / 状态行 / 两行统计 / Open Web Console / Operator 子菜单 / Settings / Quit），英文状态词与统计行（取不到显示「—」），Operator 规则（运行中 Stop+Restart、已停止/错误 Start+禁用 Restart、只观察不出现），开机自启改为首次启动一次性注册（应用内开关与关联状态全部删除），UI-2 的窗口可见通知刷新机制随面板移除，状态行 / Operator / 统计行断言测试 20 例；六种状态菜单走查登记在下方「遗留项」
- [x] M-3 文案清场与走查：设置窗口（标题 Conductor Settings，字段占位 / 分组 / 按钮 / 行内校验 / 应用结果回显 / 中断确认框）、系统通知（等待人工 / 崩溃重启 / 自启注册失败）、单实例提示、打包事故 fatalError 全部英文化；`grep "[一-龥]" stand/Sources` 断言仅剩注释；设置入口走查断言测试 3 例（窗口标题英文、关窗再点复用同一窗口、重开重新回读 stand.json）；M-1 审阅两条不阻塞建议闭环（test_api_stats.py 补 tokens（30 天窗口）.available=true 且 tokens_7d.available=false 混合场景、api.md §14.1 末条措辞改为「窗口边界与 turns_7d 一致（7 天）」）；swift test 103 例与 uv run pytest 1127 例全绿
- [x] M-4 自包含打包与构建编排：Supervisor 拉起 podium 前注入 `PODIUM_WEBROOT=<app>/Contents/Resources/musical`（显式配置优先级最高，数据目录残留的旧 share/web 被绕开，根因消除）+ `Resources/musical/index.html` 完整性守卫（缺失进错误状态 `app bundle incomplete (missing musical)`，不静默降级）；build-app.sh 全链编排（baton → podium → musical → 组装 → 临时签名 → DMG，`--podium-dir` / `--baton-dir` / `--musical-dir` 复用跳过，撤掉 PODIUM_WEBROOT 保证 podium onedir 无内嵌 musical + 组装时双份校验，Node 缺失清晰报错，`.musical-version` 写入 Resources/musical）；make-release.sh macOS 分支简化（去掉 dist 预检，直接全链调 build-app.sh）；`STAND_MUSICAL_DIR` 开发覆盖；新增测试 4 例（webroot 缺失 / 无 index.html 进错误状态不拉起子进程、PODIUM_WEBROOT 注入落盘断言、环境组装覆盖旧 webroot 残留）；进程级冒烟：bundle 内 podium 按 Supervisor 同款环境拉起，`/web/` 与 Resources/musical 逐字节一致、改标记文件即反映、旧 share/web 残留场景仍出 Resources 版本（对照组证实无显式 webroot 时残留确实会被命中）、干净树一条 make-release.sh 出 DMG
- [x] 设置窗口表单空白修复（P4 潜伏 bug）：macOS 上 `Form` 是贪婪容器，窗口初始高 0 时表单接受 0 高被布局锁死（窗口稳态 460×80，只剩 Revert / Apply 按钮）；修复 = 表单 `.fixedSize(horizontal: false, vertical: true)`（按内容真实高度撑开）+ `show()` 创建窗口后显式 `setContentSize` / `contentMinSize` 兜底（不依赖 AppKit fitting size 二次撑开时序）；`SettingsWindowTests` 补渲染回归断言 2 例（窗口内容高 > 300 且 Form 滚动区可见高 > 100；人为制造校验错误时窗口自适应增高、按钮不被挤出可视区、表单不被压出滚动条）；排查报告 `.opencode/bugs/2026-10-31-settings-window-blank-form.md`
- [x] 设置窗口超高修复（2026-11-06 回归）：新增 Session Title LLM 区块后表单比屏幕高，窗口高度又完全跟随内容撑开、没有上限，底部「应用 / 还原」按钮被顶出屏幕外点不到；修复 = 窗口高度按屏幕可用高度收敛（`SettingsWindowMetrics`：上限 = `NSScreen.visibleFrame.height - 80`，上下限写入 `contentMinSize` / `contentMaxSize`）+ 表单包进 ScrollView（内容超出窗口在表单区内部滚动，校验文案与按钮行在滚动区外始终可见可点；屏幕装得下时窗口仍按内容真实高度撑开、无滚动条）；窗口不再跟随内容自动增高（内容增多改为多滚动，语义见 `testValidationErrorKeepsWindowWithinScreenAndButtonsVisible`）；`SettingsWindowMetricsTests` 4 例断言收敛规则
- [x] Conductor 账号接入（work item 288，任务 C 配套）：菜单新增 Conductor 账号状态行（`MenuLine.conductor` 三态：Not signed in / Connected / Disconnected）与 `Sign in…` / `Sign out`（按登录状态显隐，登录成功不自动启用远程连接）；设置窗口新增「Conductor Remote Access」区块（URL + 远程开关，`PUT /api/conductor/remote`）；`PodiumClient` 新增账号状态 / 发起登录 / 退出登录 / 远程设置四个本机端点调用（配置了本地凭证照常透传）；账号快照随统计 30 秒轮询、打开设置窗口立即补查；`MenuContentTests` 状态行与显隐断言、`ConductorAccountClientTests` 快照解码断言

## 遗留项（最终验收前需人工走查）

- **菜单六状态走查**：代码层已由 `MenuContentTests` 断言（状态行六态文案、Operator 四规则、统计行缩写与「—」），实际渲染需人工点开菜单核对——系统原生下拉（正常宽度、原生高亮、无自定义面板痕迹）、头行 logo 灰化、六种状态的状态行与图标角标、Operator 子菜单显隐与禁用、错误状态 `Error — port 4099 already in use` 类文案；
- **设置窗口英文化走查（M-3）**：代码层已由 `SettingsWindowTests` 断言（窗口标题 "Conductor Settings"、重开复用同一窗口、重开重新回读 stand.json），`SettingsValidationTests` 断言英文校验文案与保存分流消息；需人工打开核对：菜单点 Settings… → 窗口立即出现并获得焦点、字段占位（Host / Port / Basic Auth Username / Basic Auth Password / API Token）、分组标题（Service / Credentials / Behavior）、按钮（Apply / Revert）、行内校验提示、应用结果回显、在途任务中断确认（"N active turn(s) will be interrupted. Apply anyway?"，Apply / Cancel）、单实例提示（"Conductor is already running."）与两类系统通知文案；
- **Conductor 账号与远程开关走查（work item 288）**：代码层已由 `MenuLine.conductor` 三态断言、`Sign in…` / `Sign out` 显隐断言与 `ConductorAccountClientTests` 快照解码断言覆盖；需人工核对：podium 未登录时菜单显示 `Conductor: Not signed in`、点 `Sign in…` 后浏览器打开 conductor 授权确认页（8 位确认码一致）且批准后菜单随轮询变化、启用远程后状态行到 `Conductor: Connected`、`Sign out` 后回到 Not signed in、设置窗口「Conductor Remote Access」区块的保存 / 回显与 URL 校验提示、明暗两种外观下的菜单与设置窗口渲染；
- **干净环境全功能走查**：本阶段以「临时 HOME + 隔离数据目录」做了等价验证（DMG 结构、全新数据目录首启、托管、清理链，见下）；新用户账户下的真实走查（挂载 DMG → 拖入应用程序 → 双击打开）需人工执行；
- **正式签名 DMG 的 Gatekeeper 走查（T3 登记）**：给下载的 DMG 保留隔离属性（从浏览器下载即有；本机已有文件可用 `xattr -w com.apple.quarantine "0081;6700000000;Safari;" <DMG路径>` 补上），然后双击挂载 → 拖入「应用程序」→ 双击 Conductor.app，应只弹一次常规「已从互联网下载」确认框，点「打开」直接运行（无需右键放行）；同一包再确认：菜单栏图标与面板、podium 托管（面板状态行 Running）、设置窗口可打开、开机自启注册（「系统设置 → 通用 → 登录项」出现 Conductor）全部正常。签名与装订状态已由 T3 自动化验证（`spctl` accepted / `stapler validate` 通过），此项只需人工确认交互路径。
- 设置窗口的视觉确认（UI-3 走查清单，本开发环境无录屏权限、无法截图比对，均已在代码层核对、观感项需人工确认）——已代码核对：设置窗口与菜单共用 Palette（区块标题 caption secondary、「应用」accent tint、校验错误 err 色）；需人工打开核对：设置窗口（P4）窗口布局、行内校验提示、应用结果回显、在途任务中断确认弹窗、明 / 暗两种外观；
- 开机自启的系统设置移除验证：首启注册已在隔离数据目录实机验证（登录项出现、重启不重复注册、幂等）；「系统设置里移除登录项 → 重启应用不再出现」与「重启机器 → 登录后自动就绪」需人工执行；
- 图标实机走查：六状态图标已离屏渲染比对（见 docs/architecture.md「视觉资源管线」），但真实菜单栏在明 / 暗两种外观与默认 / 放大辅助功能两档缩放下是否清晰可辨、以及 .app 在 Finder / 系统设置登录项 / 通知中心是否显示品牌图标，需人工在实机确认。

## 图标与视觉资源

- **权威源**：`stand/Resources/logo/conductor-mark.svg`，指挥家剪影单色矢量图，颜色用 `currentColor`。坐标来自 musical 的 `LogoMark17` 组件（`designs/conductor-web.pen` 设计稿经 pencil 导出的机器生成坐标），pencil 导出不可用时的合并备选路径已做过逐像素比对（与 musical dev 页真实组件渲染差异为 0）。**改图形只改这个 SVG，禁止手绘新图**；
- **菜单栏图标**：`stand/Sources/Stand/Resources/MenuBarMark.pdf`（上面 SVG 的纯黑矢量导出，18pt，随包嵌入），运行时由 `MenuBarMark.swift` 按状态合成 template 图：透明度与角标规则见 docs/architecture.md 的状态表。template 图（纯黑 + 透明）由系统自动适配明 / 暗菜单栏，所以角标不用彩色；
- **应用图标**：`stand/Resources/logo/AppIcon.icns`（暗底 `#0E140E` + 绿 `#4AFF8A` 剪影圆角矩形，颜色取自 `designs/web/design-tokens.md`），由 `build-app.sh` 拷进 .app 并写 `CFBundleIconFile`；
- **设置窗口配色（Palette）**：`Sources/Stand/Palette.swift` 集中定义 accent / accentSoft / ok / warn / err 五个令牌，用 NSColor 的 dynamicProvider 做明暗映射——浅色对齐 paper 皮肤、深色对齐 terminal 皮肤（取值对照表见 docs/architecture.md「设置窗口视觉统一」一节），**禁止取新值**；菜单本身是系统原生渲染，不用 Palette；其余文字 / 背景一律系统语义色；
- **再生**：改了 SVG 后跑 `stand/scripts/make-icons.sh` 重新生成两份产物（cairosvg 用 `uv run --with` 按需拉取，不进依赖树）；`stand/scripts/make-icons.sh --check` 可验证提交产物与 SVG 再生结果一致。

## 已知限制

- 测试、Preview、运行期与构建过程的临时文件统一写入 `$HOME/.agents/tmp/` 的独立子目录；
- 登录环境解析不支持多行取值的环境变量（printenv 输出里没 = 号的行直接丢弃）；
- shell 配置文件里的调试输出（例如遗留的 echo）会被当成环境变量注入给 podium，请保持 shell 配置文件无杂散输出；
- **有意不启用 App Sandbox**（签名不含 sandbox entitlement）：沙盒会被子进程继承，podium、baton、agent 命令行程序全部关进容器后将无法读写用户的任意项目目录、无法正常使用用户自装的命令行程序（homebrew 等），核心功能会全部失效（VS Code、iTerm2、Docker Desktop 等需要横跨用户文件系统的开发工具都不沙盒，同理）。对应措施：默认回环监听（stand.json 的 host 缺省仍是 127.0.0.1，扩大监听范围是用户主动选择）、非回环无凭证时设置窗口显示不阻断的风险提示行、Developer ID 签名 + Apple 公证（公证不要求沙盒）；
- 数据目录放在真实 `$HOME/.conductor/podium`（不进 App Sandbox 容器）：与「终端里手动 `podium serve`」共用同一个数据库与会话历史（只观察模式也依赖这一点），目录三平台统一、Time Machine 正常备份；
- 非沙盒应用的已知行为：首次访问「桌面 / 文稿 / 下载」等受 TCC 保护的目录时，macOS 会弹授权框（归属 Conductor.app），属正常现象；
- 登录项按路径注册：.app 在标准安装位置内移动后，下次启动自动重注册拉回；移出标准位置（如拖回项目目录）则登录项不再被自动纠正，在「系统设置 → 通用 → 登录项」重新添加即可；
- 正式签名 + 公证：下载的 DMG 双击打开只需一次常规的「已从互联网下载」确认；仅当构建机缺凭证回退临时签名时，才需要右键 → 打开放行（此时构建日志有明确提示）。
