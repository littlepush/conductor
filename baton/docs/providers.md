# provider catalog 参考

> 状态：随阶段演进持续补全。本文记录内置 catalog 条目、兼容补丁指南与真机实测记录。

## 内置 catalog

| 条目 | mode | command | args | compat_patch | fidelity |
| --- | --- | --- | --- | --- | --- |
| opencode | acp | `opencode` | `["acp"]` | auto | full |

full access 说明（实测结论）：opencode 的 ACP 模式**无专用 full access flag**；
实测（v2.0.18，全局配置无 permission 键）bash / write / edit 全部直接执行，
全程无 `session/request_permission` 往返。若用户 opencode 配置启用了权限确认，
行为以该配置为准（baton 不支持授权往返，`request_permission` 会被回方法不存在，
agent 走失败路径）。

## 兼容补丁指南

- 补丁协议：见 `baton/src/baton/providers/acp/patches/__init__.py`（五钩子 +
  interpret_background）；原则「只翻译、不发明」；
- catalog 的 `compat_patch` 三态：`auto`（按 agentInfo.name 匹配，不区分大小写）/
  补丁名 / `none`（禁用补丁，仅退化到内置通用映射，不崩溃）；
- 四层映射优先级：补丁显式映射 → 内置 toolmap → ACP kind → other 兜底；
  action 非 other 即固定，targets 随新的完整 rawInput 快照重算（绝不回退）；
- 新补丁在 `PATCHES` 注册表登记后即可被 `auto` 发现。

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
