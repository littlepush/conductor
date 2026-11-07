# 组件清单

这个文件列出设计稿里的 17 个可复用组件。组件定稿图在 `components/` 目录下，文件名与本清单对应。

## 消息区组件（S2 任务执行台）

### C / Session Item（会话条目）— 236 × 54

侧栏里的一个会话条目。构成：状态圆点 + 标题行（标题 + 悬浮出现关闭 ×）+ 元信息行（服务商、分隔符、工作目录、时间）。状态圆点按颜色与形状区分：绿色 = 有活动（完成）、灰色 = 无活动、红色 = 失败；等待人工 = `warn` 色空心圆环 + 呼吸动画（2026-11-07 增补：与执行中同为橙色实心点时分不出来，用户会漏掉等交互的会话；圆环外径 10、边框 2、透明底，透明度 1 与 0.35 往返、周期 1.8 秒，系统减少动态效果时动画停、圆环保留）。用在 S2 侧栏会话列表。

### C / Step Node（步骤节点）— 190 × 79

编排画布上的一个步骤节点。构成：类型图标 + 步骤名 + 入口标记（entry tag）、目标（target）、徽章行（两个徽章）。用在 S3.3 编排画布。

### C / Field Row（表单项行）— 264 × 46

设置类表单的一条字段行，堆叠布局：上方字段标签行（左标签 + 右侧短注记），下方控件（输入框、下拉或分段选择器）通栏填满。用在设置类表单（S3.3 步骤检查面板、模板设置抽屉、规则编辑浮层等），详细版式见 design-spec.md「设置类表单行」一节。

取值控件分工：字段的互斥取值（二选一、三选一）用分段选择器（Segmented），在控件行内等分；Tabs 只做页面级页签（如 S3.3 面板的 Basic / I/O / Advanced / Routes），不承担字段取值。

（2026-11-07 第二次修订：当日早些时候的「左标签 72 + 右控件」两列形态作废，统一改回「标签在上、控件在下」的堆叠形态——用户反馈堆叠更顺眼；定稿图待重出，以 GitLab Wiki《Template 页面重设计方案（2026-11-07）》为准。）

### C / Skin Preview（皮肤缩略预览）— 200 × 132

一张皮肤的缩略示意：迷你顶栏 + 迷你侧栏 + 迷你对话区 + 迷你输入框。用在 S3 设置中心外观页的皮肤卡。

### C / ToolCall Row（工具调用行）— 400 × 27

消息区一行工具调用：glyph 字符 + 名称 + 标题 + 分隔空白 + 耗时 + 折叠箭头。用在 S2 时间线。悬停行头 1.5 秒后下方弹多行 tooltip（bg-elevated 底、border-strong 描边，同全局 Tooltip 规范）：id（tool_call_id）+ started（开始时间）+ duration（耗时；在途显示 running…）——2026-11-04 用户反馈定稿，行头本身只放耗时，调用 id 与开始时间只在 tooltip 呈现。

### C / Thinking Row（推理块行）— 400 × 25

消息区一行推理块：标签 + 分隔空白 + 说明文字 + 折叠箭头。用在 S2 时间线。

### C / Artifact Row（产物行）— 400 × 26

消息区一行产物：文件图标 + 产物文字 + 分隔空白 + 下载图标。用在 S2 时间线。

### C / Queue Row（排队条目行）— 700 × 28

输入区上方排队列表的一行：抓手图标 + 序号 + 文字 + 附件标记 + 立即执行 ▶ + 编辑 ✎ + 删除 ✕。用在 S2 队列。

### C / Msg User（用户消息）— 760 × 49

用户发送的消息行。用在 S2 消息区。附件 resource_link 块：图片附件（扩展名识别）渲染为可点击缩略图（高 88、圆角 3、描边 subtle，hover 描边加深；字节走 GET …/attachments/{name}），点击打开文件查看抽屉以图片预览——2026-11-04 用户反馈定稿；非图片附件维持 📎 chip 不可点。

### C / Human Banner（人工请求横幅）— 760 × 131

等待人工输入时的横幅：头部（手掌图标 + 类型 + 请求编号）、标题、说明文字、选项按钮。选项行行尾（贴右、与 agent 给的选项留出间隔）放一个 DECLINE 拒绝按钮——选项给不出拒绝出路时的唯一拒绝通路（如 ExitPlanMode 只发一个 Approve）：`err` 色文字、描边与其余选项相同（r3、border-strong），仅 agent 提问类请求渲染（授权类请求靠选项里的 deny 项拒绝；模板人工确认不渲染）。2026-11-05 增补（会话 cs_01m6nf73 卡死在无法拒绝的计划审批后定稿）。用在 S2 消息区 waiting_human 状态。

底部输入行（2026-11-08 增补，Issue #69 自由回答）：agent 提问类（kind=question）在输入框行尾加 SUBMIT 按钮（与模板人工确认形态同款 `submit` 样式），输入框 placeholder 改为 "Type a custom answer, or pick an option…"；输入文字后点 SUBMIT 或回车即提交 `{text}`（不选选项的自由回答，送达方式——直达应答或拒绝后接续——由 baton 按请求形态分流，界面不感知 provider 差异；接续场景时间线上以既有用户消息行呈现该 turn 内的一条 user 消息）。空输入时按钮禁用；点选项按钮的现行「立即提交并附补充说明」行为不变；授权类请求（kind=permission）不加 SUBMIT、placeholder 维持 "Add a note (optional)…"（授权的应答必须是选项）；多问题形态维持逐问选项作答。

### C / Subagent Group Row（子代理分组行）— 760 × 32（收起态）

时间线里一个子代理的分组行，把该子代理的工具调用和消息收在一组，默认收起。构成（收起态头部）：折叠箭头 + 子代理名 + 概要 + 工具调用数 + 进行中状态点（仅运行中显示）+ 折叠箭头。整组收进 `bg-inset` 圆角面板（r3）与主时间线做底色分层，组内 `bg-panel` 工具行在凹槽底上自然浮起一级；左缘 2px 竖线做归属 indicator，进行中 `accent`、已完成降 `border-strong`（避免常驻 accent 与 turn 选中态打架）。定稿图从上到下四个状态：收起（进行中）、收起（已完成，无状态点，计数带总耗时）、展开（头部 + 组内工具行、推理行、助手正文，行组件与主时间线同款）、说明行（704 × 26，提供者不提供子代理内部过程时，在该轮 spawn_subagent 工具行展开区显示的说明文字）。用在 S2 时间线。（2026-11-04 改版：面板 + 左缘线，此前仅有 16px 缩进、与主时间线区分不足）

### C / Job Section Header（job 分段头）— 800 × 28

时间线里一个 job 的分段头。时间线改为事件流模型后，job 不再是包着消息的卡片，而是一个按开始时间插进时间轴的分段标记：分段头之后、下一个分段头之前的条目就属于这个 job。构成：折叠箭头 + JOB 芯片（`accent-soft` 底、`accent` 字）+ 目标（provider · agent）+ 分隔线 + 状态文字 + 折叠箭头。收起态额外显示事件计数（如「· 4 events」），进行中显示状态点。分段头可以带一条错误附属行（800 × 26，`err` 12% 透明度底色，错误编号与提示文字），紧跟在分段头下方，用来呈现这个 job 的失败信息。定稿图从上到下三个状态：展开（已完成）、收起（进行中，含事件计数）、错误附属行。用在 S2 时间线（多 job 的编排轮次；单 job 的直接对话轮次不渲染分段头）。

旧版 JobCard 形态（job 卡包着 thinking / 正文 / 错误盒 / VERDICT）已废弃：消息事件是时间轴上的平级条目，按顺序平铺，不再套卡片容器。

### C / Human Request Row（提问记录行）— 760 × 123（等待态）

时间线里一条代理提问的记录行，只做呈现，不接收输入；提交应答仍走人工请求横幅（横幅是唯一的操作入口）。数据来自已持久化的人工请求事件，turn 结束后仍可回看。构成：手掌图标 + `HUMAN REQUEST · 类型` 标签 + 请求编号 + 结局标记 + 标题 + 描述 + 选项文字（静态展示，不是按钮）。等待中显示警示色描边，并附提示文字“请在上方横幅中提交应答，此处仅做记录”。定稿图从上到下四个状态：等待应答（760 × 123）、已回答、已拒绝、已取消（各 760 × 104）。用在 S2 时间线。

## 品牌组件

### C / Logo Conductor（主 Logo）— 400 × 400

完整 Logo 主稿，展示用。

### C / Logo Mark 17（顶栏图标）— 17 × 17

顶栏用的 Logo 图标。

### C / Logo Mark 40（空态图标）— 40 × 40

空状态页用的 Logo 图标。

注意（来自 S0 设计原则）：组件实例不支持缩放渲染，必须按目标尺寸出原生组件；Logo 图标颜色取 `accent`，随皮肤变化。

### C / Favicon（标签页图标）

浏览器标签页、书签、收藏用的图标，图形取 Logo Mark（指挥家），与页面内 Logo 保持一致：

- 图形：取 Logo Mark 组件的原生盒子，整体等比缩放到目标画布（宽和高按同一比例缩，不单独拉伸某个方向；盒内图形的相对位置不变）。
- 颜色：图形取 `accent`，背景取 `bg-base`，随皮肤（terminal / phantom / paper）变化。
- 文件是静态的，只能选一套皮肤：用默认皮肤 terminal（图形 `#4AFF8A`，背景 `#0A0E0A`）。换肤只影响页面内 Logo，不影响 favicon。
- 形状：圆角方块，圆角半径取 `radius-icon`（边长的 22.5%，见 design-tokens.md 圆角一节）；标签页用版本圆角外透明，`apple-touch-icon`（180 × 180）用满幅不透明方块（系统自己裁圆角）。
- 尺寸：`favicon.ico` 内含 16 / 32 / 48 三档 PNG；16px 小档用 Logo Mark 17（小尺寸原生档）渲染，32 / 48 用 Logo Mark 40；`favicon-180.png` 给现代浏览器和苹果收藏用。
- 生成与再生成：生成脚本 `musical/frontend/scripts/generate-favicon.mjs`（已入库），在 `musical/frontend/` 下执行 `npm run favicon` 即可按上述规范重新生成。重新生成后 `npm run build` 会把 `public/` 下的新图标同步到 `src/conductor/musical/` 构建产物目录（产物不入库，打包 / 发版前现场构建即可带上新图标）。脚本用无头浏览器渲染组件出图，并自检每一档的图形包围盒与组件原生位置等比一致（任一边偏差超过 1.5px 就报错退出）；中间产物不写入版本库。

## 编辑器组件

### C / List Editor（列表编辑器）— 320 × 85

列表值编辑器：条目行 + 新增行。五种状态（静态、行悬浮、点击值进入编辑、底部新增行、拖拽排序）见 S3.3.3 定稿图。用在 S3.3 步骤检查面板的列表和枚举值编辑。

## 设置扩展配置控件（S3.8）

S3.8 扩展配置页新增的控件，定稿见 S3.8 / S3.8.1 两张定稿图（2026-11-07 Issue #65 返工后待 Penpot 回流重出；原 S3.8.2 自定义 Agent 抽屉随功能移除作废）。全部复用既有 tokens（颜色、字号、圆角、间距均取自 design-tokens.md，没有新增值）；除「启用开关」外均为既有控件的尺寸 / 形态变体，不单独出组件定稿图。

### 启用开关（ENABLED 开关）— 24 × 14

条目级暂停 / 启用开关，用于 MCP 服务器列表行与编辑抽屉。开启态：`accent` 底胶囊（r7）+ `bg-base` 圆形滑块（10 × 10，靠右）；关闭态：`bg-inset` 底 + `border-subtle` 描边 + `text-dim` 滑块（靠左）。语义 = 条目级 `enabled`：关闭后该条目退出本轮同步 manifest 且豁免差集删除（目标文件保留上次写入不动），不是删除。

### 值页签组（base + provider 覆盖页签）

MCP 编辑抽屉（S3.8.1）承载「按 provider 覆盖」机制的控件：一个 base 页签 + 每个 provider 一个覆盖页签（opencode / kimi / zcode）。页签样式复用 chip 形态（active = `accent-soft` 底 + `accent` 描边 + `accent` 字 700；inactive = `border-subtle` 描边 + `text-secondary` 字）。语义：页签即值，给出的值完整生效，不与其他页签合并；无 base 页签时仅列出的覆盖页签生效；删除某覆盖页签 = 该家退出分发范围。

### 键值对编辑器（headers / env）— 308 宽

List Editor 的两列变体：行内左列键名（`text-primary`）、右列值（`text-secondary`），行尾悬浮 ✕ 删除；新增行占位文案 `key : value ⏎ add…`。用于 MCP 抽屉的 headers（HTTP 形态）与 env（STDIO 形态）。行尺寸同 List Editor（25 高，`bg-inset` 底，r3，`border-subtle` 描边）。

### 类型徽章（TYPE 徽章）— 高 16

MCP 列表行的 stdio / http 类型标识：`bg-elevated` 底、`border-subtle` 描边、r2、`text-secondary` 9.5px。同行的分发范围标签（SCOPE chips）复用既有 chip 形态：普通覆盖键 = `border-subtle` 描边 + `text-secondary` 字；`ALL · base`（有 base 值）= `accent-soft` 底 + `accent` 描边 + `accent` 字。

## 终端面板组件（S2.7）

### C / Terminal 状态条 — 通栏 × 40

终端断连 / 退出后的状态条（2026-11-07 断线呈现重设计定稿，Issue #68；定稿图待 Penpot 回流 S2.7 断连态，暂以本条目规格为准）：贴终端区底部的通栏（left / right / bottom 均为 0），`bg-elevated` 底、上边框 1px `border-strong`、内边距 8px 12px，mono 11px `text-secondary`。内容三段：状态圆点（6px）+ 归因文案与断开时刻（HH:MM:SS）+ 右侧 `new session` 按钮（高 24、`accent-soft` 底、`border-strong` 描边、圆角 `radius-ctl`）。

四类形态共用同一容器，仅文案与语义色不同：

| 终点 | 圆点 | 文案 | 按钮 |
|---|---|---|---|
| 进程正常退出 | 无 | `session ended · code N · 时刻`（中性） | 可用 |
| 链路失效 | err | `terminal link lost · 时刻 · server online / offline` | 可用 |
| 建连失败 | err | `terminal connection failed · 时刻 · server online / offline` | 可用 |
| Basic 型不可用 | err | 完整提示（浏览器 WS 带不了 Basic 认证） | 禁用 |

链路失效与建连失败形态联动探活（GET /api/health，15 秒可见时轮询）显示服务端真实状态：`server online` 取 ok 色、`server offline` 取 err 色——终端断线不代表服务端不可达（2026-11-07 用户口径）。终端不自动重连（api.md §16.2：重连即新终端），重启只能通过 new session 显式触发。
