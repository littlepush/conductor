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
| `StandApp` / `AppDelegate` | 程序入口、MenuBarExtra（window 样式）面板、单实例锁接入、信号处理器安装 |
| `Supervisor` | podium 子进程托管：启动、停止、崩溃自动重启、健康轮询、端口身份判定、只观察模式 |
| `ShellEnv` | 登录 shell 环境解析 |
| `PodiumEnvironment` | 子进程环境变量组装（在登录环境之上覆盖写入 stand 的管理变量） |
| `PodiumClient` | HTTP 客户端：health / sessions / stats 请求与应答解析 |
| `StatusPoller` | 面板数据的定时轮询（sessions 15 秒、stats 30 秒） |
| `SettingsStore` / `SettingsValidation` | stand.json 读写（0600、原子替换）与字段校验 |
| `RestartPolicy` | 崩溃重启的间隔策略（1 → 2 → 5 → 10 秒） |
| `SingleInstanceLock` | 数据目录下 stand.lock 的排他文件锁 |
| `HealthProber` | `/api/health` 端口探测（podium / 外来进程 / 空闲三态判定） |
| `Notifier` | 系统通知（授权请求、等待人工输入、崩溃重启） |
| `Views/*` / `SettingsWindowController` | 面板视图与独立设置窗口 |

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

子进程规格：argv 只有 `podium serve`（全部参数经环境变量，凭证不进命令行）；
cwd = `~/.conductor/podium`（不存在时先创建，内容由 podium 自己初始化）。

## 轮询周期表

| 轮询 | 周期 | 超时 | 用途 |
| --- | --- | --- | --- |
| `/api/health`（Supervisor 健康轮询） | 5 秒 | 探测请求 2 秒 | 运行中监视：连续 3 次失败且子进程仍在、并超过启动宽限期 15 秒 → 判定卡死，按崩溃处理（SIGTERM，10 秒后补 SIGKILL） |
| `/api/sessions?limit=1000`（StatusPoller） | 15 秒 | 请求 5 秒 | 在途任务列表（过滤 `active_turn != null`）；limit 取接口上限 1000，防排在 50 名开外的在途会话被漏报 |
| `/api/stats`（StatusPoller） | 30 秒 | 请求 5 秒 | 统计摘要 + 「等待人工输入」触发（sessions.waiting 从 0 变为大于 0 发系统通知） |
| 面板打开瞬间 | 立即 | 同上 | MenuBarExtra（window 样式）二次打开不触发 onAppear，用窗口可见通知兜底立即刷新 |

崩溃重启间隔（`RestartPolicy`）：第 1 次等 1 秒、第 2 次 2 秒、第 3 次 5 秒、之后
10 秒；稳定运行满 60 秒计数清零，下一次崩溃重新从 1 秒开始。

## 与 podium API 的对应关系

podium 零改动，stand 只消费现有接口（权威定义见 `podium/docs/api.md`）：

| stand 用途 | 接口 | 说明 |
| --- | --- | --- |
| 端口身份判定 + 运行状态 + 版本号 | `GET /api/health` | 永不鉴权（api.md §3），返回 version / protocol / baton_version；有 podium 特征应答即判定「自己的或外部的 podium」 |
| 在途任务列表 | `GET /api/sessions?limit=1000` | 取列表里 `active_turn != null` 的项：会话名、provider、状态、已运行时长；点击打开 `#/session/<sid>` 直达 |
| 统计摘要 | `GET /api/stats` | 会话（总数 / 活跃 / 等待人工）、7 天任务数、30 天 token（available=false 时整行隐藏） |
| 「等待人工输入」通知 | `GET /api/stats` 的 `sessions.waiting` | 0 → 大于 0 触发系统通知 |
| 设置保存的在途任务确认 | `GET /api/stats` 的 `sessions.active` | 托管运行中保存重启生效字段时，大于 0 先弹中断确认 |
| 打开 Web 控制台 | 浏览器直接访问 `/web/` | 静态资源不鉴权；数据请求的鉴权衔接见下表 |

## 退出清理链与信号处理

清理链只有一条，触发源共用：

```mermaid
flowchart LR
    A1["面板「退出」/ Cmd+Q"] --> CLEAN
    A2["signal SIGTERM"] --> CLEAN
    A3["signal SIGINT"] --> CLEAN
    CLEAN["统一清理链<br/>① 向 podium 发 SIGTERM<br/>② 最多等 10 秒，仍在则 SIGKILL<br/>③ 释放 stand.lock（最后）<br/>④ 退出应用"]
```

- stand 自身安装 SIGTERM / SIGINT 信号处理器：外部信号到达时不能假设主线程还能
  正常跑 AppKit 事件循环，处理器里执行与面板退出完全相同的清理链；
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
外来进程）下「打开 Web 控制台」禁用——端口上不是 podium，开了也打不开。只观察模式
下 stand.json 凭证与外部实例不匹配时，统计与在途任务两区显示降级文案
「无法读取外部实例数据（凭证不匹配），可在设置窗口核对凭证」，不弹错误框。

## 设置窗口保存语义

字段分两层（`SettingsValidation` 行内校验：端口 1–65535、host 非回环必须已配凭证、
Basic 用户名与密码成对、保存时对端口做占用探测仅提示不阻止）：

- **重启生效字段**：host、port、auth_user、auth_password、api_token——改变 podium
  子进程的注入环境，必须重启才能生效；
- **即时生效字段**：auto_start_podium、notify_waiting_human——只影响 stand 自身
  行为，保存即生效，不重启。

点击「应用」→ 写入 stand.json（保持 0600、原子替换）→ 按当前运行状态分流：

| 当前状态 | 重启生效字段有变更时的行为 |
| --- | --- |
| 托管运行中 | 先查 `/api/stats` 的 `sessions.active`：大于 0 弹确认「有 N 个在途任务，重启会中断它们，是否继续？」；确认后优雅停止（SIGTERM → 最多 10 秒 → SIGKILL）→ 重新解析登录环境 → 按新配置 spawn；取消则不重启，配置已保存、下次重启生效 |
| 已停止 | 只保存，不自动启动（尊重 auto_start_podium 的语义） |
| 只观察模式 | 无托管进程，不重启；对新的 host / port 重新执行端口判定，仍是外部实例则继续只观察，端口空闲则可手动「启动」 |
| 重启等待中（崩溃退避间隔） | 取消待执行的重启，立即按新配置 spawn（退避计数重新开始） |
| 错误状态（端口被占用等） | 写入后按新 host / port 重新执行端口判定，不自动启动；新端口仍被占用则保持错误状态并更新提示——这正是用户最可能改端口的场景，改完即可直接「启动」 |

只改即时生效字段时跳过整条重启链。「应用」后窗口内回显结果（如「已重启 · 运行中」/
「已保存 · podium 已停止」）。凭证只写 stand.json 与子进程环境：设置窗口不回显明文、
不写日志、不进命令行。开机自启开关保持在面板（SMAppService 注册状态，不是
stand.json 的字段），不进设置窗口。

## 单实例与目录布局

- 启动时对 `~/.conductor/podium/stand.lock` 加排他文件锁（flock），拿不到说明已有
  实例在跑——弹系统提示「Conductor 已在运行」后退出；同时防止两份 .app 互相拉起
  两个 podium。锁随进程退出自动释放；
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
深浅菜单栏由系统自动反色，角标不用彩色（彩色的「注意」语义由面板状态条与系统通知承载）：

| StandStatus | 剪影透明度 | 右上角角标 | 语义 |
| --- | --- | --- | --- |
| running / observing | 实色 | 无 | 服务可用（自托管运行与只观察同形，细节看面板） |
| starting | 45% | 无 | 过渡态 |
| stopped | 30% | 无 | 服务不可用 |
| waitingHuman | 实色 | 实心圆点（约 4pt） | 有任务等待人工输入 |
| error | 45% | 圆内叹号 | 需要处理（如端口被占用），原因在面板状态行 |

Supervisor 的 `restartPending`（崩溃后退避等待重启）在 AppState 里归并进
`starting` 展示（同样 45% 透明）：它表达的是「正在起来但还没好」，与 starting
同义；等退避结束真正重启后回到 running。角标用 evenOdd 填充镂空（叹号挖洞），
保持单图层 template。合成图按状态缓存（`MenuBarMark.cache`），无角标剪影单独
缓存一份（`plainCache`，面板头部与空态共用），透明度用 NSImage draw 的
fraction 绘制。透明度与角标映射由 `MenuBarMarkTests` 按六状态逐条断言。

### 面板视觉规格（PanelView.swift）

面板宽 360pt、内边距 16pt、区块间距 14pt，hairline 分隔线（系统 Divider，
leading 与文字对齐）只在主操作 / 统计+任务 / 操作行 / 底部四组之间出现：

- **按钮三档层级**（对应三档使用频率）：全面板唯一 prominent 按钮是「打开 Web
  控制台」（borderedProminent · accent · large · 整宽）；启动 / 停止 / 重启是
  bordered 紧凑按钮三等分占位（显隐规则不变：只观察模式整行不出现、错误状态只
  剩「启动」重试）；数据目录 / 日志目录 / 设置 / 退出是 caption 文字按钮收在底部；
- **统计三列数字卡片**：17pt semibold，全部 `.monospacedDigit()`（轮询刷新时
  宽度不跳动）；token 大数缩写（1.4M / 820k，完整千分数放 help 提示）；
  `available=false` 时 token 列隐藏，剩两列平分宽度；
- **在途任务行**：40pt 行高，provider 胶囊（accentSoft 底 accent 字）+ 会话名
  13pt 截断 + 状态（等待人工 = warn 色 + 暂停符号）+ 等宽数字时长；行悬停高亮
  并给手型光标，点击直达会话页（行为语义不变）；空态为 24pt 剪影
  （secondary 30% 透明）+ 文案；
- **配色**：五个品牌令牌集中定义在 `Palette.swift`（NSColor dynamicProvider
  明暗映射），取值与 `designs/web/design-tokens.md` 一致，禁止取新值：

| 令牌 | 浅色（paper） | 深色（terminal） | 用途 |
| --- | --- | --- | --- |
| accent | `#0E7A3D` | `#4AFF8A` | 主按钮、provider 胶囊文字、logo 点缀 |
| accentSoft | `#DDEEDD` | `#16301F` | provider 胶囊底色 |
| ok | `#1D8A4C` | `#4AFF8A` | 运行 / 只观察状态圆点 |
| warn | `#B06900` | `#FFB84A` | 启动中 / 等待人工状态圆点与文字 |
| err | `#C23A3A` | `#FF5F5F` | 错误状态圆点与说明文字 |

状态条为 8pt 状态圆点 + 13pt medium 状态名 + 附加说明（版本、地址、错误原因，
错误时 err 色、截断时悬停看全文）；头部为 20pt accent 剪影 + 名称 + 右侧版本号
（caption2）。文案与交互语义全部沿用 UI 迭代前规则，本次只改视觉。

### 设置窗口视觉统一（SettingsView.swift）

设置窗口与面板共用 `Palette`（UI 迭代计划 §4.5），轻度统一、不重排布局：

- 三个区块（服务 / 凭证 / 行为）的标题与面板区块标题同规格：caption secondary；
- 「应用」主按钮 accent tint（与面板「打开 Web 控制台」同令牌）；
- 行内校验错误说明用 err 色（替换系统 .red）；
- 表单控件保持系统默认样式；保存语义、校验规则、分流行为全部不变（§4.13）。
