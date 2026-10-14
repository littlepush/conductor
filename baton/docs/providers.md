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
