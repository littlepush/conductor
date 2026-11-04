# stand 架构说明

本文面向开发者，讲清 Conductor.app（stand）的内部结构：进程模型、托管状态机、
环境组装、轮询与 API 对应、退出清理链、控制台 URL 规则、设置保存语义。
用户视角的说明见 [../README.md](../README.md)，设计定稿见
`.opencode/plans/req-macos-menubar-stand-design.md`。

## 进程模型

stand 与 podium 之间只有两条通道：**父子进程关系**（环境注入、信号、进程监视）
与 **HTTP API**（状态与统计）。没有私有协议，podium 感知不到 stand 的存在。

```mermaid
flowchart TB
    subgraph macOS["macOS（DMG 安装后）"]
        Login["开机登录"] -->|SMAppService 登录项| APP["Conductor.app（stand，Swift）<br/>菜单栏常驻 · LSUIElement"]
        APP -->|"①$SHELL -il -c printenv<br/>解析登录环境"| ENV["登录环境<br/>（PATH / API Key 等）"]
        ENV -->|"②注入环境变量<br/>PODIUM_HOST/PORT/凭证/BATON_EXEC"| PODIUM["podium 子进程<br/>（.app 内嵌 onedir）"]
        PODIUM -->|"spawn per turn"| BATON["baton 子进程"]
        BATON --> AGENT["agent 命令行程序<br/>（PATH 来自登录环境）"]
        APP -->|"③HTTP 轮询<br/>health 5s / sessions 15s / stats 30s"| PODIUM
        APP -->|打开浏览器| WEB["Web 控制台<br/>/web/#/session/&lt;sid&gt;"]
        APP -->|系统通知| USER(["用户"])
    end
```

应用内的分工（`Sources/Stand` 是界面层，`Sources/StandKit` 是核心逻辑层）：

| 组件 | 职责 |
| --- | --- |
| `StandApp` / `AppDelegate` | 程序入口、MenuBarExtra（`.menu` 样式，系统原生下拉菜单）、首次启动一次性注册登录项、单实例锁接入、信号处理器安装 |
| `Supervisor` | podium 子进程托管：启动、停止、崩溃自动重启、健康轮询、端口身份判定、只观察模式 |
| `ShellEnv` | 登录 shell 环境解析 |
| `PodiumEnvironment` | 子进程环境变量组装（在登录环境之上覆盖写入 stand 的管理变量） |
| `PodiumClient` | HTTP 客户端：health / sessions / stats 请求与应答解析（含 `tokens_7d`） |
| `StatusPoller` | 菜单统计行的定时轮询（sessions 15 秒、stats 30 秒） |
| `SettingsStore` / `SettingsValidation` | stand.json 读写（0600、原子替换）与字段校验 |
| `RestartPolicy` | 崩溃重启的间隔策略（1 → 2 → 5 → 10 秒） |
| `SingleInstanceLock` | 数据目录下 stand.lock 的排他文件锁 |
| `HealthProber` | `/api/health` 端口探测（podium / 外来进程 / 空闲三态判定） |
| `Notifier` | 系统通知（授权请求、等待人工输入、崩溃重启、自启注册失败） |
| `Views/*` / `SettingsWindowController` | 菜单内容视图与独立设置窗口 |

## Supervisor 状态机

状态定义（`SupervisorState`）：

| 状态 | 含义 |
| --- | --- |
| `stopped` | 未托管（未启动、已停止，或错误之后的静止状态） |
| `starting` | 正在启动（端口判定 / 解析环境 / 拉起子进程） |
| `running(version, pid)` | 托管运行中；版本号等首次健康轮询应答后才有 |
| `restartPending(attempt, delay)` | 崩溃后等待自动重启，附带第几次崩溃和等待时长 |
| `observing(version)` | 端口上已有外部 podium 在跑：只观察，不做托管操作 |
| `error(说明)` | 无法托管（例如端口被外来进程占用），附说明文字 |

状态流转（全部发生在 Supervisor 的串行队列上，界面镜像经主线程发布）：

```
                 ┌────────────┐  端口空闲   ┌──────────┐
   start() ───▶ │  starting  │ ─────────▶ │ running  │ ──▶ 每 5 秒健康轮询
                 └─────┬──────┘            └────┬─────┘      连续 3 次失败
                       │ 端口上是 podium        │ 进程意外退出      │（宽限期后）
                       ▼                        ▼                 ▼
                 ┌──────────┐            ┌──────────────┐   卡死：SIGTERM
                 │observing │            │restartPending│ ──▶ 10 秒后 SIGKILL
                 └────┬─────┘            └──────┬───────┘        │ 走崩溃路径
                      │ 配置变更重新判定         │ 等待到点 / 被新配置插队
                      ▼                        ▼
   端口被占用 ──▶ ┌──────────┐            ┌──────────┐
   （绝不干扰     │  error   │            │ starting │ …
    外来进程）    └────┬─────┘            └──────────┘
                      │ 配置变更后端口空闲
                      ▼
                 stopped ──▶ start() 回到 starting
```

要点：

- **端口身份判定先于一切拉起动作**：探 `/api/health`，有 podium 特征应答（version /
  protocol 字段）→ 只观察；端口被占但不是 podium → 错误状态，提示改端口，绝不干扰
  外来进程；空闲 → 正常拉起。判定原则与 install.sh 一致；
- **stop() 取消排队中的自动重启**（restartPending 的等待任务被撤销，退避计数清零）；
- **配置变更后的重新判定**（`reassessAfterSettingsChange`）只作用于只观察 / 错误两态：
  按新 host / port 重探端口——仍是外部实例则继续只观察、仍被占用则更新提示、空闲则
  回到已停止等用户手动「启动」。保存配置不等于启动服务。

## 环境组装顺序

每次启动（或重启）podium **之前**重新解析一次，保证拿到最新环境。两层组装：

**第 1 层：登录环境（`ShellEnv.resolve`）**

1. 取 `$SHELL`（缺省 `/bin/zsh`），执行 `$SHELL -il -c '/usr/bin/printenv'`，5 秒超时；
2. 输出按行解析，每行以**首个 `=`** 分隔为键值；行内没有 `=` 的行直接丢弃
   （多行取值的环境变量不支持，属已知限制）；
3. **跳过 shell 私有变量**（反映的是这次解析用的临时 shell 自身，不是用户环境，
   原样注入会污染子进程的语义）：`SHLVL`、`PWD`、`OLDPWD`、`_`；
4. 解析失败 / 超时 → 退回应用自身环境，并把 PATH 补成静态默认值
   `/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin`。

**第 2 层：stand 管理变量（`PodiumEnvironment.make` 覆盖写入）**

| 变量 | 取值 |
| --- | --- |
| `PODIUM_HOST` / `PODIUM_PORT` | stand.json 的 host / port |
| `PODIUM_AUTH_USER` / `PODIUM_AUTH_PASSWORD` / `PODIUM_API_TOKEN` | stand.json 凭证；**未配置时不仅不注入，还从基础环境里清掉同名残留**，避免用到旧值 |
| `PODIUM_BATON_EXEC` | `<app>/Contents/Resources/baton/baton` 绝对路径，杜绝 PATH 查找歧义 |
| `PODIUM_WEBROOT` | `<app>/Contents/Resources/musical` 绝对路径（M-4 起注入）。podium 推导 webroot 的顺序是「显式配置 > `$PODIUM_HOME/share/web` > sys.path 探测」，显式配置优先级最高——数据目录里残留的旧 `share/web` 永远被绕开，web console 永远等于 app 内嵌 musical。基础环境里残留的同名变量也会被这里覆盖 |

子进程规格：argv 只有 `podium serve`（全部参数经环境变量，凭证不进命令行）；
cwd = `~/.conductor/podium`（不存在时先创建，内容由 podium 自己初始化）。

**完整性守卫（M-4）**：拉起子进程前校验 `Resources/musical/index.html` 存在
（连同 podium / baton 可执行文件），缺失即进错误状态
`app bundle incomplete (missing musical)`，不拉起子进程——musical 是 web console
的唯一来源，缺失属于打包事故，必须大声失败，绝不静默降级到别的 webroot。

## 构建管线（build-app.sh 全链编排）

`stand/scripts/build-app.sh` 一条命令从源码产出 .app / DMG（make-release.sh 的
macOS 分支直接调用它，不需要任何预构建产物）：

```mermaid
flowchart LR
    S1["① baton<br/>uv run pyinstaller baton.spec<br/>→ dist/baton"] --> S4
    S2["② podium<br/>uv run pyinstaller podium.spec<br/>（显式撤掉 PODIUM_WEBROOT）<br/>→ dist/podium"] --> S4
    S3["③ musical<br/>npm ci + npm run build<br/>→ musical/src/conductor/musical"] --> S4
    S4["④ 组装 Conductor.app<br/>Swift release + Resources 三件套<br/>podium / baton / musical + .musical-version"] --> S5["⑤ 签名/公证/装订<br/>→ hdiutil 打 DMG<br/>→ 签名 DMG → 公证装订"]
```

- 每个阶段可用 `--podium-dir` / `--baton-dir` / `--musical-dir` 复用现成产物跳过
  （只改 Swift 时秒级重组装）；缺省全链构建，产物永远新鲜；
- **无双份是硬约束**：podium 构建时撤掉 `PODIUM_WEBROOT`，onedir 里不允许内嵌
  `conductor/musical`；组装时校验 `Resources/podium/_internal/conductor/musical`
  不存在，命中即报错拒绝；
- 前置检查：`uv`、`node`（20.19+ 或 22.12+，Vite 7 要求，仅现场构建 musical 时
  需要）、Xcode 命令行工具，缺失时报明确错误；
- 版本号：统一版本方案（见根目录 `VERSION.md`）——四个包共用根包
  `src/conductor/__init__.py` 的 `__version__`（与 make-release.sh 同源），
  `.musical-version` 写同一版本到 `Resources/musical/`。

## 轮询周期表

| 轮询 | 周期 | 超时 | 用途 |
| --- | --- | --- | --- |
| `/api/health`（Supervisor 健康轮询） | 5 秒 | 探测请求 2 秒 | 运行中监视：连续 3 次失败且子进程仍在、并超过启动宽限期 15 秒 → 判定卡死，按崩溃处理（SIGTERM，10 秒后补 SIGKILL） |
| `/api/sessions?limit=1000`（StatusPoller） | 15 秒 | 请求 5 秒 | 等待人工通知取在途任务明细（active_turn 非空的会话，逐条查 turn 详情补 wait_kind） |
| `/api/stats`（StatusPoller） | 30 秒 | 请求 5 秒 | 菜单统计行（Turns / Tokens in 7 days）+ 「等待人工输入」触发（sessions.waiting 从 0 变为大于 0 发系统通知） |

崩溃重启间隔（`RestartPolicy`）：第 1 次等 1 秒、第 2 次 2 秒、第 3 次 5 秒、之后
10 秒；稳定运行满 60 秒计数清零，下一次崩溃重新从 1 秒开始。

菜单体每次打开时由系统按 SwiftUI 视图最新状态求值重建（`.menu` 样式的原生行为），
不需要任何「打开时刷新」机制——UI-2 为 window 面板引入的 onAppear / 窗口可见通知
兜底刷新已随面板一并移除。

## 与 podium API 的对应关系

podium 零改动，stand 只消费现有接口（权威定义见 `podium/docs/api.md`）：

| stand 用途 | 接口 | 说明 |
| --- | --- | --- |
| 端口身份判定 + 运行状态 + 版本号 | `GET /api/health` | 永不鉴权（api.md §3），返回 version / protocol / baton_version；有 podium 特征应答即判定「自己的或外部的 podium」 |
| 等待人工通知的在途明细 | `GET /api/sessions?limit=1000` | 取列表里 `active_turn != null` 的会话（limit 取接口上限 1000，防漏报），逐条查 turn 详情补 wait_kind；点击通知直达 `#/session/<sid>` |
| 菜单统计行 | `GET /api/stats` | Turns in 7 days（`turns_7d.count`）与 Tokens in 7 days（`tokens_7d.total`，窗口固定 7 天；available=false 或取不到显示「—」） |
| 「等待人工输入」通知 | `GET /api/stats` 的 `sessions.waiting` | 0 → 大于 0 触发系统通知 |
| 设置保存的在途任务确认 | `GET /api/stats` 的 `sessions.active` | 托管运行中保存重启生效字段时，大于 0 先弹中断确认 |
| 打开 Web 控制台 | 浏览器直接访问 `/web/` | 静态资源不鉴权；数据请求的鉴权衔接见下表 |

## 退出清理链与信号处理

清理链只有一条，触发源共用：

```mermaid
flowchart LR
    A1["菜单「Quit Conductor」/ Cmd+Q"] --> CLEAN
    A2["signal SIGTERM"] --> CLEAN
    A3["signal SIGINT"] --> CLEAN
    CLEAN["统一清理链<br/>① 向 podium 发 SIGTERM<br/>② 最多等 10 秒，仍在则 SIGKILL<br/>③ 释放 stand.lock（最后）<br/>④ 退出应用"]
```

- stand 自身安装 SIGTERM / SIGINT 信号处理器：外部信号到达时不能假设主线程还能
  正常跑 AppKit 事件循环，处理器里执行与菜单退出完全相同的清理链；
- 锁**最后**释放：停 podium 最长 10 秒的窗口内，如果第三实例拿到锁会进入陈旧的
  只观察状态——先停干净再放行新实例；
- **注销 / 关机场景**：macOS 对 GUI 应用先走 AppKit 终止流程，宽限期后对残留进程
  直接 SIGKILL，并不等价于「给每个进程发一个可以慢慢处理的 SIGTERM」。stand 在
  流程内收到终止要求时走清理链，定位是**尽力优雅关停**；宽限期内没清完，podium 被
  SIGKILL，由 SQLite WAL 的崩溃安全保证数据不受损——这是最后保障，不是「保证优雅」。

## 打开 Web 控制台的 URL 构建规则

三种凭证状态都必须能直接打开，不允许出现打开后数据请求全部 401：

| stand.json 凭证状态 | 打开的 URL | 行为 |
| --- | --- | --- |
| 无凭证 | `http://<host>:<port>/web/` | 直接进入 |
| 仅 Basic | `http://<host>:<port>/web/` | 页面加载后首个 `/api/*` 请求收到 401 + `WWW-Authenticate: Basic`，浏览器弹原生密码框，输入一次后同源后续请求自动携带 |
| 配置了 api_token | `http://<host>:<port>/web/?token=<api_token>`（token 在 `#` 之前；直达会话为 `…?token=<api_token>#/session/<sid>`） | musical 启动引导读取该参数，把 LOCAL 服务器条目升级为 token 鉴权并用 `replaceState` 从地址栏清除 token（musical/README「启动时 `?token=` 引导」） |

只观察模式下 URL 按同一规则构建（外部实例的控制台可以打开）；错误状态（端口上是
外来进程）下「Open Web Console」禁用——端口上不是 podium，开了也打不开。只观察模式
下 stand.json 凭证与外部实例不匹配时统计行显示「—」，不弹错误框。

## 设置窗口保存语义

字段分两层（`SettingsValidation` 行内校验，阻断性的只剩端口 1–65535 与
Basic 用户名与密码成对两类；§3.10 修订后 host 非回环不再要求凭证，改为 Service 分组
下方的告知行——非回环且无凭证时显示「Will listen on <host> without credentials — everyone
on the network can access this podium, including the terminal channel」，配置任一凭证后
消失，Apply 保持可用；保存时对端口做占用探测仅提示不阻止）：

- **重启生效字段**：host、port、auth_user、auth_password、api_token——改变 podium
  子进程的注入环境，必须重启才能生效；
- **即时生效字段**：auto_start_podium、notify_waiting_human——只影响 stand 自身
  行为，保存即生效，不重启。

点击「应用」→ 写入 stand.json（保持 0600、原子替换）→ 按当前运行状态分流：

| 当前状态 | 重启生效字段有变更时的行为 |
| --- | --- |
| 托管运行中 | 先查 `/api/stats` 的 `sessions.active`：大于 0 弹确认「N active turn(s) will be interrupted. Apply anyway?」（Apply / Cancel）；确认后优雅停止（SIGTERM → 最多 10 秒 → SIGKILL）→ 重新解析登录环境 → 按新配置 spawn；取消则不重启，配置已保存、下次重启生效 |
| 已停止 | 只保存，不自动启动（尊重 auto_start_podium 的语义） |
| 只观察模式 | 无托管进程，不重启；对新的 host / port 重新执行端口判定，仍是外部实例则继续只观察，端口空闲则可手动「启动」 |
| 重启等待中（崩溃退避间隔） | 取消待执行的重启，立即按新配置 spawn（退避计数重新开始） |
| 错误状态（端口被占用等） | 写入后按新 host / port 重新执行端口判定，不自动启动；新端口仍被占用则保持错误状态并更新提示——这正是用户最可能改端口的场景，改完即可直接「启动」 |

只改即时生效字段时跳过整条重启链。「应用」后窗口内回显结果（如「Restarted — running」/
「Saved — podium is stopped」，全部英文，见 README「界面文案」一节）。凭证只写 stand.json 与子进程环境：设置窗口不回显明文、
不写日志、不进命令行。开机自启不在设置窗口，也不在菜单里——首次启动自动注册一次
（见下节），之后只在系统设置里管理。

## 单实例、开机自启与目录布局

- 启动时对 `~/.conductor/podium/stand.lock` 加排他文件锁（flock），拿不到说明已有
  实例在跑——弹系统提示「Conductor is already running.」后退出；同时防止两份 .app 互相拉起
  两个 podium。锁随进程退出自动释放；
- **开机自启 = 首次启动一次性注册**（菜单修订 §3.3）：stand.json 首次创建的那次
  启动调用 `SMAppService.mainApp.register()`，登录项自动出现在「系统设置 → 通用 →
  登录项」；之后任何启动都不再注册——用户在系统设置里移除登录项后，应用尊重选择、
  不反复注册。注册失败不打断启动，只发一条系统通知
  （`Could not enable launch at login` / `Add Conductor in System Settings › Login Items`）。
  应用内没有任何自启开关或状态展示；
- `.app` 内嵌 podium / baton 的 PyInstaller onedir 产物（一份产物一份管理，升级 =
  替换 .app）；数据目录跨版本沿用在 `~/.conductor/podium`（数据库、日志、上传、
  stand.json、stand.lock），DMG 升级不触碰数据。

## 视觉资源管线

图标资产只有一份权威源，两处使用，禁止手绘新图：

```
musical LogoMark17 组件坐标（designs/conductor-web.pen 经 pencil 导出）
  → stand/Resources/logo/conductor-mark.svg   （合并为单个 SVG，只转格式不改坐标）
    → scripts/make-icons.sh（uv run --with cairosvg 按需拉取）
      → Sources/Stand/Resources/MenuBarMark.pdf  菜单栏 template 矢量图（18pt，纯黑）
      → Resources/logo/AppIcon.icns              应用图标（暗底 #0E140E + 绿 #4AFF8A）
```

- SVG 合并说明：pencil 导出在本期不可用（pen.dev 额度限制），走计划文档 §4.1 的备选
  路径——把 LogoMark17.tsx 的 div 定位 + 嵌套 svg（preserveAspectRatio=none）映射为
  单个 SVG 的等价路径坐标：绝对命令做完整仿射变换（缩放 + 平移），相对命令只缩放、
  不平移；描边粗细（1.2）、圆角、透明度（0.12）原样保留；17×17 几何 1:1 平移置于
  18×18 画布正中。验证：与 musical dev 预览页真实组件（`_dev/component/logo-mark-17`）
  在 Chromium 里同参数渲染，alpha 形状逐像素差异为 0；
- 菜单栏 PDF 根单位为 pt（18pt），cairosvg 生成。注意 cairosvg 在 PDF 里嵌生成时间，
  字节不逐次一致，属预期；`make-icons.sh --check` 对 PDF 用 sips 渲染成 BMP 比哈希，
  对 icns 直接比字节；
- AppIcon：1024 基底上画圆角矩形底（圆角半径 229）+ 剪影按内容区（约占画布 80%）
  居中放大；10 个规格 PNG 经 iconutil 组包。icns 与 PDF 都随仓库提交，没有 cairosvg
  也能正常构建 .app。

### 菜单栏状态图标（MenuBarMark.swift）

一份 template 剪影 + 视图叠加出六种状态，整图保持纯黑 + alpha（template），
深浅菜单栏由系统自动反色，角标不用彩色（彩色的「注意」语义由菜单状态行与系统通知承载）：

| StandStatus | 剪影透明度 | 右上角角标 | 语义 |
| --- | --- | --- | --- |
| running / observing | 实色 | 无 | 服务可用（自托管运行与只观察同形，细节看菜单状态行） |
| starting | 45% | 无 | 过渡态 |
| stopped | 30% | 无 | 服务不可用 |
| waitingHuman | 实色 | 实心圆点（约 4pt） | 有任务等待人工输入 |
| error | 45% | 圆内叹号 | 需要处理（如端口被占用），原因在菜单状态行 |

Supervisor 的 `restartPending`（崩溃后退避等待重启）在 AppState 里归并进
`starting` 展示（同样 45% 透明）：它表达的是「正在起来但还没好」，与 starting
同义；等退避结束真正重启后回到 running。角标用 evenOdd 填充镂空（叹号挖洞），
保持单图层 template。合成图按状态缓存（`MenuBarMark.cache`），无角标剪影单独
缓存一份（`plainCache`，菜单头行用），透明度用 NSImage draw 的
fraction 绘制。透明度与角标映射由 `MenuBarMarkTests` 按六状态逐条断言。

## 菜单结构（MenuContent.swift，`.menu` 系统原生样式）

点开菜单栏图标弹出的是系统原生下拉菜单（`MenuBarExtra` 的 `.menu` 样式，
macOS 13.0+，与 window 样式同版本引入，最低系统版本维持 13）：宽度、行高、
字体、高亮全部系统标准，不写任何自定义布局。条目与顺序固定（菜单修订 §3.1）：

```
 Conductor v0.1.0            ← 头行：剪影 logo（template）+ 标题 + 版本，禁用态
 ─────────────────────────
 Running — 127.0.0.1:4099    ← 状态行（§3.1 状态文案表，全部英文），禁用态
 Turns in 7 days: 38         ← 统计行 1（turns_7d.count），禁用态
 Tokens in 7 days: 1.4M      ← 统计行 2（tokens_7d.total，大数缩写 k/M），禁用态
 ─────────────────────────
 Open Web Console            ← 运行中 / 等待人工 / 只观察可用，按 §4.7 规则打开
 Operator ▸                  ← 子菜单：运行中 = Stop + Restart；已停止 / 错误 =
                             ←   Start + Restart（禁用）；只观察模式整个子菜单不出现
 ─────────────────────────
 Settings…                   ← 打开设置窗口（窗口标题与表单的英文化在 M-3）
 Quit Conductor              ← 走统一清理链退出（行为不变）
```

- 头行与状态 / 统计行都是禁用态菜单项（灰字、不可点、无高亮）；统计取不到数据
  （还没轮询到 / 401 凭证不匹配）显示「—」；
- 状态行文案与 Operator 条目推导是纯函数（`MenuLine.status` /
  `OperatorEntry.operatorEntries`），六种状态与禁用规则由 `MenuContentTests`
  逐条断言；
- 清单未列出的功能（在途任务列表、自启开关、数据 / 日志目录）一律不展示；
  实时信息的出口是菜单栏图标角标（等待人工 / 错误）与系统通知（点击直达会话页）；
- 菜单体每次打开由系统按视图最新状态重建，统计行最迟 30 秒（stats 轮询周期）
  内随状态更新，不需要「打开时刷新」机制。

### 设置窗口视觉统一（SettingsView.swift）

设置窗口与菜单共用 `Palette`（UI 迭代计划 §4.5），轻度统一、不重排布局：

- 三个区块（服务 / 凭证 / 行为）的标题 caption secondary；
- 「应用」主按钮 accent tint；
- 行内校验错误说明用 err 色（替换系统 .red）；
- 表单控件保持系统默认样式；保存语义、校验规则、分流行为全部不变（§4.13）。

配色令牌集中定义在 `Palette.swift`（NSColor dynamicProvider 明暗映射），
取值与 `designs/web/design-tokens.md` 一致，禁止取新值：

| 令牌 | 浅色（paper） | 深色（terminal） | 用途 |
| --- | --- | --- | --- |
| accent | `#0E7A3D` | `#4AFF8A` | 「应用」主按钮 tint |
| accentSoft | `#DDEEDD` | `#16301F` | （预留，当前未使用） |
| ok | `#1D8A4C` | `#4AFF8A` | （预留，当前未使用） |
| warn | `#B06900` | `#FFB84A` | （预留，当前未使用） |
| err | `#C23A3A` | `#FF5F5F` | 行内校验错误说明 |
