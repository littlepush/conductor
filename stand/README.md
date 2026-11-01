# stand（谱架）

conductor 的 macOS 菜单栏应用，对外名称 **Conductor（Conductor.app）**。常驻菜单栏，负责托管 podium 子进程（开机自启、环境解析、崩溃重启）、提供 Web 控制台入口与统计 / 实时状态查看。

设计文档：`.opencode/plans/req-macos-menubar-stand-design.md`；内部架构详见 [docs/architecture.md](docs/architecture.md)。

## 与其他子项目的关系

- 独立 Swift Package，**不参与 uv workspace**，构建走自身的 `scripts/build-app.sh`；
- 通过 podium 现有 HTTP API 交互，podium / baton 源码零改动；
- macOS 的正式发布形态是 **DMG 镜像**（`Conductor-<版本>-macos-<架构>.dmg`），由 `installer/make-release.sh` 在 macOS 构建机上产出；Linux / Windows 发布流程不受影响；
- 本目录只放源码与构建脚本，打包产物（.app / DMG）输出到 `dist/`（已被 `.gitignore` 忽略）。

## 安装（用户视角）

1. 下载对应架构的 DMG（arm64 或 x86_64，发布页面标注）；
2. 双击挂载，把 **Conductor.app 拖进「应用程序」文件夹**（卷内有替身，拖一下即完成安装）；
3. 首次打开：构建产物为临时签名（无 Apple 开发者账号），且下载的 DMG 带系统隔离属性——**右键 → 打开**，在弹出的确认框里点「打开」放行一次即可（之后双击正常）；
4. 菜单栏出现 Conductor 图标，podium 由应用自动托管启动；**首次启动会自动注册开机自启**（「系统设置 → 通用 → 登录项」里出现 Conductor，可在此移除；移除后应用不会反复注册）。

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
stand/scripts/build-app.sh --version <版本号>           # 覆盖版本号（默认读 podium/pyproject.toml，与 make-release.sh 同源）
```

五个阶段按序执行并各自打印组件版本号：

1. **baton**：`uv run pyinstaller baton.spec` → `dist/baton`；
2. **podium**：`uv run pyinstaller podium.spec` → `dist/podium`。**不设 `PODIUM_WEBROOT`**（脚本会显式撤掉该环境变量）：musical 独立进 .app 的 Resources，podium onedir 里不允许内嵌 musical（无双份是硬约束，组装时校验）；
3. **musical**：`musical/frontend` 里 `npm ci + npm run build` → `musical/src/conductor/musical`；
4. **组装**：Swift release 编译 + Resources 三件套 + 图标 + Info.plist；
5. **临时签名** → hdiutil 打 DMG（UDZO 压缩）。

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

无 Apple 开发者账号，构建脚本对 .app 做临时签名（`codesign -`，Apple Silicon 运行的硬性要求），**签名不含 App Sandbox entitlement（有意不启用，见下文已知限制）**；将来申请开发者账号后补正式签名与公证，属后续可选项。

测试（纯逻辑单元测试，不依赖界面）：

```bash
cd stand && swift test
```

## 工作原理（当前已实现）

- 应用启动后按 `stand.json` 配置（`~/.conductor/podium/stand.json`，首次启动自动生成，权限 0600）托管 podium 子进程；
- **菜单**：点开菜单栏图标是系统原生下拉菜单（8 项固定结构）：头行（剪影 logo + Conductor + 版本）→ 状态行（Running — 127.0.0.1:4099 等，六种状态各有文案）→ Turns in 7 days → Tokens in 7 days → Open Web Console → Operator（运行中 = Stop + Restart；已停止 / 错误 = Start + Restart 禁用；只观察模式不出现）→ Settings… → Quit Conductor。取不到统计时显示「—」；
- **登录环境解析**：每次启动 podium 前执行一次登录 shell（`$SHELL -il -c printenv`，5 秒超时）拿到用户终端的完整环境（PATH、API Key 等）注入子进程。用户新装 agent 命令行程序后，重启 podium 即生效；
- **端口身份判定**：启动前探测 `/api/health`——已有 podium 在跑则进入只观察模式（不重复启动、不做托管操作）；端口被外来进程占用则进入错误状态，绝不去动那个进程；
- **崩溃自动重启**：子进程意外退出按 1 → 2 → 5 → 10 秒间隔逐次加长重启，稳定运行满 60 秒计数清零；运行中每 5 秒健康轮询，连续 3 次失败判定卡死并按崩溃处理；
- **退出清理链**：菜单「Quit Conductor」、Cmd+Q、直接对应用发 `kill -TERM` / `kill -INT` 都走同一条链——先向 podium 发 SIGTERM（最多等 10 秒，仍在则 SIGKILL），再退出应用，不留孤儿进程；
- **统计与实时**：轮询 `/api/stats`（30 秒）与 `/api/sessions?limit=1000`（15 秒）驱动菜单两行统计与「等待人工输入」系统通知，点击通知直达对应会话页；实时状态的出口是菜单栏图标角标（等待人工 / 错误）与系统通知，详情在 Web 控制台查看；
- **设置窗口**（菜单「Settings…」）：可视化编辑 stand.json 全部字段（监听地址 / 端口、Basic 与 API Token 凭证、行为开关），行内校验（阻断性的只剩端口范围、Basic 用户名与密码成对两类）；host 填非回环地址且未配置任一凭证时，Service 分组下方显示一条**不阻断**的提示行（Will listen on <host> without credentials — everyone on the network can access this podium, including the terminal channel，将来时——表单未保存时 podium 还在听旧地址），「应用」照常可用，配置任一凭证后提示行消失（§3.10 修订：移除了原先的「非回环地址必须已配凭证」阻断校验，与 podium 行为对齐——podium 无凭证启动也从不阻断、只在启动日志打警告），「应用」保存后按运行状态分别处理——只改行为开关不重启；托管运行中先查在途任务、有在途任务先弹中断确认；已停止只保存；只观察 / 错误状态对新地址重新判定端口；崩溃退避等待中取消排队立即重启。密码与 token 用安全输入框，不回显明文；
- **打开 Web 控制台**：按凭证状态构建 URL——无凭证 / 仅 Basic 直接开 `/web/`（Basic 由浏览器原生密码框处理）；配置了 api_token 时拼 `?token=` 放在 `#` 之前（musical 启动引导消费并清除地址栏，见 musical/README「启动时 `?token=` 引导」）；
- **开机自启**：首次启动自动注册 SMAppService 登录项一次（注册失败只发一条系统通知，不打断启动），之后任何启动不再注册——在「系统设置 → 通用 → 登录项」移除后应用尊重选择、不反复注册；应用内没有任何自启开关。应用需放在稳定位置（建议 `/Applications`），移动 .app 会导致登录项失效，在系统设置里重新添加即可；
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

## 遗留项（最终验收前需人工走查）

- **菜单六状态走查**：代码层已由 `MenuContentTests` 断言（状态行六态文案、Operator 四规则、统计行缩写与「—」），实际渲染需人工点开菜单核对——系统原生下拉（正常宽度、原生高亮、无自定义面板痕迹）、头行 logo 灰化、六种状态的状态行与图标角标、Operator 子菜单显隐与禁用、错误状态 `Error — port 4099 already in use` 类文案；
- **设置窗口英文化走查（M-3）**：代码层已由 `SettingsWindowTests` 断言（窗口标题 "Conductor Settings"、重开复用同一窗口、重开重新回读 stand.json），`SettingsValidationTests` 断言英文校验文案与保存分流消息；需人工打开核对：菜单点 Settings… → 窗口立即出现并获得焦点、字段占位（Host / Port / Basic Auth Username / Basic Auth Password / API Token）、分组标题（Service / Credentials / Behavior）、按钮（Apply / Revert）、行内校验提示、应用结果回显、在途任务中断确认（"N active turn(s) will be interrupted. Apply anyway?"，Apply / Cancel）、单实例提示（"Conductor is already running."）与两类系统通知文案；
- **干净环境全功能走查**：本阶段以「临时 HOME + 隔离数据目录」做了等价验证（DMG 结构、全新数据目录首启、托管、清理链，见下）；新用户账户下的真实走查（挂载 DMG → 拖入应用程序 → 右键打开 → 全功能）需人工执行；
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

- 测试与 Preview 的中间产物使用系统临时目录（`FileManager.default.temporaryDirectory` / `/tmp` 前缀路径），属规范豁免场景：由系统自动清理、不落项目目录；运行期与构建产物仍严格遵守临时文件只写 `.opencode/tmp/` 的要求；
- 登录环境解析不支持多行取值的环境变量（printenv 输出里没 = 号的行直接丢弃）；
- shell 配置文件里的调试输出（例如遗留的 echo）会被当成环境变量注入给 podium，请保持 shell 配置文件无杂散输出；
- **有意不启用 App Sandbox**（签名不含 sandbox entitlement）：沙盒会被子进程继承，podium、baton、agent 命令行程序全部关进容器后将无法读写用户的任意项目目录、无法正常使用用户自装的命令行程序（homebrew 等），核心功能会全部失效（VS Code、iTerm2、Docker Desktop 等需要横跨用户文件系统的开发工具都不沙盒，同理）。对应措施：默认回环监听（stand.json 的 host 缺省仍是 127.0.0.1，扩大监听范围是用户主动选择）、非回环无凭证时设置窗口显示不阻断的风险提示行、临时签名（将来正式签名 + 公证，公证不要求沙盒）；
- 数据目录放在真实 `$HOME/.conductor/podium`（不进 App Sandbox 容器）：与「终端里手动 `podium serve`」共用同一个数据库与会话历史（只观察模式也依赖这一点），目录三平台统一、Time Machine 正常备份；
- 非沙盒应用的已知行为：首次访问「桌面 / 文稿 / 下载」等受 TCC 保护的目录时，macOS 会弹授权框（归属 Conductor.app），属正常现象；
- 登录项按路径注册：移动 .app 会导致开机自启失效，在「系统设置 → 通用 → 登录项」重新添加即可；
- 临时签名 + 隔离属性：下载的 DMG 首次打开需「右键 → 打开」放行一次（上文「安装」一节有步骤）。
