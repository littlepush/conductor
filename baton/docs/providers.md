# provider catalog 参考

> 状态：随阶段演进持续补全。本文记录内置 catalog 条目、兼容补丁指南与真机实测记录。

## 内置 catalog

| 条目 | mode | command | args | compat_patch | fidelity |
| --- | --- | --- | --- | --- | --- |
| opencode | acp | `opencode` | `["acp"]` | auto | full |
| traex | traex | `traex` | `["acp", "serve"]` | traex | full |
| zcode | zcode | `zcode` | `["app-server", "--stdio"]`（展示值，真实 argv 由启动链路解析） | none | partial（缺 image_prompt） |
| kimi | acp | `kimi` | `["acp"]` | auto | full |
| cursor | cursor | `cursor-agent` | `["-p", "--trust", "-f", "--output-format", "stream-json", "--stream-partial-output"]`（run 通道 print 参数；`--resume` / `--mode` / `--model` 由会话层追加，prompt 经 stdin 下发） | none | full |
| codex | codex | `codex` | `["app-server"]` | none | full |

codex 条目的扩展字段（选型与实测见下文「codex provider」一节）：
`metadata_collectors=("codex-rpc",)`（单通道即主通道：model/list + skills/list
同源采集）、`auth_probe=codex`（`$CODEX_HOME` 下 `auth.json` 存在性）。

kimi 条目的两个扩展字段（acp 条目专用，定义见 `catalog.py` 模块说明）：
`default_mode=yolo`（无 `--agent` 时每次建会话后切换的权限模式）、
`auth_probe=kimi`（安装探测通过后追加的登录态离线探测）。

cursor 条目的扩展字段（选型与实测见下文「cursor provider」一节）：
`metadata_collectors=("acp", "cursor-fs")`（run 走 print 私有方言，采集走
ACP 通道 + 磁盘技能通道）、`metadata_acp_args=("acp",)`（采集通道 spawn 专用
argv——条目 args 是 print 参数，采集必须走 `acp` 子命令）、
`auth_probe=cursor`（macOS Keychain `cursor-access-token` 条目存在性）、
`auth_method="cursor_login"`（采集通道建会话前的声明式 authenticate）。

traex 条目的扩展字段：
`metadata_collectors=("traex-acp", "traex-models")`（ACP 主通道采集当前
models / agents / thought_levels / commands / skills，`traex debug models`
补逐模型 variants）、`auth_probe=traex`（执行非交互的 `traex login status`）、
`builtin_candidates=("~/.local/bin/traex",)`。run 仍使用 ACP transport /
normalizer，但由独立 `TraexProvider` 在建会话后按 model → thought_level →
agent 顺序应用设置；模型切换应答返回的新 `configOptions` 会替换会话能力快照，
供后两个设置读取，通用 `AcpProvider` 的顺序不变。

full access 说明（实测结论）：opencode 的 ACP 模式**无专用 full access flag**；
实测（v2.0.18，全局配置无 permission 键）bash / write / edit 全部直接执行，
全程无 `session/request_permission` 往返。若用户 opencode 配置启用了权限确认，
baton 会按协议处理：收到 `session/request_permission` 后挂起并上报
`human_request` 事件，等 server 的 `human_request_resolve` 命令再应答
（协议文档 §7.1）。

zcode 的 full access 语义 = 执行模式词表中的 `yolo`（会话创建默认值）；词表为
`plan / build / edit / guarded / yolo`（`--agent` 切换，未知值由后端裁决，拒绝
即启动自检失败退出码 2）。`providers list` 对 zcode 列出的是解析出的完整启动
链路（node 解释器、CLI 入口、provider 表路径），不可用时列出整条候选链。

## 共用输入与人工决定处理

Cursor 与 exec 共用 `protocol.prompt.prompt_text` 和
`providers.process_io.drain_stderr_lines`，保留各自的进程启动参数、stdout 解析、
退出码映射和诊断内容。Codex 与 zcode 共用 `HumanRequestGate.await_decision`，
继续使用各自的请求归一化及应答 translator；decline 仍转为推荐答案文本，
terminate 与 agent 自行关闭仍按报告协议处理。公共函数的位置和职责见
[architecture.md §2.1](architecture.md#21-共用逻辑与-provider-边界)。

## 技能分词处理（`/技能名` → provider 方言）

musical 输入框支持在消息的任意分词位置使用 `/技能名`（用户的原始输入），
文本原样经 podium 存储与下发。baton 在收到 prompt 命令后、调用 agent 前，
对**首个 text 块内所有命中技能清单的 `/分词`** 逐个做两步处理（实现：
`src/baton/skill_token.py`，run 主流程在 `wait_prompt()` 之后接入；与前端
行内渲染面共用同一分词定义——空白分隔、整词精确命中）：

1. **成员校验**：复用 metadata 的磁盘扫描通道（channel 名以 `-fs` 结尾，即
   zcode-fs / kimi-fs，纯目录读取；主通道与 opencode-server 通道要 spawn
   进程，不在本层成本范围），名字在真实技能清单中才算技能分词。仅当出现
   候选分词时才扫描一次；构建 / 采集失败视为不命中，**不中断 turn**。
2. **按 provider 翻译**：

| provider | 处理 | 说明 |
| --- | --- | --- |
| zcode | `/name` → `$name` | `$` 前缀是 zcode 会话内既有技能语法（见 metadata/zcode_fs.py 模块头） |
| opencode / kimi / traex / codex / exec | 原样透传 | 暂无需要改写的会话内技能语法；traex 的 ACP 命令通知用 input hint 标识已加载 skill；codex 的 `skills/list` 有清单但会话内调用语法未确认（待补验，缺的条件是「真机确认 codex 会话内触发技能的输入形态」）；映射确认后在 `skill_token.TRANSLATIONS` 登记，前端与 podium 无需再动 |

非技能名（如 `/etc/hosts`）不命中校验，原样透传。翻译只影响发给 agent 的
调用内容，**不回写事件与存储**——时间线 `user_input` 与 podium 数据库里
始终是用户原文。

## 可执行文件的解析与部署要求

baton 启动 provider 时要能找到它的可执行文件。解析顺序固定三层（2026-10-22
定）：

| 顺序 | 层 | 怎么配 | 说明 |
| --- | --- | --- | --- |
| 1 | 本地覆盖 | `~/.config/baton/baton.toml` 的 `[providers.<名字>]` 里 `command` 写绝对路径 | 优先级最高；写了路径就以它为准，文件不在即失败（不再往下找） |
| 2 | 环境变量 | `BATON_PROVIDER_BIN_<provider 名大写>`（如 `BATON_PROVIDER_BIN_KIMI`） | 值必须是绝对路径；不是绝对路径或文件不在时跳过这一层 |
| 3 | PATH 查找 | 无需配置 | 缺省行为，在 PATH 里找 `command` |
| 4 | 内置候选 | 无需配置（Issue #174） | 条目 `builtin_candidates` 声明的官方安装位置逐个存在性检查（支持 `~` 展开，先声明先命中）——零配置兜底：官方安装不进 PATH 的（kimi / cursor）与装在应用包内的（codex 的 ChatGPT.app 内嵌版）靠这层直接可用 |

各条目的内置候选（官方缺省安装位置，随 catalog 发布；自定义安装目录属高级
配置，用环境变量或本地覆盖指定）：

| provider | 内置候选 |
| --- | --- |
| codex | `/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex`（系统级）、`~/Applications/ChatGPT.app/…`（用户级，同构路径）、`~/.codex/bin/codex` |
| kimi | `~/.kimi-code/bin/kimi`（官方安装不进 PATH，实测记录见 kimi 章节） |
| cursor | `~/.local/bin/cursor-agent`、`~/.local/bin/agent`（官方安装脚本的软链位置） |
| traex | `~/.local/bin/traex` |
| opencode | `~/.opencode/bin/opencode`（官方安装脚本）、`/opt/homebrew/bin/opencode`、`/usr/local/bin/opencode` |
| zcode | —（走自己的启动链路解析，本身已含安装包内置候选，是这套机制的范本） |

**zcode 不适用这四层**：zcode 有自己的启动链路解析（见下文「zcode provider」一节的
「启动链路」表——CLI 入口是 `ZCODE_BIN` 环境变量 → PATH 上的 zcode → 安装包内置
位置，node 解释器另有一串候选）。上表四层适用于 acp 条目（opencode / kimi）与
print / app-server 私有方言条目（cursor / codex）；zcode 的可执行文件按自己的链
解析，`BATON_PROVIDER_BIN_ZCODE` 不起作用。

四层都落空时报错（退出码 2）会写明：provider 名与试过的 command、已尝试的四
层、修复办法（确认已安装 / 设环境变量 / 写本地覆盖），并说明内置候选层未命中
多半意味着没安装或装在了自定义目录。

`baton doctor` 逐 provider 输出可执行文件的命中层与绝对路径（`本地覆盖` /
`环境变量` / `PATH 查找` / `内置候选`），找不到时把修复办法一并列出——问题在
部署检查阶段就能看见，不必等到 turn 失败。

**部署要求（Issue #174 定稿：零配置）**：DMG 安装后用户不做任何配置——baton
自动扫描官方缺省安装位置（第四层内置候选），不依赖用户配置 PATH / 环境变量 /
本地覆盖；这三者只是排障与自定义安装目录的手段。zcode 按自己的链解析（见
上面的 zcode 例外说明）。

## 兼容补丁指南

- 补丁协议：见 `baton/src/baton/providers/acp/patches/__init__.py`（五钩子 +
  interpret_background）；原则「只翻译、不发明」；
- catalog 的 `compat_patch` 三态：`auto`（按 agentInfo.name 匹配，不区分大小写）/
  补丁名 / `none`（禁用补丁，仅退化到内置通用映射，不崩溃）；
- 四层映射优先级：补丁显式映射 → 内置 toolmap → ACP kind → other 兜底；
  action 非 other 即固定，targets 随新的完整 rawInput 快照重算（绝不回退）；
- 新补丁在 `PATCHES` 注册表登记后即可被 `auto` 发现。

## traex provider（0.216.0）

TraeX 通过 `traex acp serve` 提供原生 ACP。`initialize` 的
`agentInfo.name` 为 `traecli-acp`；兼容补丁把
`sessionCapabilities.resume={}` 解释为支持 resume，并将已观测到的
`update._meta.traex` 子 agent 标签（`subagent_control` /
`subagent_child`，优先 `agent_name`、后备 `agent_id`）写入统一事件
`subagent` 字段。未观测到稳定字段的 child session 与 background 不推断。

会话设置不能沿用通用 ACP 的固定顺序：Seed-Code 等模型不提供 thought 选项，
切换到 `gpt-6.1-sol` 后，`session/set_config_option` 的模型应答才返回
`reasoning_effort` 词表。独立适配器因此先建纯 ACP 会话，再按 model →
thought_level → agent 应用；模型和 thought 失败沿用既有 recoverable error，
agent mode 非法仍是启动失败。

metadata 使用两个专属通道。`traex-acp` 保留 ACP 的模型、mode 和 thought
解析，并把 `available_commands_update` 中 input hint 为
`Optional skill instructions` 的非内置项归为 skill；`traex-models` 执行
只读的 `traex debug models`，以 `config_name` 作为 ACP 可选择 id，并从
`supported_reasoning_levels[].effort` 补齐 `models[].variants`。
`ultra` 在 0.216.0 的 debug catalog 中存在，但模型切换后的 ACP
`reasoning_effort` 词表不接受该值，因此不作为 `--thought-level` variant 输出。

登录态只调用 `traex login status`：退出码 0 为已登录，非 0 为未登录；
baton 不主动启动交互登录，也不读取凭据内容。0.216.0 真机验证：
`traex login status` 已登录输出 `Logged in using Trae`，隔离空
`TRAE_HOME` 时退出码 1。

## 实测记录规范

- **凡涉及 agent 行为的结论，必须写明被测版本号**；「不存在」要写成「在
  vX.Y.Z 上不存在」。agent 升级常常就改掉这类行为，不带版本号的否定结论会变成
  误导后人的说法——P0 关于「opencode 的提问类工具在 ACP 下不产生反向请求」的
  结论就是这样写进权威文档的，实际只对 v2.0.18 – v2.0.21 成立（v2.0.22 起
  opencode 改走 `elicitation/create` 发提问）；
- 版本之间行为不一致时**按版本分行记录**，不要合并成一行；
- 没有真机数据的结论写「待补验」，并注明补验缺什么条件；
- **待补项要写清缺的条件是什么**，不能只写「待补验」。例如「表单字段的多选
  形态还没验证过」，缺的条件是「opencode 侧要能产出 `type` 是 `array` 的提问
  字段」——目前 9 份真实载荷里字段的 `type` 都是 `string`，一次都没有出现过
  数组形态；
- 依据列里出现「真机触发」时，同一行必须有版本号——「真机触发」只说明「在这个
  版本上跑过」，不说明「在所有版本上都这样」，不写版本号的话，这一档表达的信息
  量和「源码推断」差不了多少。

## 实测记录：opencode v2.0.18

实测环境：macOS，opencode v2.0.18（`opencode acp`），2026-10-15。
工具样本：read / write / edit / bash（含 sed、后台）/ subagent。

### 能力探测（initialize 应答）

- `agentCapabilities.loadSession = true`；`sessionCapabilities` 含 `resume`、
  `list`、`fork`、`delete`、`close`；
  ⚠️ 同一二进制的 resume 广播在会话间观测不一致（早前实测仅 loadSession），
  baton 按 §2.3 择优：有 resume 走 resume、否则 load 吞 replay——两种路径均已实测；
- `promptCapabilities`：embeddedContext、image；
- `agentCapabilities._meta`：`{"opencode/child-session-updates": true}`（子代理
  更新的私有信号声明）。

### 工具调用差异与补丁翻译

| 实测现象 | opencode 原始形态 | 补丁翻译 |
| --- | --- | --- |
| ToolCall.name 恒为 null | 工具名在 `title`（read / write / edit / subagent）；bash 类 title 是命令串（`ls -la`）或 `shell` | bash 以 `rawInput.command` 嗅探为准 |
| bash 流式 rawInput | pending 帧 `{"cwd":…}`（无 command），后续帧才带全量 `{"command":…}` | pending 帧暂判 other 不瞎猜；命令到达后升级（`sed -n` → read_file、`sed -i ''` → edit_file，区分正确） |
| sed 脚本表达式泄漏 | `sed -i '' 's/a/b/' f.txt` 的空串备份参数使脚本表达式混入路径候选 | 嗅探跳过空串 token 与脚本表达式，targets 只留 `f.txt` |
| read / write / edit | rawInput 键为 `path` / `{content, path}`；read 带 locations（**相对路径**，违反 ACP 绝对路径约定） | targets 按 workdir 绝对化（含 locations 归一） |
| subagent 工具 | title `subagent`、kind `think`、rawInput `{agent, description, prompt}` | → `spawn_subagent`（kind 会误判为 think） |
| 子代理归属 | 子代理的 chunk / tool_call 携带 `_meta.opencode/child-session: {id, parentID, depth, title}`；主代理无 _meta | → `envelope.subagent = title`（id 兜底）；实测 8 条子代理 chunk 全部正确归属 |
| 复用子会话的标签 | 实测（2026-11-05 线上事故）：subagent 工具带 `sessionID` 复用既有子会话时，child-session 的 `title` 停留在**首次创建**的标题，复用轮的全部子代理事件仍带旧 title，时间线按标签分组会把复用轮的 tool_call / 消息并进历史分组 | → 补丁识别 subagent 工具时登记 `rawInput.sessionID → 本次 description`（覆盖式），`interpret_meta` / `child_session_of` 优先返回登记的本次标签（rawInput.sessionID 与 child-session id 同值，经 toolCallId 前缀实测确认）；首次调用（无 sessionID）不登记，title 即本次 description |
| 子代理的人工请求 | v2.0.x 实测带 `_meta.opencode/child-session`；v2.1.2 实测 `elicitation/create` 不带 `_meta`，只带子代理 session 前缀的 `toolCallId`（`ses_xxx:call_yyy`） | → `human_request` 事件的 envelope `subagent` 带同一归属（Issue #51 阶段 C）：载荷有 `_meta` 直接翻译；没有时按 `toolCallId` 前缀回退查 `session/update` 登记的「session id → 名称」表（2026-11-04 线上事故修复）；主 agent 的裸 id 查不中，如实 null |
| 后台命令 | bash rawInput 含 `background: true`；启动器 tool_call 即时完成，进程留在后台，输出不回流 | → `background: true` 标注（决策 21）；`open_tool_calls` 如实为空（启动器已完成，不虚构长生命周期） |
| messageId | 大多数 chunk 自带 messageId（含 `:reasoning:0` 形态变体） | agent 自带 ID 直接使用，synthetic_message_id=false |

### 交错与分流

子代理输出与主流程交错到达实测正常：消息按 `(message_id, subagent)` 分流、
工具按 `tool_call_id` 分流，两条流各自连续追加、互不混流（§2.6.2 规则 2）。

### 补丁禁用回退（compat_patch=none）

实测回退路径：行为判定退化到内置映射（sed -n 的命令串 title 不被识别 → execute
粗映射）、子代理归属丢失（subagent=None）、后台无标注——事件流完整、不崩溃、
turn 正常收尾。

### 遗留观察

- `sessionCapabilities.resume` 广播不稳定（同一二进制不同时刻观测不同），依赖
  择优逻辑而非能力假设——已是现状实现；
- opencode 偶发启动即退（exit=1，疑似上游模型服务瞬断）；baton 按连接错误如实
  上报，重试由 server 侧重派 turn 解决；
- bash pending 帧能判出 action，依赖「命令总会随流式 rawInput 到达」这一实测
  事实；若后续版本 bash 帧始终不带 command，action 将停留 `other`（不瞎猜的
  代价）——版本升级时对照验证。

### exec 模式遗留观察（P4）

- stdin 下发大 prompt 存在理论死锁窗口：子进程若不消费 stdin 且自身输出填满
  管道缓冲，双方互等。现网 CLI 均为「先读后写」形态不触发；启用真实 exec 目标
  agent 时按需改为「后台线程写 stdin」消除。

## 实测记录：metadata 采集通道（opencode v2.0.18）

实测环境：macOS，opencode v2.0.18（`/opt/homebrew/bin/opencode`），2026-10-16。
采集对象：conductor 项目目录（项目视角）与中立目录（全局视角）。

### ACP 主通道行为（快照固化缺陷实测确认）

- `session/new` 应答的 `configOptions`：models 仅 8 个（auth.json 供应商的
  kimi × 4 + zhipuai × 4，`currentValue` 即默认 kimi-for-coding），
  **后台的 12 个 `opencode/*-free` 模型进不了快照**——5 秒窗口内首次满足
  「有默认模型且有主 agent」即固化（`catalogs` Map 按 cwd 缓存、永不刷新，
  v2.0.18 已知缺陷）；baton 以补充通道并集补齐，实测补到 20 个；
- `configOptions[category=mode]` 仅 build / plan 两个 primary；hoster / lucy
  等全局自定义主 agent 不在快照里——同样由补充通道补齐；
- skills 无任何 ACP 来源（结构性缺失）；`available_commands_update` 通知在
  本机环境未随 session/new 到达（v2.0.18 行为）——commands 以补充通道为实际
  来源（ACP 基线为空时按并集规则全部采用补充通道数据）。

### serve --stdio 补充通道实测

spawn 参数：`opencode serve --stdio --port 0`，环境变量 `OPENCODE_PASSWORD`
注入随机密码，Basic auth 用户名 `opencode`；首行输出 `{"url":
"http://127.0.0.1:<port>"}`。四端点实测结果（v2.0.18）：

| 端点 | data 内容 | 实测 |
| --- | --- | --- |
| `GET /api/model` | 20 个（含 12 个 `opencode/*-free`），冷启动首次请求可能为 `[]` | 轮询至非空 |
| `GET /api/agent` | 16 个（4 primary + 9 subagent + 3 hidden） | 采集层过滤 hidden → 13 |
| `GET /api/command` | 2 个：init、review | 与 ACP 通知缺失场景互补 |
| `GET /api/skill` | 8 个（含 content 大对象，输出裁剪） | skills 唯一来源 |

⚠️ **端点形态修订（v2.0.18 实测）**：四端点返回的是信封结构
`{"location": {"directory": …}, "data": […]}`，数据在 `data` 键下——设计
文档早期「`/api/model` → 18 个 list」的简写记录以本节为准；采集层统一解包
取 `data`，裸 list 形态保留兼容。

### 两视角实测（scope 语义）

- **项目视角**（`--workdir .` = conductor）：models 20（默认
  kimi-for-coding）、agents 13（主 4 / 子代理 9）、skills 8、commands 2，
  用时约 2.2s；
- **全局视角**（缺省中立目录）：本机与项目视角**数量相同**——环境事实：
  9 个自定义 agent（archer / clara / cody / dalaran / faker / hoster /
  hugo / lucy / saber）与全部 8 个 skills 都装在全局 `~/.config/opencode/`，
  conductor 项目的 `.opencode/` 无项目级 agent / skill 叠加；
- **受控叠加实验**（验证 scope 传导）：在仓库外临时目录放项目级
  `.opencode/agent/m5-demo-agent.md` 与 `.opencode/skill/m5-demo-skill/`，
  `--workdir` 指向该目录采集 → agents 13→14、skills 8→9，项目叠加真实生效，
  description 单行归一、SKILL.md 正文不泄漏。

### 敏感信息红线抽查（实测）

- auth.json 供应商密钥值：未出现在任何输出；
- `/api/skill` 的 content 正文与 path 内部路径：未出现在任何输出（输出仅
  id / name / description）；
- `/api/agent` 的 permissions 权限矩阵：未出现在任何输出（输出仅
  id / name / kind / description / source）。

### 已知边界

- **stderr 排水时点**：补充通道的 stderr 排水任务在就绪首行（url）之后才
  启动；serve 若在就绪前向 stderr 超量输出，可能撑满管道缓冲写阻塞、表现
  为就绪超时。v2.0.18 实测 serve 就绪前 stderr 为空，实际风险很低——记入
  边界，后续版本若行为变化按需把排水提前；
- 采集结束后无残留进程（`pgrep -f "opencode serve|opencode acp"` 为空实测
  通过）；中立目录 `metadata-sandbox/` 采集后仍为空（opencode 不向 cwd 写
  文件的隐含假设实测成立）。

## zcode provider（app-server 私有方言）

zcode 没有原生 ACP 支持；CLI 是桌面安装包内的 `zcode.cjs`，经 `app-server
--stdio` 子命令提供「行分隔 JSON、没有 jsonrpc 字段」的私有协议。实现参考
zcode-acp 项目（github.com/martty/zcode-acp）已验证的事实规则，以下要点全部
经本机（macOS，桌面 3.15.3，安装包 CLI）实测核对。

### 启动链路（providers/zcode/resolve.py）

| 环节 | 规则 |
| --- | --- |
| CLI 入口 | `ZCODE_BIN` 环境变量 → PATH 上的 zcode → 安装包内置位置（macOS：`/Applications/ZCode.app/Contents/Resources/glm/zcode.cjs` 与 `~/Applications` 同构路径） |
| node 解释器 | 入口是 JS 文件时必须显式给：`ZCODE_NODE` → `/opt/homebrew/bin/node` → `/usr/local/bin/node` → PATH → Zed 内置 node（新版本优先）→ ZCode.app 内嵌 Electron 主二进制（`ELECTRON_RUN_AS_NODE=1`，机器上完全没有 node 时的最后候选）。每个候选用 `node -e "new (require('node:sqlite').DatabaseSync)(':memory:')"` 实测验证（Node < 22 启动即崩），结果进程内缓存 |
| node 运行参数 | `--no-network-family-autoselection --dns-result-order=ipv4first`（Happy Eyeballs 在无 IPv6 路由的网络会让所有模型请求失败；`ZCODE_KEEP_HAPPY_EYEBALLS=1` 关闭该兼容参数） |
| 子命令 | `app-server --stdio --disallowed-tools "CronCreate CronList CronUpdate CronDelete"`（Cron* 需要宿主实现 automation/* 反向请求，baton 不实现故默认禁用；`ZCODE_ENABLE_AUTOMATION_TOOLS=1` 交还用户自担） |
| 必需环境变量 | `ZCODE_BUILTIN_PROVIDER_CONFIG_FILE`（入口旁 `provider/` 或 `../config/provider/` 下的 zcode-builtin.json）与 `ZCODE_PERSONAL_PROVIDER_CONFIG_FILE`（`~/.zcode/v2/provider_config.json`，不存在也合法）**必须同时注入**：只设前者会让 CLI 走重同步路径改写 provider 表版本，之后所有账号模型全部报「Provider Registry 中不存在 Model」；都不设则安装包内的 CLI 启动后一秒内退出 |
| 数据目录 | baton 不设 `ZCODE_HOME`；用户设了且目录名是 `.zcode` 时翻译成后端认识的 `ZCODE_DATA_BASE_DIR`（后端契约是「.zcode 的父目录」），否则告警不翻译 |
| 失败 | 入口或 node 全部落空 → 启动自检错误（退出码 2），错误信息列出全部候选路径 |

### 会话生命周期（与 ACP 的方言差异）

| 维度 | ACP（opencode） | zcode |
| --- | --- | --- |
| 握手 | initialize | 无 |
| 建会话 | `session/new {cwd, mcpServers}` | `session/create {workspace{workspacePath,workspaceKey}, mode}`，id 在 `result.session.sessionId` |
| 恢复 | resume / load（吞 replay） | `session/resume` + `session/read` + `session/subscribe`（事件只经订阅流；首次订阅省略 afterSeq，避免后端物化全量重放窗口） |
| prompt | `session/prompt {prompt: blocks}`（应答带 stopReason） | `session/send {content: 字符串}`（应答只有 accepted；**turn 终态看事件**） |
| 终态 | 应答到达即终态 | `turn.completed`（resultType=success → end_turn）/ `turn.failed` 事件 |
| 取消 | `session/cancel` | `session/stop` 通知 |
| 事件 | `session/update` + `update.sessionUpdate` | `session/event` + `type/payload`（model.streaming / tool.updated / turn.* / session.updated），事件外层带 turnId |
| agent / 档位 / 模型 | configOptions + set_config_option（mode / thought_level / model 三个 category） | `session/setMode` / `session/setThoughtLevel` / `session/setModel` |

事件归一化完全复用 acp/normalizer：providers/zcode/events.py 把 zcode 事件翻
译成 ACP 形态 update 字典（字段映射 + turn 归属 + 工具入参缓存 + 后台任务
卡片），再交给既有 Normalizer。规则要点：`model.streaming` 的 tool_call 帧先
于 scheduled 帧流式声明入参（后者可能省略 input，用缓存补齐）；后台任务完成
触发的自动 turn（inputSource=background_task）事件整体丢弃（归属明确的本
turn 终态帧豁免）；后端内部 turn（换 turnId）事件丢弃直至其终态；子代理
stopped 生命周期帧结算该子代理名下仍无终态的工具调用（补 `cancelled`）——
zcode 的批量收尾帧（tool.updated kind=batch）不转发子代理调用，子代理并行
宣布的调用可能只有一部分执行，其余的停在 scheduled 后不再有后续帧（2026-11-06
cs_01m6pd39 会话实测），没有这条结算显示端会永远显示"进行中"。

### 运行时链路（headless 必需，全为 zcode-acp 验证规则的移植）

- **账号快照 push**：headless 启动没有桌面宿主推 `provider/updateAccountConfig`，
  所有账号 provider 保持 entitled:false，模型清单为空。baton 在建会话前构造并
  推送快照（推送实现在 `account.push_account_config`，metadata 主通道
  zcode-rpc 自 2026-11 起在建会话前共用同一推送助手（Issue #38），create
  应答即真实模型清单）：revision 哈希 = `zcode-builtin:<revision>:<sha256(注入路径)>`
  （哈希覆盖路径不是内容）；entitlement 证据分五层——桌面可用性判定
  （coding-plan-cache.json）→ config.json 的 builtin:* enabled+apiKey →
  加密凭据库（individual 计划 key）→ OAuth 登录态（oauth:active_provider，
  baton 能用它自行换取项目令牌，见下条）→ setting.json 选择记录；
- **默认模型绑定**：create 后会话不绑定任何模型（settings.model.current 为
  None），直接发 prompt 被「Select a model before continuing」拒绝。baton 选
  settings.model.available 第一项（账号快照 push 之后才有内容；无则回退磁盘
  模型清单），走 `session/setModel` 档位降级梯子：`--thought-level` → 不带档位
  → 逐个候选（声明了档位的模型必须带 options.reasoningLevel，否则后端拒绝）；
- **显式 --model 注入**（Issue #21）：`--model` 给了时以上面的默认选择全部跳过，
  以请求值为唯一候选走同一条 setModel 降级梯子（值 = metadata models 条目的
  id，`provider_id/model_id` 形态；会话已绑定别的模型也照发覆盖）。形态非法
  （无 `/`）不发请求直接降级；全部候选被拒把原因写入 model_apply_error 上报
  `model_apply_failed` error 事件，turn 不阻断；exec 模式无注入能力，带
  `--model` 恒降级留痕。编排（模板步骤）路径本期不下发 model——步骤级
  model 字段是模板 DSL 的后续扩展，落地后由 podium 按步骤透传；
- **反向请求应答**（两个方法应答形态互不相同，3.15.x 实测 schema）：
  `interaction/requestProviderRuntimeHeaders` →
  `{headersApplied: true, requestAuth: {apiKey}}` 或诚实拒绝
  `{headersApplied: false, errorMessage}`；`session/requestRuntimePreferences`
  → `{nativeSearchEnhancementsEnabled: false}`。凭据 key 依次尝试
  config.json、加密凭据库（AES-256-GCM，机器绑定密钥，cryptography 依赖）、
  OAuth 登录态换取（下条）；
- **人工请求应答**（`interaction/requestUserInput` 与
  `interaction/requestPermission`）：与上面两个方法不同——这两个是人工请求，
  baton 收到后**挂起并上报 `human_request` 事件**，等 server 的
  `human_request_resolve` 命令再应答（协议文档 §7.1）；其余
  `interaction/*` 方法一律回「方法不存在」，agent 走失败路径，不悬挂。
  **例外（2026-11-09，`--decline-mode-switch` 默认开启；2026-11-14 起覆盖
  ACP，Issue #220）**：ExitPlanMode 的模式切换审批请求在挂起之前被直接按
  该 provider 的拒绝形态应答，不生成 request_id、不上报人工请求事件——该
  审批与无人值守的自动化执行不符，对所有会话（编排步骤、单轮、probe）默认
  关闭该审批交互。两条识别线路：
  - zcode：`requestUserInput` 的 `prompt` 是固定文案
    `Tool ExitPlanMode requires user interaction`（真机实测于 zcode 3.15.x
    与 3.17.x；选项只有 Approve 一项），拒绝形态 `{"action": "decline"}`；
  - ACP：`session/request_permission` 的 `toolCall.title` 精确等于
    `ExitPlanMode`（真机实测于 kimi 2.4.x，现场
    cs_01m7d8erpw4kke8snh9qg17bvx；选项是「修订 / 进入实施」这类语义选项），
    拒绝形态是 ACP 规范的取消 `{"outcome": {"outcome": "cancelled"}}`。
  轨迹：baton 日志一行 + `notice` 事件一条；**工具帧同步抑制（2026-11-15，
  Issue #237）**：ExitPlanMode 的工具帧（zcode `tool.updated` / ACP
  `session/update` 的 tool_call）也不上报——被拒的调用永远不会再有终态帧，
  报出去就是一行永远 pending 的调用；normalizer 按调用 id 整体忽略该调用的
  全部帧（含不带 title 的 update 帧），`turn_finished.open_tool_calls`
  不收录。该抑制与 `--decline-mode-switch` 开关无关（人工审批路径本来就是
  固定文案盲批，不需要工具行）。AskUserQuestion 的真实提问、
  提问类与普通授权类不命中，照常挂起上报；`--decline-mode-switch=false`
  恢复人工审批；其余 provider（cursor 无人工请求能力，codex / exec 未实测到
  该请求）忽略该参数（工具帧抑制在 normalizer 一处，对全部 provider 生效）。
  agent 改文案 / 工具名时识别失效，行为退回挂起上报
  （现状），不会错误拒绝（实现：providers/human_request.py 的
  `ZCODE_MODE_SWITCH_PROMPT` / `is_zcode_mode_switch_request` /
  `ACP_MODE_SWITCH_TOOL_TITLE` / `is_acp_mode_switch_permission` /
  `MODE_SWITCH_TOOL_NAME`，
  providers/zcode/session.py 与 providers/acp/session.py 的拦截分支，
  providers/acp/normalizer.py 的工具帧抑制；测试 tests/test_decline_mode_switch.py
  与 tests/test_normalizer.py）。
  去重与归属的两条口径（Issue #51 阶段 C）：zcode 的 `tool_call_id` 恒为
  null，同一问题被拒后重试时按 §7.1.6 的文本键去重（同题只报一次）；决定
  还没下来（未决期间）agent 就重发同一问题时同样只报一次（协议文档 §7.1.6
  的未决重试规则，阶段 E 真机实测补）；
  请求载荷没有子代理信号，`human_request` 事件的 envelope `subagent` 如实
  为 null，不做假归属；
- **OAuth 项目令牌换取**（providers/zcode/project_token.py）：磁盘上没有任何
  计划 API key 的机器（GUI 里 OAuth 登录的典型形态）也能出活。用凭据库里的
  `oauth:{family}:access_token` 走桌面端同一套换取协议（逆向 zcode.cjs 实测）：
  getCustomerInfo 定位机构 / 项目（名字含「默认机构」「默认项目」的优先）→ 找
  或建 `name=="zcode-api-key"` 的项目 key（usageScene=1=CODING_PLAN）→
  POST access_tokens 换出项目令牌供给后端。令牌与机构 / 项目定位都只缓存在
  进程内（提前 120~180 秒刷新）；access_tokens 返回 404 时丢弃定位重建重走。
  瞬时失败自动重试（Issue #112）：网络类失败（连接异常 / 超时 / 5xx / 429）
  退避 1.5 秒后整条换取链重走一次（只此一次，自首次尝试起计时、超过 30 秒
  预算不再重试——会话建立回调的等待方有自己的超时）；应答形态问题与本地
  条件缺失（无登录态等）重试也不会变，如实失败。
  origin：bigmodel 用环境变量 BIGMODEL_API_BASE_URL 或 https://bigmodel.cn，
  zai 用 https://api.z.ai。HTTP 用标准库 urllib（同步），超时 20 秒；
  令牌 / key 只活在进程内存与请求头里，不写日志。

### 已知边界（首期不做 / 做不到）

- **图片 prompt**：session/send 只收纯文本（catalog missing=image_prompt 的
  唯一项）；zcode 有 attachments 机制，后续按需接；
- **OAuth 换取的边界**：individual coding plan 用 OAuth 登录态换项目令牌
  即可出活（见运行时链路）；start-plan 需要阿里云验证码，换取不实现，
  runtime headers 诚实拒绝；OAuth token 过期且 GUI 久未登录刷新的机器仍
  不可用——probe 只做离线判定（看登录 family 与 token 新鲜度），换取失败
  由 turn 阶段如实报错；
- 子代理内部工具调用的区分信号（2026-11-05 修正，原结论「无区分信号」有误）：
  信号存在——zcode 把子代理工具帧转发到父会话事件流，载荷带
  `source="subagent"` / `agentId` / `agentType` / `childSessionId` /
  `description`，callId 改写为 `tool_subagent_<agentId>_<childToolCallId>`；
  生命周期帧（spawned / stopped）映射成通用 `session.updated`（载荷带
  `agentId` + `childSessionId` + `description`）。此前调研只核对了请求方向
  （人工请求载荷确实无信号）与事件类型枚举（生命周期帧无专属类型名，从
  枚举看像不存在），漏了载荷内容。翻译层已按载荷归并归属（`events.py` 的
  `_subagent_meta` + 生命周期帧登记标签，经 `ZcodePatch` 读出）；子代理的
  **文本流**不转发（仅工具与授权），chunk 归属确实做不到；后台任务卡片
  （Agent 铸新卡 / 后台 Bash 复用启动卡）已实现；
- metadata 采集无技能正文（裁剪原则）；`state.updated` / `turn.steer*` /
  `turn.terminal` 安静忽略（前向兼容）。`session.titleUpdated` 自 2026-11-06
  起建模（→ `session_title` 事件，见下）。

### 会话标题（2026-11-06 建模）

- 载荷真机核实（zcode CLI 3.15.3 包体 schema `Nkr`，`m.object` 严格校验）：
  `{title: string, previousTitle: string, source: "default"|"first_input"|
  "generated"|"custom", messageID?: string}`，属持久化事件集（resume 时重放）；
- 后端生成时机：`first_input` 在首条输入后立即推（turn 内可达）；
  `generated` 由后端异步生成，常在本 turn 进程退出之后——baton 靠下一次
  resume 的 `session/read`（应答 session 对象带 `title` / `titleSource`，
  与 create 同构）兜底读回，只上报 `generated` / `custom`（`first_input` /
  `default` 与 server 自己的截断派生重复，不补报）；
- ACP 侧：`session_info_update` 是 UNSTABLE RFD（`{title?, updatedAt?}`，无
  能力门控），已移出未建模忽略清单、同译 `session_title`。各 provider 真机
  结论（2026-11-06，kimi 2.4.1 / opencode 2.1.2 包体反查 + ACP 探针实测）：
  - **kimi**：ACP 适配层有推送（metadata 的 title 变化 → `session_info_update`
    携带现 title，无能力门控），但标题「生成」的触发点全在它自己的 UI 层
    （TUI `handleTurnEnded` → `maybeAutoGenerateSessionTitle`；桌面端会话视图
    firstTurn 收尾）——无头 ACP 模式（`kimi acp`）没有任何生成触发点，
    `titleKind` 停在 `replaceable`（原始 prompt 占位）。且会话锁独占（实测：
    在途实例持有时 `session/resume` 报 "in use by another Kimi Code CLI
    instance"），baton 活着的窗口内别的 kimi 实例改不了标题——生成标题的
    推送在本链路上等价于收不到。注意占位推送是真实到达的（2026-11-06 真机
    实证：建会话时 kimi 把完整 prompt 写为 replaceable 占位并即推，
    `session_title` 事件 source=null）——原样翻译会绕过 server 的占位过滤
    （只忽略 source 为 first_input / default 的标题），用整段 prompt 盖掉
    50 字截断派生标题；因此 acp/normalizer 翻译前先经 providers/kimi_title.py
    复核本地 state.json，只放行 `generated` / `custom`，占位与读不到 state
    的一律跳过。**已实现读回**：catalog 声明 `title_read="kimi-state"`
    （providers/kimi_title.py），resume / load 建连时读本地
    `~/.kimi-code/sessions/*/<sid>/state.json` 的 `title` / `titleKind` /
    `isCustomTitle`（路径定位与 kimi-wire 遥测复用同一套），只报 `generated`
    / `custom`，`replaceable` 占位不报。标题的实际生成来源：用户在 kimi
    TUI / 桌面端里打开过该会话（发生在两次 turn 之间）。`session/list`（能力
    已声明）也带 title 但无 kind 字段、区分不了占位，不采用；HTTP 生成端点
    （`POST /sessions/{id}/title/generate`）只在 `kimi web` / 桌面端服务里
    存在，无头不可依赖；
  - **opencode**：`session_info_update` 在 schema 里存在，但实际只被它拿来当
    compaction 状态的私有载体（`_meta` 里塞 `{status, messageId, reason}`，
    不带 title）——ACP 通道没有标题概念，baton 侧无需也无法为其采集标题。

- 统一生成方案（2026-11-06 定，podium 侧实现）：kimi 无头模式没有生成
  触发点、opencode 通道没有标题概念，依赖 provider 生成标题覆盖不了全部
  provider。podium 改为在创建会话时用自建 LLM 端点（`$PODIUM_HOME/llm.json`
  配置）统一生成简短标题，全 provider 一致；有生成能力的 provider 标题
  （zcode 的 `generated` / kimi 经 state.json 读回的 `generated`）以
  provider 为准——provider 先到则 LLM 结果丢弃，LLM 先到则 provider 后到
  仍覆盖（到达顺序由 podium 的 `title_source` 条件决定，见 podium api.md
  §4.1 / §4.3）。baton 侧无改动，本节的推送过滤与读回逻辑保持原样。

### 提问自动应答与运行偏好（2026-11-07 建模，Issue #66）

zcode 3.17.x 对 `AskUserQuestion` 内置一个 300 秒的自动应答定时器（包体
zcode.cjs 内 `V4InteractionRegistry` 的 `autoResolutionMs = 300000`，另有
`hiddenGraceMs = 60000`；桌面端把它做成用户偏好 `askUserQuestionAutoResolutionEnabled`，
**缺省开启**）。到点 CLI 自动以 `{action:"accept", content:{answers:{}}}` 收尾
提问并继续执行——工具结果写 "The user did not provide answers to these
questions. Continue using your best judgment…"，此时对 baton 的
`interaction/requestUserInput` 请求被**本地中止且不发送取消通知**，用户迟到
提交的答案由 baton 写回后被 CLI 按「请求编号不存在」静默忽略（会话
cs_01m6s3n5q2x25qa1p48d7s7b1f 实测：提问 19:05:08，CLI 自动作答 19:10:08
（`permissionWaitMs=300012`），用户提交 19:10:16，晚 8.16 秒）。

关闭开关的通路（baton 侧已实现）：

- CLI 在会话建立阶段以客户端方法 `session/requestRuntimePreferences` 向 baton
  询问运行偏好（materialization / user-execution 两个 scope 都会出现），应答
  schema（包体内 `Uon`，`m.object(...).strict()`）：`nativeSearchEnhancementsEnabled`
  （必填布尔）、`askUserQuestionAutoResolutionEnabled`（布尔，**缺省 true**）、
  `toolSearchMode` / `memoryEnabled` / `modelContextBudgetStrategy`（带默认值）、
  `additionalDirectories` / `subagentRuntimeConfigEnabled` / `integratedTerminalShell`
  （可选）。CLI 收到应答后经 `initializeAskUserQuestionAutoResolutionEnabled`
  决定定时器挂载；设为 `false` 后所有代码路径都不再挂超时。客户端不支持该方法
  （-32601 / -32020）时 CLI 按缺省值处理（开关为开）；应答解析失败（严格模式
  多带未知键 / 键型不符）时 CLI **抛错、会话建立失败**——这是版本防护的依据；
- baton 应答（`providers/zcode/session.py` 的 `_serve_zcode_builtin`）：已验证
  版本线（3.17.x）追加 `"askUserQuestionAutoResolutionEnabled": false`；未验证
  版本维持 `{nativeSearchEnhancementsEnabled: false}` 不变并记日志。版本来源：
  入口位于 .app 安装包内时读 `Contents/Info.plist` 的 `CFBundleShortVersionString`
  （resolve 阶段读取、进程内缓存；安装包外入口为未知版本，不放行）；
- 已验证版本线集合在 `providers/zcode/resolve.py` 的
  `AUTO_RESOLUTION_OFF_VERIFIED_LINES`（当前仅 `("3", "17")`，实测 3.17.2）；
  **新版本线必须真机复测后追加**：① 应答 schema 仍接受该键；② 关闭后提问
  挂起超过 300 秒不再被自动作答。环境变量
  `ZCODE_E2E_ASK_USER_QUESTION_CLOCK_SCALE` 仅 `ZCODE_ENV=test` 生效，生产
  无法调整这 300 秒；
- 防护层（开关未生效的版本 / 未来同类行为）：baton 识别「提问挂起中、未收到
  决定，而 AskUserQuestion 工具调用到达终态」→ 关闭挂起请求并上报
  `human_request_closed` 事件（reason=agent_self_resolved，协议 §5.2 / §7.1.5），
  server 撤掉等待态、界面显示「agent 已自行继续」。

### 实测记录（本机，2026-10-17）

环境：macOS arm64，桌面 3.15.3，CLI `/Applications/ZCode.app/Contents/Resources/glm/zcode.cjs`，
node nvm v24.21.0。

- `baton providers list`：zcode 行正确列出 node / 入口 / provider 表三路径；
- `baton metadata zcode --json`：ok=true，30 个模型（runtime 内置表，
  GLM-5.3 variants=low/high/max 正确）、5 个 thought_levels、6 skills、
  10 commands（4 内置 slashCommands + 6 skills 投影）、5 agents（mode 词表，
  yolo 带默认标记）；耗时约 0.7s；
- `baton probe` 端到端：会话建立、账号快照 push（providerCount=10 received）、
  默认模型 setModel 成功（available 首项 + high 档位首选命中）、send 接受、
  turn 进入模型请求阶段；事件流完整、无悬挂；
- 凭据链路实测（2026-10-18，同一台机器）：凭据库只有 bigmodel OAuth 登录态、
  磁盘无任何计划 key 的环境。probe 一个真实 turn：反向请求触发项目令牌换取
  （getCustomerInfo → 默认机构 / 默认项目 → zcode-api-key → access_tokens，
  expiresIn=18000），换取出的令牌被后端接受、模型请求真实发出；该账号当周
  额度已满，turn 以后端返回的额度错误（每周 / 每月上限）收尾——凭据链路
  本身全通，事件流完整、无悬挂。两处与早期推测不同的实测形态：api_keys
  列表条目的标识字段是 apiKey（不是 apiKeyId）；access_tokens 应答的启用
  字段是 enabled（不是 enable），缺省按可用处理；
- 列表条目只有 apiKey、应答只有 enabled 两种形态已钉进
  test_zcode_project_token.py。

#### 修复复测（2026-11-02，Issue #38）

环境：macOS arm64，桌面 3.17.1，本机账号 BigModel 个人版套餐。

- 修复前实测（2026-11-01 排查）：`baton metadata zcode --json` 报 30 个模型、
  分属 10 个 `account:*` 供应商——磁盘补充通道把内置静态套餐目录
  （builtinProviderModelRules）当成了可用清单全量并入；桌面端真实界面只有
  BigModel 个人版 1 个供应商 2 个模型；
- 修复后：metadata 主通道在 create 前推送账号快照，`settings.model.available`
  返回 2 条（`account:bigmodel-individual-coding-plan/GLM-5.3` 与
  `/GLM-5.3-Flash`，各带 low/high/max 档位，GLM-5.3 带默认标记），
  thought_levels 为 low/high/max（max 带默认标记），与桌面端界面逐项一致，
  warnings 为空；
- 对照脚本（推送前后各起一次 app-server）：不推快照 create 应答
  available=0 条；推送后 available=2 条——证实清单来自账号快照推送；
- run 链路回归：`baton probe` 一个真实 turn 正常收尾（会话建立、快照推送、
  默认模型绑定、模型请求、turn 正常结束）；
- 根因与方案详见 Issue #38；磁盘补充通道自本次修复起只保留用户自配第三方
  provider 两层，内置静态套餐目录不再进模型清单。

#### 修复复测（2026-11-05，Issue #64）

frontmatter 块标量解析修复的 zcode 通道复测（zcode-fs 换用与 kimi-fs 共用的
公共解析器，扫描规则不变）：

- `baton metadata zcode --json`：skills 仍为 7 条（computer-use、gitlab-ci、
  glab-cli、inner-k8s、jargon-blocklist、pen-design、playwright-cli），
  `ok: true`、warnings 为空；
- pen-design 的 description 由修复前的 `">"`（块标量标记本身）纠正为归一后的
  完整描述文本；其余 6 个单行 description 技能输出不变；
- `$` 命令投影数量不变：7 条投影与 7 条 skills 一一对应（主通道
  slashCommands 10 条不受影响）；
- 根因与方案详见 Issue #64（私有逐行解析器不支持 YAML 块标量，公共化后
  kimi-fs 与 zcode-fs 共用一份实现）。

#### 子代理归属实测（2026-11-05， podium 会话 cs_01m6nhe07 的三个 Explore 子代理）

排障起点：podium 时间线里子代理的 Bash / Read 工具调用与主 agent 混流
（envelope `subagent` 恒 null），musical 无法分组；桌面 GUI 同一会话能按子代理
分组呈现。对照 zcode.cjs（/Applications/ZCode.app/Contents/Resources/glm/
zcode.cjs）源码与本机 zcode 数据库（`~/.zcode/cli/db/db.sqlite`、
`~/.zcode/cli/agents/`）逐段核实：

- **转发机制**：zcode 内部 `mirrorSubagentToolEvent` 把子代理的每次工具调用
  重新发布到父会话事件流——载荷补 `source="subagent"`、`agentId`、`agentType`、
  `childSessionId`、`childToolCallId`、`parentToolCallId`、`description`，
  `toolCallId` 改写为 `tool_subagent_<agentId>_<childToolCallId>`；
- **协议定义**：wire 层 tool.updated 载荷结构（zod `$ge`）明确含上述可选字段；
- **生命周期帧**：SubagentSpawned / SubagentStopped 在事件类型映射函数里走
  default 分支变成通用 `session.updated`（无专属类型名），载荷原样透传
  （agentId / agentType / childSessionId / description / status / error）；
- **podium 实证**：events 表该时段 tool_call 的 `tool_call_id` 形如
  `tool_subagent_agent_38a201bd-…_call_55cf65bd…`——身份一直随帧到达 baton；
- **文本流不转发**：`mirrorSubagentToolEvent` 只镜像工具与授权两类事件，
  子代理的模型文本流不进父会话事件流（该时段 podium 无子代理 chunk 与
  桌面行为一致）；
- **本地存储**（GUI 会话列表 / 恢复用，事件流不依赖）：zcode 数据库 session
  表每个子代理一行（`parent_id` 指向父会话、`task_type='subagent_child'`），
  `~/.zcode/cli/agents/<父会话id>/agent_<uuid>/metadata.json` 含
  agentId / childSessionId / parentToolUseId / profileId / status / usage。

修复：翻译层（`events.py`）读载荷信号归并进 update 的 `_meta`
（键 `zcode/child-agent`），生命周期帧先到先登记「agentId → 标签」
（description → agentType → agentId 前缀），`ZcodePatch.interpret_meta`
读出标签 → envelope `subagent`；单测见 `tests/test_zcode_events.py`。

## cursor provider（print stream-json 私有方言）

Cursor 官方 CLI 是独立安装的（`curl https://cursor.com/install | bash`，
不是桌面版的一部分）：装到 `~/.local/share/cursor-agent/versions/<版本>/`，
并在 `~/.local/bin/` 建两个等价软链 `agent`（主名）与 `cursor-agent`（兼容名）。
baton 的条目用 `cursor-agent`（PATH 上不易与其他程序重名）。登录走
`agent login`（浏览器），凭据存 macOS Keychain（`cursor-access-token` 条目）。

### 通道选型（2026-11-11 定）

cursor 有两条可用通道，按「实时反馈、功能齐全、数据齐全」三条标准真机
实测后选定 **print stream-json 为 run 主通道**：

| 维度 | ACP 通道（`cursor-agent acp`） | print 通道（`cursor-agent -p`，选定） |
| --- | --- | --- |
| 实时反馈 | chunk 流式 | thinking 逐段 + assistant 逐段增量（`--stream-partial-output`）+ 工具事件即时 |
| 工具事件信息量 | 抽象（title / rawInput / rawOutput） | 结构化分键（diff 全文、命令解析树、子代理回复全文） |
| 子代理 | 仅 Task 工具帧 + 完成通知 | taskToolCall 带子代理输出全文 |
| usage | **无**（见下） | **每 turn result 事件带五分类** |
| 会话恢复 | load 吞 replay | `--resume`（实测上下文保持） |
| 人工请求（权限 / 提问挂起） | ✓（request_permission / cursor/ask_question） | ✗（`-f` 恒放行 = yolo 语义，kimi default_mode 先例） |
| 取消 | session/cancel 通知 | SIGTERM 杀进程（退出码 143）+ 合成 cancelled |
| 标题 | session_info_update 推送 | 无（podium LLM 统一生成已覆盖） |
| metadata 采集 | configOptions / available_commands | 无直接来源 |

usage 的 ACP 通道缺失是三重证据的既成事实：4 轮真机探测全部原始帧 0 个
usage 字段；社区多方独立报告同一现象（同一二进制 print 路径正常、ACP 从不
报，如 2389-research/tracker #167）；协议根因是 ACP 规范的 turn 终态 usage
（End-Turn Token Usage）仍为 RFD 草案（opencode 超前实现、kimi / cursor 均
未实现）。ACP 模式还**零本地持久化**（chats / agent-transcripts 只有 print
会话，ai-tracking 是代码行数统计），kimi-wire 式本地补充无数据可读。

### run 主链路（providers/cursor/）

每 turn 一个 print 进程（与 baton 每 turn 一进程模型天然契合）：

```
cursor-agent -p --trust -f --output-format stream-json --stream-partial-output \
  [--resume <agent_session_id>] [--mode plan|ask] [--model <modelId>]   # prompt 经 stdin
```

- **spawn 在 prompt() 内**（实测：CLI 在 stdin 写入前阻塞，session_id 随
  首个 turn 的 system/init 事件产生）——open_session 只记录参数；binding
  的写回因此分两段：establish 阶段能写则写（agent_session_id 为空则跳过），
  turn 结束后补写（app.py 的既有 PUT 逻辑加了空值跳过与 turn 后补写）；
- stdout 逐行 JSON 事件经 `providers/cursor/events.py` 翻译成 ACP 形态
  update，交既有 `acp/normalizer` 归一化（zcode 同款复用路径）；
- 事件里的 `session_id` 以进程观测值为准回填 `agent_session_id`（new 场景
  在此产生 id；resume 场景真机返回同一 id，覆盖无感）。

### 实测记录（2026-11-05-86047df，macOS arm64，已登录）

**事件形态**（stdout 逐行 JSON）：

| 事件 | 形态 | 翻译去向 |
| --- | --- | --- |
| `system/init` | `session_id` / `model` / `permissionMode` | 会话 id 捕获（不出事件） |
| `user` | 回显用户消息 | 忽略（server 已有原文） |
| `thinking/delta` + `completed` | 流式思考增量 | agent_thought_chunk |
| `assistant`（增量帧） | **有 `timestamp_ms` 且无 `model_call_id`** | agent_message_chunk |
| `assistant`（完整帧） | 带 `model_call_id`，或两者都无 | 只标记消息闭合（不出 chunk） |
| `tool_call` started/completed | 载荷按工具类型分键 | tool_call / tool_call_update |
| `result` success/其他 | 最终回复 + usage 五分类 | turn 终态 + turn_finished.usage |

**assistant 帧判定（2026-11-11 真机复核）**：结尾段落会先以增量帧发出、
随后**同一内容以无标记的完整帧再到达一次**（既无 timestamp_ms 也无
model_call_id）——按增量处理会把结尾渲染两遍，判定必须用官方区分法
「增量 = 有 timestamp_ms 且无 model_call_id」，完整帧只闭合不重发。

**工具事件分键**（比 ACP 的抽象形态信息量大）：

| 键 | args（started） | result（completed） |
| --- | --- | --- |
| `editToolCall` | `path` + `streamContent` | `success.path/linesAdded/diffString`（diffString 翻译成 ACP diff 内容块） |
| `shellToolCall` | `command` + `workingDirectory` + 解析后的命令树 | 命令输出 |
| `readToolCall` | `path` | 文件内容摘要 |
| `taskToolCall` | `description` / `prompt` / `subagentType` / `agentId` | `success.conversationSteps[].assistantMessage.text`（**子代理回复全文**）+ `isBackground` |

未识别的类型键（CLI 升级新增）整体进 rawInput 的 `_toolBody` 保留（action
走 other，不崩溃）；toolCallId 内含换行符（`call-…\nfc_…_0` 形态），按不透明
标识原样保留不改写。

**usage 口径实证**：result 事件
`{"inputTokens", "outputTokens", "cacheReadTokens"(无 d), "cacheWriteTokens",
"reasoningTokens"}`；样本 `inputTokens=76, cacheReadTokens=12288`——76 < 12288
数学上不可能包含，证明 **inputTokens 不含 cacheReadTokens**（与 opencode 同
口径、与 zcode 相反），直接映射不需做减法；`outputTokens` 与
`reasoningTokens` 的包含关系样本无法判定（29 vs 28），按不相交直接映射，
升级版本时以总量等式复核。`build_turn_usage` 的键表已同时认两个真机键名
（`cachedReadTokens` / `cacheReadTokens` → cache_read_tokens）。

**行为实测**：

- resume：`--resume <sid>` 接续上下文（跨进程正确回忆先前创建的文件），
  session_id 保持；`baton probe` 第二轮经 debug 缓存命中 → resume 验证通过；
- 取消：SIGTERM → 退出码 143、无 result 事件 → 合成 cancelled；
- 崩溃：非零退出且无 result → error 收尾 + agent_connection_lost 事件
  （含 stderr 尾巴）；进程退出与 EOF 哨兵的到达顺序有竞态，终态判定统一
  在循环外做（挂在单条路径上会漏 error 事件）；
- prompt 模式需要 `--trust`（未信任目录启动即退）；`-f` 使非白名单命令
  （find / wc / git status）直接执行，全程无权限往返。

### metadata 采集（acp 主通道 + cursor-fs 补充通道）

run 走 print 但**采集走 ACP 通道**（只读短连接，与 run 通道分离）：

- 主通道 acp：`authenticate {methodId: "cursor_login"}`（条目 auth_method
  声明注入；**不认证直接 session/new 报 -32000**）→ session/new 应答的
  configOptions[category=model]（47 个模型，modelId 是参数化方括号形态如
  `grok-4.7[context=256k,reasoning_effort=high,fast=true]`）与
  configOptions[category=mode]（agent / plan / ask）；
  `available_commands_update` 的 `availableCommands` 字段 → commands（32 个，
  description 尾部带 `(global)` / `(builtin skill)` 标记）；
  **采集 spawn 用 `metadata_acp_args=("acp",)`**——条目 args 是 print 参数，
  不声明的话采集器会把 print 参数错发（进程等 stdin 永远不应答，采集
  超时，真机踩过）；
- initialize 应答**无 agentInfo**（opencode / kimi 都有）→ metadata 输出的
  agent_name / agent_version 如实为空；
- thought_levels 恒空（档位编在 modelId 方括号参数里）；
- 补充通道 cursor-fs：扫描源与顺序照抄 cursor CLI 的技能源列表（2026.11.11-b912975
  版 index.js 的技能源定义），同名先到者优先（Issue #173，2026-11-13 起）：
  `<cursor根>/skills/`（用户个人技能）→ `~/.claude/skills/` →
  `~/.codex/skills/` → `~/.grok/skills/` → `~/.agents/skills/`（跨工具共享
  目录，固定真实系统主目录，不随 CURSOR_CONFIG_DIR 转移）→
  `<cursor根>/skills-cursor/`（CLI 内置技能，随 CLI 自动更新，目录内带
  .sync-manifest.json 同步标记）。目录不存在按空处理（各机器的目录存在性
  本就有差异）；全部源目录都不存在（CLI 未装）记一条 warning。

真机 `baton metadata cursor --json`（2026-11-13，扫描源扩展后）：ok=true、
models 47 / agents 3 / skills 31 / commands 32 / thought_levels 0、warnings
为空（skills 31 = 内置 20 + 共享目录 11；本机 .claude / .codex / .grok /
skills 用户目录无叠加）。

### cursor 对共享技能目录的识别（2026-11-13 复核，Issue #173）

背景：cursor-fs 原先只扫 `~/.cursor/skills-cursor/`，依据是「共享目录
`~/.agents/skills/` 的技能不被 cursor 识别」（2026-11-11 实测，被测版本
2026.11.05-86047df）。版本升级复核清单第 5 条要求升级时复核此项，2026-11-13
复核结论：**该结论已过期**，cursor 当前版本已识别共享目录。

| 版本 | 对 `~/.agents/skills/` 的识别 | 依据 |
| --- | --- | --- |
| 2026.11.05-86047df | 实测未识别（当时）；index.js 技能源定义已含该目录 | 真机会话命令清单未见共享技能名（2026-11-11）；技能源静态定义与本节复核脚本（2026-11-13）。两证据矛盾，推测被 statsig 特性开关控制，**待复核**（缺的条件：cursor 账号有可用额度后对旧版复测一轮 ACP 探测） |
| 2026.11.11-b912975 | **已识别**，共享目录 11 个技能全部以 `(user skill)` 标记出现在命令清单 | 真机（2026-11-13，ACP 通道建会话不发 prompt，不耗额度）：initialize → authenticate → session/new → `session/update` 通知嵌套载荷 `sessionUpdate=available_commands_update`，`availableCommands` 含全部共享技能（gitlab-ci / glab-cli / how-to-* / inner-k8s / jargon-blocklist / playwright-cli / take-actions）与内置技能（`(builtin skill)`） |

补充两点：

- cursor 的技能源不止共享目录与内置目录：index.js 技能源定义还包括
  `~/.cursor/skills/`（用户个人技能）与 `~/.claude/skills/`、
  `~/.codex/skills/`、`~/.grok/skills/`（第三方工具目录）。cursor-fs 的
  扫描源已按该定义全量接入（扫描顺序照抄，同名先到者优先，与 cursor
  自身的合并顺序一致）；
- print 通道（run 主通道）是否同样识别共享技能**待补验**（缺的条件：
  cursor 账号有可用额度，真实 turn 探测）；技能 catalog 是会话建立阶段
  的同一链路（merged-agent-skills），print 与 ACP 两通道大概率一致。

### 登录探测（auth_probe=cursor）

macOS：`security find-generic-password -s cursor-access-token` 不带 `-w`
（只查条目存在性，不读凭据内容、不触发授权弹窗）；条目缺失 / 命令失败按
未登录（提示 `agent login`）。非 macOS 返回「可用但未验证」（不做探测，
登录状态由 turn 阶段的认证错误如实上报——Linux 凭据存储形态未调研，
误标未登录比误标已登录更糟）。

### 已知边界（一期不做 / 做不到）

- **人工请求**：print 通道无交互（`-f` 恒放行），权限确认与提问不挂起、
  不产生 human_request 事件（musical 对 cursor 不出现权限横幅）——yolo
  语义，kimi default_mode=yolo 先例。ACP 通道具备完整人工请求能力，作为
  演进备份保留实测知识；
- **thought_level**：无该能力，`--thought-level` 走既有降级路径（上报
  thought_level_apply_failed error 事件，turn 不阻断）；
- **标题**：无标题事件，podium 的 LLM 统一生成方案覆盖；
- **embeddedContext / 图片**：prompt 经 stdin 只传文本块，图片输入本期
  不支持（ACP 通道 image=true，演进备份启用时自然获得）；
- **plan 模式约束力**：`--mode plan` 下 agent 可自行切换模式继续执行
  （ACP 实测 switch_mode 工具行为，无人工审批），编排模板依赖 plan 只读
  语义时需知晓；
- **子代理归属**：taskToolCall 的工具帧归属主 agent 时间线（envelope
  subagent 为 null），子代理回复全文在工具结果里；子代理内部步骤不可见
  （ACP 通道同样无归属信号）；
- **ACP 通道演进备份**：官方给 ACP 补 usage（End-Turn Token Usage RFD
  落地 + cursor 跟进）或业务需要权限确认挂起时，可评估切换 run 通道到
  ACP——届时经 build_turn_usage 通用路径自动接入（注意 cacheReadTokens
  键名已在键表），并获得 cursor/ask_question / cursor/create_plan 的完整
  人工请求能力。

### 版本升级复核清单

1. **usage 字段出现检查**（必查）：升级后跑一轮 ACP 真机探测，全扫
   session/prompt 应答与通知是否出现 usage 字段（社区已在推动，出现即评估
   切换 ACP 通道）；
2. 事件形态漂移：assistant 帧标记（timestamp_ms / model_call_id）判定、
   工具类型键（editToolCall / shellToolCall / taskToolCall…）是否有新增或
   改名（未识别键进 _toolBody，不崩溃但 action 退化 other）；
3. `outputTokens` 与 `reasoningTokens` 的包含关系：以总量等式复核
   （样本不足，2026-11-11 待补验）；
4. 登录判据：Keychain 条目名是否变化（CLI 更换存储时探测会误报未登录）；
5. skills 目录：`~/.cursor/skills-cursor/` 的布局（.sync-manifest.json
   同步机制）是否变化；CLI 技能源列表是否增删目录（2026-11-13 已按
   2026.11.11-b912975 的列表接入六源扫描，cursor-fs 的 sources 列表与
   CLI 的技能源定义逐项对照）。

## codex provider（app-server 私有方言）

OpenAI Codex CLI 没有原生 ACP；CLI 经 `app-server` 子命令提供「行分隔
JSON-RPC 2.0、应答与通知省略 jsonrpc 字段」的协议（请求带 jsonrpc 字段可被
接受），协议带官方 JSON Schema 生成命令（`codex app-server generate-json-schema
--out <dir>`，0.167.0-alpha.4.1 实测 39 个文件）与官方文档。以下要点全部经
本机（macOS arm64，ChatGPT.app 内嵌版 codex-cli 0.167.0-alpha.4.1，已登录
chatgpt 账号 / pro 计划）实测核对，直连探测与经 baton 全链路各若干轮。

### 通道选型（2026-11-13 定）

codex 有两条可用通道，按 cursor 接入的三条标准（实时反馈、功能齐全、数据
齐全）真机评估后选定 **app-server 原生通道**：

| 维度 | 官方 ACP 适配器（zed-industries/codex-acp） | app-server（选定） |
| --- | --- | --- |
| usage | 无（ACP 的 End-Turn Token Usage 仍是草案） | 五分类 tokenUsage + 额度窗口 + 上下文窗口 ✓ |
| skills | 无 ACP 来源 | `skills/list` 直接可用（识别 `~/.agents/skills/` 共享目录）✓ |
| 工具事件 | ACP 抽象形态 | 结构化分键（command / exitCode / aggregatedOutput / changes[].diff）✓ |
| 子代理信号 | 仅工具帧 | `subAgentActivity` / `collabAgentToolCall` 专属 item ✓ |
| 依赖 | node + npm 适配器层（多一层中间依赖） | 直连单二进制 ✓ |

适配器方案作为演进备份保留（同 cursor 保留 ACP 通道备份的惯例）。

### 会话生命周期（与 ACP 的方言差异）

| 环节 | ACP（opencode 等） | codex |
| --- | --- | --- |
| 握手 | initialize（含 agentInfo / capabilities） | `initialize {clientInfo}`（应答 `userAgent` / `codexHome`，无 capabilities 协商）+ `initialized` 通知 |
| 建会话 | `session/new {cwd, mcpServers}` | `thread/start {cwd, approvalPolicy, sandbox}`，id 在 `result.thread.id`（UUIDv7） |
| 恢复 | resume / load（吞 replay） | `thread/resume {threadId}`（另有 history / path 两种方式，本期不用） |
| prompt | `session/prompt {prompt: blocks}`（应答带 stopReason） | `turn/start {threadId, input[], model?, effort?, sandboxPolicy}`（应答只是受理确认带 turn id；**turn 终态看事件**，zcode 同构；sandboxPolicy 见下方「审批策略与人工请求」） |
| 终态 | 应答到达即终态 | `turn/completed` 通知，status ∈ completed / interrupted / failed / inProgress |
| 取消 | `session/cancel` 通知 | `turn/interrupt {threadId, turnId}` 请求 |
| 模型 / 档位 | configOptions + set_config_option | `turn/start` 的 `model` / `effort` 字段（turn 级覆盖且持久；`--model` 是目录 id（provider_id/model_id 形态），下发前还原成 codex 原生裸名——codex 的 model/list 返回裸 id、只认裸名，带前缀会被拒 modelNotFound，Issue #179；被拒走降级梯子：原样 → 去 effort → 去 model → 去 sandboxPolicy，降级原因按既有语义上报） |
| 事件 | `session/update` + `update.sessionUpdate` | 独立通知集合：`item/started` / `item/completed` / `item/agentMessage/delta` / `item/reasoning/*Delta` / `thread/tokenUsage/updated` / `thread/name/updated` / `turn/started` / `turn/completed` / `thread/status/changed` / `account/*` / `mcpServer/*` 等（通知自带 `emittedAtMs`） |

事件归一化完全复用 acp/normalizer：providers/codex/events.py 把 codex 通知翻
译成 ACP 形态 update 字典（item 生命周期 → 工具卡、delta → 消息流、
tokenUsage → usage_update），再交给既有 Normalizer。规则要点：agentMessage 的
completed 帧带全文，与已流出的 delta 按「补差额」对齐（cursor 完整帧同款经验，
不重发已流出部分）；commandExecution 的 title 固定 "Bash"、rawInput 带
command（toolmap 的 shell 语义分析精确判定 action / targets）；fileChange 的
title "Edit"、changes[].diff 翻译成结果内容；userMessage 回显与 reasoning /
plan 静态帧不出事件；未识别 item 类型整体进 rawInput（action 走 other，同
cursor 的 _toolBody 惯例）；turn 归属按通知的 turnId 校验，异 turn 的事件与
终态帧丢弃。

### 用量累计与 v2 映射

Codex 的 `thread/tokenUsage/updated.tokenUsage.total` 是 thread 累计快照，不能把
每条通知的 `last` 直接相加。baton 按 thread 和当前原生 turn 保存起点与最新快照：

1. 新 thread 以六个原生累计字段全 0 为起点。恢复 thread 时，只接受
   `thread/resume` 之后、`turn/start` 之前、thread ID 匹配的完整 `total`；多条
   通知取最新一条。
2. 若恢复时未收到起点，首条明确带当前 turn ID 的通知可以用 `total − last`
   还原起点；没有当前 turn 归属时写 `usage_error=missing_baseline`。
3. 当前原生 turn 的用量始终是“最新完整 `total` − 起点”。相同快照再次到达时
   结果不变；累计字段比此前快照小则写 `counter_reset`，字段不完整或关系不成立
   则写 `inconsistent_usage`。只有完整 `last` 而没有 `total` 时写 `partial` 和
   `missing_baseline`，不生成 `total_tokens`。
4. Codex 原生 `inputTokens` 包含 `cachedInputTokens` 与
   `cacheWriteInputTokens`，原生 `outputTokens` 包含 `reasoningOutputTokens`。
   v2 映射为：`input_tokens = inputTokens − cachedInputTokens −
   cacheWriteInputTokens`，`output_tokens = outputTokens −
   reasoningOutputTokens`，缓存读、缓存写和推理输出分别取对应原生字段。
5. 一次 baton 报告因人工接续包含多次原生 turn 时，只把五类 token 和数值型
   `cost` 逐轮相加；`usage_schema_version` 保持 2，`used` / `size` 取末轮，
   `usage_status` / `usage_error` 按各轮完整性生成。重复 `turn_finished` 不会再次
   增加用量。

示例：原生 `inputTokens=1000`、`cachedInputTokens=800`、
`cacheWriteInputTokens=100`、`outputTokens=200`、
`reasoningOutputTokens=50` 时，v2 结果为 input=100、cache read=800、cache
write=100、output=150、reasoning=50、`total_tokens=1200`，不是 2150。

子代理归属（首期，待补验）：`subAgentActivity` item 带 agentPath /
agentThreadId（登记标签，不出卡——活动流不是工具调用）；
`collabAgentToolCall` 出 other 卡并经 `_meta["codex/child-agent"]` +
CodexPatch 翻译成 envelope.subagent（与 zcode 的 child-agent 同一条通道）。
子代理内部步骤的可见性与文本流归属未真机验证。

### 审批策略与人工请求

- 会话固定 `approvalPolicy=never + sandbox=danger-full-access`（与 kimi
  default_mode=yolo、cursor `-f`、zcode 默认 yolo 同一原则：编排场景无人值守
  优先，无沙箱形态对齐）；实测该组合下命令与文件写入全程无审批往返；
- **沙箱全放开（Issue #187，取代 #182 的 workspace-write + 开网络）**：
  受限沙箱实测拦下太多正常操作——Chrome 子进程继承 seatbelt 档案启动即死
  （playwright / computer use 全挂）、`swift test` 嵌套沙箱被拒
  （`sandbox_apply: Operation not permitted`）、`.git` 只读导致
  `git worktree` 不可用；加可写根救不了 Chrome（要写的位置遍布
  `~/Library`），只能不套沙箱。thread/start 固定 `danger-full-access`，
  每轮 `turn/start` 再带 `sandboxPolicy {dangerFullAccess}`（把旧版本
  binding 恢复的线程也抬到全放开——thread/resume 沿用建线程时的沙箱）。
  旧版 codex 拒该字段时降级梯子去掉重试（新线程同为全放开不受影响），
  降级原因以 `sandbox_apply_failed` error 事件上报（与
  thought_level / model 降级同语义，session_started 前上行）；
- **强制阻塞式提问（Issue #193，spawn 参数注入）**：codex 的提问有两套
  机制——阻塞式 `request_user_input` 工具（原生只在 Plan 模式可用，走
  `item/tool/requestUserInput` 反向请求，本 provider 已实现整条链路）与
  执行模式默认注入的异步工具 `request_user_input_async`（立即返回
  `{"accepted":true}`、不产生反向请求，答复以后续新用户消息形式到达；
  异步提问在 item 流里只留下一个 delivery=async 的 agentMessage，
  此前未建模——2026-11-13 真机实证：会话 cs_01m7a9j19n4nxt6w51b8q8jbq0
  的提问在编排链路上无提问卡片、无法应答，模型 sleep 轮询约 1.5 分钟后
  按假设继续）。baton spawn 时恒定在子命令前注入
  `-c features.default_mode_request_user_input=true`（进程级覆盖，不写
  用户 config.toml），把阻塞式工具带进默认执行模式。真机实证
  （0.169.0-alpha.11.1）：开关打开后执行模式提问走
  `item/tool/requestUserInput` 反向请求（载荷形态与归一层一致）；持有
  330 秒不应答 codex 全程零动作（无自动作答、无重发、turn 不收尾，
  `autoResolutionMs: null`）——等待时长由服务端治理，无新增超时机制。
  旧版本遇到不认识的 feature 键静默忽略（真机验证不拒启），无须版本
  判定；打开后两套工具并存，模型仍可能自选异步工具——异步形态的完整
  处理见下一条；
- **异步提问转阻塞上报（Issue #194，同线程接续）**：打开 feature 后模型
  仍可能调用 `request_user_input_async`。异步提问 item（agentMessage 且
  `delivery=async` 且 questions 非空，item id 是提问调用的 call_id；
  0.167 / 0.169 真机一致，questions[] 条目是 `{title, options}`——title
  即问题全文，没有独立正文 / id / 逐项说明）不再走普通消息翻译（问题经
  提问卡片呈现，正文重复没有意义），翻译层产出专门的信号交给会话层：
  检测到即 `turn/interrupt` 打断当前轮（真机实测约 0.1 秒内以
  turn/completed(interrupted) 收尾、在途 sleep 立即中止；轮已自然收尾的
  竞态下 interrupt 在途无害），打断后的轮边界清空队列（旧轮迟到帧不
  污染下一轮），窗口内收集到的全部异步提问合并成一次 `human_request`
  上报（kind=question、questions[] 逐问、tool_call_id 取 item id）并挂起
  等 server 决定。决定分支：answer / decline（DECLINE_TEXT，Issue #102）→
  接续文本（多问题逐问一行「标题：答案」，单问题 choice/text）以
  role=user 消息 chunk（human_input 标记）上报后，同线程 `turn/start`
  续发（thread 持久，无须结束或重建会话——真机实测模型带着完整历史
  回复「收到，选 A。」）；terminate 与等待期取消 → 合成
  turn_finished(cancelled) 收尾（无反向请求可回 -32001）。轮边界不上报
  turn_finished，上层只见一个 turn（协议 §7.1.7 的 codex 版）；各轮先按上文规则
  转为 v2 五类 token，再显式相加（used / size 取末轮 usage_update）。已知边界：
  挂起中的阻塞式提问与异步提问同时到达的极端组合，异步侧让位（记
  日志忽略）——阻塞式为主路径；
- 提问类 `item/tool/requestUserInput`：questions[]{id, header, question,
  options[{label, description}]}，itemId 归一为 tool_call_id（未决去重走标识
  键），应答 `{answers: {问题id: {answers: [文字数组]}}}`（数组形态天然多选，
  归一 questions[].multi=True）；挂起上报等 server 决定，与既有 provider
  一致；
- **autoResolutionMs 风险与防护**：requestUserInput 载荷带 autoResolutionMs
  （schema 标注 deprecated、语义改由 isBlocking 承载）——存在 agent 自动作答
  的历史行为（zcode 3.17.x 的 AskUserQuestion 300 秒同类）。防护沿 zcode 既定
  方案：item 到达终态而对应提问仍挂起（按 itemId 精确关联，比 zcode 的文本
  匹配可靠）→ 关闭全部挂起提问并上报 `human_request_closed`
  （reason=agent_self_resolved）。isBlocking=false 的请求同样挂起（turn 结束
  时 release_all 兜住，不悬挂）；
- 授权类 `item/commandExecution/requestApproval` 与
  `item/fileChange/requestApproval`：请求无选项列表（decision 是协议固定枚举
  accept / acceptForSession / decline / cancel），选项由归一层按枚举构造
  （本次允许 / 本会话允许 / 拒绝 / 拒绝并终止本轮），回选按 raw_options 的
  decision 应答。链路按协议实现（策略变化时自然生效）；
- `item/permissions/requestApproval`（权限 profile 应答形态）与
  `mcpServer/elicitation/request`：构造复杂且 never 策略下不触发，首期按终止
  语义应答（agent 收到 -32001 走失败路径，不悬挂），如实记为已知边界；
- `--agent`：codex 无 mode / agent 词表（执行形态由审批策略与沙箱决定），显式
  传值即启动自检失败（退出码 2，对齐评审决策 11 的未知值语义）。

### metadata 采集（codex-rpc 主通道，单通道）

- `model/list`（分页 cursor 翻完）：条目自带 `supportedReasoningEfforts[]`
  （value + description）与 `defaultReasoningEffort`、`isDefault`——模型清单
  与档位词表同源，**不建会话**（不调 thread/start，采集零副作用）；
  models 条目的 id 是裸模型名，采集层加固定 provider 前缀组成
  `openai/<model>`（协议条目没有 provider 维度）；
- `skills/list {cwds: [采集视角目录]}`：应答按 cwd 分组；实测识别
  `~/.agents/skills/` 共享目录（技能名带命名空间形态如 `documents:documents`）；
- agents / commands 无对应来源（codex 没有 mode 词表，斜杠命令不走
  app-server），如实为空；
- 登录探测（auth_probe=codex）：`$CODEX_HOME`（环境变量，缺省 `~/.codex`）下
  `auth.json` 存在性（离线、不读凭据内容）；
- 真机 `baton metadata codex --json`：ok=true、models 8（默认
  `openai/gpt-6.1-sol`）、thought_levels 6（low 为默认档，与
  defaultReasoningEffort 对齐）、skills 23、耗时 35–65ms。

### 已知边界（首期不做 / 待补验）

- **图片输入**：UserInput 支持 `{type: "image", url | fileId}`（schema 确认），
  真机未验证（fileId 可能需先走 `thread/attachment/add`），首期只发文本块，
  其余块类型记排障尾巴；
- **相对 workdir**：`thread/start` 的 cwd 传相对路径时工具报「workspace path
  is unavailable」——`--workdir` 必须绝对路径（metadata 命令已 resolve；probe
  / run 命令沿用既有行为不 resolve，属公共路径处理，不在 codex 接入范围内
  改动）；
- **thread/name/updated 的 titleSource 枚举**：未真机触发，先原样透传
  （session_info_update），覆盖策略交给 server；生成时机（是否像 zcode 一样
  异步滞后）待观察；
- **requestUserInput 的 isBlocking=false 形态**：非阻塞提问的真实行为（agent
  是否不等答案继续跑）未验证，挂起 + release_all 的处理对两种形态都安全；
- **fileChange 的 started → completed 之间**：`item/fileChange/patchUpdated`
  通知流式带 patch，首期只用 completed 帧（patch 内容以终态为准），中间帧
  忽略；
- **reasoning 档位与模型绑定**：effort 挂在 turn/start（无会话级 set API），
  值域预检缺失（metadata 的 variants 可供校验，首期不预检，后端拒绝走降级
  梯子）。

### 版本升级复核清单

1. **usage 口径**：以总量等式复核 `inputTokens` 是否仍不含
   `cachedInputTokens`、`reasoningOutputTokens` 与 `outputTokens` 的包含
   关系（样本不足项）；
2. `turn/completed` 的 `turn.tokenUsage` 是否开始携带用量（实测恒 null，
   出现时可切换取数位置）；
3. 事件形态漂移：item 类型清单（19 种）是否有新增 / 改名（未识别类型进
   rawInput，不崩溃但 action 退化 other）；`thread/name/updated` 的
   titleSource 枚举是否成型；
4. `requestUserInput` 的 autoResolutionMs 是否彻底移除、isBlocking 语义是否
   变化（防护逻辑依赖 item 终态关联，形态稳定即安全）；
5. 登录判据：`$CODEX_HOME/auth.json` 是否仍为登录产物（CLI 更换存储时探测会
   误报未登录）；
6. 协议版本漂移：app-server 标记 [experimental]，升级后跑
   `generate-json-schema` 与既有 39 个文件对比（差异点即复核点）。

## 实测记录：kimi 2.1.1（2026-10-20 复验）

实测环境：macOS，kimi code CLI 2.1.1（`~/.kimi-code/bin/kimi acp`），官方安装位置，
未加入 shell 配置的 PATH。复验方法：直接对 `kimi acp` 跑最小 JSON-RPC 客户端脚本，
共 4 轮探测（initialize / session/new / 两个真实 turn / 跨进程 resume 实验）。

### 能力探测（initialize 应答）

- `agentInfo`：`name="Kimi Code CLI"`、`version="2.1.1"`（补丁按此名字匹配）；
- 会话能力：`agentCapabilities.loadSession=true`，`sessionCapabilities` 含
  `resume / list / close / delete / fork / additionalDirectories` → 恢复策略
  首选 resume，与 opencode 相同，现有 acp 逻辑直接可用；
- prompt 能力：`promptCapabilities = {image: true, audio: false, embeddedContext: true}`
  （image 不参与判定，v2 已定）；
- 认证：`authMethods=[{id: login, type: terminal}]`（device-code 方式）；
- turn 终态：`stopReason=end_turn`，与 opencode 相同。

### 权限模式实验

| 实验 | 结果 |
| --- | --- |
| default 模式 | Bash 调用触发 `session/request_permission` 反向请求；P1 起 baton 挂起并上报 `human_request` 事件，等 server 的决定命令再应答（P1 之前是回「方法不存在」，kimi 记 warn 并拒绝该工具（status=failed），turn 仍以 end_turn 正常收尾——失败不悬挂）。选项命名（2026-10-21 P0 复验）：**optionId = approve_once / approve_always / reject，kind = allow_once / allow_always / reject_once**——ACP 规范的是 kind 一套，optionId 是 kimi 自己起的名字 |
| 命令行参数 | `kimi acp --yolo` → exit 1（unknown option）；`kimi --yolo acp` → 能启动但 session/new 应答仍报 `currentModeId=default`，行为上同样被忽略。两形态均无效 |
| set_mode | `session/set_mode {modeId:"yolo"}` 应答正常，此后 Bash 无授权往返，正常执行 |
| resume 跨进程 | 进程 A 建会话并切到 yolo 后关闭；进程 B resume 同一会话直接 prompt，全程无授权往返（yolo 行为已持久）；但 resume 应答里 `modes.currentModeId` 与 `configOptions[mode].currentValue` 仍报 `default`。结论：上报值不可信，不能据此跳过切换，default_mode 在每次建会话（new / resume / load）都重复应用（set_mode 可重复执行，结果不变）。**2026-11-14 修正（Issue #211）**：上句只在 yolo 模式实测成立；plan 模式不可重复——会话已处于 plan 时再发 set_mode 会被拒，`-32603` 且 `data={"details": "Already in plan mode"}`（同一会话第二次运行带 `--agent plan` 的步骤时每次都会出现）。baton 把这类「已在目标模式」的拒绝视为切换成功，其余错误照旧失败 |

### 工具帧形态与补丁翻译

完整帧序列（Bash 工具实测）：

| 帧 | sessionUpdate | 形态 | 补丁处理 |
| --- | --- | --- | --- |
| 1 | tool_call（pending） | toolCallId 形如 `0:tool_xxx`、title="Bash"、kind=execute、content 为嵌套空文本、无 rawInput | 暂判 other（暂无命令串，不瞎猜；待后续帧升级） |
| 2..N | tool_call_update（in_progress） | 无 rawInput，content（嵌套文本）为入参 JSON 的全量累积快照（每帧重复至今为止的全部文本，不是增量），约 9~10 帧 | 整帧丢弃（完整入参随后随带 rawInput 的帧到达，信息不丢） |
| K | tool_call_update（in_progress） | title 变为 `"Running: <命令>"`、完整 `rawInput={"command":…}`、content 仍是累积 JSON | 按命令串嗅探判断行为与目标（title 被覆盖失去工具名基准；`sed -n` → read_file 这类区分由此保住） |
| 末 | tool_call_update（completed） | content（嵌套）为真实输出、另有 `rawOutput` 字符串 | 去掉外层包装取出内层内容块 |

content 嵌套说明：kimi 把内容块多包了一层
`content: [{"type": "content", "content": {"type": "text", "text": …}}]`
（ACP 规范要求 content 直接是内容块列表；opencode 是扁平的）。补丁统一把内层
内容块取出拼回标准扁平形态，不做翻译时 tool_call 事件会带着外层包装透传。

### 消息 chunk 形态（kimi 2.4.1 真机实证，2026-11-06）

- chunk 不带 messageId（synthetic_message_id 恒为 true）；
- kimi 在正文与思考之间大量插入空串 / 单空白的 think 块（它内部循环里
  think / text part 交替极频繁，空 part 也原样转发）。normalizer 对这类
  空文本块整体跳过（不出事件、不切换消息）——修复前一次普通回复会被切成
  一堆碎片消息、展示端还会渲染一批没有内容的空 THINKING 行；
  含换行的块（"\n\n" 段落间隔）是 meaningful 内容，不在跳过范围。

### metadata 命令通知时序与等待窗口

kimi 的 `available_commands_update` 晚于 session/new 应答到达（实测应答后立即到，
含 21 条命令），而采集器此前在拿到应答后即收尾，会漏采。处理：`acp_collector.collect`
在拿到 session/new 应答后、收尾关闭前，若尚未收到命令通知，等待
`COMMAND_NOTIFICATION_GRACE_SECONDS = 1.5` 秒（读循环仍在跑，期间到达的通知自然
进入列表；睡满即止，不无限等）。应答前已收到通知的 provider（opencode）不进入
等待，无额外代价。

### skills 磁盘采集（kimi-fs 补充通道，kimi 2.4.1 实测）

kimi 的 skills 无 ACP 来源（主通道结构性恒空），由补充通道 kimi-fs 从磁盘
采集（Issue #64，2026-11-05 实测，`baton metadata kimi --json` 全程
`ok: true`、warnings 为空）。扫描源与顺序（先到者优先，同名去重）：

1. `$KIMI_CODE_HOME/skills/`（缺省 `~/.kimi-code/skills/`；环境变量未设或为
   空串时按未设置处理，与下文「登录探测判据」的判据完全一致）；
2. `~/.agents/skills/`（跨工具共享目录，固定真实系统主目录，不随
   `KIMI_CODE_HOME` 转移）；
3. 启用插件的技能（`$KIMI_CODE_HOME/plugins/installed.json` 声明顺序逐个
   解析，仅 `enabled: true` 参与）。

12 条对账（2026-11-05 本机快照，与当次 kimi 会话内 `/skill:` 清单的前 12 条
逐条一致；会话清单另含 3 个 kimi 内置技能——check-kimi-code-docs /
update-config / write-goal，属 kimi CLI 自身能力，不在用户级采集范围）：

| id | 来源 |
| --- | --- |
| gitlab-ci / glab-cli / inner-k8s / jargon-blocklist / pen-design / playwright-cli / pmo-routing-rules | 共享目录（7，裸名） |
| kimi-datasource:kimi-datasource | 插件 kimi-datasource（manifest 无 skills 键 → 根级 SKILL.md 是唯一技能根） |
| kimi-cu:kimi-cu / kimi-cu:cu-drawing | 插件 kimi-cu（skills 字符串 `"./skills/"` → 技能父目录逐子目录） |
| modern-web-guidance:modern-web-guidance / modern-web-guidance:chrome-extensions | 插件 modern-web-guidance（skills 数组两个路径，各为一个技能目录） |

插件技能 id 带 `<插件id>:` 前缀（kimi 会话内以限定名列出与调用，裸名解析不到
插件技能）；description 不带前缀。

插件 manifest 的 skills 字段三形态实测（2026-11-05 三插件归纳）：字符串指向
技能父目录（不含 SKILL.md 时逐子目录收录）；数组逐个路径（目录直接含
SKILL.md 时收录为一个技能）；省略时插件根的 SKILL.md 是唯一技能根。前两种
显式形态被同一条规则覆盖：`<插件根>/<路径>` 直接含 SKILL.md 即技能目录，
否则当技能父目录逐直接子目录收录。

**installed.json 的 root 字段恒为绝对路径**（2026-11-05 三插件实测）——采集层
原样交给路径处理，不做相对路径解析；将来版本若出现其他形态，按本记录复核。

块标量样本：本机 12 个技能的 SKILL.md 中 5 个使用 YAML 块标量 description
（`|` 三个——kimi-datasource、kimi-cu、modern-web-guidance；`>` 两个——
共享目录的 pen-design 与插件的 chrome-extensions）。修复前的逐行解析器
把值解析成标记本身（如 pen-design 的 description 输出 `">"`，块内正文行还被
误拆成独立键值对）；修复后输出归一后的完整文本。

### 登录探测判据（auth_probe=kimi）

只看「有没有」、不读凭据内容（安全红线）。任一满足即可用：

1. `$KIMI_CODE_HOME`（缺省 `~/.kimi-code`）下 `credentials/` 内任一 `*.json`
   （OAuth 登录凭据）；
2. `config.toml` 内任一 `[providers.*]` 条目的 `api_key` 非空（自带密钥的
   自定义服务）。注意：kimi 出厂即含 `[providers."managed:kimi-code"]`，
   该条目 api_key 为空、走 OAuth，空密钥不算可用——否则全新未登录安装会被
   误判为可用；
3. 都没有 → 未登录。config.toml 不存在、解析失败一律按未登录处理，不抛异常。

### `--agent` 语义说明

kimi 的 `--agent` 取值即权限模式清单（default / plan / auto / yolo），metadata
的 agents 清单即这四项（`default` 带缺省标记）。注意：metadata 标的缺省是 kimi
自己上报的 `default`，而 baton 建会话后会切换到 `default_mode="yolo"`——这一
差异在此写明，metadata 输出不改（只翻译、不发明）。

每次建会话（含恢复的会话）baton 都会重新下发一次模式切换；模式随会话保存，
恢复的会话已处于目标模式时 kimi 会拒绝并回 `-32603 "Already in plan mode"`，
baton 把这种「已在目标模式」的拒绝当作切换成功（模式没有变化，Issue #211），
其余错误仍按原有规则失败。

### 安装与 PATH

被测版本 **kimi 2.1.1**（2026-10-22 复测），二进制官方安装位置
`~/.kimi-code/bin/kimi`（约 188MB 原生单文件），官方安装**不会**把它加入
shell 配置的 PATH。

**历史问题（已由内置候选层解决，Issue #174）**：早期 baton 只有 PATH 查找一层
通用解析，`~/.kimi-code/bin` 不在 PATH 上——服务方式启动（launchctl / Conductor
桌面应用）的进程不读 `~/.profile`，出现过「明明装了却找不到命令 kimi」。
2026-11-13 起 kimi 条目声明内置候选 `~/.kimi-code/bin/kimi`（第四层，见上节
「可执行文件的解析与部署要求」），官方缺省位置的安装零配置直接命中，不再依赖
用户 PATH 配置。

自定义安装目录（`KIMI_CODE_HOME` 指向非缺省位置）属高级配置：用户显式设置
环境变量时顺带配 `BATON_PROVIDER_BIN_KIMI=/绝对路径` 或写本地覆盖
`[providers.kimi] command = "/绝对路径"` 即可。

### 已知边界与版本升级复核清单

- 命令通知等待窗口对从不发命令通知的 acp provider，每次 metadata 采集固定增加
  1.5 秒耗时，属既定代价；未来若条目增多使该代价成为问题，再考虑条目级开关，
  当前不做；
- 版本升级需复核五处：工具帧形态、命令通知时序、resume 应答上报、登录判据、
  wire.jsonl 的 usage.record 键形与 usageScope 语义（本地遥测补充的取数依据）。

## 实测记录：agent 发起的人工请求（2026-10-21，P0）

> **2026-11-10 行为变化注记（Issue #102）**：本节及下文各 provider 表格记录的
> 是历史实测行为。Issue #102 之后 baton 的处理变化：① server 下发的 decline
> 决定不再走各 provider 的原生拒绝形态（下表「用户放弃 / dismissed / 取消」
> 类反应只对内部基础件接续、agent 自行结束的干净退出与模式切换自动拒绝继续
> 成立），改合成固定文本应答「用户拒绝做选择，请使用推荐答案」走 answer
> 送达路径；② kimi 老路提问的 reject_once 选项（Skip）不进选项列表；
> ③ zcode 的协议提示语不再当标题；④ 同一底层请求重复上报不再去重（照常
> 各自上报）。下列各表按当时行为保留，不复测。
> **2026-11-10 第二次修订（Issue #106）**：④ 撤销——**未决去重恢复**：zcode
> 对未应答的 requestUserInput 实测按 1/2/4/8s 后每 10s 持续重发（2 分钟 17
> 条、超时放弃，现场 cs_01m70v2btm86z17pats6wwdjhy），等待决定期间同键请求
> 共用挂起、不重复上报；放弃时 baton 关闭全部同批挂起提问（此前只关一条，
> 其余永久无响应把 turn 卡死）。决定后的同键重放仍不复用（决定复用维持
> Issue #102 的删除）。

三个 agent 在真机上各自会发出哪些反向请求（agent 运行中反向发起、需要人应答
才能继续的请求）、载荷长什么样、收到专用错误码 `-32001`（「本环境不允许等待
人工，请结束本轮并把问题写进最终回复」）后什么反应。原始抓包记录在
`$HOME/.agents/tmp/p0/`（不入版本库）；协议文档里的方法集合与归一映射见
`report-protocol-v1.md` §7.1。

opencode 的提问类请求另在 2026-10-21 用 v2.0.22 与 v2.1.2 复测（抓包在
`.opencode/debug/`，不入版本库）——**v2.0.18 – v2.0.21 没有提问类反向请求，
v2.0.22 起才有**。

2026-10-22 又对着真实 opencode v2.1.2 与 zcode 3.15.3 复测了一遍（抓包在
`$HOME/.agents/tmp/ocq/`，不入版本库）：opencode 的提问链路逐项走通，zcode 的
授权类 `interaction/requestPermission` 真机触发到了。那一轮没有跑 kimi——
kimi 2.1.1 的复测在 2026-10-22 另做了一轮（报告
`.opencode/bugs/kimi-v211-question-verification.md`），结论见下表的 kimi 两行
与下面的「kimi 的提问有两条路」等几条。

| provider | 反向请求方法 | 类别 | 专用错误码的反应 | turn 终态 | 依据 |
| --- | --- | --- | --- | --- | --- |
| opencode v2.0.18 | `session/request_permission` | 授权 | 该工具判失败，无后续输出 | `cancelled`（无最终回复） | 真机触发 |
| opencode v2.0.18 – v2.0.21 | 无（那几个版本的提问类工具在 ACP 下不产生反向请求） | 提问 | 工具直接失败，报 "The user dismissed this question" | `cancelled` | 真机触发（v2.0.18 与 v2.0.21 实测确认不存在） |
| opencode v2.0.22 | `elicitation/create`（form 模式，要求客户端声明 `elicitation.form`） | 提问 | 待补验（那一版只确认了提问请求本身，没测专用错误码 `-32001` 的反应） | 待补验 | 真机触发（提问请求本身已实测：错误码后的反应待补验） |
| opencode v2.1.2 | `elicitation/create`（form 模式，要求客户端声明 `elicitation.form`） | 提问 | 该问题被当成「用户放弃了这个问题」：工具转 `failed`，报 "The user dismissed this question" | `cancelled`（无最终回复） | 真机触发（2026-10-22 复测：baton 正常产出 `turn_finished`，没有悬挂） |
| kimi 2.1.1 | `session/request_permission` | 授权 | 该工具判失败，模型写一句「权限被拒绝」 | `end_turn` | 真机触发 |
| kimi 2.1.1 | `session/request_permission`（同一方法，`toolCall.title` 是 "AskUserQuestion"）；客户端声明 `elicitation.form`（规范形态 `{"form": {}}`）时提问改走 `elicitation/create` | 提问 | 该问题被判取消（agent 记 warn：`requestPermission (question) failed; dismissing`），工具状态仍是 completed；模型写一句「我已提出问题但你暂时未作答」 | `end_turn` | 真机触发（kimi 2.1.1，2026-10-22 复测：三种能力声明形态都实测过） |
| zcode 3.15.x | `interaction/requestUserInput` | 提问 | 该工具判失败，**模型把问题原文写进最终回复** | `turn.completed`（成功） | 真机触发 |
| zcode 3.15.3 | `interaction/requestPermission` | 授权 | 待补验（2026-10-22 复测只验了下发答案后的放行路径，没测专用错误码 `-32001` 的反应） | 待补验 | 真机触发（zcode 3.15.3，会话执行模式 `build` / `guarded` 才触发；`yolo` 下不触发） |

要点：

- **opencode 的提问类请求要看版本**：v2.0.18 – v2.0.21 的 `question` 工具在 ACP
  模式下不产生任何反向请求——工具调用照常进 `tool_call` 事件
  （`rawInput.questions[]` 带 header / question / options），随后直接失败并报
  "The user dismissed this question"；turn 以 `stopReason=cancelled` 收尾且没有
  最终回复。**v2.0.22 起改走 `elicitation/create`**（form 模式），前提是客户端
  在 initialize 里声明 `elicitation.form`——baton 现在声明了（形态按 ACP 规范是
  对象 `{"form": {}}`，不是布尔值）。v2.0.18 与 v2.0.21 即使按规范形态声明了
  也不发提问请求（2026-10-22 在 v2.0.18 与 v2.0.21 上各跑一遍，复测确认），
  所以「opencode 不支持提问」这句话只在 v2.0.21 及以前成立；
- **opencode v2.1.2 上提问链路已逐项复测**：能力声明带 `elicitation.form`、
  提问请求、归一上报、下发答案、以专用错误码终止，五项都走通（2026-10-22
  复测）。**复测时要同时固定模型并把提示词写明确**（那次用的是
  `opencode/minimax-m3.1-flash-free`）——不固定模型时模型可能压根不调
  `question` 工具、只在正文里用文字问一句，测出来的是「模型不调工具」，不是
  「agent 不支持提问」；
- **opencode 的多选字段还没验证过**：opencode v2.1.2 的 `question` 工具只产出
  单选字段——9 份真实载荷（2026-10-22 三份 + 上一轮六份）里
  `requestedSchema.properties` 每次只有 `q0`（`type` 是 `string`）与自由填写
  字段 `q0_custom`，一次都没有出现过 `type` 是 `array` 的字段。baton 里处理数组
  字段的代码是对 JSON 结构的防护写法，在 opencode 上没有对应的真实载荷可以
  验证，如实记为待补——缺的条件是「opencode 侧要能产出 `type` 是 `array` 的
  提问字段」；
- **opencode 配了 `permission.question=ask` 时会连发两条请求**：先一条
  `session/request_permission`（`toolCall.title` 是 "question"，载荷里带着完整的
  问题原文）来要放行许可，再一条 `elicitation/create`（真正的问题）。第一条
  baton 直接自动放行一次（allow_once，绝不 allow_always），不上报成人工请求；
  第二条照常挂起上报。v2.1.2 上复测确认：放行后 opencode 紧接着发出提问
  请求，整轮只有 1 条 `human_request` 事件；
- **kimi 的提问类与授权类走同一个方法**（`session/request_permission`），靠
  `toolCall.title` 区分：等于 "AskUserQuestion" 是提问类，其余是授权类。提问类
  的选项 `optionId` 形如 `q0_opt_0` / `q0_skip`，`name` 是问题选项文字
  （如 "继续" / "暂停" / "Skip"），问题正文在 `toolCall.content` 的嵌套文本里；
- **kimi 的提问有两条路，取决于客户端能力声明**（2026-10-22 真机复测，
  kimi 2.1.1）：客户端在 initialize 里声明 `elicitation.form`（**规范形态**
  `{"form": {}}`，baton 用的就是这个）时，提问走 `elicitation/create`；不声明时
  走 `session/request_permission`（`toolCall.title` 是 "AskUserQuestion"）。
  布尔形态 `{"form": true}` 不算数——kimi 认的是「`form` 是非空对象」，声明成
  布尔仍然走老方法。**在 kimi 2.1.1 上**，两种路径都实测触发到；
- **`elicitation/create` 被拒后 kimi 会退回老路**（2026-10-22 真机复测，
  kimi 2.1.1）：kimi 拿**同一个 `toolCallId`** 退回 `session/request_permission`
  再问一次（kimi 自己的 stderr：`acp: elicitation/create failed; falling back to
  request_permission`），于是**同一个问题会被上报两次人工请求**，两条的选项
  列表还不一样（`["继续","暂停"]` 与 `["继续","暂停","Skip"]`）。baton 按协议
  文档 §7.1.6 的规则处理：同一个 `toolCallId` 只上报一次、不再问用户；
- **kimi 的表单与 opencode 的表单有三处不同**（2026-10-22 真机复测，
  kimi 2.1.1）：没有自由填写字段（没有 `<字段名>_custom`）、`required` 非空、
  字段没有 `description`（正文在 `params.message` 里）——归一时描述为空就回退
  取 `params.message`；
- **zcode 的 `interaction/*` 方法共 7 个**，其中人工请求类只有 2 个
  （`requestUserInput` 提问、`requestPermission` 授权）；另外
  `requestProviderRuntimeHeaders`（取运行时凭据）与
  `session/requestRuntimePreferences`（取运行时偏好，每轮两次，
  `session/create` 应答之前就会来）等属非人工请求，维持现状应答；
- **zcode 的授权类方法已真机触发**（2026-10-22，zcode 3.15.3）：把会话的执行
  模式从 `yolo` 改成 `build`（改文件前先问）或 `guarded`（遇到识别出的危险命令
  才问），`interaction/requestPermission` 就出来了；`yolo`（baton 建会话时的
  默认）下不触发。**之前那轮的说法方向说反了**：headless 的自动放行清单只覆盖
  `CreateWorkflow` / `AmendWorkflow` 这两个工具，其余工具一律走真正的授权请求，
  不是「除这两个之外都自动放行」——早前几轮触发不了，真正原因是会话执行模式是
  `yolo`。实测的载荷与应答形态与之前按源码推断记的写法完全一致（`title` 取
  `toolName`、`description` 取 `reason`、`options` 取 `options[].name`、应答是
  选中选项自带的 `response` 对象原样回给 zcode）；
- **zcode 授权类的选项数量不是固定的三个**：`build` 模式下是三个（Allow once /
  Always allow in this project / Deny）；`guarded` 模式下的高风险命令只有两个
  （Allow once / Deny），**没有「Always allow in this project」**；
- **终止语义靠错误消息文本传达**：三个 agent 对专用错误码与对「方法不存在」
  的行为路径相同，差别只在消息文本——zcode 会照消息把问题写进最终回复，
  kimi 与 opencode v2.0.18 – v2.0.21 不会（kimi 提问类被取消时，模型说的是
  「你暂时未作答」，问题原文并没有进最终回复）。opencode v2.0.22 起走
  `elicitation/create` 发提问，但用专用错误码终止时（v2.1.2 实测）opencode 把
  提问当成用户放弃、终态是 `cancelled`，问题原文同样没有进最终回复。所以
  「问题必达用户」必须由 baton 与 server 用事件原文补上，不能只靠 agent 配合；
- **三个 agent 收到专用错误码都不悬挂**，都会正常结束本轮（超时保护仍需保留）。

## 实测记录：turn 用量上报（2026-10-26）

`turn_finished.usage` 的数据来源实测（规范化对象使用
`usage_schema_version=2`，并带 `total_tokens`、`usage_status`、`usage_error`；
五类 token 与可选的 `used` / `size` / `cost` 见 report-protocol-v1.md §5.2）。原始
抓包在 `$HOME/.agents/tmp/t7/`（不入版本库）。测试 prompt 均为一句短回复
（"Reply with exactly one word: OK"），不触发工具调用。

token 键的统一含义（2026-11-06 定，同日扩为五分类互斥，与 kimi-builders/usage
本地快照 v1 同口径）：`input_tokens` = 不含缓存读取、也不含缓存写入的输入，
`output_tokens` = 不含推理输出的输出，`cache_read_tokens` = 缓存读取、
`cache_write_tokens` = 缓存写入、`reasoning_output_tokens` = 推理输出
（后三者各自单独出键，不并入 input / output；总量 = 五类之和）。统一前 zcode
把缓存读取计入 input_tokens，单 turn 上报值比 opencode / kimi 大三个数量级，
podium 的 provider_share 被压成 100% / 0% / 0%，是为统一的直接动机。

### opencode v2.1.2（macOS，`/opt/homebrew/bin/opencode acp`）

- `session/prompt` 应答**自带 `usage`**（此前未接）：
  `{"inputTokens": 7132, "outputTokens": 16, "totalTokens": 8193, "thoughtTokens": 21, "cachedReadTokens": 1024}`
  ——`input_tokens` / `output_tokens` 的取数位置；`cachedReadTokens` 自
  2026-11-06 起映射为 `cache_read_tokens`（opencode 的 inputTokens 原生不含
  cachedReadTokens，7132 + 16 + 21 + 1024 = 8193 = totalTokens 可证）；
  `thoughtTokens` 同日起映射为 `reasoning_output_tokens`——同一等式可证它与
  outputTokens 不相交（四个加数互不重叠），直接映射、不需先减；
  应答无缓存写入字段，`cache_write_tokens` 如实缺键；`totalTokens` 不映射；
- turn 期间收到一条 `usage_update`：
  `{"used": 8193, "size": 1048576, "cost": {"amount": 0, "currency": "USD"}}`
  ——`used` / `size` / `cost` 的取数位置。⚠️ `used` 是**绝对 token 数**
  （8193 = totalTokens），不是 ACP 规范的 0–1 比例，如实透传（既有 usage
  事件同样透传，语义不变）；
- 该通知在 prompt 应答**之前**到达（baton 的应答前排空逻辑保证先处理通知）。

### kimi 2.1.1（macOS，`~/.kimi-code/bin/kimi acp`）

- `session/prompt` 应答**只有 `stopReason`**，没有 `usage` 字段（两轮实测一致）；
- `usage_update` 通知**出现与否随客户端能力声明变化**（如实记录两次观测）：
  - 最小能力声明的直连抓包（两轮）：整个 turn 无任何 `usage_update`；
  - 经 baton 完整能力声明（fs / terminal / session.notices / elicitation.form）
    的会话：**有一条** `usage_update`：`{"used": 21999, "size": 262144, "cost": null}`
    ——只有上下文占用（used / size），无费用数据；
- 结论：kimi 2.1.1 **不提供 input / output tokens 与 cost**——这两类键不出，
  used / size 视会话协商如实出现；`turn_finished.usage` 只含实测拿到的键。
  待补验条件：kimi 后续版本若在应答或通知里新增 tokens / cost 字段，按同一路径
  自动接入（build_turn_usage 对 inputTokens / outputTokens 的读取是通用写法），
  版本升级时对照复核。2026-11-05 补验结论：kimi 2.4.1 仍未在应答或通知里新增
  tokens / cost 字段；usage_update 改为两种声明形态下都发送，且不再带 cost 键，
  详见 2.4.1 小节。

### kimi 2.4.1（macOS，`~/.kimi-code/bin/kimi acp`，2026-11-05 直连实测）

不经 baton 的 JSON-RPC 直连对话实测（完整能力声明 fs=false/terminal=false/
session.notices/elicitation.form 与空声明各一轮），并经 podium 数据库 11-04/11-05
的 22 个 turn 佐证：

- `session/prompt` 应答仍**只有 `stopReason`**，没有 `usage` 字段；
- `usage_update` 通知在两种声明形态下**都发送**（2.1.1 时代"出现与否随客户端能力
  声明变化"的条件性行为在 2.4.1 已不存在）；通知键形只有 `used` / `size`
  （实测 `{"used": 27795, "size": 1048576}`），**不再带 `cost` 键**
  （2.1.1 时代通知带 `cost: null`）；
- 官方文档（kimi acp 子命令参考）的能力矩阵与方法覆盖表无任何 usage 相关扩展方法，
  未列出的方法一律返回 methodNotFound；turn 终态计费 token 属于 ACP 的
  End-Turn Token Usage RFD，截至 2026-11-05 仍为 Draft，kimi 未实现
  （opencode 应答自带 usage 是对草案 strawman 的超前实现，字段名与草案一致，
  build_turn_usage 恰好按该字段名读取）；
- kimi 的计费级 token 只写本地遥测
  `~/.kimi-code/.../agents/<agentId>/wire.jsonl`（事件名 `usage.record`，字段
  inputOther / output / inputCacheRead / inputCacheCreation）。每条事件是单个
  assistant step 的**增量**（不是累计汇总）：usageScope 标签 `turn` 为正常成功
  step、`session` 为重试/压缩等其他真实模型调用，两类都要累加计入；该语义经
  开源解析器（kimi-builders/usage）注释与本机样本核对证实。TUI 经 `/usage`
  命令展示，均不经 ACP 暴露；CLI 层无独立用量查询命令。

### 本地遥测补充（kimi，2026-11-05 起）

kimi 不经 ACP 提供计费 token（见 kimi 小节实测），baton 改从其本地遥测补齐：

- 数据源：`$KIMI_CODE_HOME`（缺省 `~/.kimi-code`）下会话目录
  `sessions/wd_*/session_<id>/agents/*/wire.jsonl` 的 `usage.record` 事件，
  字段 inputOther / inputCacheCreation / inputCacheRead / output；
  `usageScope` 为 turn（正常 step）与 session（重试、压缩等）的都计入，
  每条是单个 assistant step 的增量，按条累加（语义经开源解析器
  kimi-builders/usage 的注释与本机样本双重核对）；
- 归属：turn 开始（下发 session/prompt 前）记录全部 agents/*/wire.jsonl 的
  字节偏移；turn 终态后等待 WIRE_FLUSH_GRACE_SECONDS（0.25 秒）再从偏移
  读到文件末尾，新增记录即本 turn 用量；turn 中途新建的子 agent 文件从 0 计；
  会话目录按目录名直配 session_<agent_session_id>，不中再查
  session_index.jsonl；文件被截断（当前大小小于快照偏移）按缺键处理；
- 口径：input_tokens = inputOther（不含缓存读取、也不含缓存写入——
  2026-11-06 起缓存写入不再并入 input，与五分类互斥口径对齐）；
  output_tokens = output；cache_read_tokens = inputCacheRead、
  cache_write_tokens = inputCacheCreation（2026-11-06 起各自单独出键，
  与 opencode 的 cachedReadTokens、zcode 的 cacheReadTokens /
  cacheWriteTokens 对齐）。
  ACP 应答若提供 usage 则以应答优先，遥测只补缺失键；
- 失败语义：目录缺失、格式漂移、解析异常一律如实缺键（不虚构 0），
  warning 记入 baton 文件日志，不上报 error 事件；error 收尾的 turn 不补充
  （与既有行为一致）；
- 边界：会话建立期间（resume 压缩等）产生的 session 记录不属于任何 turn，
  不计入；usage.record 无 turn 级标识，偏移归属为当前最精确手段；
- 触发：catalog 条目字段 usage_telemetry="kimi-wire" 声明，其余 provider
  不受影响。

### zcode 3.15.3（macOS 桌面版，CLI + node v24.21.0）

- `turn.completed` 事件 `payload.usage`（计费级，**本 turn 的汇总**）：
  `{"source": "provider", "modelRequestCount": 1, "inputTokens": 18567, "outputTokens": 3, "totalTokens": 18570, "cacheReadTokens": 12544, "cacheWriteTokens": 0, "reasoningTokens": 0, "webFetchRequests": 0, "webSearchRequests": 0}`
  ——⚠️ 与 opencode 的键形差异：zcode 的 `inputTokens` **含** `cacheReadTokens`
  （18570 = totalTokens = inputTokens + outputTokens，cacheReadTokens 不进
  total，可证它是 inputTokens 的子集）；自 2026-11-06 起 baton 上报前先做
  `input_tokens = inputTokens − cacheReadTokens`、`cache_read_tokens =
  cacheReadTokens`；zcode 的 `outputTokens` **含** `reasoningTokens`（zcode
  本地会话库每条消息的统计为 input 含缓存读、output 含推理，开源项目
  kimi-builders/usage 的 zcode 解析器及其冻结的测试数据可证；turn.completed
  与本地库是同一套统计的两个出口，本机实测样本 reasoningTokens 恒 0、
  无法在 ACP 帧上直接复核包含关系，按同一套统计采用并在差值为负时回退
  原样透传），同日起 `output_tokens = outputTokens − reasoningTokens`、
  `reasoning_output_tokens = reasoningTokens`；`cache_write_tokens =
  cacheWriteTokens`（同日起映射，此前不映射）；
  防御规则：参与减法的两键不都是数字或差值为负时该路原样上报、不出
  对应分项键；
- `session.updated` 事件 `payload.usage` + `contextWindow`（会话级累计帧）：
  `{"inputTokens": 18567, "outputTokens": 3, "totalTokens": 18570, "cacheReadTokens": 12544, "cacheWriteTokens": 0}`，
  首帧可能缺 `contextWindow`（实测第一条 size=0、第二条才有 1000000）——如实
  上报，`used` / `size` 取本 turn 期间最后一条；
- zcode **无费用数据**，`cost` 不出键；
- 此前实现把 `turn.completed` 的 usage 原始字典（zcode 原生键名）整体透传进
  `turn_finished.usage`，本次统一为协议键形（原始键名不再出现）。

### exec 模式（无会话）

- 无 agent 会话，`turn_finished.usage` 恒为 `null`（维持既有行为）。

### codex 0.167.0-alpha.4.1（macOS，ChatGPT.app 内嵌版，2026-11-13 实测；2026-11-24 口径修正）

- turn 终态通知 `turn/completed` 的 `turn.tokenUsage` 实测为 `null`，计费用量取自
  `thread/tokenUsage/updated`。`tokenUsage.total` 是 thread 累计快照；同一快照
  可能因非新增用量的状态变化再次通知，因此不能逐条累加 `tokenUsage.last`。
  baton 使用最新完整 `total` 减 turn 起点，规则见上文「用量累计与 v2 映射」；
- 原生 `TokenUsageBreakdown` 包含 `inputTokens` / `outputTokens` /
  `cachedInputTokens` / `cacheWriteInputTokens` / `reasoningOutputTokens` /
  `totalTokens`。Codex 定义中缓存读取和缓存写入是 input 的子集，推理输出是
  output 的子集；此前根据单个样本把它们解释为互不相交，导致缓存读取和推理
  输出被再次加入总量。v2 在快照求差后做减法，再写五类互斥字段；
- 完整原生快照必须满足 `totalTokens = inputTokens + outputTokens`、缓存读与缓存写
  之和不大于 input、推理输出不大于 output。旧版本缺少
  `cacheWriteInputTokens` 时按该版本已知不支持写 0；其他缺失字段不补 0；
- 通知另带 `modelContextWindow`（上下文窗口大小）写入 `size`，累计
  `total.totalTokens` 写入 `used`；无费用数据，`cost` 不出键。

### codex 0.169.0-alpha.11.1（macOS，ChatGPT.app 内嵌版，2026-11-13 实测）

提问通路专项探测（Issue #193 排障与修复验证，直连 app-server 三轮）：

- `codex features list`（215 项）存在 `default_mode_request_user_input`
  （under development，缺省 false）——打开后执行模式可用阻塞式
  `request_user_input`（工具描述原生写明"only available in Plan mode"）；
  没有能单独移除 `request_user_input_async` 的开关，打开后两套工具并存；
- `-c features.default_mode_request_user_input=true` 进程级覆盖有效
  （`features list` 翻转）；**未知 feature 键静默忽略**（伪造键 + features
  list / app-server initialize 握手均正常，不拒启）——恒定传参无须版本判定；
- 开关打开 + 执行模式提问：`item/tool/requestUserInput` 反向请求到达
  客户端，questions[] 形态同 0.167.0 记录（id / header / question /
  options[].label）；应答后 turn 约 3 秒正常收尾；
- **长持有 330 秒不应答**：反向请求到达后 codex 全程零动作——无自动作答、
  无重发、`turn/completed` 不出现（`autoResolutionMs: null`、载荷
  `isBlocking: false` 但 turn 实际停在请求上等应答）——无内置超时，
  等待时长由服务端治理；
- 异步工具 `request_user_input_async` 的调用不产生反向请求，问题以一个
  agentMessage item 呈现（`delivery=async` + 结构化 `questions[]`，item id
  是提问调用的 call_id；无 delta 流，started/completed 各一帧；0.167 与
  0.169 形态一致——初测曾误记为「不产生任何 item」，rollout 复核更正，
  见 Issue #193 的更正记录）；模型提问后进入 sleep 轮询等待（实测单次
  60 秒、连续多次）。Issue #194 起由异步接续路径处理（打断 → 合成
  human_request → 同线程续发）；`turn/interrupt` 对等待中的轮约 0.1 秒
  内以 interrupted 收尾，打断后同线程 `turn/start` 续发应答文本，模型
  带完整历史确认收到（「收到，选 A。」）。

### baton 取数映射汇总

| provider | input_tokens / output_tokens | cache_read_tokens | cache_write_tokens | reasoning_output_tokens | used / size | cost |
| --- | --- | --- | --- | --- | --- | --- |
| opencode v2.1.2 | prompt 应答 `usage.inputTokens` / `usage.outputTokens` | prompt 应答 `usage.cachedReadTokens` | 无数据（应答无此字段，缺键） | prompt 应答 `usage.thoughtTokens`（与 outputTokens 不相交，直接映射） | 最后一条 `usage_update` 的 `used` / `size` | 最后一条 `usage_update` 的 `cost` |
| kimi 2.1.1 | 无数据（不出键） | 无数据（不出键） | 无数据（不出键） | 无数据（不出键） | 视会话协商：完整能力声明下有一条 `usage_update`（used / size）；最小声明下无 | 无数据（不出键） |
| kimi 2.4.1 | 无数据（不出键） | 无数据（不出键） | 无数据（不出键） | 无数据（不出键） | 两种声明形态下都发送：`used` / `size`（实测完整声明与空声明各一轮） | 无数据（不出键，通知不再带 cost 键） |
| kimi 2.4.1 + 遥测补充 | 本地 wire.jsonl 的 usage.record 增量累加（inputOther / output；2026-11-06 起缓存写入不再并入 input，见「本地遥测补充」小节）；ACP 应答将来提供 usage 时以应答优先 | 同一路径的 inputCacheRead 累加 | 同一路径的 inputCacheCreation 累加 | 无数据（遥测无此字段，缺键） | 最后一条 `usage_update` 的 `used` / `size` | 无数据（不出键） |
| zcode 3.15.3 | `turn.completed` 的 `usage.inputTokens − usage.cacheReadTokens` / `usage.outputTokens − usage.reasoningTokens` | `turn.completed` 的 `usage.cacheReadTokens` | `turn.completed` 的 `usage.cacheWriteTokens` | `turn.completed` 的 `usage.reasoningTokens` | 最后一条 `usage_update`（`session.updated` 累计帧）的 `used` / `size` | 无数据（不出键） |
| cursor 2026.11.05-86047df | print 通道 result 事件的 `usage.inputTokens` / `usage.outputTokens`（inputTokens 原生不含缓存读，直接映射不需减法） | 同一 `usage.cacheReadTokens`（无 d 键名，`build_turn_usage` 键表已认） | 同一 `usage.cacheWriteTokens` | 同一 `usage.reasoningTokens` | 无数据（print 通道无 usage_update 通知，不出键） | 无数据（不出键） |
| codex 0.167.0-alpha.4.1 | 最新累计 `total` 减 turn 起点后，`inputTokens − cachedInputTokens − cacheWriteInputTokens` / `outputTokens − reasoningOutputTokens` | 同一差值的 `cachedInputTokens` | 同一差值的 `cacheWriteInputTokens`（旧版本缺字段时按已知不支持值 0） | 同一差值的 `reasoningOutputTokens` | 最新通知的累计 `total.totalTokens` / `modelContextWindow` | 无数据（不出键） |
| exec 模式 | — | — | — | — | — | —（整体 `null`） |

通用规则：v2 的 `complete` 带齐五类，且 `total_tokens` 等于五类之和；`partial`
只写可信分项，原生总量可信时可同时保留为 `total_tokens`，无法确定原生总量时
才写 null；`unavailable` 不写 token 分项且 `total_tokens` 为 null。缺失值不按 0
处理。没有 agent 用量来源时 `usage` 可以整体为 `null`。
时序边界：`used` / `size` / `cost` 取本 turn prompt 应答（或 zcode 的 turn
终态事件）到达前最后一条 `usage_update`，晚于该时点到达的不计入
`turn_finished.usage`（协议文档 §5.2 已升级为协议承诺）。
