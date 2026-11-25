# musical

musical（**乐谱**）是 conductor 的 **Web 界面**子项目——指挥家看到的画面，与 [conductor](../README.md)（指挥家）、[baton](../baton/README.md)（指挥棒）、[podium](../podium/README.md)（讲台）同属一个音乐主题命名体系，是仓库的第四个成员。

一句话职责：**用 React + Vite 构建 Web 界面，把构建出的静态资源作为 Python 包内容安装到 `conductor/musical/` 路径下，由 podium 托管**。

## 定位

- musical 是仓库 uv workspace 的成员，与 baton / podium 同级：单独目录、单独打包（hatchling 出 wheel）；
- 运行时没有 Python 逻辑：包内容就是前端构建出的静态文件（html / js / css / 图标），加一个只有版本号的 `__init__.py`；
- podium 启动时扫描 `sys.path`，找到第一个含 `index.html` 的 `conductor/musical` 目录作为界面目录，全部静态资源挂在 `/web/` 路径前缀下；浏览器打开 `/` 会跳转到 `/web/`。

## 目录结构

```
musical/
├── pyproject.toml                # workspace 成员；hatchling 打包（sources 前缀重写）
├── README.md                     # 本文件
├── frontend/                     # npm 工程（React + TypeScript + Vite）
│   ├── package.json              # engines: node >= 20.19；dev / build / check / lint / test / visual / visual:self
│   ├── package-lock.json         # 提交，npm ci 可复现安装
│   ├── eslint.config.js          # ESLint（typescript-eslint + react-hooks 核心规则）
│   ├── vite.config.ts            # base './'（相对资源路径，work item 288）；构建输出到 ../src/conductor/musical；vitest 配置
│   ├── tsconfig.json
│   ├── index.html                # Vite 入口（图标用相对路径 ./favicon.ico，随装载前缀解析，work item 288）
│   ├── public/                   # 原样拷贝的静态文件（favicon.ico、favicon-180.png、conductor-api/SKILL.md、conductor-template/SKILL.md）
│   ├── scripts/
│   │   ├── postbuild.mjs         # vite 清空输出目录后恢复 __init__.py
│   │   └── generate-favicon.mjs  # 生成 favicon.ico（16/32/48 三档）与 favicon-180.png（npm run favicon）
│   ├── visual/                   # 像素对比工程（仅开发期，不进产物）
│   │   ├── manifest.mjs          # 对比目标清单（名字 → 路由 / 基准图 / 通过线）
│   │   ├── run.mjs               # playwright 驱动 + pixelmatch 判定（visual / visual:self）
│   │   └── baselines/<skin>/     # visual:self 自身基线图（入库，跨 MR 存活）
│   └── src/
│       ├── python-template/__init__.py   # __init__.py 模板（postbuild 恢复用，须与产物内逐字一致）
│       ├── main.tsx              # 入口：挂载 + 应用本地存储的皮肤与密度
│       ├── router.tsx            # createHashRouter 路由表（hash 路由；#/_dev/* 仅 DEV 注册）
│       ├── styles/
│       │   ├── tokens.css        # Design tokens: eight built-in skins, custom skins, fixed density
│       │   ├── fonts.css         # @fontsource 字体引入（本地内置，离线可用）
│       │   └── base.css          # 全局基础样式（重置、文字规范类、滚动条拇指、fixture 禁过渡）
│       ├── stores/
│       │   ├── ui.ts             # zustand：皮肤选择 + 右栏折叠（conductor.skin；密度已移除，Issue #123）
│       │   ├── servers.ts        # zustand：服务器清单 + 当前服务器 + 删除回退（§3.3-①）
│       │   ├── openSession.ts    # zustand：S1 弹窗开关与页签（U4；入口暂为 AppShell 顶栏 NEW SESSION，U5 移交侧栏）
│       │   ├── unreadSessions.ts # zustand：会话未读差分（内存态；侧栏蓝点，2026-11-06）
│       │   └── draft.ts          # zustand：S2.4 输入草稿（内存，不落盘）
│       ├── lib/                  # 与界面无关的基础设施（vitest 主战场）
│       │   ├── api/              # 类型化 REST 客户端，按 api.md 章节分文件
│       │   │   ├── request.ts    #   统一出口：拼 baseUrl、注入鉴权头、解析 §1.2 错误形态
│       │   │   ├── types.ts      #   共享类型（服务器条目、分页信封、各章节响应）
│       │   │   ├── health.ts     #   §3 健康检查
│       │   │   ├── sessions.ts   #   §4 会话 + 排队队列（§4.2h）
│       │   │   ├── turns.ts      #   §5 turn 操作（消息 / 工具调用 / 事件 / jobs / artifacts / transitions）
│       │   │   ├── providers.ts  #   §6 provider metadata 三接口（带 X-Podium-Cache 缓存头）
│       │   │   ├── templates.ts  #   §11 模板 CRUD
│       │   │   ├── fs.ts         #   §13 文件接口（只读：会话 workdir 会话级 + 根外文件所在目录 workdir 级，Issue #232）
│       │   │   ├── stats.ts      #   §14 用量统计
│       │   │   ├── uploads.ts    #   §15 附件上传
│       │   │   └── webroot.ts    #   §12.5 运行期界面目录（Settings → Debug，work item #271）
│       │   ├── ws/               # 实时数据通道
│       │   │   ├── frames.ts     #   /ws/client 帧协议类型 + buildWsUrl（?token= 拼接）
│       │   │   ├── events.ts     #   事件去重与补洞游标（event_id 去重，乱序 / 重复 / 缺口）
│       │   │   ├── queueSync.ts  #   队列快照同步（重连重建 + 稳态增量 + 实时帧回灌）
│       │   │   ├── polling.ts    #   Basic 服务器降级通道：REST 轮询合成帧流
│       │   │   └── client.ts     #   每服务器一条 WS 连接（懒建、引用计数、退避重连）+ 通道选择
│       │   ├── storage/          # localStorage 读写：键位 schema、版本信封、坏数据容错
│       │   ├── fixture.ts        # fixture 门控（URL 参数 + DEV 开关）与 useFixture 钩子
│       │   └── query.ts          # QueryClient 装配 + queryKey 约定（第一维 serverId）
│       ├── components/           # 共享控件库（S0.3 全套，CSS Modules）+ Logo 三件套 + 图标集 + Skin Preview（C-Skin_Preview）
│       ├── features/             # 页面域（U3 起：settings = S3 外壳与真实页面；U4 起：open-session = S1 弹窗、settings/servers = S3.1 表单抽屉与探测）
│       │   ├── settings/         #   SettingsShell（左导航+顶栏面包屑）、ServerChips、OfflineNotice、数据钩子与映射、servers/（ServerFormDrawer + TEST CONNECTION 探测）
│       │   └── open-session/     #   S1 打开会话弹窗（双页签、S1.2 补全浮层、BROWSE 降级、打开历史）
│       ├── dev/                  # 仅 DEV 构建：fixture 数据态、#/_dev/* 预览页、S3.6 / S3.9.1 定标静态壳、控制台句柄
│       ├── app/
│       │   ├── AppShell.tsx      # S2 执行台外壳占位（U5 立骨架；U3 已移除 SkinSwitcher 占位）
│       │   └── providers.tsx     # QueryClientProvider 装配
│       └── pages/                # 路由级薄壳：任务执行台 + 设置中心 7 个子页（U3：外观/Providers/Storage/About 真实页面）
├── src/conductor/musical/        # 构建输出目录（不入库，npm run build 生成；只有 __init__.py 入库），同时也是 wheel 的打包内容
│   ├── __init__.py               # 只有版本号与定位说明（postbuild 恢复）
│   ├── index.html                # 首页（vite 输出）
│   ├── favicon.ico               # vite public 拷贝（16/32/48 三档 PNG）
│   ├── favicon-180.png           # vite public 拷贝（苹果收藏 / 现代浏览器）
│   ├── conductor-api/SKILL.md    # vite public 拷贝（无浏览器 HTTP 交互使用说明，读取地址由注入提示词给出，见 podium/docs/api.md §10.5）
│   ├── conductor-template/SKILL.md # vite public 拷贝（模板 HTTP 使用说明，读取地址由任务 SKILL 按需引用，见 podium/docs/api.md §11）
│   └── assets/                   # vite 输出（带哈希的 js / css / woff2 字体）
└── tests/
    └── test_web_assets.py        # 布局校验：__init__.py 恒校验；index.html、assets/、favicon.ico 三档在已构建时校验，未构建跳过
```

两个目录的分工：

| 目录 | 职责 |
| --- | --- |
| `musical/frontend/` | 前端源码（React + TypeScript + Vite），只在开发前端时需要 Node ≥ 20.19 |
| `musical/src/conductor/musical/` | 前端构建出的静态文件，**不入库**；`uv sync` 与 PyInstaller 打包不需要 Node，wheel 打包与安装包组装前需先 `npm run build` |

## 与 podium 的路径约定

- 前端构建时 `base` 为相对路径 `./`，产物内的资源引用按页面所在目录解析（work item 288，设计文档 §8）：同一份产物既由 podium 在 `/web/` 装载，也由 conductor 在 `/p/{service_id}/web/` 代理前缀下装载；conductor 把 `/p/{id}/web` 无尾斜杠形态重定向到 `/p/{id}/web/`，保证相对路径解析目录一致；
- 从 `/p/{service_id}/web/` 装载时（代理入口），`src/app/proxyEntryBootstrap.ts` 在渲染前把「当前来源 + `/p/{service_id}`」登记为当前服务器（鉴权固定 NONE，凭证就是同源会话 Cookie），渲染后按 conductor 服务列表（`GET /api/conductor/services`）对齐服务器名；运行中任意 API 收到 401 时先向 conductor 核实网站会话（`GET /api/conductor/me`），确认过期才跳 `/login?next=…`，登录成功后回到本页。本地 `/web/` 入口行为不变；
- podium 的 webroot 查找顺序：显式 `--webroot` / `PODIUM_WEBROOT` → `$PODIUM_HOME/share/web` → 扫描 `sys.path` 找含 `index.html` 的 `conductor/musical`（musical 命中这里）→ 都找不到则静态路由照常注册、页面入口返回统一 404（运行期可经 Settings → Debug 指向有效目录后提供界面，见 api.md §12.2）；
- 界面内部用 hash 路由（`#/session/...`、`#/settings/...`），不同页面有各自独立的完整 URL，可以直接打开；hash 部分不会发送到服务器。
- 视觉验证口径：像素对比（「视觉对比」一节）始终以本地 `/web/` 入口为准——两个入口装载的是同一份构建产物与同一套 CSS，基线不随代理前缀翻倍；代理入口 `/p/{service_id}/web/` 的显示与交互（装载、刷新、hash 路由、下载、WebSocket）按设计文档 §8 以实际打开浏览器走查验收，不另设像素基线。
- 静态 SKILL（无浏览器交互使用说明，共两份）：
    - **任务 SKILL**：源文件 `frontend/public/conductor-api/SKILL.md`，vite 构建时原样拷贝到产物 `src/conductor/musical/conductor-api/SKILL.md`，podium 按 `/web/conductor-api/SKILL.md` 提供（api.md §12.2 静态路由，不做鉴权）；下发提示词的环境信息块（api.md §10.5）把这个读取地址写给 agent，agent 需要创建子任务会话时按需读取该地址，即可无浏览器使用 Conductor 的会话 API（创建会话、查询结果、回答人工请求）。注入提示词的静态 SKILL 地址仍只有这一个。
    - **模板 SKILL**：源文件 `frontend/public/conductor-template/SKILL.md`，同样原样拷贝到产物 `src/conductor/musical/conductor-template/SKILL.md`，podium 按 `/web/conductor-template/SKILL.md` 提供（api.md §12.2 静态路由，不做鉴权）；说明模板 HTTP 工作流——查看现有模板、校验模板正文、创建与更新模板（api.md §11）。该地址不进注入提示词，由任务 SKILL 在任务确需查找、创建或更新模板时按需引用（api.md §10.5）。
    - 两份共同：自定义 webroot 无对应文件时该地址返回 404；接口形态变化时先更新 `podium/docs/api.md`，并在同一变更中同步核对 SKILL 的字段与示例。`podium/tests/test_documented_api_skill.py` 对两份 SKILL 做双向逐项核对（端点与方法、提交体与响应用法、字段与错误码，漏改任何一侧测试即失败）；模板 SKILL 的示例正文另用 podium 的模板校验函数直接检查可保存性。

## 路由表

`src/router.tsx` 用 react-router 的 `createHashRouter`，全部界面走 `#/` 开头的 hash 路径：

| hash 路由 | 页面 |
| --- | --- |
| `#/` | 任务执行台空白 draft 空态（S2.4） |
| `#/session/:sid?server=` | 任务执行台（S2 全系列状态；server 参数携带归属服务器，缺省取当前服务器） |
| `#/settings` | 无独立页面：**替换当前历史记录**重定向到 `#/settings/appearance`（浏览器后退不多出一步）。重定向只表示「默认打开第一个子页」，将来 settings 有了独立首页，去掉重定向挂自己的页面即可 |
| `#/settings/appearance` | 设置中心 - 外观（S3：皮肤卡 ×3 + CUSTOM 禁用卡 + 密度切换） |
| `#/settings/servers` | 设置 - 服务器管理（S3.1：服务器卡 + 探活/延迟/会话数/providers + CONNECT 切换 + ADD/EDIT 抽屉 + 行内删除确认 + ALL ACTIVE TURNS 聚合） |
| `#/settings/templates` | 设置 - 模板列表（S3.2：IMPORT + NEW TEMPLATE；每行依次为 ✎ 编辑、🗑 删除确认与下载导出） |
| `#/settings/templates/:name?server=` | 设置 - 编排画布（S3.3：Step Node / 转移连线 / STEP INSPECTOR 三页签 / 模板设置抽屉 / 服务端校验 / POST `/api/templates/save` 原子保存正文与画布）；For each 在 Type 中选择 list 产物，agent 可在 Advanced 选择按项新对话；Auto reply（Issue #276）在 Basic 填 Max reply count 与回复文本，转移固定为 `auto_reply = true / false` 两条单条件规则（协议见 [templates.md §4.4.4](../podium/docs/templates.md)） |
| `#/settings/providers` | 设置 - Providers（S3.4：metadata 信封表 + REFRESH + 缓存头；Issue #184 起全量接口为 podium 缓存拼装——REFRESH 异步强刷（立即返回旧值、按钮进入 COLLECTING… 状态、`metadata_updated` 帧驱动逐 provider 更新、collecting 名单清空后恢复），查询键与 Composer 同用 metadata 键随帧自动重拉） |
| `#/settings/storage` | 设置 - 存储（S3.5：本地键位清理 + stats 七组指标） |
| `#/settings/statistics` | 设置 - 统计（S3.7：四张摘要卡、token 与任务耗时两行主图、provider 单行明细和 Activity；支持 7/30 天、provider 与耗时分布切换） |
| `#/settings/extensions` | 设置 - 扩展配置（S3.8：同步状态条 + AGENTS.md 编辑 + MCP 服务器（值页签组抽屉）+ Skills 四区，界面全英文；写成功自动触发同步，页面轮询 GET /api/sync） |
| `#/settings/debug` | 设置 - Debug（S3.9：Web 界面静态目录临时切换——当前目录、目录输入与候选、SAVE / RESET、只读启动目录；work item #271，仅桌面、仅对本机 podium 生效，移动端无入口） |
| `#/settings/about` | 设置 - 关于（S3.6：真实 health 的 version / protocol） |
| `#/_dev/controls`、`#/_dev/component/<名>`、`#/_dev/page/s3-6`、`#/_dev/page/s3-9` | 开发专用：控件预览、组件截图、定标静态壳（**仅 DEV 构建注册**，不进生产产物） |

### Settings → Templates（S3.2）导入与导出

每个模板行最后的下载图标用于导出。点击后打开 `Export template`：

1. `Include provider settings` 默认不选中。保持默认时，单项 provider 配置会从文件中
   删除，多候选只保留数量与顺序；导入者必须为每项选择当前服务器可用的 provider。
2. 选中后会保留模板中的 provider、agent、model 和 thought level，导入时仍逐页确认。
   导出文件结构不会额外写入账号凭证、服务器地址、provider 安装配置或 metadata。
   除保持默认时删除或替换约定的 provider 配置字段外，模板正文的其他字段与画布保持
   不变；作者写入这些内容的敏感信息不会被检查或删除，分享前需要自行检查。
3. 点击 Export 下载 `<template name>.template.json`。文件包含按上述规则转换后的模板正文
   与已保存画布；模板名取 JSON 正文，不取下载文件名。

标题行的 IMPORT 用于创建模板：

1. 选择一个 UTF-8 `.json` 文件。界面先检查文件格式；失败时显示 JSON 字段路径，可选择
   同一个文件重试。模板业务规则在确认页由服务端现有校验接口检查。
2. 每个 agent 步骤占一页，同一步骤的候选 provider 在一页按执行顺序排列。只有目标
   服务器 metadata 中可用的 provider 可以选择；源名称相同且可用时自动选中。改选后清除
   该项原有的 agent、model 和 thought level。一个步骤不能重复选择同一 provider；多候选
   可以删除，但至少保留一项。显式 formatter 可以选择 provider，也可以选
   `Use template default`。
3. 确认页可修改模板名，并显示 provider 摘要、errors、warnings 与画布状态。errors 阻止
   Import，warnings 允许继续。缺少子模板时，先在目标服务器创建被引用模板，再重试。
4. 点击 Import 后才创建模板。重名时向导保留全部选择并聚焦名称输入。传输结果不明确时，
   不要修改名称或 provider，直接使用同一请求重试。成功后返回列表并刷新当前服务器数据。

导入期间切换服务器会取消尚未提交的向导；已经发送的创建请求只刷新原服务器。Cancel、Esc
或关闭弹窗会丢弃尚未提交的选择。文件协议见
[podium 模板规范 §2.4](../podium/docs/templates.md#24-模板-json-文件)，创建请求见
[podium API §11.1](../podium/docs/api.md#111-原子保存模板)。

### Settings → Statistics 页（S3.7，work item #292）

Statistics 通过 `GET /api/stats?daily_days=7|30` 一次取得当前服务器的 Token、任务耗时和
Activity 数据。页面包含 Total tokens、Tasks、Median task time、P95 task time 四张摘要卡，
以及 Token trend、Time breakdown、Task time trend、Duration distribution、Provider usage 和
Activity。Token 趋势可按 provider 筛选；30 天的全 provider 趋势可切换 Daily / Last 7 days；
耗时分布可切换 Total / Tool / Human / Agent。趋势图与 Activity 共享选中日期，Time breakdown
与 Task time trend 共享选中的耗时类型。图表支持鼠标、键盘和触屏操作，并提供可展开的数据表。

页面可见且服务器在线时每 30 秒重新获取数据；切到后台后暂停，回到前台立即重新获取。手动
Refresh 使用同一查询。同一服务器和日期范围更新失败时保留原数据并显示 Retry；切换服务器或
7d / 30d 后不会继续显示上一个查询的数据。

统计范围有以下限制：

- Token 总量只使用 `usage_schema_version=2` 且 `usage_status=complete` 的任务。五类数据互不
  重叠：Input 是不含缓存读取和缓存写入的输入，Output 不含 Reasoning；`total = input +
  cache_read + cache_write + output + reasoning_output`。这避免把 Cache read 再计入 Input。
- `coverage.reported_turns`、`partial_turns`、`unavailable_turns`、`unverified_turns` 四类数量
  之和等于窗口任务数。partial、unavailable 和 unverified 不进入 Token 总量与图表；完整上报
  的零值任务计入 reported。旧记录不会在读取时除二或猜测缺失字段，因此历史窗口可能显示
  `No verified usage` 或较低的完整数据比例。
- provider 明细按实际执行的 job provider 统计。同一任务使用多个 provider 时，各 provider 的
  `reported_turns` 相加可以大于全局任务数，不能用它们计算全局完整数据比例。
- 任务耗时只使用已经结束且 `timing.status=complete` 的任务。Agent、Tool、Human 三段互不
  重叠且合计等于任务经过时间；incomplete、interrupted、unreported 和仍在运行的任务只计入
  `timing.coverage`，不进入摘要、趋势和分布。并行执行按任务实际经过时间分类，不把并行 job
  的耗时直接相加。
- 7 天和 30 天均按任务开始日归入 UTC 自然日；跨日任务的全部 Token 和耗时仍归入开始日。
  Sessions 是请求时的当前快照，不是所选窗口内的历史平均值。精确字段定义见
  [podium API §14](../podium/docs/api.md)。

视觉检查使用本次重新导出的定稿图：

| 文件 | 用途与当前检查状态 |
| --- | --- |
| [`S3.7-settings-statistics.png`](../designs/web/screens/S3.7-settings-statistics.png) | 1440 × 1100 的 7 天完整页面，也是新的 `S3.7` 像素对比目标。`visual/manifest.mjs` 已引用此文件，但尚未指定 1440 × 1100 视口，当前仍按 1440 × 900 截图，运行时会因图片尺寸不同而失败；该目标还保留旧版统计图的 `deviation: 0.05`，因此当前自动结果不能作为新定稿图的通过证明。1440 × 900 首屏仍需在浏览器检查中显示四张摘要卡和第一行主图。 |
| [`S3.7.1-statistics-states.png`](../designs/web/screens/S3.7.1-statistics-states.png) | 4950 × 2300 的状态定稿图，包含 normal、30-day、narrow、no-data、low-coverage、refresh-failed 和 provider-expanded；这是各状态浏览器视觉检查的对照图，目前不是 `visual/manifest.mjs` 中单独截图的自动目标。 |

两张图都替换了旧 Statistics 设计。后续像素对比和浏览器检查必须以这两张新图为准；旧图的差异
比例不能作为新设计的通过依据，也不能通过提高允许差异比例来代替修正实现或重新导出定稿图。
在自动目标改为 1440 × 1100 并依据新定稿图重新测量允许差异比例之前，`S3.7` 的自动像素对比
状态明确为待更新，不得记录为通过。

### Settings → Debug 页（S3.9，work item #271）

桌面 Settings 左侧导航在 ABOUT 前新增 DEBUG（路由 `#/settings/debug`；移动端无入口）。页面只向本机 podium（提供页面的那台，即 `LOCAL` 服务器条目）发请求——本地条目缺失或来源对不上时显示错误行，不向其他服务器发请求、也不新建服务器条目。功能是进程运行期间临时切换 Web 界面静态目录（调试另一份构建产物；podium 侧见 [podium/docs/api.md §12.5](../podium/docs/api.md) 与 [podium/README.md](../podium/README.md)）：

- 打开页面 GET /api/settings/webroot：显示 Current directory（当前目录）与 Startup directory（启动目录，只读），并把当前目录填入输入框；
- Directory 输入框边输入边出目录候选浮层（复用 S1 的目录补全规则与 `GET /api/fs`，只列目录；点选候选只填入输入框，不自动保存、不动最近工作目录）；
- SAVE = PUT `{path}`：成功用响应更新当前目录并出全局轻提示 `Web root updated. Reload the page to use it.`（切换后由调试者刷新页面取用新目录）；失败保留输入并显示接口错误（`code · message`）；提交期间 SAVE / RESET 均禁用，避免重复提交；
- RESET = 把 startup_path 作为普通 path 一次 PUT（同 SAVE 的成功 / 失败 / 禁用规则）；重启 podium 后恢复启动目录；
- 页面说明文 `Temporary setting. Restarting podium restores the startup directory.`；
- 定稿图 S3.9 / S3.9.1（四状态：SAVED / CANDIDATES / SUBMITTING / SAVE FAILED）；像素对比按页面图 1% 通过线执行，画板改稿重导出前按实测量失败（留档见 `visual/calibration/s39-debug/README.md`）。

皮肤切换写浏览器本地存储（键 `conductor.skin`），值 = 八套内置皮肤名之一（`terminal` / `phantom` / `paper` / `ember` / `orchid` / `glacier` / `dusk` / `slate`，2026-11-11 从三套扩展，后五套参考 VSCode 生态经典配色，色表见 designs/web/design-tokens.md §一.1）或自定义皮肤 id（`skin_` 前缀）；通过 `<html data-skin="...">` 属性即时生效。自定义皮肤本体跟服务端走（api.md §4.8 `/api/custom-skins`，存每台 podium 的 `custom_skins` 表，任何浏览器连同一台服务器看到同一份皮肤库）：外观页「New custom skin」进编辑器（复制基板 + 16 色全量编辑，`/settings/appearance/custom/:skinId`），「Import skin file」支持 `.skin.json` 文件导入（导出在编辑器 footer，格式见方案 §4.5：`type: "conductor-skin"` + 16 键颜色）；选中的自定义皮肤被删或换服务器后自动回退 terminal（绝不出现半套配色）。密度设置已于 2026-11-11 整体移除（musical Issue #123：行高 / 控件内边距 / 正文字号为固定取值，历史遗留的 `conductor.density` 键不再读取）。

## 数据层（U2 定稿）

REST / WS 客户端、本地存储与状态分界的实施约定，代码在 `src/lib/` 与 `src/stores/`。

### localStorage 键位

全部 `conductor.` 前缀（方案 §3.3-③）；列表类键位存 `{"version": 1, "items": [...]}` 版本信封，读时任何一步解析或校验失败都按坏数据回缺省值（不抛异常），下次写入自然覆盖。

| 键 | 内容 |
| --- | --- |
| `conductor.skin` | 内置皮肤名（八套之一）或自定义皮肤 id（`skin_` 前缀，stores/ui.ts） |
| `conductor.skin.custom` | 选中自定义皮肤的本地缓存：`{"version": 1, "item": CustomSkin}`（皮肤本体在服务端，本键只缓存当前选中这条——启动时同步注入消除首屏闪烁，清单拉取后以服务端为准核对，stores/ui.ts） |
| `conductor.servers` | 服务器清单： `{id, name, baseUrl, auth: {type: "none"\|"token"\|"basic", ...}, createdAt}`（S3.1 管理，U4 实施） |
| `conductor.activeServer` | 当前服务器 id（JSON 字符串） |
| `conductor.recentWorkdirs` | `{serverId, workdir, usedAt}[]`，上限 20 条，最新在前 |
| `conductor.panels` | 面板折叠状态（服务器级记忆）：`{serverId, sidebarCollapsed}[]`。**右栏折叠已改为按会话实例记忆**（多实例方案 §4.6，instanceUi store，内存态），**终端开关已废弃**（多实例方案 §4.7，terminalSessions store 内存态、刷新默认收起，阶段 3 起不再写入本键位）；旧版本写入的 `inspectorCollapsed` 字段读取时保留（作该服务器新实例的折叠初值）、`terminalOpen` 字段读取时忽略；写回时 inspectorCollapsed 透传保留（作新实例折叠初值来源）、terminalOpen 写回丢弃；S3.5 Storage 页 CLEAR 行为不变 |
| `conductor.templateLayout` | **旧版画布记忆（只读迁移源）**：`{serverId, template, positions: {节点id: {x,y}}, viewport?, handles?}[]`。服务端无画布时读取一次；下一次 SAVE 随正文通过 `/api/templates/save` 提交，不再单独写画布。本键此后不参与读写。S3.5 Storage 页 CLEAR 行为不变 |

连线路线从画布记录 version 3 起由两端连接点与任意数量的转折点组成。拖动线段、连接点或节点时逐帧保持水平和竖直线段，松手保存最后显示的路线；吸附及合并规则见 `designs/web/components.md`。旧版 version 2 的连线记录仍可读取，保存时转为 version 3。旧客户端不能覆盖已经保存的 version 3 画布。

鉴权凭证按设计存浏览器本地（S3.1）；代码、文档、示例一律不得硬编码真实凭证。

### 多服务器与「当前服务器」

- 浏览器本地维护服务器清单（stores/servers.ts），其中一台为**当前服务器**（S3.1 CONNECT 切换，U4 实施）；S3.2–S3.5 展示当前服务器数据，S2 侧栏按服务器分组展示全部会话；
- **首次打开**（清单为空）自动把 `location.origin` 登记为清单第一条 `LOCAL`（鉴权 NONE）并设为当前，否则首屏无任何可用入口（`initServers()`，渲染前调用）；
- **删除回退**：删当前 → 自动切到清单剩余首条；删空 → 重建同源 `LOCAL` 并设为当前；
- **离线行为**：当前服务器离线（health 失败）→ S3.2–S3.5 数据区显示离线提示与重试（不展示过期数据，U3 起实施）；S2 侧栏离线服务器分组保留并置灰，会话条目展示最近一次成功拉取的缓存（U5 起实施）；
- TanStack Query 的 queryKey 统一以 **serverId 开头**（`[serverId, "sessions"]` 等，见 lib/query.ts），天然隔离多服务器缓存；zustand 只放客户端状态，服务端数据一律进 Query，不复制进 store（防两份真相）。

### 启动时 `?token=` 引导（stand「打开 Web 控制台」的配套机制）

macOS 菜单栏应用 stand 在 API Token 凭证模式下打开控制台时，会在 URL 上携带
`http://<host>:<port>/web/?token=<api_token>`（token 位于 `#` 之前；直达会话时为
`…?token=<api_token>#/session/<sid>`）。musical 在渲染前消费这个页面级查询参数
（`src/app/tokenBootstrap.ts`，`initServers()` 之前调用）：

1. 读取 `location.search` 里的 `token`（与 hash 路由内部的 `?server=` 无关）；
2. 非空时把 `LOCAL` 服务器条目的鉴权升级为 `{type: "token", token: <值>}`并持久化
   （覆盖旧值——podium 侧换 token 后 stand 下次打开自然刷新）；清单里没有 `LOCAL`
   （用户删过）时重建并升级；
3. 用 `history.replaceState` 从地址栏清除 token（保留其余查询参数与 hash），
   浏览器历史不残留凭证；podium 访问日志不记查询串（api.md §1.1），风险可控。

之后从收藏夹直接打开 `/web/` 无需再配（localStorage 已持久）。参数为空时不做任何事，
既有行为不变；设置页手工配置的其他服务器条目不受影响（本引导只动 `LOCAL` 条目）。


### 会话页多实例（多实例正式方案：注册表与生命周期、实例级界面状态、终端按服务器保活）

方案：`.opencode/plans/req-musical-session-multi-instance-design.md`（5 项关键决策已与用户确认）。代码：实例注册表 `src/stores/sessionInstances.ts`、路由同步 `src/app/sessionRouteSync.ts`、统一关闭 `src/features/console/closeInstance.ts`、删除联动 `src/app/serverRemovalSync.ts`、界面状态 `src/stores/instanceUi.ts`、终端保活 `src/stores/terminalSessions.ts`。

- **实例模型**：instanceKey = `服务器id/会话id`，空白草稿实例键 `blank`；内容区按实例常驻挂载（显示/隐藏切换），实例上限 8（LRU，超出卸载最久未看的，**草稿保留**；当前实例刚被 touch 到表尾不会被卸）。
- **激活入口唯一**：路由订阅在 React 渲染前同步 touch 注册表 + 当前服务器跟随（决策 D2：看哪台服务器的会话，终端面板 / 顶栏版本号 / 面板折叠记忆跟到哪台）；终端 SERVER chip 显式切换仍只切服务器不动路由。
- **× 关闭**（关闭动作层，统一入口 `closeInstance`）：清草稿 + 抽屉归属清理（抽屉展示的文件归属该实例才关）+ 卸载实例；关当前 → 切最近使用的剩余打开实例（无则回空白草稿页，决策 D1）；关非当前 → 路由不动。
- **LRU 淘汰**：只卸载 + 抽屉归属清理，**不清草稿**（用户输入优先保护）。
- **服务器删除**：启动级联动把该服务器全部实例关闭（清草稿 / 抽屉归属 / 卸载）、挂断其终端（保活表移除，PTY 随终端体卸载回收）、当前路由指向被删服务器时导航到剩余最近使用实例（无则空白页）。
- **闪断 / 离线打开**：实例保持挂载、时间线数据保留，订阅只退订；恢复在线自动重订阅补拉；流式块按（消息 id + 事件 id）去重，重放不重不漏。
- **实例级界面状态（阶段 2，instanceUi store）**：时间线滚动位置、右栏页签 / 折叠 / 内容滚动、输入框焦点，全部按 instanceKey 分键。滚动保存走 200ms trailing 节流（实例隐藏 / 路由切走时冲刷），切回时 layoutEffect + rAF 双设恢复——**不依赖浏览器对 display:none 滚动容器的隐式保留**（G1 归位：Chromium 保留、Firefox / Safari 不保证）；右栏 Inspector 维持单一 DOM，三态换键读写、内容零重建；折叠取值 = 实例值 → 服务器持久化旧偏好（`conductor.panels` 旧数据只读兼容）→ 默认展开；焦点在输入区时切走、切回自动回输入框（光标位置随组件保持挂载保留）。实例卸载（× 关闭 / LRU 淘汰 / 服务器删除 / 进设置中心）时 instanceUi 随组件卸载层一并清理。
- **终端按服务器保活（阶段 3，terminalSessions store）**：终端面板按**服务器**保活（不是按会话）——面板开着时每台服务器的终端体保持挂载，当前服务器的可见、其余 `display:none`（PTY 连接不断、回滚内容保留）；保活表 LRU **上限 3**，超出挂断最久未使用的（挂断的唯一动作是终端体组件卸载 → 关 WS，服务端回收 PTY 子进程）。**收起面板 = 全部挂断**（定稿语义），重开只对当前服务器新建；开合是内存态**不持久化**（`terminalOpen` 键位废弃，刷新默认收起）。顶栏 >_ 是全局开关；终端 SERVER chip 显式切换仍只切当前服务器不动路由。xterm 主题订阅挂在每个终端体上，隐藏的实例跟着换肤，恢复显示即正确配色；皮肤切换经 `getComputedStyle` 重建主题（canvas 不识别 CSS 变量）。服务器删除挂断其终端（并入 `closeServerInstances` 删除联动）。
- **阶段 4 收官验证（2026-10-30，方案 §7 阶段 4 / §11 验收 11–12 项）**：组合场景走查 **47/47**——8 实例上限 × 3 终端保活 × 抽屉归属 × 断网恢复同现场叠加（真实 podium × 4 + 真实 PTY 子进程 `ps` 复核，证据 `visual/calibration/multi-instance-p4/`：walkthrough.cjs + walkthrough-results.txt + 截图）。内存实测（CDP 强制 GC 后 3 次取中位数）：空白页 10.6 MB → 1 实例 11.9 MB → 8 实例 13.9 MB → **8 实例 + 3 终端 16.9 MB**，通过线 ≤150 MB 余量近 9 倍（单实例增量 ~0.3 MB，实测场为单 turn 轻量会话；方案 §4.9 的 1–3 MB/实例口径按真实内容会话留档）。抽屉是顶层全屏 scrim 模态：打开时侧栏 × 指针不可达，「× 关闭 + 抽屉开着」在真实浏览器走不到——× 路径的归属清理由 `closeInstance.test.ts` 单测覆盖，走查用两条可达路径（LRU 淘汰、服务器删除）验证同一规则；切换实例抽屉不动（§4.8）逐跳断言。

### WS 与 Basic 型服务器降级（§3.3-④）

浏览器 WebSocket 握手带不了自定义头，podium 的 WS 侧只支持 `?token=`（api.md §1.1）。定稿：

- `lib/ws` 只支持 NONE / TOKEN 两型建连；凭证为 Basic 的服务器，会话数据通道**自动降级为 REST 轮询**（`PollChannel`）：3 秒间隔轮询 turn / job / message 列表 + queue 快照，写操作完成后 `kickChannel()` 立即拉取；queue 快照必须进轮询集（出队是服务端自动行为，不轮询会导致 Queue Row 残留且拿不到 queue_id → turn_id 的转换依据）；轮询发出的帧与 WS 通道同构（turn / message / job / queue），消费方无感；界面不新增任何控件，降级对用户透明；
- S3.1 表单（U4 实施）：auth 选 Basic 时就地提示「浏览器实时订阅不支持 Basic 鉴权，建议使用 Token」；TEST CONNECTION 分行探测 REST（GET /api/health）与 WS（试建一条 /ws/client 连接，握手成功即关闭）——TOKEN 型两行都通、BASIC 型 WS 行明确不可用并按定稿提示（`features/settings/servers/testConnection.ts`，vitest 覆盖三型）；
- 轮询通道没有 WS 的 dequeue 帧：靠「队列项消失 + 出现未知新 turn」配对还原成 dequeue 帧（等价获取 queue_id → turn_id 映射）；
- **两通道的客观差异（U6 消费方注意）**：
  - **帧序不同**：api.md §7 保证出队时 WS 依次推「旧 turn 终态 → dequeue → 新 turn pending」；轮询通道单轮内先收集 turn 帧、后收集 queue 帧（新 turn 先于 dequeue 到达），且 turn 帧按创建时间倒序成组到达（WS 是时间顺序单发）。两通道都要求消费方把帧当作**按键更新的状态**（turn / job 按 id upsert、queue 按 queue_id 对齐快照）而不是追加式事件日志——U6 时间线的渲染模型依赖这一点；
  - **粒度不同**：轮询通道不发 event 帧（§3.3-④ 轮询集本就不含 events），Basic 服务器没有时间线流式中间态，只有 3 秒粒度的快照刷新——这不是漏接线，是降级的固有形态；
- 断线补洞（NONE / TOKEN）：重连后重新订阅，按每 turn 的 `event_id` 去重游标经 `GET …/events?after_seq=` 翻页拉齐（实时帧不推进游标，缺口由补洞填齐）；**已闭合 turn 的装载走 `GET …/turns/{tid}/snapshot` 记录快照**（终态不需要逐补丁重放：一次拿到 tool_calls 最终快照 / usage 采样 / human_requests，服务端折叠并合成时间，2026-11-04 用户反馈定稿：终态记录是独立接口，不在 events 上叠过滤参数；旧版 podium 404 时回退 events 全量重放，同一 turn 只装一次不随重连重复下载）；queue 帧不进补洞序列，重连后以 `GET …/queue` 快照重建。

### 路由 server 参数（U5 起生效）

会话 id（`cs_*`）由各服务器独立生成、跨服务器可能重名。定稿： `#/session/:sid?server=<serverId>`（search 参数携带归属服务器，缺省取当前服务器）；同理 `#/settings/templates/:name?server=<serverId>`。U5 已实施生效。

多实例改造后（阶段 1）：路由变化在渲染前同步把当前服务器切到该会话所属服务器（终端 / 顶栏 / 面板折叠记忆跟随，决策 D2）；终端 SERVER chip 显式切换不动路由。服务器不在清单内（伪造参数 / 已删除）不进实例注册表、不切当前服务器，路由级提示由页面渲染。

### S2 侧栏交互语义（U5 实施，待 U9 走查确认）

- **会话条目 ×（关闭页签，navigation.md「纯浏览器侧，服务端会话保留；删除走 ⋯ 菜单」）**：侧栏展示的是服务器会话列表（非打开页签集合），列表接口没有页签概念。多实例方案（用户已确认，决策 D1）落地为——× 走统一关闭动作：清掉该页签草稿、卸载其内容实例（服务端会话保留）；关的是当前会话时切到**最近使用的剩余打开实例**，全部关完才回空白草稿页（`#/`）；关非当前会话时路由不动。草稿键按会话 id 分键，实例时间线数据随卸载清理。
- **会话圆点灰态**：定稿图 S2.4 中「调研 ACP」条目为灰色圆点，但会话列表接口（api.md §4.3）只带 `active_turn` 在途快照，「最近一条 turn 终态」不可推导。U5 按「无在途即绿（有历史活动）、在途橙、失败红」落地（`features/console/sessionStatus.ts`），灰态语义列入设计债清单（见「设计债」一节）；
- **会话圆点蓝态（有更新未读，2026-11-06 用户需求）**：turn 执行期间切到别的会话、原会话随后在后台收工时，圆点若只是随状态同步变绿，绿色作为常态收工色起不到提示作用。为此加第五种圆点色 **info 蓝**（`--info` token，三皮肤各有取值），表示「有新输出但还没看过」。实现与口径：
  - 状态源 `stores/unreadSessions.ts`（记录只存在浏览器内存里，服务端与接口都不需要改动）：侧栏在元数据快照（15s 轮询 + 动作后失效）或路由变化时做一次 `updated_at` 差分——不是当前打开的会话且 `updated_at` 与上次看到的不同即未读；点开该会话（路由切过去）即视为已读、蓝点消失。首帧基线（刷新后第一次快照）全部视为已读，故蓝点只提示「本次使用期间错过的更新」，刷新 / 换浏览器不保留（跨刷新、跨设备的已读记录需要服务端保存，本期不做）；
  - 蓝点只覆盖「本来是绿色」的形态（completed / 无活动）：在途橙、失败红提示性更强不覆盖，取消灰是用户自己触发的动作不覆盖。映射规则在 `features/console/sessionStatus.ts`（`sessionDot` 第三参数）；
  - 时效：不新增 WS 推送，蓝点随侧栏元数据轮询出现，最迟约 15s；接入范围仅桌面侧栏 S2，移动端两个列表（全量会话浏览）「已读」语义不同，待后续单独接；
  - 设计稿未含此状态（定稿为四色圆点），本条即留档：按用户确认落地，待设计平台迁移后如遇圆点改版可一并对齐。
- **空白草稿条目**：有草稿内容（workdir / 文本 / 附件任一）时挂在当前服务器分组顶部，标题斜体 "(blank draft)"，不计入 SESSIONS 总数与分组计数。空白草稿首发成功（建立会话并跳转）后整份清掉草稿（含 WORKDIR），条目随之消失（Issue #48）；已有会话追加发送仍按 G6 只清文本与附件、五个下拉保留。

### S2 输入区 `/` 技能选择（2026-11-07 用户需求；v2 行内形态同日返工定稿）

- **交互（v2 修订）**：**光标处于任意分词开头**（文本起点或空白之后）键入 `/` 弹出候选弹层（v1 只允许文本开头，用户定稿放开），弹层绝对定位向上弹出、最多 10 行滚动；过滤对象为**光标所在分词**（"/" 之后的字符），按名称 / 描述过滤（ASCII 大小写不敏感），↑↓ 循环移动高亮，Enter / Tab 选中，Esc 放弃并只删当前未确认的 `/分词`（其余文本保留），空格放弃但保留文本（兼容 `/etc/hosts` 这类路径输入）；点候选外区域关闭；输入法组合期（`isComposing`）不拦截按键、不序列化；光标离开分词弹层自动收起。编排模式（TEMPLATE ≠ none）不触发弹层；
- **行内节点渲染（v2 修订，v1 附件行 chip 已删除）**：输入框为 contenteditable 富文本载体（`features/console/ComposerInput.tsx`），**任意位置**命中的 `/分词` 渲染为行内节点——sparkles 图标 + accent 文字 + pill 底色 + `contenteditable=false`（退格整体删除），多个技能分词可共存；手打完整分词 + 空格亦就地转节点；分词判定单一来源 `features/console/skillToken.ts` 的 `scanSkillTokens`（与 baton 翻译面同一分词定义）；
- **文本仍是唯一事实来源**：行内节点序列化回 `/技能名 ` 原文写入 draft.text（`buildTurnParams` 与 draft store 零改动，发送原文直达 podium）；本地编辑经序列化上抛、外部变化（发送清空 / 队列回填 / 切页签 / provider 命中面变化）重建内容，回环由「外部 value 与本地序列化一致即跳过」防护；队列任务「编辑」（`QueueSection.edit`）撤销回填原文后节点自然重现，再次入队仍是原文；
- **数据源**：`GET /api/providers/metadata` 的 `providers[].skills`（baton 从 agent 侧真实探测的清单，Composer 既有查询 60 秒缓存，零新增请求）。PROVIDER 已选只列该 provider 的技能（按 source 分组），未选列全部 ok provider 并集（组头 `provider · source`，**选中即联动设置 PROVIDER**）；failed provider 与 metadata 的 `commands` 清单（与 skills 同内容的重复命名）不进候选；
- **执行语义在 baton（v2 同步扩展）**：podium 与前端都不解析 `/技能名`——baton 执行期对首个 text 块内**所有命中分词**逐个成员校验并按 provider 翻译（zcode 改写为 `$技能名`；其余 provider 原样透传），与前端渲染面对齐（所见即所得），时间线 `user_input` 始终显示用户原文。实现见 baton `src/baton/skill_token.py`，完整设计见 GitLab Wiki《Musical 输入框斜杠选择 skill 设计方案》（v2 修订）；
- **发布闸门（contenteditable 重写的实现风险集中点）**：中文输入法组合期真机走查（macOS 拼音 + 第三方输入法）、Safari + Chromium 双浏览器、队列「编辑」往返真机确认；jsdom 单测（组件 13 例 + 分词 10 例）覆盖序列化往返 / 回环防护 / 粘贴分流 / 命令式光标操作，覆盖不了输入法真机行为；
- **fixture 种子**：`dev/fixtures.ts` 的 `skillEntries` 带 user / project / plugin 来源循环与非空描述，供 `#/_dev` 走查页演练分组头与描述截断。

### 设计债（待设计确认，U9 前闭环）

| 项 | 现状 | 来源 |
| --- | --- | --- |
| S3.1.2 探测结果单行 | **已闭环（U9）**：定稿图早于 §3.3-④「REST / WS 两行」定稿；U9 已从 conductor-web.pen 源改版重导出（补 WS 行）并替换 `designs/web/screens/` 定稿图，fixture / 三皮肤基线 / 偏差记录同步更新（两行基准复测 1.874%，偏差线维持 2.2%） | U4 已登记（方案 §11） |
| 会话圆点灰态 | 列表接口无「最近 turn 终态」信号，灰态不可推导；现按「无在途即绿」落地 | U5（见上节）；**列入 U9 走查确认清单** |
| 解剖图列内行距 = 统一密度 | S3.3.1/2/3 解剖定稿图的列内字段行距是设计工具逐行手调值，实现按统一表单密度（gap 7~8）排布（列锚与检查带几何已锁定，列底累计差 ~30 逻辑 px 由 bboxTolerance 留档）。设计二选一：① 接受统一密度（.pen 改版时解剖图重导出对齐）；② Inspector 按图逐行调行距（放弃统一密度）。**S3.3.1/S3.3.2 已按 ① 落地（2026-11-07，步骤检查面板重设计：堆叠表单、字段行距 10、控件统一 34 高）**，定稿图待重导出；S3.3.3 仍待确认 | U8 登记（calibration/u8/README §四/§五）；**列入 U9 走查确认清单** |
| S2.4 输入区 MODELS 下拉无定稿图 | Issue #21 功能改版（协议 + 前端落地）：单一模式（TEMPLATE = none）第 5 个下拉 MODELS，选项 = metadata models 清单；设计稿漏画（S2.4 定稿图只有 4 个下拉，基准图欠第 5 控件）。pencil 暂停收费、设计平台迁移推迟——**MODELS 下拉画板定稿图待新设计平台迁移后补**，.pen 改版重导出 S2.4 后重定基线复测。像素口径见 calibration/batch-f/（新增下拉深底低对比、重合像素大多在 pixelmatch 阈值下，S2.4 实测 2.306% 在 2.7% 冻结线内不上调） | 批 F 登记（2026-10-30，Issue #21） |
| S2.4 输入区 `/` 技能弹层与 chip 无定稿图 | 纯实现落地（2026-11-07 用户需求），以设计文档为定稿依据：交互规则与视觉 token 见 GitLab Wiki《Musical 输入框斜杠选择 skill 设计方案》与 navigation.md「S2 输入区」新增两行。默认态（未键入 `/`、无技能分词）无新增元素，`npm run visual` 全目标 PASS、基线零漂移，不涉及偏差线调整 | 2026-11-07 登记；待设计平台迁移后如遇 S2.4 改版可一并补图 |
| S2 消息区回到底部浮动按钮无定稿图 | 纯实现落地（2026-11-07 用户反馈：上翻后不便回到底部），以设计文档为定稿依据：组件规格见 components.md「C / Scroll To Bottom Button」、交互与定位修订见 navigation.md「S2 消息区与右侧面板」修订记录（2026-11-08）。按钮仅在距底 ≥40px 时浮现——各 fixture 基准截图的消息区均处于贴底 / 近底形态（S2.5 内容整体在视口内），按钮不出现，`npm run visual` 全目标 PASS、基线零漂移，不涉及偏差线调整；右栏 turn 定位修订（折叠目标自动展开 + 顶部对齐 8px + 实例内查询）无视觉形态变化 | 2026-11-08 登记；待设计平台迁移后如遇 S2 改版可一并补图 |
| S3.3.1 / S3.3.2 定稿图待重导出 | 步骤检查面板 2026-11-07 再次改版（Template 页面重设计：页签 Basic/I/O/Advanced + 堆叠字段行 + 底部删除 footer + Inputs/Deliverables 产物多选 + 规则取值组件 + 文案白话化；画布三类节点连接点统一四边中心）；2026-11-09 ROUTES 页签收敛为只读清单（Issue #97：行点击定位画布连线，编辑唯一入口是转移规则面板）；2026-11-10 ROUTES 页签整体删除（Issue #110：连线可直接选中编辑后清单页签没有独有功能，页签恢复 Basic/I/O/Advanced 三项——S3.3 系基准图里的四页签 / ROUTES 清单形态全部过期）。S3.3 / S3.3.1 / S3.3.2 / S3.3.3 基准 PNG 仍是旧设计，**待 Penpot 按 GitLab Wiki《Template 页面重设计方案（2026-11-07）》重出后重定基线与偏差线，替换定稿图须经用户确认**；visual:self 三皮肤基线已随实现刷新 | 2026-11-07 登记；设计方案见 GitLab Wiki《Template 页面重设计方案（2026-11-07）》；2026-11-09 / 2026-11-10 增补见 navigation.md 修订记录（Issue #97 / #110） |
| S3.3.1 / C-Step_Node 多 provider 候选区待改板重导出 | agent 步骤新增 providers 候选列表（多 provider 顺序切换，feat/agent-step-provider-list）：Basic 页签的 Provider / Agent / Thought / Model 四个平铺字段升级为候选区——旧单候选格式维持原四个字段 + Add provider 入口（未改动继续按旧格式保存），加第二行起切列表写法（候选卡片：grip 拖拽调优先级、首行 default 标记、行删除，每行独立 Provider / Agent / Thought / Model，换 provider 清空该行其余三项）；画布节点 / 移动端节点执行者行在列表写法下显示第一家与候选总数 ×N；时间线 job 芯片对切换后的尝试追加 a{n} 标记（分段头 provider 即该次尝试的实际执行者）。**Penpot 的 S3.3 / S3.3.1 / C-Step_Node 画板更新与定稿图重导出待 Penpot 连接后补做**（MCP 插件本轮未连接，走查用户确认改板优先级后补），此前以本条目与 components.md「Providers 候选区」规格为准；新增形态不触既有基准图（旧格式界面除新增 Add provider 按钮外零变化），visual:self 三皮肤基线随实现刷新 | 2026-11-14 登记（providers 候选列表功能） |
| S3.3.12 Human prompts and save conflict | 已在 Penpot 的 PushLab 团队完成定稿：逐 enum 选项提示、桌面与移动端布局、结构化校验定位、Template changed 弹窗和相同请求重试状态。画板 `f4e31fe5-b60b-8025-8008-f6456431a9b6`，导出见 `designs/web/screens/S3.3.12-human-follow-up-prompts.png` | 2026-11-18 模板修复 |
| S2 消息区根外文件链接与正文文件链接无定稿图 | 文件查看器放开根外路径（Issue #232，api.md §13.4 新口径）：tool 行 / FILES 行的根外目标改为可点，以文件所在目录为浏览根打开抽屉（取数走 api.md §13.6 workdir 级端点，chip 显示该目录）；agent 正文（think / message / 最终回复）markdown 里指向服务器文件的链接（`/` 绝对、`~` 家目录、`file://` 本地）渲染为文件链接进同一抽屉，用户消息与抽屉内预览不链接。**Penpot 的 S2 系消息区画板待补画根外行可点态与正文文件链接形态后重导出**（MCP 插件本轮未连接），此前以 components.md「C / ToolCall Row」2026-11-15 增补为准；既有 fixture 不含根外链接与正文文件链接，`npm run visual` 全目标 PASS、基线零漂移，不涉及偏差线调整 | 2026-11-15 登记（根外文件查看，Issue #232） |
| S3.9 / S3.9.1 Debug 画板与实现三处非字体差异 | 两处画板导出图与实现有三处非字体差异。两目标保留在对比矩阵内、按页面图 1% 通过线执行，在差异消除前保持「按实测量失败」的显式状态（不得移出矩阵——新增页面必须接受视觉对比；不得为非字体差异冻结偏差线——偏差清单只收字体渲染噪声）：① SUBMITTING 的 SAVE 填充色——画板实测色（#216337 底 / #1b4c2b 字）不是已登记变量，实现按「不新增设计变量」取 `--accent-soft` / `--text-dim`（本页已定为只使用现有设计变量，不存在登记新变量的选项；消除方式 = 画板改用登记变量重出）；② SAVE FAILED 错误文案——画板为占位文案，实现按设计文档 §3.4 显示真实接口错误（样式已对齐；消除方式 = 画板示例文案改用与解剖页一致的真实格式文本）；③ 面包屑图标——画板用 terminal 图标，实现沿用 SettingsShell 现有规则（server 图标），最终图标待人工决定，定稿后画板与实现对齐重出。三项落定并重导出后重跑 `npm run visual`：若字体渲染噪声 ≤1% 即自然通过；若仍超 1%，按页面图偏差清单流程审阅确认，只冻结噪声线（组件图「地板 + ≤1pp」定线规则不适用页面目标）。实测参考值与证据见 `visual/calibration/s39-debug/README.md` | 2026-11-20 登记（work item #271）；待人工决定图标 + Penpot 画板改稿 |
| S3.9 Debug 页 LOCAL 条目边界行为 | 设计文档只规定「请求发到提供页面的 Podium」，未定义浏览器服务器清单里 LOCAL 条目缺失、或与页面来源不一致时的行为；实现按「只发本机」落地——条目缺失或来源对不上时页面显示错误行、不发请求、不新建条目。待设计定稿后更新 navigation.md 与 musical/README | 2026-11-20 登记（work item #271）；待设计定稿 |

### DEV 控制台句柄

仅 DEV 构建（`import.meta.env.DEV`，不进生产产物）：`window.__conductor` 暴露 servers / draft / **timeline** / **instanceUi** / **terminalSessions** store、**QueryClient**、REST 出口、WS 订阅与 storage 读件，供数据层手动冒烟（对真实 podium 增删服务器条目、验 localStorage 落盘）、浏览器端调试与 U9 长会话性能复核（seedSession / ingestFrame 注入合成时间线）。

## npm scripts

| 命令 | 作用 |
| --- | --- |
| `npm run dev` | Vite 开发服务器（:5173，/api /ws 代理到本机 podium :4099） |
| `npm run build` | 构建到 `src/conductor/musical/`（postbuild 恢复 `__init__.py`） |
| `npm run check` | TypeScript 类型检查（`tsc --noEmit`） |
| `npm run lint` | ESLint（typescript-eslint + react-hooks 核心规则，保持零错误） |
| `npm run test` | 字体与 CSS 规范检查、vitest（jsdom 环境，跑 `src/**/*.test.*`） |
| `npm run visual` | 像素对比：对设计稿定稿图（`designs/web/` 的 PNG） |
| `npm run visual:self` | 像素对比：对自身历史基线（三皮肤，零漂移回归）；`-- --update` 更新基线 |
| `npm run visual:layout` | S2 布局尺寸断言（playwright 实测：侧栏 264/52、右面板 296、内容列 800、四布局状态 A/B/C/D） |

## 第三方依赖

方案 §4.2 定稿清单，全部 MIT（lucide 为 ISC，同为宽松协议）：

| 用途 | 依赖 |
| --- | --- |
| REST 数据缓存 | `@tanstack/react-query` |
| 客户端全局状态 | `zustand` |
| 编排画布（U8） | `@xyflow/react` |
| Markdown 渲染（U6/U7） | `react-markdown` |
| 语法高亮（U7） | `highlight.js` |
| 终端（U7） | `@xterm/xterm`、`@xterm/addon-fit` |
| 字体（本地内置，离线可用） | `@fontsource/jetbrains-mono`、`@fontsource/inter`、`@fontsource/noto-sans-sc` |
| 测试 | `vitest`、`@testing-library/react`、`@testing-library/dom`、`jsdom` |
| 像素对比 | `playwright`、`pixelmatch`、`pngjs`（及 `@types/pixelmatch`、`@types/pngjs`） |
| 静态检查 | `eslint`、`@eslint/js`、`typescript-eslint`、`eslint-plugin-react-hooks` |
| 图标 | 内联 SVG，图形取自 lucide（ISC），与 Penpot 设计稿引用的图标库一致，**不引 npm 包**，见下文「图形资产」 |

## 时间线事件流装配模型（Issue #51 阶段 D）

S2 时间线的渲染模型是**按时间排序的事件实例列表**（代码在 `features/console/timeline/model.ts` 的装配层）：没有槽位，每条事件自带 `type`（决定行组件）、`sortTime`（决定位置）、`subagent`（决定嵌套归属），三层渲染：

1. **第一层 · 按 type 选行组件**：`user_input` / `thinking` / `message` / `tool_call` / `human_request` / `formatter` / `artifact` / `verdict` / `job_header` 各对应一行组件；thinking、message、tool_call 交错出现是 agent 的正常输出形态，按事件时间逐行平铺。
2. **第二层 · 按 subagent 嵌套**：`subagent` 非空的事件按子代理名收拢为一个 `subagent_group`（一个子代理一组，位置 = 首见事件时间，决策 D6；默认收起，行组件见 !145 定稿）。zcode 等不提供子代理信号的 provider，事件如实平铺，`spawn_subagent` 工具行展开区附说明文字。
3. **第三层 · 按 job 分段**：多 job 的编排轮次，`job_header`（C/Job Section Header 定稿）按开始时间插进时间轴，分段归属 = 排序后的相邻关系（分段头之后到下一个分段头之间的条目属于该分段）；单 job 的直接对话轮次不渲染分段头（决策 D5）。

装配是纯函数：`assemble`（实例化 → 全局排序 `(sortTime, tieBreak, key)` → 子代理收拢）与 `assembleSegments`（分段切切 + D5 剥离），装配不变量（排序稳定、闭合消息与流式项互斥、组内时间序、分段边界只由分段头位置决定）由 `model.test.ts` 断言。

摄取层口径：

- live 流式聚合键为 `(message_id, role, subagent)` 三元组（与服务端协议 §5.5 一致），闭合消息帧按同一三元组删除对应 live 项；
- `human_request` 事件登记完整提问记录（`humanRequests`），提问记录行只呈现不交互（agent 提问的应答入口是横幅表单），结局五态由前端推导（`humanRequestOutcome`：等待 / 已拒绝 / 已取消 / 已回答 / agent 已自行继续），历史 turn 由 REST events 重放补齐。declared 人工步骤没有 human_request 事件、不渲染记录行——等待期由横幅（verdict 点选 / input 只读条）与主输入区接管（Issue #204）承载，提交成功的应答由 podium 物化为 origin=human 消息在时间线回显；
- `human_request_closed` 事件（2026-11-07 增补，Issue #66）在对应提问记录上登记结束时间：agent 对提问有内置计时器（旧版 zcode 300 秒自动作答并继续执行）时，流程继续但答案没有送达，该行显示「agent 已自行继续」（灰色弱化）而不是「已回答」，横幅随等待态撤除而隐藏；
- Export Transcript 按同一事件序列输出 markdown。

### 模板步骤执行摘要与输入详情抽屉（模板执行可见性，2026-11-15，api.md §4.2c-1）

编排轮次的每个模板步骤分段在分段头下方渲染一条**执行摘要行**（`executionRow`，
`features/console/timeline/model.ts`），数据来自 job 条目的 `execution_summary` /
`step_type` / `input_availability`，客户端不推导执行事实：

- agent / formatter：显示 prompt 状态（`Prompt ready` / `Historical prompt` /
  `Prompt unavailable`，来自 `prompt_state`）与 `View prompt` 动作；formatter 行
  provider 跨度与摘要行在 390px 宽度下换行成两行（间距用 `--space-6`，形态见
  `designs/web/components/C-Input_Detail_Drawer.png` 底部段落）；
- human：显示请求预览与 `View request and response` 动作；
- loop_count_detector：显示 `count / limit` 与 reached/watching 状态，动作
  `View inputs and result`；for_each：显示 `index+1 / total` 与清单来源
  （耗尽显示 `List exhausted · N items`），动作同上；
- auto_reply（Issue #276）：显示 `replied_count_after / max_reply_count` 与
  replied / limit reached 状态（缺记录显示 `Auto reply · no completed record`
  占位行、不画计数），动作 `View inputs and result`；
- 摘要行动作打开**输入详情抽屉**（`InputDetailDrawer.tsx`）：只读，分 OVERVIEW
  （job 概要）与 INPUT（执行记录）两页签；INPUT 按 execution-records 端点分页
  加载（50/页，`has_more` 续拉），各记录按 `record_type` 呈现（装配 prompt
  原样块、发送动作、人工请求与应答、内置步骤输入输出），`[redacted]` 值照实显示；
  无记录的存量 job 走 `legacy` 输入形态；`unavailable` 显示不可用说明；
- 增量更新：抽屉按 job_id 解析**实时 job 对象**（不保存打开时刻的快照），
  job 帧带来的 `execution_revision` 变大时对已读部分按 `after = 已读最大
  record_index` 拉增量；修订号为 0（尚无记录）的 job 在 job 对象变更时整页
  重读一次（等待转运行的首条记录经此补上）；jobs 列表回填带修订号守卫——
  旧 REST 响应不覆盖更高 `execution_revision` 的 job（`setJobs` 并集合并）。

## 图形资产

Logo 三件套与图标集的图形**一律从设计稿源文件导出**，不看图临摹：

- 设计稿源文件在 Penpot 上：自建实例 `https://penpot.impush.cc`，团队 **PushLab**，项目 **conductor**，文件 **conductor-web**（2026-11-01 起，走查批 G 改稿完成；原 `designs/conductor-web.pen` 已删除，pencil 工具停止服务）。用浏览器登录后即可查看与编辑；
- Logo（Mark 17 / Mark 40 / Conductor）：现用 React 组件（`src/components/logo/`）即从旧源文件按路径结构机械转换而来（颜色 `currentColor` 随 accent）。Penpot 上改 Logo 时，重新导出精确结构（含每个路径的 viewBox 与非缩放描边语义）再同步到组件；
- 图标：设计稿的 icon 节点全部引用 lucide 库，把对应图标的 SVG 路径内联进 `src/components/icons.tsx`（`currentColor`），不引入图标 npm 包；
- 插件接口取不到的部分，才对照 `designs/web/` 的 PNG 定稿图核对，作为最后手段。

**回流规则**：Penpot 上的 conductor-web 改版后，必须重新导出受影响的定稿图替换 `designs/web/screens/`、`components/` 同名文件；涉及 Logo 时重新核对 `src/components/logo/` 组件结构，并复跑 `npm run visual`（Logo 相关组件图 + visual:self 基线）确认无漂移；只改源码不重导出视为资产失步。

**图标核对留档（2026-10-28，U1）**：用 pencil 对 `conductor-web.pen` 做全文档 icon 节点统计，共 45 个去重图标名，与 `src/components/icons.tsx` 的 `ICON_NAMES` 逐一比对，**双向零差异**（核对方法：pencil `Get` 访问器收集 `type === "icon"` 节点的 `icon` 字段去重排序，与源文件中的 `ICON_NAMES` 常量集合比较）。后续设计稿新增图标时按同法核对。

## S2.11 Visual 执行视图

会话头提供 MESSAGE / VISUAL 切换，状态按会话实例保存在 `instanceUi`。Visual 直接读取 Message 使用的时间线 store，不建立第二套订阅。切换视图不会重启任务或重新创建时间线；草稿、附件、SEND / QUEUE / STOP 继续使用同一 Composer。等待人工输入时不显示 Composer，只显示请求数量与 Open Message；人工回答和会话切换仍在 Message 完成。

地面、晶球与输出块使用透视相机；Messages、Turn info 和 Composer 固定在屏幕坐标中，不随相机移动。运行中的 provider job 在各自执行区域中央显示晶球，Message / Reasoning / Tool 是外围晶球。每个区域最多完整显示 8 个外围对象，超出的消息由 `More outputs` 晶球表示；从记录定位被隐藏的对象时，临时显示该对象和所属 provider。场景提供 Focus、Overview、Fit、Follow live 和键盘对象选择，详情弹窗限制键盘焦点并在关闭后恢复焦点。

### Visual 对象身份

| 对象 | 身份 | 使用规则 |
| --- | --- | --- |
| provider 执行 | `server_id + session_id + turn_id + job_id` | 每个 job 是一次实际执行；循环、候选切换和并行不会复用另一个 job 的对象。 |
| 消息 | `turn_id + job_id + message_id + role + subagent` | `job_id = null` 只用于 turn 级记录或旧数据。相同 `message_id` 出现在不同 job 时仍是不同消息。 |
| 输出块 | `event_id` | 一个保存的 `message_chunk` 对应一个逻辑块，并用消息身份确定发射者和目标；`block_index` 只表示消息内部位置，不作为全局身份。 |
| 工具调用 | `turn_id + job_id + tool_call_id` | 同一调用的完整快照更新原对象，不重复增加完成记录。 |
| 人工请求与回答 | `turn_id + job_id + request_id` | 同一 job 的多个请求分别处理。旧回答没有 `request_id` 时，仅在该 job 只有一个请求的情况下关联；否则保持未关联。 |
| 产物 | `turn_id + name` | 新版本更新原产物记录，不按版本数量创建多个对象。 |
| 最终回复 | `turn_id` | 每个 turn 最多一条；Messages 标题区保留固定入口，卡片移出可见区域后仍可打开。 |

实时 event 帧和历史 event 条目都带 job 归属，聚合 message 返回 `job_id`。运行中的 turn 按 `seq` 读取全部事件页；终态与运行中的 turn 都通过 chunks 接口读取最新 512 个真实 `message_chunk`，同时读取不受该数量限制的全部消息身份。历史加载、断线恢复和迟到记录只恢复状态，不播放输出块或卡片移动动画。前端仅在已结束消息的身份不在 chunks 接口的 `identities` 中时显示 `Chunk history unavailable`；不按静默时间、512 个显示上限或聚合正文推测输出块。

### 记录结束规则

- 完整 `message` 事件自带结束事实。流式消息在身份变化、显式 `message_end` 或 `turn_finished` 时结束；进程退出时保存但没有结束事实的消息保持 `ended_at = null`。
- Messages 仅为真实结束的消息、终态工具调用、已处理或已关闭的人工请求、产物和最终回复增加完成记录。等待中或运行中的对象继续在场景和执行列表显示，不提前创建完成记录。
- 消息停止输出、界面静默或动画完成都不是结束条件。失败、取消、中断和 `Unresolved` 分别保留真实状态，不改成成功。
- 重复事件按 `event_id` 忽略；同一消息身份再次结束时合并到原记录，并可用新的结束时间更新 `ended_at`。完成记录按当前 `ended_at` 排序，因此结束时间更新后位置可以变化。同一毫秒内首次到达的新完成记录仍按保存顺序计入未读数。

### Turn info 用量与耗时

- Turn info 只读取当前 `turn.usage`。简单 turn 使用 `turn_finished.usage`；编排 turn 使用 Podium 已汇总的 job usage，不在前端再次累加 `job.usage`。
- token 总量只计算五个互不重叠的分类：`input_tokens`、`output_tokens`、`cache_read_tokens`、`cache_write_tokens`、`reasoning_output_tokens`。缺少分类表示未上报，不表示 0。只要至少一个分类已上报，合计就显示已知分类之和；分类不完整时在合计旁显示 `PARTIAL USAGE`，已知合计为 0 时显示 `0 · PARTIAL USAGE`。五类全部缺少时显示 `Not reported`。`used`、`size` 和 `cost` 不计入 token 总量。
- 每个条形图以已上报分类之和为分母，缺失分类不按 0 参与计算。已上报合计为 0 时显示空条，不进行除法。界面不按正文长度、输出块数量或执行时间估算 token。
- 耗时优先使用保存的 `duration_ms`；终态缺少该字段时使用 `finished_at - started_at`；运行中每秒按 `started_at` 更新。连接中断时停止增加显示值，恢复后根据保存状态重新计算。

阅读位置、跟随状态、未读数、相机、Follow live、选中对象和当前查看的 turn 保存在当前标签页的 `sessionStorage`，关闭实例时删除对应状态。前端最多保留 512 个 Visual 块、同时绘制 96 个飞行块；轨迹按实际端点及 `h = 0.6R`、`g = 30R/s²` 计算。实现与桌面定稿图对应：`S2.11-visual-running.png`、`S2.11.1-visual-waiting.png`。

## 视觉对比

像素级视觉对比是每里程碑的强制验证（方案 §4.7-4）。工程在 `frontend/visual/`，只在开发机本地执行，不进 CI（CI 字体渲染差异不可控）。

页面结构或控件形态改变时，必须先更新 Penpot 画板并导出相应 PNG，再调整前端和视觉测试。旧图与新实现不一致时，不能提高 `deviation` 或 `bboxTolerance` 使测试通过；偏差清单只记录已核对过的字体渲染等差异。统计页的颜色、字体、圆角、常用间距和滚动容器由 `designs/web/` 的规则约束，`npm run test` 中的 `check:design-css` 检查本次涉及的样式文件；其他旧 CSS 文件需在相关页面改动时逐步纳入检查。

- **工具链**：playwright（脚本式驱动，程序化起 vite dev server）+ pixelmatch（逐像素判定）+ pngjs（PNG 解码 / 裁剪 / 叠层）；
- **对比对象**：`designs/web/screens/` 的 36 张页面状态图 + `designs/web/components/` 的 18 张组件图，按里程碑分配（清单在 `visual/manifest.mjs`）；
- **fixture 机制**：`src/dev/fixtures/` 为每个基准图维护固定数据态，URL 参数 `?fixture=<名>` 激活（useFixture 的门控：DEV 构建且 URL 名字匹配才生效，页面传名时只认同名参数）；fixture 态禁用一切过渡动画、等待字体加载完成——等待人工圆环的呼吸动画同在冻结范围（base.css 的 `data-fixture` 全局规则，动画停在最亮帧）。`#/_dev/*` 路由仅 DEV 构建注册（`import.meta.env.DEV` 条件懒加载），生产产物零影响——**fixture 数据本体**（dev/fixtures.ts）不进产物；lib/fixture.ts 的名字登记表与门控钩子随页面代码留在产物里（字符串级别的名字常量，U2 起如此，无数据泄露）。U4 新增 s1 / s1-1 / s1-2 / s3-1 / s3-1-1 / s3-1-2 六组；U7 新增 s2-6 / s2-7 / s2-8 三组（文件查看抽屉两态 + 终端面板态，抽屉/面板作为页面状态的一部分进截图，种子走 SessionConsolePage / panels store）；
- **截图规格**：页面图视口 1440×900、deviceScaleFactor=2（输出 2880×1800，与 PNG 同尺寸）；组件图容器尺寸 = 基准图 PNG 物理像素 ÷ 2，dsf=2 整视口截图后按物理像素裁剪，输出与 PNG 严格同尺寸；
- **判定阈值（U1 定标后冻结）**：pixelmatch `threshold=0.1`；整图差异占比通过线：**页面图一律 ≤1%**；组件图（面积小、文字与亚像素笔画密集）按各里程碑实测的渲染器抗锯齿噪声地板冻结为：C-Field_Row ≤6%（实测 5.08%）、C-Logo_Mark_17 ≤3%（实测 2.68%）、**C-Skin_Preview ≤9.47%（U3 实测地板 8.47%）**、**C-Logo_Conductor ≤1.04%（U3 实测地板 0.037%）**。差异来源已查明为设计稿栅格器与 Chromium 的抗锯齿差异（几何与墨色包围盒逐像素核对一致，结构断言通过），不是布局或颜色错误；
- **新组件图定线规则（纪律）**：组件图首次进对比矩阵时，按 U1 同口径实测噪声地板——跑 `npm run visual` 得实测占比，附 diff 叠层图 + 包围盒核对证据（`--archive` 输出到 `visual/calibration/<里程碑>/`），**通过线 = 地板 + ≤1pp 余量**，写入 `visual/manifest.mjs` 该目标注释与 musical/README 本表；MR 描述附证据经审阅确认后冻结。页面图不分档，一律 1%；
- **U3 偏差清单（已确认 2026-10-28，U3）**：S3 实测 1.320%（冻结偏差线 1.5%）、S3.5 实测 2.485%（冻结偏差线 2.7%），曾超页面 1% 线，经审阅确认后按偏差线通过。两项布局几何均已逐值对位（卡尺、行高、面板链见 `visual/calibration/u3/README.md`）、结构断言通过；剩余差异集中在小字号文字笔画抗锯齿与图形边缘的亚像素覆盖度（设计稿栅格器与 Chromium 的系统性差异，与 U1 定标确认的噪声形态一致），非布局错位或颜色错误，不涉及设计回流。机制：manifest 目标可带 `deviation` 字段（实测 + 余量），占比落在通过线与偏差线之间时 `npm run visual` 报 `PASS (偏差清单)`，实测占比与 diff 叠层照常输出；超偏差线一律 fail；偏差线随清单冻结，上调须走新的偏差清单；
- **U4 偏差清单（已确认 2026-10-28，U4）**：S1 实测 1.155%（冻结偏差线 1.5%）、S1.1 1.021%（1.3%）、S1.2 1.182%（1.5%）、**S3.1 2.089%（列位按 PNG 实测整改后复测，2.4%）**、S3.1.1 1.805%（2.1%）、S3.1.2 1.908%（2.2%）。六个目标几何已按 PNG 扫描锚点逐值对位（检查带 cluster 断言全过）；剩余差异为 9–12px 文字笔画与 accent 描边的抗锯齿覆盖度（与 U1/U3 确认形态一致，S3.1 系列与 S3.5 同噪声档位）。证据、整改记录与复现命令见 `visual/calibration/u4/README.md`；偏差线随清单冻结，上调须走新的偏差清单；
- **U5 组件定标（2026-10-28，U5）**：C-Session_Item 实测地板 11.348%（通过线 = 地板 + 1pp = 12.35%）、C-Logo_Mark_40 实测地板 1.219%（通过线 2.22%）。依据与证据见 `visual/calibration/u5/README.md`；
- **U5 偏差清单（已确认 2026-10-28，U5）**：S2.4 整改后实测 2.439%（冻结偏差线 2.7%）。审阅整改（右栏字段行距按 PNG 实测 21.5 落值、会话头 chip 链去多余复制图标并级联对位、补齐检查带）后结构断言全过（包围盒 + chip 链/页签/字段/tokens 共 12 条 band）；剩余差异为 CJK 标题字形度量（同 U4 S3.1 已确认形态）与 13–16px 英文标题的字重抗锯齿覆盖度。证据、整改记录与逐值对位见 `visual/calibration/u5/README.md`；
- **U6 组件定标（2026-10-28，U6）**：C-Msg_User 实测地板 1.692%（通过线 2.67%）、C-Thinking_Row 5.008%（6.01%）、C-ToolCall_Row 2.854%（3.85%）、C-Artifact_Row 4.606%（5.61%）、C-Human_Banner 2.852%（3.85%）、C-Queue_Row 2.455%（3.46%）。通过线 = 地板 + 1pp 余量。证据见 `visual/calibration/u6/README.md`；
- **U6 偏差清单（已确认 2026-10-28，U6）**：S2 实测 4.586%（冻结偏差线 4.9%）、S2.1 4.983%（5.3%）、S2.2 4.929%（5.2%）、S2.3 4.812%（5.1%）、S2.5 3.951%（4.3%）。S2 系列为全矩阵文字密度最高的页面（S2.4 的约 2.2 倍），剩余差异经逐带 diff 密度分析确认为设计工具字形度量与 Chromium 的系统性偏差（同 S2.4 已确认噪声形态按文字量同比放大），无单点热点；左/上/下三边包围盒漂移 ≤2px，几何由包围盒锁定——S2.2/S2.3/S2.5 右缘按目标覆盖 `bboxTolerance: 6`（四边实测归因：实现侧 tab » 墨缘 2848~2849，基准右缘锚互差 6px——S2/S2.1 由 tokens 值列承担 2851、S2.2/S2.3 由顶栏徽章承担 2845、S2.5 由 « 边条承担 2850，单一布局值数学上无法同时满足，缺省仍 3px 不动存量目标）。C-Queue_Row 组件定稿图导出字号与页面口径不一致（组件图 CJK 14.5px vs 页面 11px，逐字符墨缘实测），实现按页面口径 11px，几何另由页面目标覆盖；
- **U7 偏差清单（已确认 2026-10-28，U7）**：S2.6 实测 3.694%（冻结偏差线 4.0%）、S2.7 4.074%（4.4%）、S2.8 3.939%（4.3%）。三目标为「抽屉/面板作为页面状态」的 fixture 态截图：剩余差异 = 页面区 CJK 字形度量噪声（S2 族已确认形态，S2.7 按图幅加权折算与实测吻合）+ 两项设计稿出入（目录树按 api.md §13.1 排序与设计稿行序差异；S2.8 页签设计稿双 "SOURCE" 笔误按 design-spec 实现 PREVIEW/SOURCE）。几何逐项按 PNG 像素扫描定标（树 220 / 代码行距 19 / 行号槽 52 / 终端面板 294 等，全部实测值见 `visual/calibration/u7/README.md` §二）；S2.6/S2.8 包围盒容差 8（基准图画板锚点左 8 / 上 7，同 U6 S2.2 先例，四边实测归因见 §四）。另：**终端面板高 294**——design-spec §二 写 280，S2.7 定稿图实测 294.5（顶部边框 1211 物理 px），按 PNG 像素扫描口径取 294，设计文档内部不一致在此留档；
- **U8 组件定标（已确认 2026-10-28，U8）**：C-Step_Node 实测地板 11.967%（通过线 = 地板 + 1pp = 12.97%）、C-List_Editor 6.112%（7.11%）。证据见 `visual/calibration/u8/README.md`；上调须走新的偏差清单，不得直接改数值；
- **U8 偏差清单（已确认 2026-10-28，U8，审阅通过）**：S3.2 实测 1.239%（冻结偏差线 1.5%）、S3.3 3.791%（4.0%，回边弧整改后复测，初测 3.744%）、S3.3.1 9.303%（9.6%）、S3.3.2 8.168%（8.5%）、S3.3.3 10.231%（10.5%）。S3.2 为行名字形度量噪声（S3.1 同版式族）；S3.3 为 15 条边标签 + 7 节点徽章的 9px mono 文字（S2 族同形态）；S3.3.1/2/3 为全矩阵文字密度最高的三张解剖规范图（字段标签 + 注记的 CJK/mono 混排，噪声同形态、文字量 2~2.5 倍）。几何全部按 PNG 像素扫描定标（S3.2 列网右缘与行高 40/行距 15；S3.3 画布底 = bg-inset、网格 88px、节点 190×78 border-strong、小地图块 = border-strong、回边顶部弧；S3.3.3 行高 24/行距 5 pitch 29），检查带逐值配对证据见 `visual/calibration/u8/README.md` §三；S3.3.1/2 底边容差 66/64、S3.3.3 底边容差 22（解剖图列内行距为设计工具逐行手调值，实现按统一表单密度排布的累计差，四边其余锚一致——设计决策已列入「设计债」U9 确认清单）；C-List_Editor 组件图与 S3.3.3 页图行高口径不一致（26/4 vs 24/5，设计稿两处导出不一致），实现走 `--le-*` 变量双口径，同 U6 C-Queue_Row 案；
- **Issue #270 视觉核对（2026-11-19）**：S3.3.13 实测 3.144%（偏差线 3.45%），C-Additional_Input_Item 实测 3.414%（通过线 4.41%，余量 0.996 个百分点）。页面和组件均通过默认 2px 包围盒检查；页面不设置额外结构容差。空列表按钮使用 `bg-inset`，已有条目下方的按钮使用 `accent-soft`，两种填充色均与定稿图逐像素一致。条目、字段和按钮坐标与定稿图一致，剩余差异集中在文字栅格化和一像素控件边缘。叠层图、逐值坐标与复现命令见 `visual/calibration/issue270-extra-inputs/README.md`；
- **work item #271 像素对比留档（2026-11-20）**：S3.9 / S3.9.1 画板与实现存在三处非字体差异——SAVE FAILED 错误文案（实现按设计文档 §3.4 显示真实接口错误，画板为占位文案）、SUBMITTING 的 SAVE 填充色（画板色不是已登记变量，实现取 `--accent-soft` / `--text-dim`）、面包屑图标（画板 terminal、实现沿用 SettingsShell server 图标，最终图标待人工决定）。两目标保留在对比矩阵内、按页面图 1% 通过线执行，在画板改稿重导出前**按实测量失败**（实测参考值 S3.9 1.107%、S3.9.1 3.366%，检查照跑、失败照记，不是跳过检查）；不为非字体差异冻结偏差线，也不把目标移出矩阵。消除方式与复测定线流程见 `visual/calibration/s39-debug/README.md`，登记见「设计债」表；
- **U8 真机验证（2026-10-28，podium 0.1.0）**：模板与画布端到端 15/15——S3.2 列表 → NEW TEMPLATE 空白画布 → +ADD STEP 加 agent/human 两类节点 → 拖 handle 连转移线 → 模板设置抽屉命名 → SAVE 创建（POST）跳路由显示 · v1 → 列表出现（计数 2/16 · 1/64）→ 重开结构一致 → human 步骤 I/O 页签 marker only → ROUTES + ADD RULE → PUT 保存版本自增 · v2 → 构造环状态栏 ⚠ cycle detected → 加至 17 节点状态栏 ✗ step limit exceeded 且 SAVE 禁用 → 改名撞已存在模板名服务端 409 `template_exists` 在 SAVE FAILED 横幅呈现 → 🗑 行内确认删除后列表移除。证据（脚本 + 截图 + 结果）在 `$HOME/.agents/tmp/u8-e2e/`；整改项：回边改上缘 → 上缘 smoothstep 弧（原与正向边共线不可辨）、环/不可达 warning 排到 otherwise 之前；
- **U7 真机验证（2026-10-28，podium + zcode）**：文件查看（语法高亮三皮肤 / md PREVIEW·SOURCE / DIFF 仅编辑类 tool_call 进入且内容正确 / 2 MiB 截断提示 / binary 不预览 / 根外置灰带提示）与终端面板（输入回显 / clear / 宽度变化 fit 生效 / exit 复位条 + 新会话重启 / 配色三皮肤联动 / >_ 开关 conductor.panels 服务器级跨刷新保持）20/20 通过；整改项：读文件类 tool_call 标题纳入抽屉入口（FILES 行仍只列改动文件）、zcode 的 title 仅工具名时链接回退相对路径、zcode edit diff 的 JSON 信封解析（`coerceDiffText`）、tool content 嵌套文本块递归提取（`extractChunkText`）。
- **实施反馈留档（2026-10-28，U6 真机验证）**：declared 等待（模板 human 步骤）的 waiting_request 缺陷已移入「已知缺陷与反馈清单」专门小节（见下），本节不再重复；
- **检查带纪律（2026-10-28，U6 成文）**：**bandClusters 带内墨迹噪声底实测 ≥ cluster 容差（12 物理 px）时，该目标可不声明 bands**——继续声明只会把字形度量噪声冻进断言；豁免必须满足两条：① 噪声证据留档 `visual/calibration/<里程碑>/README`（逐带 cluster 漂移的实测记录，U6 实证 9~48 逻辑 px）；② 几何改由包围盒（必要时按目标覆盖 `bboxTolerance` 并留四边实测归因）+ diff 叠层人工核对锁定。bandClusters 众数背景估计在 uniform 深底色带区会失效（terminal 底色 (10,14,10) 与纯黑重建底差 34 > INK_THRESHOLD 32，整带误判为墨——U6 C-Queue_Row 实证），修法涉及既有断言行为一律回滚，不在里程碑内改工具；
- **设计债登记（2026-10-28，U4）**：**S3.1.2 探测结果 PNG 从 conductor-web.pen 源改版重新导出**——补 §3.3-④「REST / WS 两行」定稿的 WS 行（设计稿 PNG 早于该定稿；2026-10-28 审阅裁决：两行实现正确，fixture 复刻单行态仅为过渡，像素对比长期对着产品永不展示的单行态会失去验收意义），重导出后复测并更新该图基准与偏差线。**最迟 U9 前完成**；
- **结构断言（几何错误兜底）**：占比线只管颜色漂移；run.mjs 对每个目标额外做非背景像素包围盒比对（四边容差 3px，U1 实测抗锯齿噪声上限；缺元素、整段错位等真几何错误 ≥8px，躲不掉）。**2026-10-28（U4 审阅整改）新增检查带 cluster 断言**：manifest 目标可声明 `bands`（水平检查带，逻辑 y 区间，可带 x 区间），带内墨迹聚成 cluster 后比对数量与重心（容差 12 物理 px = 6 逻辑 px）——全图包围盒对「内部重分布但四边不变」天然失明（S3.1 列重分布 90px 而四边全过的实证），内部几何（如 S3.1 指标列锚点 570.5/677/745.5/820.5/900.5）由检查带锁定；断言定标证据与 CJK/双色文本的排除依据见 `visual/calibration/u4/README.md`。定标时的关键证据（diff 叠层 + 判定结论）随里程碑入库 `visual/calibration/<里程碑>/` 留档，复现命令见该目录 README；
- **几何证据纪律（2026-10-28 审阅裁定）**：几何对位证据一律来自设计稿 PNG 的像素扫描（`calibration/u4/scan-geometry.mjs` 同法入库），**禁止转抄文字文档尺寸表**；文档与 PNG 冲突以 PNG 为准并记录；
- **visual:self 独立判定线**：自回归不复用对设计稿的通过线，统一 ≤0.1%（零漂移只允许亚像素级抖动），三皮肤任一超标即失败——皮肤间轻度串色无处藏身。超出通过线（对设计稿或对基线）必须在 MR 里走偏差清单：图名、差异、原因、是否需回流设计，经确认后方可合并；
- **报告**：`npm run visual [-- --milestone <名>]`，报告按模式分文件（`summary.designs.json` / `summary.self.json`，互不覆盖），每图差异比例 + diff 叠层图输出到 `$HOME/.agents/tmp/visual/<里程碑>/`，不进版本库；
- **visual:self**：三套皮肤（terminal / phantom / paper）对 `visual/baselines/<skin>/` 下的自身基线回归（防皮肤间串色与布局漂移），基线**入库**、跨 MR 存活；每里程碑首次合入时对该里程碑新增或变更的页面执行 `npm run visual:self -- --update` 生成或更新基线，更新必须随源码同提交，diff 报告仍落临时目录。
- **U10 设计改版复测（2026-10-28，走查问题 1–4 / Issues #6–#9）**：**设计改版性质**——直接改 `conductor-web.pen` 源（三栏头统一 48 高、页签拉伸贴底、删右栏重复 TURN 区块标题；顶栏源本就统一，陈旧导出重导出即对齐）并重导出 17 张定稿图（S2 系 9 张 + S3 系 8 张）。受影响图全部复测：S2 系实测随改版下降并按新实测收紧冻结（S2 4.298%→4.6%、S2.1 4.776%→5.1%、S2.2 4.775%→5.1%、S2.3 4.643%→4.9%、S2.4 2.178%→2.4%、S2.5 3.662%→3.9%、S2.6 3.586%→3.9%、S2.7 3.815%→4.1%、S2.8 3.831%→4.1%）；S3 系持平沿用原线。S2.4 检查带按改版后几何重登记，template 标签带收窄、template 值带按检查带纪律豁免（证据 `visual/calibration/u10/README.md` §四）。`visual:self` 三皮肤基线随改版刷新后零漂移。前端随之抽共享顶栏组件 AppTopBar（S2/S3 复用）、徽章改 accent-soft 居中形态、三栏头 48、右栏去重复标题。注意：`.pen` 磁盘文件仍旧（应用内存含 U9 S3.1.2 改版与 U10 改版），PNG 基准以重导出为准，`.pen` 入库需应用内保存后另行提交；
- **设置类表单字体混排改稿（2026-11-09，用户反馈「消息区紧凑精致、模板页松散无序」，musical Issue #83）**：根因为设置类表单（检查面板 / 模板设置抽屉 / 规则编辑浮层）整页 mono 小字（标签 9.5 / 区块标题 10 / 短注记 8.5）——mono 需要大段纵向对齐才可读，表单字段长短不一、天然不齐。改稿：叙述性文字（标签 / 区块标题 / 短注记 / 长说明）改 body 字体并上调字号（标签 11、区块标题 11·600、短注记 9.5、长说明 11），数据值（步骤名 / provider·agent / 数字）保留 mono；design-spec「设置类表单行」字阶与「文字」表同步重写（混排原则成文：mono 只留给代码与数据值），navigation.md 修订记录登记。复测：`npm run visual` 全目标在阈值内（S3.3 实测 4.236% / 偏差线 4.7%、S3.3.1 7.172% / 8.9%、S3.3.3 12.227% / 12.8%，均在既有冻结线内）；`visual:self` 三皮肤基线随实现刷新（--update）后零漂移；vitest 663 / lint / tsc / build 全过。同批 Template 页面修订（Model 下拉 / 右栏三态 / ADD STEP 单一入口 / 版本号删除等）见 navigation.md 2026-11-09 修订行与 GitLab Issue #74–#85；
- **ROUTES 页签整体删除（2026-11-10，用户第 3 次反馈，GitLab Issue #110）**：连线交互按元素模型重构完成（Issue #109 后续：连接点抓取 / 意图点 / 选中后手柄）后，画布连线可直接选中并打开转移规则面板完成全部编辑，Step 检查面板的 ROUTES 只读清单页签（Issue #97 形态）没有独有功能，整体删除——页签恢复 BASIC / I/O / ADVANCED 三项（human 只有 BASIC / I/O），该步骤出边规则一览 = 画布连线（自带条件标签），单条规则编辑 / 删除唯一入口仍是转移规则面板。实现：InspectorTab 类型收窄为三值，旧状态 tab=routes 经既有回退逻辑落 BASIC（补回归测试）；RoutesTab 组件与 ruleList / ruleRow / ruleSummary / ruleEmpty 样式删除；TemplateEditor 的 openRuleLine 联动回调删除；I/O 页 Output contract 提示文的「Routes conditions」改「transition rule conditions」；dev 解剖页 S3.3.1 改三列、S3.3.2 删 ROUTES 列（Template level 列左移补位），fixture s3-3 selectedStep 态 tab 改 basic；移动端画布页同步注释（页签仍固定 Basic）。文档同步：navigation.md 控件表（删 ROUTES 页签行）与修订记录、components.md 两处、本 README 遗留项行。复测：vitest 752（StepInspector.test 改两用例：旧 tab=routes 回退 BASIC + 三页签渲染）/ lint / tsc / build 全过；`npm run visual` 全目标通过（S3.3 实测 4.483% / 线 4.7%、S3.3.1 6.728% / 线 8.9% 差异比线内但结构断言报包围盒右缘漂移 358 物理 px——第四列删除的有意变更，容差 66 → 380 临时覆盖并登记恢复条件、S3.3.2 8.232% 按新实测重冻结偏差线 8.5%（同 S1 批先例），证据 `visual/calibration/routes-tab-removal/README.md`，其余目标全部线内）；`visual:self` S3.3 系三皮肤基线随实现刷新后零漂移（其余基线不动；本机另有 12 个与本次无关的目标自回归超标——S2 系 / C-Human_Banner 等不含检查面板的页面，main 原始代码同机实测同样 12 个超标，属既有环境噪声非本次引入）；浏览器走查 9/9（playwright 脚本 `visual/calibration/routes-tab-removal/walkthrough.mjs` + 截图人工核对：三页签恰为 Basic / I/O / Advanced、无 Routes、连线点击右栏切转移面板、移动端无 Routes 入口）；
- **空白草稿回填一次性开关（2026-11-11，GitLab Issue #114）**：上次选择记忆只剩 template 非空（provider 可随编排模板缺省，api.md §4.5）时，新会话把 TEMPLATE 选回 none 会让草稿回到五框全空、回填门槛重新满足、effect 重跑把记忆写回——none 永远选不上（live 实例 playwright 只读复现实锤：点 none 后 0.5s / 2s 值均为 Archetector）。修复：回填读后即置位（含全空记忆），同一挂载期内每个 server/draftKey 不再自动回填，用户清空 / 改选不被记忆覆盖；会话创建成功跳转后再次进入空白页是新的挂载，仍按最新记忆回填——2026-11-07「记住上次选择」功能与 Issue #72 配套行为不变。桌面 Composer 与移动端 MobileComposer 同批同规则；记忆只对应「新建会话」的语义（api.md §4.7 记录时机）本次不动（用户拍板：只改弹回循环）。复测：新增 Composer.test.tsx 三用例（回填生效 / 选 none 保持——该用例在未修复代码上实测为红、无记忆不回填），vitest / lint / tsc / build 全过；纯逻辑改动无视觉形态变化，不涉及像素基线。文档同步：api.md §4.7（读取方校验条补一次性回填）、navigation.md 五选择框行与修订记录；
- **走查批 E 修复落地 + 复测定标（2026-10-29，Issues #31/#32/#33/#34/#35，纯实现零设计回流）**：#31 xterm fontFamily 从 getComputedStyle 解真实字体栈（canvas 不解析 CSS 变量）+ document.fonts.ready 重测重 fit；#32 行高 1.4→1.2（JetBrains Mono 13px boundingBox 17 × 1.2 → cell 20 = 设计稿行距 40 物理 px ÷ 2），并修 fit 取数口径残留（内边距从 .termHost 改挂 .xterm 元素，消除 padding 重复计入导致的末行截断与右侧裁切）；#33 删 .groups 旧 border-top + margin-top（NEW SESSION 下方双线合一）；#34 侧栏 server 分组头 hover 高亮改右栏 turn 选中态同款（accent-soft 底 + inset 2px 0 0 accent 左边线、无圆角）；#35 输入盒自动长高上限 5 行（超出滚动，inputMaxHeight 纯函数入 sendLogic + 单测）+ SEND/附件/语音排 bottom-right 对齐（单行视觉居中不变，S2 系定稿图多行对齐未画、按用户决策落地）。复测全量 38 目标通过且全部线内下降或持平（S2.4 2.434%→2.298% 等），偏差线一律不动，S2 系九图在 manifest 逐图补批 E 复测注释；`visual:self` 三皮肤基线刷新（8 S2 页 × 3 皮肤）后零漂移（114/114）；浏览器走查 16/16（真实终端字体/字宽 7.8px/行距 20px/11 行不截/纵横不溢出 + 单线 + hover 三令牌 + 5 行封定滚动 + SEND 排 bottom-right），证据 `visual/calibration/batch-e/`（README + summary + 叠层 + walkthrough.cjs + results）；
- **走查批 G P2 纯实现落地 + 复测定标（2026-10-31，G4/G5/G6/G10/G11/G15 接线/G21，零设计回流）**：G4 输入框超 5 行滚动接浮动覆盖式拇指规范（原生滚动条隐藏，同 ScrollViewport 规格：只有拇指没有轨道、滚动或悬停淡入、可拖拽；文本域自身是滚动容器，单独实现同规格拇指）；G5 AGENT 下拉去重（服务商 primary agents 自带 id 或名称 = auto（忽略大小写）时不再合成额外 auto 选项，保留服务商自带条目；buildAgentOptions 纯函数入 sendLogic + 单测）；G6 五下拉回显（发送成功只清文本与附件、五选择框保持选中；打开已有会话且本地草稿五选择框全空时按最近一条 turn 的参数回填）；G10/G11 删 S1 两页签页脚接口说明文；G15 画布节点 selected 接线（StepNodeWrap 透传 xyflow selected，既有 .selected 样式生效）；G21 时间线全部 turn 默认展开（移除 upsertTurn 自动折叠逻辑，手动折叠保留；S2 系 fixture 去默认折叠种子，S2.5 显式手动折叠种子不变；model.test 补新 turn 不移折断言）。复测全量 38 目标通过、偏差线一律不动（rebase 叠加 G1 输入区等分改版后实测：S2 6.260%、S2.1 7.780%、S2.3 6.457%、S2.7 5.329% 线内下降；S1 系 1.186%/1.055%/1.213% 线内）；**G21 六图基线重定配套**：S1/S1.1/S1.2（G10/G11）+ S2/S2.1/S2.3/S2.6/S2.7/S2.8（G21）共 9 页 × 3 皮肤 `visual:self --update` 刷新后零漂移（114/114）；**S1 系包围盒底边容差临时放宽登记**：三张基准 PNG 底部带有被删说明文（文字检索 designs/ 无此文案，以 PNG 为准），manifest 对 S1/S1.1/S1.2 覆盖 `bboxTolerance: 60`，模态内部几何由检查带锁定，恢复条件 = P1 S1 系基准重导出后恢复 3px 并重测。证据 `visual/calibration/batch-g/`（README + 38 目标叠层与判定 json）；
- **S1 入口批改（2026-11-03，用户反馈两个严重入口问题，纯实现 + podium 配套）**：① NEW BLANK——CREATE 主操作从弹窗底部页脚移入 workdir 输入行内（S1.2 补全浮层绝对定位在输入下方，底部按钮被浮层盖住且点不到；移入行内后浮层永远盖不住它），空白页签不再渲染底部主按钮（⏎ 语义不变）；补全候选点选 = 填入 + 浮层收起并保持收起（根因：点选后 serverDirs 按新输入重算、选中目录仍在候选里，浮层立刻复弹——补 completionDismissed 标记，输入再变化或重新 BROWSE 才恢复）。② OPEN HISTORY——删 workdir 输入行（打开历史会话用会话自身缺省值）；列表封顶 5 条（`?limit=5`，脚注注明总数，更多旧会话靠搜索触达）；搜索改**服务端全局搜索**（podium `GET /api/sessions` 新增 `?q=`，title / session_id 子串、ASCII 大小写不敏感、对全表过滤，防抖 250ms，不做本地过滤）；行尾 ✕ = 服务端物理删除（`DELETE /api/sessions/{sid}` 级联硬删，接口 podium 已有；删除后 `[serverId, "sessions"]` 前缀失效刷新侧栏与列表，若删的是已打开实例走 closeInstance 清理并导航离开）；**podium 配套（schema v9→v10）**：删除会话不回收统计——级联删除前把 turns / jobs 的统计列归档进 `stats_turns_archive` / `stats_jobs_archive` 纯归档表，`GET /api/stats` 读活表 ∪ 归档（turns / jobs / tokens / provider_share / outcomes / daily_turns 删除前后不变，sessions 快照除外）。复测：`npm run visual` S1 2.493% / S1.1 4.115% 按新实测重冻结偏差线 2.7% / 4.4%（有意布局变更，Penpot 改稿回流重导出基准后重定），S1.2 2.634% 线内；`visual:self` S1 系三皮肤基线刷新后零漂移（其余 S2.x / C-ToolCall_Row 既有偏差与本次无关、干净 main 同样存在）。浏览器走查（真实 podium × 4100 临时实例）：CREATE 行内禁用/启用、点选候选填入 + 浮层收起不复弹、无 workdir 行、5 条封顶 + 总数脚注、`q=jpeg` 命中默认列表外会话、session_id 大小写不敏感命中、✕ 删除后行消失 + 列表刷新 + 服务端物理删除 + 统计读数不变（归档表 1 turn + 2 job 行）；
- **会话条目 workdir 短名（2026-11-05，用户反馈：全路径太长）**：SessionItem 元信息行的 workdir 只显示最后一段目录名（`workdirName`，"/Users/x/proj/conductor" → "conductor"，"~/Projects/conductor" → "conductor"，根路径 "/" 原样），全路径留在 title 悬停提示。复测：`npm run visual` 全目标通过；C-Session_Item 实测 13.040%（上一批 13.479%，线不动：通过线 12.3% / 偏差线 14.0%，偏差下降因文字变短）；`visual:self` 含侧栏会话条目的页面基线随本批刷新后零漂移，更新随源码同提交；
- **THINKING 行提示文字删除（2026-11-05，用户决定：一排提示文字过于多余）**：`collapsed · click to expand / click to collapse` 提示文字删除（thinking 行连排时每行一句噪音太大，且工具行无同款提示），展开去向改由箭头（▸/▾）+ 整行可点 + 悬停 tooltip（Click to expand / collapse）表达；文字span 改 `.thinkingSpacer` 占位推箭头到行右缘。复测定标（证据 visual/calibration/thinking-hint-removal/）：npm run visual 40/40 通过，C-Thinking_Row 实测 5.458%（上一批 7.865%，线不动），S2 系含 THINKING 行页面全部在既有冻结线内；C-Thinking_Row 检查带按检查带纪律豁免 bands（右端 chevron 墨量低于 INK_THRESHOLD 检不出 cluster；左端文字锚会把上一批 11→28 的有意偏离冻进断言），几何由包围盒（bboxTolerance 18 沿用）+ diff 叠层人工核对锁定；`visual:self` 三皮肤基线刷新后零漂移，更新随本提交。
- **收起窄栏 / 窄轨悬停展宽提速（2026-11-05，用户反馈：1.5s 太慢）**：`useHoverReveal` 默认延迟 1500ms → 500ms（左栏侧栏窄栏与右栏 turn Inspector 窄轨共用同一 hook，一处改默认值两侧同步生效；suppress / mousemove 等行为不变）。**配套补缺**：右栏 Inspector 的 Collapse panel 此前没接 suppress——收起后窄轨挂在静止指针下，Chromium 补发 mouseenter 立即开始计时，提速后 0.5s 就「刚收起又在原地浮回来」（走查实测复现）；镜像左栏 `onAfterToggleCollapse` 模式给 Inspector 加 `onAfterCollapse` 回调接上 `hover.suppress`。纯交互时序调整、无布局变化，不涉及像素对比基线。vitest 全过（ConsoleShell 悬停计时断言同步 500ms + 右栏 suppress 回归用例），lint / tsc / build 通过；浏览器走查（s2 测试数据，真实鼠标）：左右两栏 hover 350ms 不展宽、约 517ms 展宽、移开立即收回，点击收起后静止指针下不再自动浮回（复现脚本 `$HOME/.agents/tmp/reopen-gap-check.cjs`）。
- **移动端执行台可用性修复批（2026-11-20，GitLab Issue #277，移动端 UI 基本不可用 + 切换清空 + 键盘收起空白 + 滚动失效 + 横向溢出共 8 项）**：① 运行中输入文字按钮固定 STOP 无提交入口——MobileComposer 改与桌面同一套 `sendButtonState` 五态推导（运行中有文字 QUEUE 入队、空文本 STOP、空闲 SEND / 禁用），textarea 补 ⏎ 提交、⇧⏎ 换行；② 模板人工文本步骤无 SUBMIT——接入共享 `declaredWaitView` 判定与 human-input 提交（与桌面 Issue #204 同一口径）：接管期间应答文本为独立本地状态（普通草稿冻结）、五选择器禁用、附件行与 📎 隐藏、按钮槽 INTERRUPT + SUBMIT（空文本禁用）；③ 五选择器菜单被 chipRow 滚动容器裁切且向视口下方溢出——浮层移到不滚动的定位外层、向上展开盖住消息区（M2.5 定稿形态）、加 fixed 透明遮罩点按外部关闭，不再被裁切；④ 共享 HumanBanner 输入按钮行窄屏溢出横幅——textRow 允许换行、textInput `min-width: 0` 允许收缩，INTERRUPT 等按钮留在横幅内；⑤ 切换会话清空时间线——卸载不再无条件 `resetSession`（切回立即显示已加载内容、历史读取失败不空白），改为缓存上限 5 个会话、超上限淘汰最旧、删除会话时主动清；阅读位置卸载直写 instanceUi（绕开 200ms 节流丢失），重挂时挂起点恢复（`pendingRestore` 等内容高度就位再落点），有保存位置时消费贴底请求但不跳底部；⑥ 收起软键盘后底部大块空白——index.html 补 `viewport-fit=cover`（env(safe-area-inset-*) 生效前提），MobileShell 高度从 100dvh 改为跟随 VisualViewport 可见高度（键盘收起 resize 即恢复），底部安全区内边距统一由 Shell 提供（输入区不再叠加第二份）；⑦ 键盘收起后消息区不能滚动——与 ⑥ 同源处理（可见视口同步恢复后布局重新参与滚动），真机键盘恢复行为待真机复核；⑧ 多类消息横向溢出拖动整列——主消息视口（web Timeline + mobile 页面包裹层）横向策略明确为裁切 `overflow-x: hidden`；人工请求记录头允许换行、请求编号断行，标题 / 描述 / 选项 / 答案行 `overflow-wrap: anywhere`（512 字符无空格回复不再撑宽）；GFM 表格与代码块同规格套 `HorizontalScroll` 局部滚动；JOB 分段头长步骤编号断行；用户附件名 chip 限宽省略号。复测：新增 MobileComposer.test.tsx 5 用例（STOP↔QUEUE、⏎/⇧⏎、接管按钮态、human-input 提交不污染草稿）、Timeline.test.tsx 卸载重挂恢复用例（先红后绿）、Markdown 表格滚动容器用例；vitest 1310 全过、lint / tsc / build 全过；桌面与 mobile 共用组件（Timeline / Markdown / HumanBanner / HumanRequestRow / JobSectionHeader / MsgUser）改动同步生效，S2 系像素目标基线为存量形态（表格未进基线消息），行为变更（横向裁切）不改变既有目标几何；真机复核项（iOS 键盘开合、焦点缩放、触摸恢复）留待设备验证；
- **THINKING 行对齐整改（2026-11-04，用户反馈行头左右都不对齐）**：根因两项——① 事件流重构（Issue #51 阶段 D）把行头自带卡壳与 ThinkingBlock 的正文卡壳叠成双层（各垫左右 10），行头墨缘 20 / 箭头距右缘 20，U6 定标形态（11 / 约 10）被破坏且重构后未复测；② 定稿图本身无图标位，用户要求预留完整 icon 宽度让 THINKING 与工具名同列。整改：行头不再自带卡壳（卡壳归 ThinkingBlock，行 + 正文共用一张卡）；行头首位加 `.thinkingGlyph` 空 13px 槽（卡左内边距 10→8、行间距 6→7，与 `.toolRow` 同一套几何，实测 THINKING 墨缘 = 工具名墨缘 = 348、箭头右缘同为 1078，fixture s2 页面 playwright 实测）；live 圆点移到箭头之前（箭头列不随流式态移动，与 SUBAGENT 行「● ›」右侧形态一致）。复测：`npm run visual` 40/40 在阈值内；C-Thinking_Row 实测 7.865%，偏差线重冻 8.4%（有意布局变更：左墨缘 11→28，原 THINK 起点锚检查带下线，新增右端锚带 + bboxTolerance 18，定稿图待改稿回流重导出）；含 THINKING 行的 S2 8.827% / S2.1 8.553% / S2.3 8.533% / S2.5 4.162% 全部在既有冻结线内，偏差线不动；`visual:self` 三皮肤基线刷新后零漂移。证据 `visual/calibration/thinking-row-align/README.md`；
- **已打开会话清单跟服务端走（2026-11-04，用户反馈：多台电脑切换要重新找会话）**：侧栏「已打开」清单从浏览器 localStorage（`conductor.openSessions` 键位废弃、读写模块删除）迁到每台 podium 的 `opened_sessions` 表——任何浏览器 / 电脑连到同一台服务器看到同一份清单。前端：register / remove 先改本地（即时反馈）再异步调对应服务器的 `GET/POST/DELETE /api/opened-sessions`（api.md §4.6），启动时 `refreshOpenedSessions` 对每台服务器全量拉取重建（拉取失败的服务器不出条目）；顺序口径不变（首次打开时间倒序、重复登记不改动、× 移除后重开插表头）；启动竞态（全量刷新先于登记返回）由登记回调补核对收敛。空清单态说明文同步改为「服务端保留 · 刷新 / 换电脑不丢」。**podium 配套（schema v10→v11）**：`opened_sessions` 纯新表 + 三端点（POST 校验会话存在 404、DELETE 未登记 404）+ 删除会话级联清登记。localStorage 键位表无 `conductor.openSessions` 行（该键位从未入表），无需改表。验证：podium 单测（登记 / 倒序 / 重复登记位置不变 / 移除 / 校验矩阵 / 级联清理）；前端 vitest 463 全过（store 8 例：顺序 / 幂等 / 移除 / removeServer / 未知服务器 / 全量重建 / 失败服务器 / 竞态收敛）；浏览器走查（真实 podium × 4199 临时实例）：空态 → 打开 A 登记 → 打开 B 倒序在上 → 刷新保留 → **清空全部 localStorage 模拟换电脑后清单照常** → × 移除（服务端清单同步删除、会话本身保留）；
- **OPEN HISTORY 不再列出已打开的会话（2026-11-05，用户反馈：列表里重复出现侧栏已有的会话）**：S1 弹窗历史页签按该服务器已打开清单过滤（搜索仍在服务端，`GET /api/sessions` 拉取条数 = 5 + 已打开数，过滤后仍尽量满 5 条；openedCount 进 queryKey，打开 / 移除会话自动重查）；其他服务器的已打开条目不影响本服务器列表；全部会话都已打开时行区空态说明 "all sessions are open"；fixture 态（s1-1）不读已打开清单，像素对比行为不变。测试：OpenSessionModal 4 例新增（本服务器过滤 + 拉取补足 / 搜索叠加 / 其他服务器不误伤 / 全部已打开空态），vitest 467 全过；浏览器走查（真实 podium × 4199 临时实例）：打开 A 后历史只列 B、C → 再打开 B 后只列 C → 再打开 C 后显示 "all sessions are open"；
- **File Viewer PREVIEW 接入 GFM / mermaid + 图片文件预览（2026-11-06，用户反馈：表格塌成竖线原文、mermaid 不渲染、图片文件无法查看）**：① PREVIEW——抽屉裸 `react-markdown` 换 `remarkGfm` + 消息区同一套代码围栏分流（`renderCodeElement` 抽出共享：```mermaid``` → MermaidDiagram、语言围栏 → highlight.js；行内 / 无语言围栏结构不变），排版仍是抽屉自己的 `.markdown` 规则（S2.8 基线口径不动），补 GFM 元素样式（表格横向滚动 / blockquote / hr / del / 任务列表勾选框 / md 内图片不破宽度，取值与消息区 Markdown.module.css 同一套皮肤变量）；GFM autolink 使正文里的裸 URL 变链接（GitHub 同款语义，S2.8 实测 +0.012% 唯一来源）。② 图片预览——podium 新增 raw 端点（`GET /api/sessions/{sid}/fs/raw?path=` 与 `GET /api/fs/raw?workdir=&path=`，api.md §13.7）：图片扩展名白名单 → 原始字节（响应带 CSP `default-src 'none'`：SVG 被直接当文档打开时禁止脚本；存在性检查先于扩展名检查；非图片 400 bad_request），前端 `isImageName` 同一份白名单，图片文件渲染 `<img>`（复用附件预览容器样式）、meta 行 IMAGE 口径、页签组不渲染（无 SOURCE/DIFF 形态）、复制钮禁用、下载用已取得的字节保存文件（fixture 态从 dataURL 解码，不走 fetch）、binary 警告只对非图片二进制保留；空白草稿态走 workdir 级 raw 端点。③ fixture——新增 s2-10 走查态（GFM 表格 / mermaid / python 围栏 / 任务列表 / 图片一次看全；`FileViewerFixtureData.blobs` 以 dataURL 供图，fixture 态不发请求），不进 visual manifest（无像素基线）。验证：podium 单测 39 例 fs 全过（raw 白名单矩阵 / 包含 / 404/403/400 映射 / workdir 同伴端点 / CSP 头），全量 720 过（`test_web_static` 3 例失败系本机已装 Conductor.app 的 webroot 探测命中，干净 main 同样失败、与本批无关）；vitest 502 全过（PreviewView 5 例：GFM 表格 / 围栏分流 / mermaid 回退 / 无语言围栏 S2.8 形态；ImageFileView 6 例：白名单口径 / fixture dataURL / raw 取数 / 失败文案 / 下载）；`npm run visual` 41/41 通过，S2.6 实测 4.496% 与干净 main 逐位一致、S2.8 4.795% vs main 4.783%（差 0.012% = autolink，均在冻结偏差线内；~4.8% 的总量为环境性漂移，干净 main 同值）；浏览器走查（playwright × fixture s2-10）：表格 / mermaid / 高亮 / 任务列表 / 引用块 / 图片预览 / SOURCE 模式全部正常；
- **STATISTICS tokens 卡五分类（2026-11-06，usage 五分类改造配套）**：tokens 卡子行从三段（in · out · cache r）扩为五段（in · out · cache r · cache w · reasoning，baton 新增 cache_write_tokens / reasoning_output_tokens 键，口径参照 kimi-builders/usage 五分类互斥模型：总量 = input + cache write + cache read + output + reasoning output，input 不含缓存读、output 不含推理），子行折成两行、卡行高 +25px，下方三个面板整排下移；测试数据数值随五分类口径重算（7d total 1410000 / 30d total 5340000，provider_share 同步）。复测定标：S3.7 实测 6.704%，偏差线按新实测重冻 7.2%、bboxTolerance 14→32（包围盒底边漂移 25px = 三面板整排下移，几何另由 diff 叠层人工核对：子行两行折行整齐、无溢出裁切）；属有意布局变更，定稿图待设计回流重导出后与既有 s37-mixed-window 清单一并重定标；`visual:self` 三皮肤基线随本批刷新，更新随源码同提交；
- **mermaid 流式渲染整页抖动修复与时间线渲染隔离（2026-11-09，用户录屏反馈，Issue #86）**：① 抖动根治——mermaid.render 不传容器时把临时渲染 div 挂在 document.body 参与文档流，渲染期间把 body 顶出页面级原生滚动条，流式增量逐次触发渲染 → 滚动条反复出现/消失 → 整页横抖；切走会话仍抖（隐藏实例保持订阅继续渲染，body 上的临时 div 不受 display:none 影响）。修复：渲染容器改为挂在 body 的模块级单例宿主（fixed / 0×0 / overflow hidden / pointer-events none / aria-hidden，不参与文档溢出；不放组件树因隐藏实例子树无布局、getBBox 量出 0 会产出坏 viewBox），传 mermaid.render 第三参数（公开 API）；渲染收尾去抖 200ms（未闭合围栏每个增量合并为一次渲染，消除 mermaid 全局串行渲染队列积压——录屏里 pending 的「mermaid …」长期不落定即此因）。② 页面级滚动条保护规则——base.css 隐藏 html 原生滚动条（scrollbar-width none + ::-webkit-scrollbar 置零），对齐 design-spec §三「出现和消失时内容宽度不变」；任何缺陷导致的 body 溢出不再推动布局（备选 scrollbar-gutter: stable 否决：常驻空白槽改变全页像素基线）。③ 时间线渲染隔离——任何增量原本触发整个会话全量重算（装配 / 行组件 / markdown 解析 / 高亮全部重跑，排查记录见 Issue #86 补充评论），现 TurnItems / TurnHeader 加 memo（未变化 turn 的 entry 引用不变，整棵子树跳过）、ThinkingBlock / AssistantProse / Markdown 加 memo（props 原始值）、TurnItems 的 viewer 内联对象改 useMemo 固定引用，highlightCode 增加有界缓存（语言+代码为键，200 条插入序淘汰）；流式成本从 O(全会话) 收敛到 O(变化 turn)；SubagentGroup / JobSection 接收每次重建的 renderNode 不做 memo（包装层成本可控，子行已被隔离）。范围外留档：流式消息自身的 markdown 增量解析（react-markdown 无增量接口，架构级改动）、消息闭合键切换（live<消息id> → m<数据库id>）引起的整条消息重挂载（宿主落地后无 DOM 副作用）。验证：vitest 664 全过（新增 MermaidDiagram 宿主 3 例：容器参数 / 单例复用 / 卸载保留 + 去抖 1 例：连续增量合并到最后值 + highlight 缓存 2 例 + 渲染隔离 3 例：react-markdown 计数桩断言未变化 turn / 未变化行零重解析与 memo 类型）；tsc、eslint、build 全过；`npm run visual` 全目标在阈值内（41 组基线零漂移）；浏览器 DOM 断言走查（playwright × fixture s2-10）：两轮刷新全程 body 无 mermaid 临时节点（修复前渲染期实测挂入 156px 高临时 div、scrollHeight 720→876 脉冲）、scrollHeight 恒定 720、宿主规格 fixed / 0×0 / overflow hidden 就位、html scrollbar-width none 生效、mermaid / 表格 / 高亮渲染与修复前一致；
- **走查批 D 设计改版落地 + 复测定标（2026-10-29，Issues #17/#19/#22/#26/#27/#29）**：**设计改版性质**——`conductor-web.pen` 源改 6 项（右栏 TURN/FILES 页签上内边距 12→17 文字垂直居中；右栏手风琴倒序最新在上 + 收起行 bg-elevated 浮起底 / 加粗序号；新增全局复制轻提示 "✓ copied" 规格注记 + S2.2 示意；右栏收起态重建为 48 窄轨（« 行头 + 图标计数，替代 12px 边条悬浮 «|）；SERVERS 标题行右侧说明文删除；ALL ACTIVE TURNS filter 改 chip 按钮 + 展开浮层）并重导出 12 张基准图（S2 系 9 张 + S3.1 系 3 张）。前端落地：Toast 组件（toastStore 节奏单测）+ 三处复制点接入（workdir chip 的 copied 描边反馈移除）；Inspector 手风琴倒序 + 收起行新样式；ConsoleShell 右栏窄轨（48 / « 行头 / activity+file-text 计数）；ServersPage 删说明文 + filter chip 下拉（offline 置灰）；fixture 补齐（s2-2 pinned toast、s3-1 静态展开、s2/s2-1/s2-3 增加更早 turn、s2-5 turn1 补文件改动）。复测全量 38 目标通过：S2/S2.1/S2.3/S2.7 因时间线新增 TURN #1 折叠行 + #2 组头（下方内容整体下移 ~35px，首帧从顶渲染是既定行为）按新实测重冻结偏差线（6.7% / 8.4% / 6.9% / 5.9%，证据 `visual/calibration/batch-d/README.md`），其余 8 张改版图沿用原线通过；`visual:self` 三皮肤基线刷新后零漂移。浏览器走查 23 项全过（visual/calibration/batch-d/walkthrough.cjs）；
- **U12 右栏手风琴落地 + 复测定标（2026-10-29，Issue #11 闭环 / Issue #10 / resetSession 缓存修复）**：**设计定稿落地**——右栏 TURN 页签改手风琴（无计数标题、#n + input 前 n 字符单行截断、点击展开该 turn 的详情且同时只展开一个、展开块 accent-soft + accent 左边线、块内 10px 统一节奏）；状态芯片按状态着色（透明底 + 状态色描边/文字）；JOBS / ARTIFACTS 行卡化（bg-inset 卡、✓/✗/● 状态色 + 耗时恒 dim、长名换行撑高）；FILES 页签 = 会话级汇总（`sessionFileRows` 跨 turn 按路径合并、job 序号会话级连续编号）；点击手风琴行联动左侧时间线定位高亮。fixture 口径补齐（s2-1/s2-3 prompt_summary、s2-3 usage/duration）；设计稿同步微调（单 turn 叙事对齐，4 张基准重导出，.pen 随用户保存入库）。复测全量 38 目标通过，S2 系偏差线按新实测重冻结（S2 4.8%、S2.1 6.9%、S2.3 5.4%、S2.7 4.4% + bboxTolerance 6 仅右边；S2.2 沿用 5.1%），证据 `visual/calibration/u12/README.md`；`visual:self` 三皮肤基线刷新后零漂移。同批：Select 下拉视口边界检测（下方空间不足向上展开，Issue #10）；`resetSession` 清同会话 hydrated/enriched/inflight 补拉缓存（重开会话 JOBS 不再为空，hugo 走查复现）。浏览器走查 14 项全过（手风琴互斥/左侧联动/FILES 汇总/drop-up/resetSession）；
- **U11 设计改版复测（2026-10-29，Issue #11：会话头 turn_id → session_id + 右栏 turn 选中态重构）**：**设计改版性质**——直接改 `conductor-web.pen` 源（8 处会话头状态文 `tn_…` → `cs_…` 短格式；S2.5 TURN #2 组头加选中态高亮）并重导出 6 张定稿图（S2、S2.1、S2.2、S2.3、S2.5、S2.7；S2.6/S2.8 会话头状态文被 File Drawer 遮挡，重导出字节不变）。右栏放弃滚动联动（滚不到触发位置的 turn 永远切不到），改为点击 turn 组头选中（+ 折叠/展开）、默认最新 turn、选中态 accent-soft 底 + accent 左边线（S2.5 演示）；新 turn 到达时未选或选中原最新则跟随，用户回看历史 turn 不打断。复测全量 38 目标通过：S2 4.300%、S2.1 4.777%、S2.2 4.775%、S2.3 4.644%、S2.5 3.778%（选中态 +0.116pp，线内）、S2.7 3.818%，均沿用 U10 冻结线（证据 `visual/calibration/u11/README.md`）；`visual:self` 三皮肤基线随改版刷新后零漂移。前端落地：`SessionHeader` 状态文前缀 session_id 短格式（`shortId` 前缀 + 8 位）、timeline store 新增 `selection`/`selectTurn`、`Inspector` TURN / FILES 改绑选中 turn。`.pen` 磁盘文件仍旧（应用内存含 U9 + U10 + U11 改版），`.pen` 入库需应用内保存后同分支提交；
- **U9 全量像素回归（2026-10-28）**：24 张页面图 + 14 张组件图全部通过（页面图按各里程碑已确认偏差线，组件图按各定标线；逐图实测占比与 diff 叠层归档 `visual/calibration/u9/`）；`visual:self` 三皮肤基线零漂移（S3.1.2 因基准重导出 + fixture 两行化，三皮肤基线按纪律同步刷新后归零）。

## U9 走查留档（2026-10-28，端到端验收）

本节记录当时的验证结果，不表示当前构建或界面规范。构建产物不提交；当前皮肤与密度规则见 [设计规范](../designs/web/design-spec.md)。

一次性 playwright 脚本（`$HOME/.agents/tmp/u9-e2e/walkthrough.mjs`，不进 npm 测试工程）对真实 podium + dev 构建跑全量走查，**80/80 通过**（结果 JSON 与截图在 `$HOME/.agents/tmp/u9-e2e/`）：

- **全页面 × 三皮肤 × 两密度矩阵**（9 路由 × 6 组合 = 54 项）：`<html data-skin/data-density>` 全部即时生效，三皮肤 accent 变量实测不同值（#4aff8a / #5ae0ff / #0e7a3d），刷新后经 localStorage 还原；外观页 UI 点选皮肤 / 密度无刷新即时生效。
- **键盘走查**：S1 空白页签 ⏎ 建立草稿并关弹窗；S1 历史页签 ⏎ 打开第一条会话；Composer ⏎ 触发发送请求；declared Human Banner 输入框 ⏎ 提交。
- **declared Human Banner 端到端**（服务端缺陷归位的真实验证）：横幅渲染 waiting_request（标题 = 步骤 config 摘要「请确认方案」、选项 = marker 枚举「通过 / 驳回」）→ 点选结论 + 意见 + ⏎ → human-input 提交 → job completed、turn 推进到 completed。
- **离线态**：当前服务器离线时 S3.2 / S3.4 / S3.5 / S3.6 数据区一律离线提示（`deadbox offline · data unavailable` + RETRY），不展示过期数据；侧栏离线分组置灰（offlineGroup 样式 + `offline` 标注），展开后展示缓存会话条目（定稿图形态：离线分组默认收起，见 `Sidebar.tsx` isExpanded 注释）。
- **长会话性能复核**：80 turns ×（3 jobs + 3 messages + 3 tool_calls）注入首屏渲染 145ms；3000 条 message_chunk 流式帧 burst 处理 + 渲染 134ms；滚动帧间隔与同等行数朴素文本基线同档（timeline avg 121.7ms vs plain 148.9ms，max 同为 216.7ms——headless 软件渲染的平台基线，非组件瓶颈）。**结论：时间线无卡顿，不引入虚拟滚动**；EventDeduper seen 集合已按 U2 审阅建议 FIFO 封顶 10000（被挤出的远古 id 重发只多收一次，消费方按键更新幂等无害）。
- **发布链路端到端**：`npm run build` 产物提交 → pyinstaller（podium / baton）→ `make-release.sh` 组装 → `install.sh` 真实安装（LaunchAgent 服务注册，health 探活通过）→ 浏览器直开 `/` 跳 `/web/`，安装态冒烟 **20/20**（8 页面渲染无错误、三皮肤 × 两密度生效、生产产物无 DEV 句柄与 `#/_dev/*` 路由、侧栏真实数据点开历史会话；截图 `$HOME/.agents/tmp/u9-e2e/installed/`）→ `uninstall.sh` 卸载，服务注销、端口释放、本机恢复原状。
- **U9 修复的真实缺陷**：探活双形态缓存撞键——S3 外壳批量探活（`{info, latencyMs}` 包装形态）与 About 页（原始 HealthInfo 形态）共用 `queryKeys.health` 同键不同形态，SPA 导航 about → 外观时缓存互相污染导致崩溃；修复为探活挂 `healthProbe` 子键（`[serverId, "health", "probe"]`），按 health 前缀的失效同时覆盖两形态。

**走查确认清单（待用户确认项）**：

1. 会话圆点灰态语义：列表接口无「最近 turn 终态」信号，现按「无在途即绿」落地（见「设计债」）；
2. 解剖图统一密度决策（设计二选一，见「设计债」）；
3. S3.1.1（ADD 态）探测结果仍为单行定稿图：真实探测永远两行（§3.3-④），与 S3.1.2 同源；本次按授权范围只重导出 S3.1.2，S3.1.1 是否同样改版重导出待确认；
4. 语音输入图标：浏览器完全不具备语音能力（无 getUserMedia 且无语音识别 API）时隐藏；具备能力但功能未实施（差距分析只记录不实施），点击提示「voice input is not available in this browser」。

## 已知缺陷与反馈清单（待服务端 / 设计回流）

前端实施中发现的**非前端可控缺陷**，统一登记在此：影响面、建议修复、归位时点。
不擅自修改服务端实现；归位后由对应里程碑恢复完整形态并复测。

| 登记日期 | 缺陷 | 影响面 | 建议修复（服务端） | 归位时点 | 前端兜底现状 |
| --- | --- | --- | --- | --- | --- |
| 2026-10-28（U6） | **declared 等待不填 waiting_request_json**：podium `conductor/engine.py` 的模板 human 步骤等待路径只置 `wait_kind=declared`，`waiting_request_json` 仅 agent_question 路径（`internal/baton_ws.py`）写入——api.md §4.2d/§4.2f「等待中的人工请求原文（问题原文与选项）」与实现不符；且 marker 契约的 verdict 枚举不经任何 API 暴露 | Human Banner 在 declared 等待下拿不到标题 / 说明 / 选项，带 marker 契约的步骤无法从界面给出 verdict（提交必 400） | declared 路径写入 waiting_request_json（title 取步骤 config 摘要、options 取 marker 枚举）；模板快照中的 marker 枚举经 turn/jobs API 暴露 | **已归位（U9）**：engine 写入 + api.md §4.2d 补形态说明；Human Banner 恢复完整横幅（结论选项 + 意见输入，`{text, verdict}` 提交）；uv run pytest 全量回归通过；浏览器端到端实测（横幅渲染 → ⏎ 提交 → turn completed） |

## 开发流程（前端）

需要 Node ≥ 20.19（Vite 7 的硬性要求）。依赖用 `npm ci` 安装（`package-lock.json` 入库，保证可复现）。像素对比脚本需要本机 playwright 浏览器（`npx playwright install chromium`，一次性）。

```bash
cd musical/frontend
npm ci

# 开发：双终端（热更新即时生效，不需要重建产物、不需要重启 podium）
uv run podium serve            # 终端 1：podium :4099
npm run dev                    # 终端 2：Vite :5173，/api /ws 代理到 4099
# 浏览器打开 http://localhost:5173/web/

# 静态检查 / 类型检查 / 测试 / 构建
npm run lint
npm run check
npm run test
npm run build

# 像素对比（开发机本地执行，详见「视觉对比」一节）
npm run visual
npm run visual:self
```

## 构建与提交纪律

- **构建输出不入库**：`src/conductor/musical/` 是构建输出目录，只有 `__init__.py`（版本号载体）入库，index.html / assets/ / favicon 等产物一律不提交；改了前端源码只需提交源码，产物由需要它的环节各自现场 `npm run build`；
- **现场构建**：wheel 打包、`installer/make-release.sh`（Linux / Windows 安装包）、`stand/scripts/build-app.sh`（macOS DMG）都要求先执行 `npm run build`；CI 的 macOS / Linux 打包 job 已自带构建步骤，`uv sync` 与 PyInstaller 打包则完全不需要产物；
- `npm run build` 幂等：连续跑任意次输出一致；`__init__.py` 由 `scripts/postbuild.mjs` 从 `frontend/src/python-template/__init__.py` 模板恢复，模板与产物内的 `__init__.py` 必须逐字一致；
- 输出目录被 `.gitignore` 忽略（`musical/src/conductor/musical/*`，例外 `!__init__.py`）；
- `musical/tests/test_web_assets.py` 校验布局：`__init__.py` 恒在；构建产物的断言在未构建的环境（新克隆、CI check-python job）自动跳过。

## 版本同步纪律

版本号在 `pyproject.toml` 与 `frontend/package.json` 各自维护，**靠人工保持一致**（发布时两边同步改）。musical 没有命令行入口，wheel 内部版本号以 `pyproject.toml` 为准。

## 字体文件说明

界面字体（JetBrains Mono / Inter / Noto Sans SC）经 `@fontsource` 本地内置（`styles/fonts.css` 引入，构建产物内是带哈希的 woff2/woff，unicode-range 分片按需加载），**离线可用、无 CDN 依赖**；只引入设计稿用到的字重。字体不开放用户自定义（design-tokens.md「字体」一节）。

## Mobile 前端（/m 路由树）

早期移动 Web 实现参考的 36 张 M 系列图片已经过期并从
`designs/mobile/` 删除。`visual/mobile-benchmarks/` 仍保留 34 张当时生成的
历史裁剪图；视觉检查当前只读取 M2.14（HOME）和 M3.4（模板编辑器）两张，
相应允许差异分别为 15.9% 和 6.2%。这两个用例只检查已有移动 Web 页面没有
发生意外变化，不代表当前原生 iPhone 或 iPad 设计，也不得用于新的像素调整。
旧图片的生成脚本已经删除，历史裁剪图不再从 `designs/mobile/` 重新生成。

移动 Web 与桌面 Web 位于同一工程：mobile 使用 `#/m/*` 路由，入口按 UA 自动
选择，`conductor.platformPref` 保存手动选择；store 与数据访问共用，页面外层
位于 `src/mobile/`；消息列表、TURN/FILES、文件查看、终端、设置详情和
StepInspector 复用 Web 组件。原规划仍见
`.opencode/plans/mobile-frontend-plan.md`。

### Mobile 遗留项

- 🎙 语音输入：按钮占位，录音转写链路待接 web 同款实现；
- 模板级设置抽屉（六组字段）：复用 web TemplateSettingsDrawer 待接入画布页；
- 画布双指平移手势（pinch 缩放已实现）；HOME 顶栏 >_ 终端入口；
- 密度使用独立键 `conductor.density.mobile`；mobile 布局当前不依赖 `--row-height`，需要时再单独处理；
- M2.14 的已知字号和状态点差异仅保留为历史回归记录；新的视觉调整必须先取得当前设计稿。


## StepResponse Consume（Issue #183）

模板编辑器 agent / human 的 I/O → Outputs → StepResponse 下可设置 Consume；
detector 在 Basic → Limit 后设置 StepResponse consume。Issue #183 的这三类步骤
桌面和移动端共享控件；auto_reply（Issue #276）只在桌面模板编辑器的
Basic → Auto reply content 后设置同一 Consume 控件，移动端不含本步骤。
always 为默认，once 复用产物的按批消费规则。保存重开保留选择。

一次性的人工补充意见适合 once；需依次供人工确认和后续 agent 读取的审查原文
应使用 always。此设置不删除历史消息，也不清除 agent 已有上下文。
协议及示例见 podium/docs/templates.md §6.7。视觉验证覆盖三类步骤的默认、
选中、切换及保存重开；旧解剖图新增 Consume 行及后续内容下移为明确设计偏差，
其他区域沿用原像素阈值。

## 保存视口保持（Issue #202）

画布缩放是浏览器当前视图状态：只要用户没有离开页面（导航 / 刷新），保存
不得改变它。改名 / 新建保存虽会 navigate 到新名字路由，但对用户只是
「改个字段点保存」，不是重新进入——与「重新打开画布恒按 100% 起步」
（Issue #161）不冲突，后者口径维持不变。

实现要点（TemplateEditor.tsx）：① 改名 / 新建保存在 navigate 前预写新名字
的模板详情缓存（此前只预写画布缓存，详情查询无数据会先渲染「载入中」把
编辑器整个卸掉再重挂——页面跳动、视口重置的来源）；② 视口初始化把
「保存登记的来源键命中」视为保留当前视口（与 Issue #113 的同路由保护同源，
延伸到保存引起的路由切换——按记录恢复会把恒写 1 的 zoom 套回来）；③ 来源
基线重置分支识别保存过渡帧：save() 的 setPrevSourceKey 是同步渲染、navigate
的路由更新经 startTransition 晚一帧，中间帧「新基线键 × 旧来源」不是来源
切换，不做整体重置。回归测试 viewportInit.test.tsx 页面级覆盖
（真实路由 + 种子缓存驱动完整保存链路）。

## Template editor data preservation

The editor keeps received step fields separately from display defaults. Opening a
stored template does not remove malformed provider candidates, unknown fields,
explicit defaults, or conflicting singular and list provider declarations.
Validation and saving send those original values to Podium. Its errors remain
visible until the corresponding field is explicitly edited. Editing a candidate
preserves its other fields; reordering moves the original data with that row.
Switching provider syntax explicitly writes the selected form. New agent steps
must specify a provider; an omitted provider does not inherit a session default.
Human-step follow-up controls use the same field tracking: editing or clearing
an option prompt updates `input_prompts` without changing other step fields.
Switching away from the human type explicitly removes the field, including a
malformed original value.

### Human enum edits (Issue #264)

Renaming a value in the first enum output moves its follow-up prompt and default
selection to the new value. Deleting a value removes those references. Reordering
or inserting choices keeps prompts attached to their original values. Editing a
follow-up prompt clears hidden choices left in older drafts and writes the
current per-option prompt format.

### Template rename and validation errors (Issue #227)

Renaming a step updates entry, transition targets, detector watch, built-in artifact references in Inputs, the corresponding `extra_input_titles` keys, iterator items, and final response. Explicit output names, prompt titles, and instruction text remain unchanged. References survive saving and reopening.

Validation errors mark the affected nodes and transitions in red, including selected nodes. Warnings use the warning color and do not mark nodes as invalid. The footer lists every error and warning; Next cycles through each list. Locate appears only when the API supplies a usable location. Input/output errors open the I/O tab. The editor consumes location information from the validation API; it does not implement validation rules.

### Ordered additional inputs (Issue #270)

Agent, human, and sub-template steps use the same Additional inputs editor in I/O. Add input appends an artifact to the end and focuses its Prompt title field. Each row shows its sequence number, source label, complete artifact key, Prompt title, generated `# Additional Input: <title>` preview, drag handle, Move up, Move down, and Remove actions. Dragging or using the move buttons changes `extra_inputs` order; the title remains attached to its artifact. Removing a row also removes its title.

An empty Prompt title does not write `extra_input_titles` for that artifact. The preview uses the artifact key and shows `Using artifact name. Add a descriptive title.` Saving and reopening, export and import, and an unchanged source round trip preserve order and titles. Switching among agent, human, and sub-template keeps both fields. Switching to for-each or loop-count detector clears both; switching back starts with an empty list. Server validation errors for a title keep the draft, open I/O, and display the server message on the matching title field.

The exact prompt and validation rules are in [the template protocol](../podium/docs/templates.md#3-步骤提示词拼接固定格式作者只写任务指令与附加输入标题). Visual checks cover the agent, human, and sub-template boards, the empty state, fallback title, validation error, reordering, long content, and 390 px layout.


### Editing a sub-template call

In the parent template, add a step and choose Type → Sub-template. Select the saved template in Basic. In I/O, use Additional inputs to select artifacts such as `find_problem.step_response`, arrange them, and give each one a Prompt title. `Original requirement` selects the task's initial request through the system key `OriginalRequirement`. A legacy template that already declares an output or template input with that name keeps the declared source and label instead of changing to the system input. Selected contents become ordered shared child materials, so the called template does not need to declare or know parent step names. The current turn input is separate and reaches only the turn's starting execution. Input mapping remains available below Additional inputs when the called template declares named inputs such as `task`; bind those names to sources such as `each.item`. Configure Consume if the returned StepResponse should be consumed once, connect the step, and save. The call exposes its StepResponse to other parent steps and Final reply. See [the template protocol](../podium/docs/templates.md) for reference and input rules.

Edit template opens the called template and asks how to handle a modified parent draft. Server rejection preserves the draft and its full error message, including parent compatibility errors. Template names and mappings remain visible when a reference disappears. No-input templates omit empty mappings when saved. Mobile supports the same Basic, I/O and Advanced controls and Template level input declarations.

Template canvas zoom uses build-time display settings `VITE_TEMPLATE_MIN_ZOOM` and
`VITE_TEMPLATE_MAX_ZOOM`. They default to `0.2` and `2`; both must be positive, and the
maximum must be greater than the minimum. Fit view remains available with either setting.

The new design targets can be checked with:

```bash
CONDUCTOR_BROWSER_PROFILE="$HOME/.codex/chrome" VISUAL_TARGETS=S3.3.5,S3.3.6,S3.3.7,S3.3.8 npm run visual -- --milestone sub-template
```

Run this from `musical/frontend` after closing other automation sessions that use the same browser profile. `VISUAL_TARGETS` selects comma-separated manifest names; omitting it checks all targets. The profile option starts an isolated Chrome context. Design exports and board IDs are in [the web design index](../designs/web/README.md).


Transition history and sub-template formatting (Issue #249): select an edge on desktop, or tap a transition on mobile, then choose Conversation → Reuse / New. Sub-template I/O supports Add output and the shared format editor; Advanced supports Format retries. Conditional transitions can read those outputs. Saving preserves the explicit conversation setting and JSON operand types. See S3.3.6, S3.3.7 and S3.3.10 in the web design index.
