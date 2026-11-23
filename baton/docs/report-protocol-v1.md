# baton 上报协议 v1（已冻结）

| 项目 | 内容 |
| --- | --- |
| 协议版本 | 1（`protocol` 字段恒为 1） |
| 状态 | **已冻结**（P6 定稿；2026-11-14（Issue #220 ACP 模式切换审批自动拒绝：§7.1.1 的例外从仅 zcode 扩展到 ACP——`session/request_permission` 的 `toolCall.title` 精确等于 `ExitPlanMode` 时（kimi 2.4.x 真机形态）在挂起之前直接按取消形态（§7.1.3 的 ACP 拒绝形态行）应答，不生成 request_id、不上报 human_request 事件，轨迹与 zcode 相同（baton 日志 + notice 事件）；`--decline-mode-switch` 生效范围从「仅 zcode」改为「zcode 与 acp」。协议仍为 1，只加行为说明不加键）；2026-11-14（Issue #194 codex 异步提问接续：新增 §7.1.8——codex 两套提问机制（阻塞式反向请求 + 异步 request_user_input_async 的 delivery=async item），异步形态由 baton 打断当前轮后合成既有 human_request 键形上报、决定后同线程 turn/start 续发、轮边界不上报 turn_finished（§7.1.7 的 codex 版），terminate 映射 cancelled 收尾；协议版本仍为 1，只加行为说明不加键）。baton 侧实现与本文件一一对应，server 侧按本文件实现）；2026-11-05 按「多问题请求被合并呈现且答案丢失」真实故障（会话 cs_01m6nhe07：zcode 一次 `interaction/requestUserInput` 带两个问题，归一时并成单问题，用户答了之后 zcode 丢弃 `content.answer`、AskUserQuestion 以 requires user answers 失败）的修复结论增补：§5.2 `human_request` 事件 data 增可选 `questions[]`（逐问条目）、§3 `human_request_resolve` 增可选 `answers`（逐问答案）、§7.1.2 / §7.1.3 补 zcode 多问题的归一与应答形态（`content.answers` 按问题正文映射），协议版本不变（只加键不删键，旧消费方按单问题退化呈现照常工作）；2026-11-05 按 zcode 子代理归属实测增补：§5.1 envelope `subagent` 字段与 §5.3 保证 9 写明 zcode 通道的归属来源（tool.updated 载荷的 `source="subagent"` / `agentId` 信号 + 生命周期帧登记标签，子代理文本流不转发），协议版本不变；2026-11-05 按「无法拒绝人工请求」真实故障（会话 cs_01m6nf733hj5h2gq44k23rfb73：zcode 对 ExitPlanMode 只发一个 `Approve` 选项，拒绝通路全链路缺失）的修复结论增补：§3 `human_request_resolve` 的 `action` 增取值 `decline`、§7.1.3 增拒绝形态表、§7.1.6 增「decline 不登记复用」，协议版本不变；2026-11-04 按 2026-11-04 长 turn 暂存溢出真实故障（会话 cs_01m6h09qgykqemk65a77amfmvk 的 turn 累计 9999 帧触及上限被放弃）的修复结论增补：§3 命令表新增 `ack` 写确认命令、`attach_ack` 增可选键 `last_event_id`、§6 由三机制扩为四机制（写确认 + 断线最小重叠补发取代全量暂存整体重发），协议版本不变；2026-10-21 按 P0 实测结论增补 §7.1（各 provider 人工请求的触发方法集合、载荷归一与应答形态、应答 agent 的专用错误码）；同日按 P1 实现增补 §3 命令表（`human_request_resolve`）与 §5.2 事件表（`human_request`，移除 `permission_request` 占位条目），协议版本不变；同日按 opencode 提问问题的排查结论修正 §7.1（opencode 的提问类方法改为 `elicitation/create`，并给 opencode 的结论补上版本号），协议版本不变；2026-10-22 按真机复测结论更正 §7.1（zcode 授权类改成真机触发并写明触发条件；opencode v2.1.2 的提问类错误码反应补上实测结论），协议版本不变；2026-10-22 按 kimi 2.1.1 复测结论增补：`human_request` 事件增 `tool_call_id` 字段（§5.2）、新增 §7.1.6（同一底层请求重复上报时的去重与决定复用）、§7.1.1 与 §7.1.2 补上 kimi 的两条提问路径与表单形态差异，协议版本不变；2026-10-22 按审阅意见把 §7.1.6 与设计决定 D-6 对齐（去重键写法与规则编号两处一致，补上 D-6 编号与决策记录出处），协议版本不变；2026-10-26 按 turn 用量真机实测结论给 §5.2 `turn_finished.usage` 加键（`input_tokens` / `output_tokens` 可选键，只加不删，向后兼容），协议版本不变；2026-11-03 按 Issue #51 的实施结论增补：§7.1.6 给没有 `tool_call_id` 的请求补文本替代键去重（zcode 被拒后重试同一问题不再被问第二次）、`human_request` 事件的 envelope `subagent` 字段可带子代理归属（能翻译出信号才带，其余如实 null），协议版本不变 |
| 权威性 | 本文件是 baton ↔ server 交互的唯一权威规范；与设计文档冲突时以本文件 + 代码为准 |
| 最后更新 | 2026-11-15 修订（Issue #237 工具帧同步抑制：§7.1.1 的例外补全——ExitPlanMode 的工具帧也不上报。审批被 `--decline-mode-switch` 自动拒绝后该调用永远不会再有终态帧，此前 `tool_call` 事件照常上报，呈现端出现一行永远 pending、plan 不可见的调用（现场 cs_01m7dvmn9aa73dr868vd3sqy6d 与 cs_01m7d8erpw4kke8snh9qg17bvx）。normalizer 按调用 id 整体忽略该调用的全部帧（首帧按 title 命中后登记，含不带 title 的 update 帧）：`tool_call` 事件不产生、`turn_finished.open_tool_calls` 不收录；抑制与开关无关（`=false` 人工审批照常上报 `human_request`，工具帧照常抑制——该请求本来就是不携带 plan 的固定文案盲批）。协议仍为 1，只改行为说明不改键形）。2026-11-14 修订（Issue #220 ACP 模式切换审批自动拒绝：§7.1.1 的例外从仅 zcode 扩展到 ACP——kimi 的 ExitPlanMode 走 `session/request_permission`，靠 `toolCall.title` 精确匹配识别（真机实测 kimi 2.4.x），拒绝形态为 ACP 规范的取消；`--decline-mode-switch` 生效范围改为 zcode 与 acp，§7.1.5 的 probe 说明同步。协议仍为 1，只改行为说明不改键形）。2026-11-11 修订（Issue #120 接续回填：§7.1.7 步骤 2 从「等第一个 ACP 轮自然收尾」改为「baton 登记接续文本后立即内部取消当前轮」——模型不再带着「用户未作答」的中间结论继续跑后续工作（现场 cs_01m749m2w75560h0bceaxantpc：等自然收尾的 3 分钟里模型按假设跑偏、用户取消把接续文本一并作废）；「失败与取消」补内部取消与用户取消的区分——内部取消照常注入接续文本，用户取消随时生效并覆盖内部取消。协议仍为 1，只改行为说明不改键形）。2026-11-10 第二次修订（Issue #106 回归修复，现场 cs_01m70v2btm86z17pats6wwdjhy）：① §7.1.6 恢复**未决去重**——zcode 对未应答的 requestUserInput 按 1/2/4/8s 后每 10s 持续重发（2 分钟 17 条后超时放弃），同键请求等待期间共用挂起、不重复上报、决定一起生效；② §7.1.6 / §7.1.5 补**放弃时全批关闭**——AskUserQuestion 终态到达时关闭全部挂起提问（此前只关最早一条，16 条残留把 turn 卡死），closed 事件取首条；③ **决定复用维持删除**（未被证伪，键随共享条目结束清除）。协议仍为 1，只改行为说明不改键形）。2026-11-10（Issue #102 ask question 链路重做，一次性修订五处：① §3 `human_request_resolve` 的 `answers` 从逐问选项文字列表改为**逐问对象数组** `{choice, text}`——每问选项（多选问题 choice 为字符串数组）+ 该问自由输入，至少给一项，baton 宽容解析旧纯字符串形态；`action=decline` 语义改为「用户拒绝做选择，请用推荐答案继续」，baton 合成固定文本应答 DECLINE_TEXT 走 answer 送达路径，不再使用 provider 原生拒绝形态；② §5.2 `human_request` 的 `questions[]` 逐问增可选 `multiSelect` 与 `option_details`（选项说明），单问题（zcode 与 ACP 表单）也带恰好 1 条；③ §7.1.2 归一表：zcode 协议提示语不再当标题（取第一问 header）、kimi 老路 reject_once 选项（Skip）过滤、opencode `_custom` 不再追加为 "(other)" 伪选项；④ §7.1.3：逐问 {choice, text} 的应答形态（zcode 多选为数组、ACP 逐问自由文本写 `_custom` 字段、kimi 无字段整体转接续）、decline 合成文本应答、原生拒绝形态降级为内部基础件；⑤ §7.1.6 去重与决定复用**整体删除**（触发场景不出现，Issue #102 决策记录），重复请求照常各自上报，`tool_call_id` 不再参与去重。协议仍为 1：`answers` 元素形态变化与 decline 语义变化按修订记录承载（baton 与 podium 同仓同发，无跨版本消费方）。）。2026-11-09（zcode 模式切换审批自动拒绝：§3 `human_request_resolve` 不变、无新命令新事件；新增 §7.1.1 例外——baton 启动参数 `--decline-mode-switch`（默认开启，仅 zcode 生效，其他 provider 忽略）命中 `interaction/requestUserInput` 的 ExitPlanMode 固定文案 prompt（`Tool ExitPlanMode requires user interaction`，真机实测于 zcode 3.15.x / 3.17.x）时，在挂起之前直接按 §7.1.3 拒绝形态应答（`{"action": "decline"}`），不生成 request_id、不上报 `human_request` 事件，与 opencode「提问授权自动放行」并列为例外；轨迹为 baton 日志 + `notice` 事件（§5.2 既有类型）；AskUserQuestion 真实提问与授权类不命中照常上报；`=false` 恢复人工审批；§7.1.5 补 probe 下同样生效。协议仍为 1，只增行为说明不改键形）。2026-11-08（Issue #71 ACP 多问题表单：§7.1.2 的 kimi / opencode 表单归一从只取第一问改为保留全部问题，多问题使用既有 `questions[]` 上报；§7.1.3 补逐问答案按 `q0`、`q1` 等原字段名写回的规则，答案数量不符或跨问选项以 `-32602` 回绝；多问题表单的整体自由文本改走 §7.1.7 接续，不再只填第一问。协议仍为 1，沿用既有键形）。2026-11-08（Issue #69 自由文本应答：① §3 `human_request_resolve` 的 `action=answer` 增自由文本形态——`choice` 为空、`text` 必填非空，仅提问类放行（授权类双层校验拒绝）；② §7.1.3 增分流表——zcode 单问题与带 `_custom` 的 opencode 表单直达（后者 server 无须先选中自由填写选项）、kimi 两条提问路径走接续、授权类 `-32602` 回绝；自由文本决定不登记 §7.1.6 复用；③ 新增 §7.1.7「自由文本应答的接续」——拒绝应答 → 轮边界不上报 → role=user 接续原文上报 → 同连接补发 prompt → 合并一个 turn_finished（token 类 usage 逐轮相加、used/size/cost 取末轮），含重问防护（窗口内自动拒绝上限 2 次、不上报）与失败/取消语义；④ §5.2 `turn_finished` 补多 ACP 轮合并说明、`message_chunk` 增可选键 `human_input` 并补 role=user 接续产生点（server 据此标 origin=human，prompt 回显的 origin=agent 抑制契约不变）。协议仍为 1，只加键不删键）。2026-11-07（Issue #66 人工提问等待语义：① §5.2 新增 `human_request_closed` 事件（request_id / reason=agent_self_resolved）——agent 对提问类反向请求有内置计时器、到点自动作答并继续执行（轮次中途形态，§7.1.5 增补对应识别与上报规则），baton 关闭挂起请求并上报本事件，server 撤掉等待态、界面显示「agent 已自行继续」，迟到提交按 409 回绝；② §7.1.1 zcode 行增补运行偏好开关——zcode 3.17.x 的提问内置 300 秒定时器由 CLI 向客户端请求的运行偏好键 `askUserQuestionAutoResolutionEnabled` 控制（缺省 true），baton 对已验证版本线显式返回 false 关闭定时器，未验证版本不带该键（应答 schema 严格模式）。协议仍为 1，只加事件不改既有键形）。2026-11-06（kimi 占位标题过滤：§5.2 `session_title` 的 ACP `session_info_update` 路径对 kimi 不再原样翻译——推送先经本地 state.json 复核（providers/kimi_title.py 同一实现，acp/normalizer 调用），只放行 generated / custom，占位与读不到 state 的跳过。动因：kimi 建会话时把完整 prompt 写为 replaceable 占位并即推，翻译出 source=null 的事件会绕过 server 对 first_input / default 的占位忽略，用整段 prompt 盖掉 50 字截断派生标题（2026-11-06 真机实证）。协议仍为 1，只改行为说明不改键形）。2026-11-06（token 五分类互斥口径：§5.2 `turn_finished.usage` 增可选键 `cache_write_tokens` / `reasoning_output_tokens`，五类互斥（总量 = input + output + cache_read + cache_write + reasoning_output，与 kimi-builders/usage 本地快照 v1 同口径）——zcode 的 `outputTokens` 实测含 `reasoningTokens`，上报前先减掉，`cacheWriteTokens` 同日映射入键；opencode 的 `thoughtTokens` 与 `outputTokens` 不相交，直接映射；kimi 本地遥测 `input_tokens` 改为纯 `inputOther`，`inputCacheCreation` 单独出 `cache_write_tokens`。协议仍为 1，只加键不删键）。2026-11-06（token 口径统一：§5.2 `turn_finished.usage` 增可选键 `cache_read_tokens`，并统一 `input_tokens` 含义为「不含缓存读取的输入」——zcode 的 `inputTokens` 实测含 `cacheReadTokens`，上报前先减掉；opencode 映射此前丢弃的 `cachedReadTokens`；kimi 本地遥测同路补 `inputCacheRead`。协议仍为 1，只加键不删键）。2026-11-06（kimi 标题读回兜底：§5.2 `session_title` 的产生点补 kimi 第③条——resume / load 建连时从本地 state.json 读回（catalog `title_read="kimi-state"`，providers/kimi_title.py）；同时按真机核实更正 ACP 结论——kimi 2.4.1 的 session_info_update 推送存在但无头模式无生成触发点、会话锁独占使推送收不到，opencode 2.1.2 只把它当 compaction 私有载体（不带 title）。协议仍为 1，只改说明不改键形）。2026-11-06（会话标题动态更新：§5.2 新增 `session_title` 事件（title / source / previous_title，非 turn 级）；两个产生点——zcode `session.titleUpdated` 推送全量翻译（载荷真机核实于 zcode CLI 3.15.3 包体 schema：title / previousTitle / source:default|first_input|generated|custom / messageID?）与 resume 建连时从 `session/read` 读现值补报（只发 generated / custom，兜底晚于进程退出异步生成的标题）；ACP `session_info_update`（UNSTABLE RFD，无能力门控）移出未建模忽略清单、同译此事件，opencode / kimi 现有版本未实测到发送。协议仍为 1，只加事件不删键）。2026-11-05（多问题人工请求：§5.2 human_request 增可选 questions[]（zcode 一次请求多问时逐问保留，旧单问题字段照常填充供老消费方退化呈现）、§3 human_request_resolve 增可选 answers（逐问选项，顺序与 questions 一致）、§7.1.2 zcode 行与 §7.1.3 增多问题应答形态 content.answers={问题原文: 选中选项}。协议仍为 1，只加键不删键）。zcode 子代理归属：§5.1 / §5.3 写明 zcode 通道的 envelope.subagent 来源——子代理工具帧（tool.updated，callId 改写为 `tool_subagent_<agentId>_<childToolCallId>`）的 `source="subagent"` / `agentId` 信号由翻译层归并进 `_meta`（键 `zcode/child-agent`），ZcodePatch 读标签；生命周期帧（映射成通用 session.updated）先到、登记「agentId → 标签」（description → agentType → agentId 前缀）。协议仍为 1，只写明既有字段的新来源，键形不变）。「无法拒绝人工请求」故障修复：`human_request_resolve` 的 `action` 增取值 `decline`（不给答案，按 §7.1.3 拒绝形态表应答 agent；zcode `interaction/requestPermission` 不支持，`-32602` 回绝）；§7.1.6 增「decline 不登记复用」——拒绝后同文本请求重新问用户，防 ExitPlanMode 改稿重提被自动拒绝。协议仍为 1，版本规则不变）。2026-11-05（Issue #63：kimi 的 input_tokens / output_tokens 改由本地遥测 wire.jsonl 增量补齐（ACP 通道不提供，2.4.1 直连复测确认；usage_update 两种声明形态下都发送、只含 used / size 不再带 cost 键）。键形不变、只改 kimi 的数据来源说明，§5.2 kimi 条目整条更新。协议仍为 1，版本规则不变）。2026-11-04（写确认应答落地：§3 新增 `ack` 命令、`attach_ack` 增可选键 `last_event_id`、§6 三机制扩为四机制——写确认与断线最小重叠补发取代全量暂存整体重发；暂存语义从"本 turn 全部帧留到结束"改为"只保留未确认帧"。协议仍为 1，只加键不删键）。2026-11-03（Issue #51 阶段 E：§7.1.6 增补未决期间的重试规则——同键请求还在等决定时重发同一问题不再重复上报，两条请求共用同一个未决挂起，server 只记一次提问次数；协议仍为 1）。2026-11-03（Issue #51 阶段 C：§7.1.6 增补无 `tool_call_id` 请求的文本替代键去重、`human_request` 事件 envelope `subagent` 可带子代理归属；协议仍为 1）。2026-10-26（T7 审阅收尾：§5.2 键形说明补「时序边界」一条——晚于 prompt 应答 / turn 终态事件到达的 `usage_update` 不计入 `turn_finished.usage`，实现行为升级为协议承诺）。协议仍为 1，版本规则不变。2026-10-26（按 turn 用量真机实测结论给 §5.2 `turn_finished.usage` 加键：键形扩为 `{"input_tokens"?, "output_tokens"?, "used"?, "size"?, "cost"?}`，只加键不删键、旧消费方不受影响；数据来源按 provider 实测接入——ACP 类取 `session/prompt` 应答 usage 的 inputTokens / outputTokens，zcode 取 `turn.completed` 的 usage，kimi 2.1.1 不提供 input/output 与 cost（如实缺键，used / size 视会话协商），exec 模式恒 null；逐版本实测记录见 providers.md）。协议仍为 1，版本规则不变。2026-10-22（按审阅意见把 §7.1.6 与设计决定 D-6 对齐：去重键写法与规则编号两处一致——键一律写作 `(session_id, tool_call_id)`、命中规则三条的写法与代码一致，并写明 D-6 编号与决策记录出处）。协议仍为 1，版本规则不变。2026-10-22（按 kimi 2.1.1 复测结论增补：`human_request` 事件增 `tool_call_id` 字段（§5.2）、新增 §7.1.6「同一底层请求被重复上报时的处理」——kimi 被拒后退回老路时同一个问题只上报一次、不再问用户；§7.1.1 补上 kimi 的两条提问路径（取决于客户端能力声明）、§7.1.2 补上 kimi 的表单形态差异（没有自由填写字段、required 非空、字段没有 description、正文取 params.message）。协议仍为 1，版本规则不变。同日按真机复测结论更正 §7.1.1 / §7.1.2 / §7.1.3 / §7.1.4：zcode 授权类 `interaction/requestPermission` 从「源码推断」改成「真机触发」（zcode 3.15.3，会话执行模式 `build` / `guarded` 时触发，`yolo` 下不触发），并更正之前把 headless 自动放行范围说反的说法；opencode 提问类在 v2.1.2 上以专用错误码终止的收尾行为补上实测结论；表单字段的多选形态（`type` 是 `array`）如实记为待补。协议仍为 1，版本规则不变。2026-10-21（P1 审阅后补：§7.1.5 增「baton 侧不设内部超时」一条——超时与终止由 server 侧负责，避免 P2 / P3 的实现者误以为 baton 会自己计时；另修正测试注释里的用词。同日按 opencode 提问问题的排查结论修正 §7.1.1 / §7.1.2 / §7.1.3 / §7.1.4：opencode 的提问类请求改走 `elicitation/create`，所有 opencode 结论补上版本号。协议仍为 1，版本规则不变） |

> 版本规则：v1 阶段完全不考虑兼容性，字段随需增删；将来大规模发布时由用户明确
> 通知再启用版本升级（`protocol` 字段届时递增）。

---

## 1. 通道与进程模型

- **每 turn 一个 baton 进程、一条 WebSocket 连接**：进程生命周期 = 连接生命周期；
  turn id 不下发 baton——server 以进程 / 连接关联 turn。
- baton 是 server 的内部子进程，不要求**用户**配置凭证（决策 12）；传输层由
  server 注入的进程级令牌保护（见下节「传输层鉴权」）。
- 两类通道：
  - **WebSocket**（`ws(s)://{server}/ws/baton`，路径自 P6 冻结为正式契约）：
    attach 握手、命令下行、事件上行，单通道全双工、天然保序；
  - **HTTP**（server 既有 API）：binding 查询 / 写回（低频、请求响应）。
- 单帧上限默认 16 MiB（两端可配），超限按协议错误处理。

### 1.1 传输层鉴权（D16）

podium 按 turn spawn baton 时生成一次性随机令牌（256 位熵），经环境变量
`BATON_AUTH_TOKEN` 注入子进程。baton 侧行为：

- **WS 握手**：`/ws/baton` 握手请求携带 `Authorization: Bearer <token>` 标准头；
  握手被 HTTP 403 拒绝（令牌缺失 / 错误）视为**终态**——不重试，进程以退出码 3
  结束（与 attach 被拒同语义）；
- **binding HTTP**：GET / PUT 同样携带 `Authorization: Bearer <token>`；被
  401 / 403 拒绝时走既有失败路径——查询按 miss 继续 + `binding_query_failed`
  error 事件，写回返回失败（`binding_write_failed`），均不阻断 turn
  （server 可从 `session_started` 事件的 `agent_session_id` 冗余补记 binding）；
- 令牌生命周期与 turn 绑定：断线重连为同一进程，同令牌继续有效；进程退出即作废
  （server 侧崩溃重启后非终态 turn 全部置 incomplete，不存在持旧令牌回连的进程）；
- 未配置 `BATON_AUTH_TOKEN`（如本地自建 mock server 调试）时不带头，行为与
  历史版本一致。

## 2. WS 帧

一条 WS 消息 = 一帧 JSON，`frame` 字段区分三类：

| frame | 方向 | 用途 |
| --- | --- | --- |
| `attach` | baton → server | 连接握手：声明归属的 chat session 与 provider |
| `command` | server → baton | 命令（attach_ack / prompt / cancel_turn） |
| `event` | baton → server | 归一化事件上行 |

### 2.1 attach（baton → server）

```json
{
  "frame": "attach",
  "protocol": 1,
  "baton_instance": "baton@host/3f9a2c",
  "baton_version": "1.0.0",
  "session_id": "cs_7f3e",
  "provider": "opencode"
}
```

| 字段 | 说明 |
| --- | --- |
| `protocol` | 恒 1；不匹配 → server 关闭连接（close code 1008），baton 以退出码 3 终止 |
| `baton_instance` | 进程随机标识（`baton@<host>/<6 位 hex>`），**重连时携带同一标识**，server 据此把新连接映射回原 turn |
| `baton_version` | baton 版本 |
| `session_id` / `provider` | 来自启动参数 |

应答为 `command: attach_ack`（见 3.1）。session 不存在 / 版本不匹配 → server 直接
断开（1008），baton 以退出码 3 终止。

### 2.2 event（baton → server）

见 §5 事件模型。`event_id` 全局唯一（ULID），是去重的唯一依据。

## 3. 命令（server → baton）

命令帧统一形态：`{"frame": "command", "cmd": <名称>, "cmd_id": <id|null>, …参数}`。

| cmd | 参数 | 说明 |
| --- | --- | --- |
| `attach_ack` | `server_version`、`protocol`、`last_event_id`（可选） | attach 应答；`protocol` 不匹配即拒。`last_event_id` 是 server 对本 turn 已持久化的最大 event_id（重连且已有事件落库时携带，首连省略）：baton 据此先释放已确认的暂存帧，只补发该位置之后的帧；不带该键（旧 server）时 baton 退回整体重发 |
| `ack` | `session_id`、`last_event_id`、`cmd_id` | 写确认应答（§6）：`last_event_id` 及之前的事件帧 server 已持久化保存，baton 收到即释放对应暂存帧。确认不携带即无应答语义，baton 无须回应。旧 baton 不认识该命令，会回 error（`unknown_command`，可恢复）——两端同装发布，该组合只出现在升级间隙 |
| `prompt` | `session_id`、`prompt[]`（ContentBlock 列表）、`cmd_id` | 下发本 turn 的 prompt。**时机契约：server 收到 `session_started` 事件后下发**。每个连接只应收到一条；第二条视为协议违反 → error（`duplicate_prompt`） |
| `cancel_turn` | `session_id`、`cmd_id` | 取消在途 turn（baton 转发 session/cancel 给 agent） |
| `human_request_resolve` | `session_id`、`job_id`、`request_id`、`action`、`choice`、`text`、`answers`、`cmd_id` | 回答 agent 发起的人工请求（§7.1 的决定命令）。`action` 取 `terminate`（终止本轮）、`answer`（给出答案）或 `decline`（用户拒绝做选择——2026-11-10 语义修订，Issue #102：baton 把它**合成成固定文本应答**「用户拒绝做选择，请使用推荐答案」再走 answer 的翻译与送达路径（直达 / 接续），不再使用 provider 原生拒绝形态；拒绝语义由提问面板的 DECLINE 按钮承载，授权类仍靠选项里的 deny 项）。`action=answer` 时单问题请求用 `choice`（须属于该请求的 `options`）+ 可选 `text` 补充说明，或**自由文本应答**（`choice` 为空、`text` 必填非空——2026-11-08 增补，Issue #69：提问类请求放行，授权类请求不放行（授权的应答必须是选项，server 与 baton 双层校验）；送达方式由 baton 按请求形态分流（§7.1.3 直达 / §7.1.7 接续），server 不感知），多问题请求（事件的 `questions` 数量 ≥ 2）用 `answers`（**逐问对象数组**，2026-11-10 修订，Issue #102：每问 `{"choice": "<该问选项>", "text": "<该问自由输入或补充>"}`，顺序与 `questions` 一致，每问 `choice` 与 `text` 至少给一项——多选问题的 `choice` 是字符串数组；baton 宽容解析旧纯字符串形态为只选该项；不支持整体 `text`）；`action=decline` 时 `choice` / `text` / `answers` 恒空 |

`human_request_resolve` 的字段说明：

| 字段 | 说明 |
| --- | --- |
| `request_id` | 对应挂起请求的标识（`human_request` 事件的 `data.request_id`）。串行引擎下同一时刻至多一个等待请求，但显式关联保证命令指回正确的请求，也为 agent 先后发起多个请求留出余地 |
| `action` | `terminate`：baton 以专用错误码 `-32001` 应答 agent（§7.1.4），agent 收尾；`answer`：baton 把 `choice` / `text` 翻译回该 provider 反向请求的应答格式（§7.1.3），agent 继续执行；`decline`：baton 按该方法的拒绝形态应答（§7.1.3 的拒绝形态行），agent 收到拒绝后按自己的路径继续（如 zcode 的 ExitPlanMode 只发一个 Approve 选项时，拒绝计划走这条通路）。zcode `interaction/requestPermission` 没有拒绝形态，`decline` 以 `-32602` 回绝（该方法的选项自带 deny 项，拒绝靠 `answer` 选中 deny 项） |
| `choice` | 选中的选项文字（须属于该请求的 `options`）。ACP 授权类的应答格式只支持选项选择，`text` 送不到 agent；ACP 表单形态（`elicitation/create`）选了自由填写字段时 `text` 是自由文本；zcode 提问类的应答格式支持自由文本，`text` 会一并送达 |
| `text` | 补充说明，可选。**表单形态（`elicitation/create`）里它是自由填写的内容**：选了自由填写字段（`<字段名>_custom`）时必填，否则 baton 以参数非法回绝 |
| `session_id` | 与连接不符 → error（`session_mismatch`），不执行 |
| `job_id` | **baton 不感知**：baton 的启动参数与 attach 帧都不带 job_id，该字段只对 server 内部路由与日志关联有用，baton 忽略即可 |
| `cmd_id` | 命令级失败（找不到对应的挂起请求）时回填 |

约束与失败约定：

- `prompt[]` 是非空对象数组，只允许 `{"type":"text"}` 与
  `{"type":"resource_link"}` 两类块。块类型由写入入口调用
  `baton.protocol.prompt.validate_prompt_blocks` 检查：Podium 在发布、追加或
  入队时拒绝非法输入，probe 构造本地输入时使用同一函数。非对象元素和非法
  type（包括数组、对象）同样被拒绝；不会过滤元素或改写用户数据。块内字段
  延续原有可选规则，resource_link.name 仍可省略。
- baton run 消费生产方已接受的块，不维护第二份类型白名单。接收命令时仍检查
  session、状态与必要字段；prompt 缺失、不是数组或为空时返回 `bad_params`
  并继续等待。重复 prompt、身份不符及帧解码错误继续遵守原有命令协议。
- text 块允许包含 `/技能名` 分词（musical 输入框 `/` 技能选择的产物，用户的
  原始输入，可出现在任意分词位置）：baton 收到后对首个 text 块内**所有命中**
  技能清单的分词做成员校验并按 provider 翻译（zcode 逐个改写为 `$技能名`，
  其余 provider 原样透传；非技能名一律透传）。翻译只影响发给 agent 的调用
  内容，不回写事件与存储——`user_input` 等事件与 podium 落库内容始终是
  server 下发的原文。实现见 `skill_token.py`，provider 对照表见
  providers.md「技能分词处理」。
- `prompt.session_id` 与连接不符 → error（`session_mismatch`），继续等待。
- 未知命令 → error（`unknown_command`）。命令级失败的 error 事件**必须回填
  `cmd_id`**；`data.recoverable` 标注可否重试（duplicate_prompt 固定 false）。
- 稳定错误码集合：`unknown_command` / `bad_params` / `session_mismatch` /
  `duplicate_prompt`。
- `human_request_resolve` 找不到对应的挂起请求（迟到的决定）→ error
  （`bad_params`，可重试），不影响 turn——幂等回绝。
- 等价取消手段：server 直接向 baton 进程发 SIGTERM → baton 优雅取消
  （turn_finished(cancelled)，退出码 0）。取消在**全部阶段**生效：run_turn 之前
  的建立阶段（binding 交换 / 打开会话 / 等待 prompt）由护栏竞争取消标记
  （Issue #229），cancel_turn / SIGTERM 即刻打断并以 turn_finished(cancelled)
  尽力直发收场（退出码 0）。

## 4. binding HTTP 契约

键 = `(chat_session_id, provider, conversation)`（对话槽位三元组，2026-10-17
C2 增补），值 = `agent_session_id`，由 server 持久化。

| 语义 | 形式 | 应答 |
| --- | --- | --- |
| 查询（主槽） | `GET {server}/sessions/{sid}/providers/{provider}/binding` | 200 `{"agent_session_id": …}` / 404 查无 |
| 写回（主槽） | `PUT` 同路径，body `{"agent_session_id": …}` | 204 |
| 查询（槽位） | `GET {server}/sessions/{sid}/providers/{provider}/conversations/{conversation}/binding` | 200 / 404 同上 |
| 写回（槽位） | `PUT` 同路径，body `{"agent_session_id": …}` | 204 |

- **主槽 main**：既有无槽位路径冻结不动，等价 `conversation = "main"`；
- **槽位命名**：与编排步骤名同规则（`^[a-z][a-z0-9_]{0,31}$`），`main` 为主槽；
- **兼容性（双向）**：`--conversation` 是可选参数——旧版 server（无槽位路径）
  + 新版 baton：缺省不传参 → baton 只走旧路径，完全兼容；新版 server
  + 旧版 baton：旧版无该参数、只走旧路径，同样兼容（podium 侧仅编排槽位
  才传参，主槽恒不传）。

baton 侧行为（§2.3）：

- 启动序列在 attach 成功后查询：命中 → 按能力 resume（首选）/ load（吞 replay）；
  查无 → new；
- **new 成功后写回**；写回失败按短退避重试（默认 3 次），仍失败则继续本 turn 并
  上报 error（`binding_write_failed`，`recoverable=true`）——server 可从
  `session_started` 事件的 `agent_session_id` 自行补记（双通道互为冗余）；
- 查询失败（网络类错误重试后仍失败）按 miss 继续并上报
  `binding_query_failed`（`recoverable=true`）；
- **exec 模式**：查询照走但恒按 miss 处理，不执行写回（无 provider 会话 id）。

## 5. 事件模型（envelope + 类型）

### 5.1 envelope

```json
{
  "frame": "event",
  "protocol": 1,
  "event": "message_chunk",
  "event_id": "01JDY8Z9W3AX5RF2VK6ZC8QTNB",
  "ts": "2026-10-15T08:30:12.345Z",
  "baton_instance": "baton@host/3f9a2c",
  "session_id": "cs_7f3e",
  "agent_session_id": "sess_abc",
  "provider": "opencode",
  "subagent": null,
  "cmd_id": null,
  "data": {}
}
```

| 字段 | 说明 |
| --- | --- |
| `event_id` | 标准 ULID（26 字符 Crockford Base32），进程内单调递增；**去重唯一依据** |
| `ts` | ISO 8601 UTC，毫秒精度 |
| `baton_instance` | 同 attach；重连复用；排障与归属用 |
| `session_id` | chat session id（启动参数），恒有值；事件不带 `turn_id` / `job_id`，server 根据已经绑定的执行连接补充这两个范围标识 |
| `agent_session_id` | provider 侧 sessionId；exec 模式恒为空串 |
| `subagent` | 可选；子 agent 标识（来源按通道：ACP 类从私有 `_meta` 翻译；zcode 从事件载荷的 `source="subagent"` / `agentId` 归并，见 §5.3 归属来源），缺省 null = 主 agent |
| `cmd_id` | 事件由某命令引发时回填（命令级失败必填） |
| `data` | 各事件类型的具体内容 |

### 5.2 事件类型（全量清单）

| event | data 要点 | 阶段 |
| --- | --- | --- |
| `session_started` | `agent_session_id`、`fidelity`（full/partial/degraded）、`capabilities`、`resumed`（new/resume/load） | P1 |
| `turn_started` | `prompt_summary`（首段文本截断）、`block_count` | P1 |
| `message_chunk` | `message_id`、`role`（user/assistant/reasoning）、`block_index`、`content`（MCP ContentBlock 原样透传）、`synthetic_message_id`、可选 `human_input`（2026-11-08 增补：仅 baton 合成的 §7.1.7 接续原文携带 true）。空文本块（空串 / 仅空格与制表符、无换行）在归一化层跳过不上报：kimi 在正文与思考之间大量插入这类空 think 块，照单全收会把一次回复切成碎片消息（2026-11-06 真机实证）。`role=user` 的产生点除个别 agent 的 prompt 回显外，另有 baton 合成的接续原文（§7.1.7 步骤 3：自由文本应答的接续文本以单 text 块上报，`message_id` 为 baton 合成 ID，携可选键 `human_input: true` 与回显区分——server 据此把它标为 origin=human（人的字，与 declared 路径物化的人工文本同语义），未带该键的 user chunk 维持 origin=agent（回显抑制契约不变）） | P1 |
| `message` | `message_id`、`role`、`content[]`、`synthetic_message_id`（message 模式聚合后上报；自带闭合语义） | P2 |
| `message_end` | `message_id`（显式闭合）。**当前无产生点**：实现中流以同 message_id 的 chunk 连续上行自然闭合（§5.5）；保留类型定义供后续场景启用 | 当前无产生点 |
| `tool_call` | `tool_call_id`、`title`、`name`、`kind`、`action`、`targets[]`、`status`（五态）、`background`、`content`、`locations[]`、`raw{rawInput,rawOutput}` | P1 |
| `plan` | `entries[]`（content/priority/status） | P1 |
| `usage` | `used`、`size`、`cost{amount,currency}` | P2 |
| `notice` | `severity`、`title`、`description`（需客户端声明 notices 能力，baton 已声明） | P2 |
| `session_title` | `title`、`source`（default/first_input/generated/custom；ACP 的 session_info_update 无此概念取 null）、`previous_title`（可空）。provider 侧会话标题更新，非 turn 级。产生点按 provider（2026-11-06 真机核实，详见 providers.md）：**zcode** ① turn 内 `session.titleUpdated` 推送全量翻译（载荷：title / previousTitle / source / messageID?；source=first_input 与 server 自己的截断派生重复，是否应用由 server 决定）② resume 建连时从 `session/read` 读现值补报（只发 generated / custom，防晚到的异步生成标题丢失）；**kimi** ③ resume / load 建连时从本地 state.json 读回（`title_read="kimi-state"`，只发 generated / custom——kimi 无头 ACP 模式没有标题生成触发点，标题只在两次 turn 之间被它的 TUI / 桌面端生成，会话锁独占使别的 kimi 实例的生成推送在本链路上收不到）；ACP 的 `session_info_update`（UNSTABLE RFD，`{title, updatedAt?}`，无能力门控）同译此事件——kimi 有实现（title 变化即推），其推送翻译前先按本地 state.json 复核（providers/kimi_title.py 同一实现，acp/normalizer 调用），只放行 generated / custom——kimi 建会话时把完整 prompt 写为 replaceable 占位并即推（2026-11-06 真机实证，事件 source=null），原样翻译会绕过 server 对 first_input / default 的占位忽略、用整段 prompt 盖掉 50 字截断派生标题，占位与读不到 state 的跳过；opencode 只把它当 compaction 状态私有载体（不带 title，实际不产生本事件） | 2026-11-06 |
| `human_request` | `request_id`（baton 进程内唯一标识）、`kind`（permission / question）、`title`、`description`、`options[]`（选项文字）、`questions[]`（可选，逐问条目 `{header, question, options[]}`，2026-11-10 起逐问另带可选 `multiSelect`（true 时该问可多选，应答的 `choice` 是数组）与 `option_details[]`（`{label, description}` 选项说明，只含有说明的选项；Issue #102）——一次请求带多个问题时各问的选项不混在一起，客户端按组呈现、逐问应答；单问题请求 zcode 与 ACP 表单也带恰好 1 条（多问题的判定门槛是数量 ≥ 2），不带 `questions` 的消费方继续用 `title` / `description` / `options` 的单问题语义，多问题时它们是逐问拼接 / 铺平的退化形态，2026-11-05 增补）、`tool_call_id`（底层请求标识：ACP 类请求带值，zcode 无此概念取 null；仅作回指，不参与任何去重——去重已删除，见 §7.1.6）。**授权与提问合一**（靠 `kind` 区分）。baton 收到后**一律挂起**（不应答 agent）并上报，等 server 的 `human_request_resolve` 命令（§3）再应答；等待决定期间同一底层请求重发时共用同一个挂起、不重复上报（§7.1.6 的未决去重，Issue #106 恢复）。子代理发起的请求在 envelope 的 `subagent` 字段带归属（决策 17；只有能从请求载荷翻译出该信号的通道才有值，其余如实 null） | P1 |
| `human_request_closed` | `request_id`（对应 `human_request` 事件的请求标识）、`reason`（固定 `agent_self_resolved`：agent 在收到决定前自行结束了该请求）。agent 对提问类反向请求有内置计时器时（轮次中途形态，§7.1.5；如 zcode 3.17.x 对 `AskUserQuestion` 的 300 秒定时器——该形态可用运行偏好开关关闭，见 §7.1.1 的 zcode 行），baton 识别到提问工具调用到达终态而对应请求仍挂起 → 关闭挂起项并上报本事件；server 据此撤掉等待态（job 回运行态、广播 job 帧），界面把该请求显示为「agent 已自行继续」，迟到的提交按 409 回绝。被关闭的请求不产生任何登记（去重与决定复用已删除，§7.1.6；agent 自行作答后重新问出的请求照常重新上报） | 2026-11-07 |
| `turn_finished` | `stop_reason`（end_turn/max_tokens/max_turn_requests/refusal/cancelled/error）、`usage`（可空对象，v2 键形见表后说明）、`duration_ms`、`open_tool_calls[]`。一个报告周期只上报一个 `turn_finished`：自由文本应答的接续（§7.1.7）会让本周期包含多次 ACP prompt 周期，中间的轮边界不上报，末轮时合并上报（`stop_reason` 取末轮；五类 token 与数值型 `cost` 逐轮相加；`usage_schema_version` 保持 2；`used` / `size` 取末轮；`usage_status` / `usage_error` 按完整性重新生成；`duration_ms` 贯穿计算） | P1 |
| `session_closed` | 原因。**当前无产生点**：「收尾靠进程退出 + 退出码对账」模型取代显式关闭事件；保留类型定义 | 当前无产生点 |
| `error` | `code`、`message`、`recoverable`（命令级失败回填 `cmd_id`；另有 `binding_query_failed` / `binding_write_failed` / `buffer_overflow` / `startup_timeout` / `exec_exit_nonzero` / `agent_connection_lost` / `agent_no_response` / `agent_error` / `exec_reported` / `thought_level_apply_failed` 等） | P1 |

稳定 error 码补充说明：`thought_level_apply_failed`（`recoverable=true`）——
`--thought-level` 无法生效时的降级上报，**先于 `session_started` 上行**（不变量：
session_started 时本 turn 全部 turn 级配置已生效或已降级上报），turn 不阻断。
四种触发情形：① provider 未声明 thought_level 选项；② 档位值不在当次会话的
可用值域中；③ agent 对 `session/set_config_option` 应答错误；④ exec 模式
（无 ACP 会话）。`message` 含降级原因与可用值域（逗号分隔）。


`agent_no_response`（Issue #278，`recoverable=false`）——无响应双计时到点：message 写明是首 token 超时（下发后 N 秒无任何 provider 活动）还是事件间隔超时（首个活动后 N 秒无后续活动）。计时值由 podium 随 spawn 参数下发（`--first-token-timeout` / `--event-gap-timeout`），baton 侧人工请求挂起期间暂停计时；到点按 error 终态收尾（退出码 4），podium 侧走既有 error 判定切换下一个 provider 候选。

未建模的 ACP 变体（`config_option_update`、`compaction_*`、
`available_commands_update`、`current_mode_update`）**永久安静忽略**（不报错、
不产生事件），保证前向兼容。`session_info_update` 自 2026-11-06 起建模为
`session_title` 事件（§5.2）。

**`permission_request` 占位条目已移除**（2026-10-21，P1）：该条目自 P6 冻结以来
没有任何产生点，现由 `human_request` 取代——授权与提问合用一个事件，靠 `kind`
区分，客户端不必处理两种事件。

**协议版本不变**：本次增补（新增 1 个事件 + 1 个命令 + 移除 1 个无产生点的占位
条目）按库内增补处理，**不升版本号**（`protocol` 字段恒为 1）。依据是本文件
开头的版本规则——v1 阶段完全不考虑兼容性，字段随需增删；将来大规模发布时由
用户明确通知再启用版本升级。

**`turn_finished.usage` v2 键形（2026-11-24）**：报告协议 envelope 的
`protocol` 仍为 1；用量对象通过独立的 `usage_schema_version=2` 标记新口径。
`usage` 仍是可空对象，exec 模式等没有 agent 用量来源的报告可以为 `null`。
规范化的 v2 对象包含以下字段：

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `usage_schema_version` | integer，必有且固定为 2 | 表示对象使用本节的五类互斥口径 |
| `input_tokens` | nonnegative integer，按状态必有或缺省 | 不含缓存读取和缓存写入的输入 |
| `output_tokens` | nonnegative integer，按状态必有或缺省 | 不含推理输出的输出 |
| `cache_read_tokens` | nonnegative integer，按状态必有或缺省 | 缓存读取输入 |
| `cache_write_tokens` | nonnegative integer，按状态必有或缺省 | 缓存写入输入 |
| `reasoning_output_tokens` | nonnegative integer，按状态必有或缺省 | 推理输出 |
| `total_tokens` | nonnegative integer 或 null，必有 | `complete` 时为五类之和；`partial` 在原生总量可信时保留该总量，否则为 null；`unavailable` 时为 null |
| `usage_status` | `complete` / `partial` / `unavailable`，必有 | 五类完整、只有部分可信分项、没有可信分项 |
| `usage_error` | string 或 null，必有 | `complete` 时为 null；其他状态见下方错误码 |
| `used` / `size` / `cost` | 可选，沿用原定义 | 上下文状态或费用，不参与 `total_tokens` 求和 |

五类 token 互不重叠。`complete` 必须带齐五类，并满足唯一的完整分项公式：
`total_tokens = input_tokens + output_tokens + cache_read_tokens +
cache_write_tokens + reasoning_output_tokens`。`partial` 至少带一个可信分项；原生
总量可以独立确定时，`total_tokens` 保留该非负整数，但不能从不完整分项重新求和，
原生总量也无法确定时才写 null。`unavailable` 不带任何 token 分项，
`total_tokens` 必须为 null。缺省不等于 0，只有 provider 契约确定该类不支持或
明确报告 0 时才能写 0。`usage_error` 的稳定值为：

- `missing_usage`：没有收到用量；
- `inconsistent_usage`：字段缺失、类型错误或分项关系与原生总量冲突；
- `missing_baseline`：累计快照缺少可归属到当前 turn 的起点；
- `counter_reset`：累计计数比此前快照小。

用量校验只在规范化结果的写入入口执行。非法上游用量不改变任务的成功、失败或
`stop_reason`；写入的用量对象标记为 `usage_status=unavailable`，使用对应的
`usage_error`，不带 token 分项，且 `total_tokens=null`。原生用量继续保留在既有
事件记录中供排查。负值不得截成 0，也不得改写为 `partial` 或 `complete`。统计读取
只使用已经写入的状态，不再次校验或修改用量。

数据来源按 provider 实测接入（逐版本结论见 `providers.md`「实测记录：turn
用量上报」）：

- **Codex**：`thread/tokenUsage/updated.tokenUsage.total` 是 thread 累计快照，
  `inputTokens` 包含 `cachedInputTokens` 和 `cacheWriteInputTokens`，
  `outputTokens` 包含 `reasoningOutputTokens`。当前 turn 的原生用量等于最新完整
  `total` 减 turn 起点，再转换为 `input_tokens = inputTokens −
  cachedInputTokens − cacheWriteInputTokens`、`output_tokens = outputTokens −
  reasoningOutputTokens`，三个细分字段直接映射。不得逐条累加 `last`；重复快照
  不增加用量。新 thread 的起点为全 0；恢复 thread 时只接受匹配 thread ID、
  位于 `thread/resume` 之后且 `turn/start` 之前的完整 `total` 作为起点。若该起点
  不存在，只能用首条明确属于当前原生 turn 的 `total − last` 建立起点；无 turn
  归属时标记 `missing_baseline`。累计字段减少标记 `counter_reset`，字段不完整或
  分项关系不成立标记 `inconsistent_usage`。只有完整 `last` 而没有 `total` 时可写
  `partial`，不能据此生成本 turn 总量。人工接续产生多次原生 turn 时，各轮 v2
  分项显式相加，版本号和状态字段不参加求和；

- **ACP 类**（opencode v2.1.2 实测）：`input_tokens` / `output_tokens` /
  `cache_read_tokens` 取 `session/prompt` 应答的 `usage.inputTokens` /
  `usage.outputTokens` / `usage.cachedReadTokens`（opencode 的 inputTokens
  原生不含 cachedReadTokens，与统一口径一致）；`reasoning_output_tokens`
  取应答的 `usage.thoughtTokens`——它与 outputTokens 不相交（实测样本
  7132+16+21+1024=8193=totalTokens，四个加数互不重叠），直接映射；
  应答无缓存写入字段，`cache_write_tokens` 如实缺键；
  `used` / `size` / `cost` 取本 turn 期间最后一条 `usage_update` 通知
  （该通知本身是会话级累计值，取末条即本 turn 结束时的汇总）；
- **kimi**（2.1.1 实测；2.4.1 于 2026-11-05 直连复测）：应答只有 `stopReason`，
  不提供 `input_tokens` / `output_tokens` 与 `cost`（这两类键不出）；
  `usage_update` 在 2.1.1 下出现与否随客户端能力声明变化（完整声明下有一条、
  只含 used / size，最小声明下无），2.4.1 起两种声明形态下都发送、通知只含
  used / size（不再带 cost 键），如实上报；自 2026-11-05 起 baton 从 kimi
  本地遥测 wire.jsonl 的 usage.record 增量补齐 `input_tokens` /
  `output_tokens`，2026-11-06 起同路补齐 `cache_read_tokens` /
  `cache_write_tokens`（= usage 的 `inputCacheRead` / `inputCacheCreation`
  增量累加；`input_tokens` 同日改为纯 `inputOther`，缓存写入不再并入——
  口径与归属规则见 providers.md「本地遥测补充」小节；
  ACP 应答将来提供 usage 时以应答优先，遥测只补缺失键）；
- **zcode**（3.15.3 实测）：`output_tokens` 取 `turn.completed` 事件的
  `usage.outputTokens − usage.reasoningTokens`（zcode 的 outputTokens 把
  推理输出算在内，减去后 `reasoning_output_tokens` = `reasoningTokens`；
  zcode 的 `usage.inputTokens` 把缓存读取算在内
  （`cacheReadTokens` 不进 totalTokens、inputTokens 含它，实测依据见
  providers.md），故 `input_tokens` = `inputTokens − cacheReadTokens`，
  `cache_read_tokens` = `cacheReadTokens`；`cache_write_tokens` =
  `cacheWriteTokens`（参与减法的两键不都是数字或差值为负时该路原样
  上报、不出对应分项键，不虚构分项）；
  `used` / `size` 取本 turn 期间最后一条 `usage_update`（`session.updated`
  累计帧的汇总）；无费用数据，`cost` 不出键；
- **exec 模式**：无会话，`usage` 恒为 `null`。
- **时序边界**：`used` / `size` / `cost` 取本 turn prompt 应答（或 zcode 的
  turn 终态事件）到达前最后一条 `usage_update`；**晚于该时点到达的
  `usage_update` 不计入 `turn_finished.usage`**（实现行为，升级为协议承诺）。

### 5.3 归一化保证（baton 对 server 的承诺）

1. `message_id` 永远存在：agent 不给时 baton 合成（`synthetic_message_id=true`）；
   同 turn 内同 (role, subagent) 连续 chunk 共用；role / subagent 变化、新
   tool_call_id 首现、turn 结束即切换；合成 ID 绝不跨产生者复用。
2. `role` 统一三值：user / assistant / reasoning。
3. `content` 原样透传（含不认识的自定义字段）。
4. tool_call 状态统一五态机（pending/in_progress/completed/failed/cancelled）；
   update 只带变化字段，baton 补丁式合并后上报完整快照。
5. 事件有序：单条 WS 保序；断线重连按确认位置只补发缺口（§6），重发先于新事件。
6. `turn_finished` 必达：agent 崩溃时合成 `stop_reason=error`，状态机不悬空。
7. 保真度显式声明：full / partial（catalog 静态标定）/ degraded（exec）。
8. tool 的 `action` 永远有值：映射失败兜底 `other` 并保留 `name` / `raw`。
9. 事件自带产生者归属：`envelope.subagent`（缺省 = 主 agent）。归属来源按通道：
   ACP 类（opencode / kimi）从 session/update 私有 `_meta` 翻译（补丁层，§7.1.6
   尾部的两级解析同样适用于事件）；zcode 从事件载荷直接归并——子代理的每次
   工具调用被后端转发到父会话事件流（tool.updated 载荷带 `source="subagent"`、
   `agentId`、`agentType`、`childSessionId`、`description`，callId 改写成
   `tool_subagent_<agentId>_<childToolCallId>`），生命周期帧（spawned / stopped）
   映射成通用 `session.updated`（载荷带 `agentId` + `childSessionId` +
   `description`）先到、翻译层据此登记「agentId → 标签」（标签取 description →
   agentType → agentId 前缀）。子代理的文本流不转发（仅工具与授权），zcode 的
   子代理归属只见于 tool_call 类事件（2026-11-05 zcode.cjs 实测增补）。
10. 不重排、不虚构：background 交错按到达顺序如实上报；未获终态的 tool_call 以
    `open_tool_calls` 如实列出。

### 5.4 工具 action / targets / background 生命周期（v4.5 冻结）

- **action 枚举**（稳定集合，只加不改）：read_file / write_file / edit_file /
  delete_file / move_file / search / execute / think / fetch / switch_mode /
  spawn_subagent / other。
- **映射优先级**：provider 补丁显式映射 → 内置通用映射表（含 shell 命令
  语义分析，规则见 toolmap 模块头：按管道分段、重定向只在语法位置认且
  `/dev/null` 视为丢弃、heredoc 体不嗅探、只报输出方向的文件——`cat a > b`
  只报 b、`sed -i` → edit_file、`sed -n` → read_file）→ ACP kind 粗映射 →
  最后落到 other。execute / fetch / other 不从命令串报 targets（未知命令的
  参数没有语义，误报代价远高于漏报——FILES 页签与时间线文件链接的直接
  数据源）。
- **生命周期**（按 `tool_call_id` 记忆）：
  - action：非 other 即固定（重算不采纳变化，防漂移）；other 可在带来新的完整
    输入时升级，绝不降级；
  - targets：随新的完整 rawInput 快照重算刷新（绝对路径化，按 workdir），绝不
    回退——空快照保留旧值；与 ACP `locations[]` 合并去重；
  - background：与 action 同规则，判定后固定，判定不了不标（不影响正确性）。

### 5.5 聚合规则与 stream / message 模式

- 聚合在 server 端执行（正式路径，stream 模式）；聚合键 = `(session_id,
  message_id, subagent)`；同 message 内按 `block_index` 分组、同块 text 顺序
  追加；闭合判定：新 message_id / role 变化 / 显式 message_end / turn_finished。
- `message_id` 不是跨执行的全局标识。一个 Baton 连接在 server 绑定到确定的
  turn 与 job；server 持久化时以 `(turn_id, job_id, message_id, role, subagent)`
  区分消息。消费方不得只凭 `message_id` 合并不同 job 的输出，也不得从时间或
  provider 名称推测 job。
- 完整 `message` 事件自带闭合语义。进程在 `turn_finished` 之前退出时，server
  可以保存仍在缓冲区中的内容，但该记录没有闭合时间；消费方不得把静默当成
  `message_end`。
- `output_mode = "message"` 时 baton 侧按同一份规范合成完整 `message` 事件
  （含首 chunk 的 `synthetic_message_id`），不再上行 chunk——规范只有一份，
  实现位置可切换。

## 6. 可靠性：event_id 去重 / 写确认 / 断线补发 / 退出码

四机制承担可靠性（无 watchdog、无逐帧确认）：

1. **event_id 去重**：baton 是唯一发送方、单出口顺序发送；server 按事件
   `event_id` 去重。
2. **写确认（ack）**：server 每把一批事件持久化保存之后，按需下发 `ack` 命令
   （携带已持久化的最大 `event_id`）。确认调度：批次内出现消息闭合边界
   （`message_chunk` 的 `message_id` 变化，即前一条消息结束）立即确认；长时间
   无闭合边界时按最小间隔节流（1 秒）。baton 收到即释放对应暂存帧——连接健康
   时暂存量始终很小，长 turn 不会触及暂存上限。背景：2026-11-04 真实故障中，
   一个 46 分钟的长 turn 累计 9999 帧，触及旧版"全量暂存到 turn 结束"的上限
   10000 被主动放弃；写确认应答就是该故障的修复。
3. **断线重连最小重叠补发**：事件先入内存暂存（只保留未确认帧，上限 10000 条，
   触顶即 server 长时间未确认的真异常，放弃本 turn）；断线后指数退避重连
   （1s 起、倍增、上限 60s、加抖动）；重连成功 → 重新 attach（同一
   `baton_instance`）→ 按 attach_ack 的 `last_event_id` 先释放已确认帧，
   **只补发该位置之后的缺口（先于新事件）**；server 去重落库。确认位置缺省
   （旧 server / 首连）时退回整体重发。
4. **退出码对账**：进程退出本身就是终态兜底信号——

| 退出码 | 含义 |
| --- | --- |
| 0 | turn 正常完成（含优雅取消，含建立阶段收到的取消） |
| 2 | 启动自检失败（catalog 未命中 / 未安装 / 配置非法） |
| 3 | attach 被拒（版本不匹配 / session 不存在），终态 |
| 4 | turn 以 error 收尾 / 暂存超限放弃 / agent 连接失败 / 建立阶段超时放弃 |
| 130 | 被信号杀死且未能优雅收尾 |

对账规则：退出码 0 但未收到 `turn_finished` → 该 turn 标记「结果未知 / 不完整」；
「长时间连不上」不设独立放弃路径——由暂存溢出 + 父进程死亡检测间接兜底
（无 watchdog 的推论）。

**建立阶段护栏（Issue #229，2026-11-15 增补）**：run_turn 之前的整段——binding
交换、打开会话（initialize / 建线程 / 恢复线程）、等待 prompt——有整体上限
（120 秒）并可被取消打断。动机：真实故障里 agent 进程活着但不应答，
`open_session` 无超时地等下去，`session_started` 上不去、server 不发 prompt，
双方互等，turn 永远显示 running，取消只能靠 server SIGKILL。护栏行为：

- 超时 → error（`startup_timeout`）+ 合成 turn_finished(error) 尽力直发，
  stdout 打印原因行（server 对账 exit=4 时采集为 error_message），退出码 4；
- 取消（cancel_turn / SIGTERM）→ turn_finished(cancelled) 尽力直发，退出码 0；
- server 侧第二道防线：job 运行 180 秒仍未收到 `session_started` 时主动终止
  并落 failed(`startup_timeout`)（覆盖旧版 baton 与事件丢失两种残缺）。
  建立 / 打开会话 / 各 RPC 的开始与结束均写 baton 文件日志（INFO），复演时
  能直接看出卡在哪一步。

**父进程死亡检测**：Linux 尽力 `prctl(PR_SET_PDEATHSIG)`，通用做法轮询
`getppid()` 变化（间隔 1s）；触发后 baton 同步终止 agent 子进程（PDEATHSIG
SIGKILL 内核兜底）并随即退出——无孤儿。

## 7. provider 接入形态

- `mode = "acp"`：子进程 + stdio 换行分隔 JSON-RPC；initialize 能力探测决定
  resume（不 replay，首选）/ load（吞 replay）/ new；补丁按
  `compat_patch`（auto / 补丁名 / none）接入实现差异。
- `mode = "exec"`：无状态兜底——每 turn 一次子进程执行；binding 恒 miss 不写回；
  `resumed=new`、`agent_session_id` 恒空、fidelity=degraded；退出码映射
  0 → end_turn / 超时被杀 → cancelled / 非 0 → error。`--thought-level` 传给
  exec 模式降级为 `thought_level_apply_failed` error 事件，不阻断。

启动参数（run）：`--conversation <槽位>`（可选，C2 增补）——对话槽位，决定
binding 读写路径（main 走既有冻结路径，其余槽位走带槽位形态，见 §4）并随
TurnContext 携带给 provider 的会话寻址链路；缺省不传 = 主槽 main，行为与
旧版逐字一致。重复传值 / 取值不合法（须匹配 `^[a-z][a-z0-9_]{0,31}$`）在
参数解析阶段拒绝（用法错误，退出码 2）。

### 7.1 agent 发起的人工请求（反向请求）

agent 运行中会反向发起需要人应答才能继续的请求。本节固定**各 provider 实际
会发出的方法**、**载荷归一形态**与**两种应答形态**（放行 / 终止）。

实测依据（P0，2026-10-21）：opencode v2.0.18、kimi 2.1.1、zcode 3.15.x
（headless app-server）。原始抓包记录见 `$HOME/.agents/tmp/p0/`（不入版本库）。

opencode 的提问类反向请求另在 2026-10-21 用 v2.0.22 与 v2.1.2 复测（抓包见
`.opencode/debug/`，不入版本库）：**v2.0.18 – v2.0.21 没有提问类反向请求，
v2.0.22 起才有**。本节各表里凡涉及 opencode 提问类的结论都标了版本号。

2026-10-22 又对着真实 opencode v2.1.2 与 zcode 3.15.3 复测了一遍（抓包见
`$HOME/.agents/tmp/ocq/`，不入版本库）：opencode 的提问链路逐项走通（能力声明、
提问请求、归一上报、下发答案、以专用错误码终止），zcode 的授权类
`interaction/requestPermission` 也真机触发到了——触发条件是**会话的执行模式**
（`build` / `guarded`），`yolo`（baton 建会话时的默认）下不触发。那一轮本机
没有装 kimi，kimi 的结论仍是 2026-10-21 P0 那轮的实测结果。

**依据强度**（本节各表都带「依据」列，实施时按它决定要不要先补验证）：

| 依据 | 含义 |
| --- | --- |
| 真机触发 | 本次真机跑出来的载荷与反应，可直接照此实现 |
| 源码推断 | 形态取自 agent 源码，**真机没有触发过**——实施前需补一次真机验证 |
| 规范 | ACP 规范定义的形态，本次未逐一真机验证 |

#### 7.1.1 触发方法集合

| provider | 授权类方法 | 提问类方法 | 依据 |
| --- | --- | --- | --- |
| opencode（acp） | `session/request_permission` | `elicitation/create`（form 模式）——**要求客户端声明 `elicitation.form`**，客户端不声明 opencode 就不发提问请求 | 真机触发（opencode v2.0.22 与 v2.1.2 实测触发到，v2.1.2 上 2026-10-22 逐项复测通过；v2.0.18 – v2.0.21 实测没有提问类反向请求） |
| kimi（acp） | `session/request_permission`（授权类：`toolCall.title` 是工具名，如 "Bash"） | **取决于客户端能力声明**：声明规范形态 `{"form": {}}` → `elicitation/create`（form 模式）；不声明（或声明成布尔形态 `{"form": true}`）→ `session/request_permission`（同一方法，`toolCall.title` 是 "AskUserQuestion"） | 真机触发（kimi 2.1.1，两类都触发到；2026-10-22 复测：能力声明的三种形态都实测过） |
| zcode | `interaction/requestPermission` | `interaction/requestUserInput` | 真机触发（zcode 3.15.x，2026-10-21 P0；授权类在 zcode 3.15.3 上 2026-10-22 复测也触发到了，触发条件是会话执行模式 `build` / `guarded`，`yolo` 下不触发） |

opencode 的两个要点：

- **版本差别**：v2.0.18 – v2.0.21 的 `question` 工具在 ACP 下不产生任何反向请求
  ——工具调用照常进 `tool_call` 事件，随后直接失败并报 "The user dismissed this
  question"，问题原文只在事件的 `rawInput` 里。v2.0.22 起改成走
  `elicitation/create`（form 模式），前提是客户端在 initialize 里声明了
  `elicitation.form`（baton 的声明见 `providers/acp/handshake.py` 的
  `build_client_capabilities()`）；
- **一次提问可能来两条请求**：opencode 配了 `permission.question=ask` 时，先发
  一条 `session/request_permission`（`toolCall.title` 是 "question"，载荷里带着
  完整的问题原文）来要「提问工具的放行许可」，再发一条 `elicitation/create`
  （真正的问题）。前一条 baton **直接自动放行一次**（应答
  `{"outcome": {"outcome": "selected", "optionId": "once"}}`，即 allow_once，
  绝不回 allow_always），**不上报成人工请求**；后一条照常挂起上报。
  （v2.1.2 上复测确认：放行后 opencode 紧接着发出提问请求，整轮只有 1 条
  `human_request` 事件，对应的是 `elicitation/create` 那条。）

zcode 的 `interaction/requestPermission` 在 2026-10-22 用 zcode 3.15.3 真机
触发到了，触发条件是**会话的执行模式**：改成 `build`（改文件前先问）或
`guarded`（遇到识别出的危险命令才问）就会触发；`yolo`（全放行，baton 建会话
时用的就是这个）下不触发。**之前那轮的说法方向说反了**：headless 的自动放行
清单只覆盖 `CreateWorkflow` / `AmendWorkflow` 这两个工具，**其余工具一律走
真正的授权请求**，不是「除这两个之外都自动放行」——早前几轮触发不了，真正
原因是会话执行模式是 `yolo`。实测的载荷与应答形态与下面 §7.1.2 / §7.1.3
两张表里原来标注「源码推断」的写法完全一致。

zcode 的提问自动应答与运行偏好开关（2026-11-07 增补，Issue #66）：zcode 3.17.x
对 `AskUserQuestion` 有内置的 300 秒定时器，到点自动以空答案 accept 收尾并继续
执行（§7.1.5 的「轮次中途自行结束提问」）。该定时器由 CLI 向客户端请求的运行
偏好控制——会话建立阶段 CLI 以客户端方法 `session/requestRuntimePreferences`
询问（materialization / user-execution 两个 scope 都会出现），应答里的布尔键
`askUserQuestionAutoResolutionEnabled` 直接决定定时器开关，**缺省为 true**。
baton 对已验证版本线（3.17.x，应答 schema 严格模式实测，包体 3.17.2）在该应答
中显式返回 `false` 关闭定时器，提问等待回到与其他 provider 一致的无时限形态；
未验证版本不带该键（多带不认识的键会让整个应答解析失败、会话建立报错），此时
依靠 §7.1.5 的识别与上报兜住状态呈现。逐版本实测结论记入 providers.md。

kimi 的两个要点（2026-10-22 真机复测，kimi 2.1.1）：

- **提问走哪条方法取决于客户端能力声明**：客户端在 initialize 里声明
  `elicitation.form`（规范形态 `{"form": {}}`，baton 用的就是这个）时，提问走
  `elicitation/create`；不声明时走 `session/request_permission`
  （`toolCall.title` 是 "AskUserQuestion"）。布尔形态 `{"form": true}` 不算数——
  kimi 认的是「`form` 是非空对象」，声明成布尔仍然走老方法。**在 kimi 2.1.1
  上**，提问类两条路都实测触发到；
- **被拒后 kimi 会退回老路**：kimi 拿**同一个 `toolCallId`** 退回
  `session/request_permission` 再问一次（kimi 自己的 stderr 写的是
  `acp: elicitation/create failed; falling back to request_permission`），
  同一个问题因此会被上报两次人工请求，两条的选项列表还不一样
  （`["继续","暂停"]` 与 `["继续","暂停","Skip"]`）。baton 按 §7.1.6 的规则
  处理：同一个 `toolCallId` 只上报一次、不再问用户。

> **补充（2026-10-22）**：zcode 授权类的真机验证已补上（zcode 3.15.3，
> 会话执行模式 `build` / `guarded`）。补测条件是「把会话执行模式从 `yolo`
> 改成 `build` 或 `guarded`」，不是「本机缺两个工具」。

**不属于人工请求**、维持现状应答的方法（勿并入上表）：

| 方法 | 性质 | 依据 |
| --- | --- | --- |
| `interaction/requestProviderRuntimeHeaders`（zcode） | 取模型请求的运行时凭据 | 真机触发（zcode 3.15.x，2026-10-21 P0） |
| `session/requestRuntimePreferences`（zcode） | 取运行时偏好 | 真机触发（zcode 3.15.x，2026-10-21 P0） |
| `interaction/requestOfficialMcpAuthHeaders`（zcode） | 取 MCP 授权头 | 源码推断（zcode 3.15.3 真机未触发） |
| `interaction/browserList` / `interaction/browserExecute`（zcode） | 浏览器控制 | 源码推断（zcode 3.15.3 真机未触发） |

provider 声明之外的方法，一律按现状回「方法不存在」（-32601）。

**baton 的处理流程（P1 实现）**：声明为人工请求的方法 → 挂起（不应答 agent）
→ 上报 `human_request` 事件 → 等 `human_request_resolve` 命令 → 按决定应答
agent。声明之外的方法直接回「方法不存在」，与本节表格一致。

**例外：模式切换审批自动拒绝（2026-11-09 增补，zcode；2026-11-14 扩展到
ACP，Issue #220；`--decline-mode-switch`）**：
agent 调用 ExitPlanMode（plan 模式切到执行模式前的计划审批）时发出的反向
请求，在挂起之前被直接按该方法的拒绝形态应答（§7.1.3）：不生成 request_id、
不挂起、不上报 `human_request` 事件，与 opencode「提问授权自动放行」（本节
前文）并列为不上报的例外。agent 收到拒绝后按自己的路径继续，turn 照常收尾。
轨迹两条：baton 日志一行 + `notice` 事件一条（§5.2）。**工具帧同步抑制
（2026-11-15 增补，Issue #237）**：ExitPlanMode 的工具帧也不上报——被拒的
调用永远不会再有终态帧（zcode 对未执行的调用停在 scheduled 后不再发帧，
ACP 对取消的调用同样不发终态），报出去就是一行永远 pending 的 tool_call
事件。normalizer 按调用 id 整体忽略该调用的全部帧（首帧按 title 命中后
登记，含后续不带 title 的 update 帧），因此 `tool_call` 事件不产生、
`turn_finished.open_tool_calls` 不收录该调用。该抑制与
`--decline-mode-switch` 开关无关（`=false` 恢复人工审批时请求照常上报成
`human_request`，工具帧照常抑制——人工审批本来就是不携带 plan 的固定文案
盲批，呈现不需要工具行）。两条识别线路：

- zcode：经 `interaction/requestUserInput` 发出，`prompt` 字段是固定文案
  `Tool ExitPlanMode requires user interaction`（真机实测于 zcode 3.15.x 与
  3.17.x；归一后成为事件的 title），选项只有 Approve 一项，拒绝形态
  `{"action": "decline"}`；
- ACP：经 `session/request_permission` 发出，`toolCall.title` 精确等于
  `ExitPlanMode`（真机实测于 kimi 2.4.x，现场 cs_01m7d8erpw4kke8snh9qg17bvx；
  选项是「修订 / 进入实施」这类语义选项），拒绝形态是 ACP 规范的取消
  `{"outcome": {"outcome": "cancelled"}}`。

AskUserQuestion 的真实提问（prompt 是另一条固定文案 / title 是
`AskUserQuestion`）、提问类与普通授权类（title 是工具名）不命中，照常挂起
上报；其余 provider（cursor 无人工请求能力，codex / exec 未实测到该请求）
不实现该行为（传入参数无效果；工具帧抑制在 normalizer 一处实现，对全部
provider 的工具帧生效）。`--decline-mode-switch=false` 恢复人工审批
（现状行为）。agent 升级改文案 / 工具名时识别失效，行为退回挂起上报
（现状）。

#### 7.1.2 载荷归一

归一后的形态（`human_request` 事件 `data`）：

```json
{"request_id": "<baton 进程内唯一标识>",
 "kind": "permission | question",
 "title": "<标题>",
 "description": "<问题正文>",
 "options": ["<选项1>", "<选项2>"],
 "tool_call_id": "<底层请求标识，zcode 为 null>"}
```

各字段的取法：

| provider / 方法 | kind | title | description | options | 依据 |
| --- | --- | --- | --- | --- | --- |
| ACP `session/request_permission`，授权类（opencode / kimi） | permission | `toolCall.title`（opencode 是命令串，kimi 是工具名） | `toolCall.content` 里的文本（kimi 是嵌套内容块，取内层 text；取不到时改用 `title` + `rawInput`） | `params.options[].name`（按出现顺序；选项的 `kind` 决定允许 / 拒绝语义，`optionId` 用于回选） | 真机触发（opencode v2.0.18 / kimi 2.1.1） |
| ACP `session/request_permission`，提问类（kimi） | question | `toolCall.title`（恒为 "AskUserQuestion"） | `toolCall.content` 里的文本（问题正文，kimi 是嵌套内容块，取内层 text） | `params.options[].name`（问题选项文字，`optionId` 形如 `q0_opt_0`、`q0_skip`，回选时原样带回）。**提问类不收 `kind=reject_once` 的选项**（如 "Skip"，2026-11-10 起过滤，Issue #102：拒绝语义由 DECLINE 按钮承载，混进选项会渲染成普通选项；授权类保留——reject_once 就是授权的 deny 通路） | 真机触发（kimi 2.1.1） |
| ACP `elicitation/create`，提问类（opencode） | question | 单问题取该字段的 `title`；多问题取第一问的 `title`（字段名形如 `q0`、`q1`；`*_custom` 的自由填写字段跳过） | 单问题取该字段的 `description`；多问题按顺序拼接逐问正文 | 每个字段 `oneOf[]` 里每一项的 `const`（没有 `oneOf` 时取 `enum`；多选字段取 `items` 里的值）。**自由填写字段（`<字段名>_custom`）不再追加为 "(other)" 选项**（2026-11-10 起，Issue #102：客户端统一用每问的输入框收自由输入，伪选项会渲染成普通选项且多问题应答时被回绝；字段名照记，逐问自由文本经应答翻译写回该字段）。`questions[]` 逐问条目**单问题也带恰好 1 条**（与 zcode 一致），逐问另带 `multiSelect`（`type` 是 `array` 的字段）与 `option_details`（`oneOf[]` 项的 `description`）；旧 `options` 按顺序铺平 | 单问题真机触发（opencode v2.0.22 / v2.1.2）；多问题按同一 JSON 结构处理，2026-11-08 与 kimi 一起补齐 |
| ACP `elicitation/create`，提问类（kimi） | question | 单问题取该字段的 `title`；多问题取第一问的 `title` | 单问题取该字段的 `description`；**kimi 的字段没有 `description`**，单问题回退取 `params.message`，多问题在合并正文行数与问题数一致时按顺序逐行拆分，再按顺序拼接进旧 `description` | 每个字段 `oneOf[]` 里每一项的 `const`；**kimi 没有自由填写字段**（没有 `<字段名>_custom`），逐问自由文本走接续（§7.1.7）；`questions[]` 逐问条目单问题也带恰好 1 条；旧 `options` 按顺序铺平 | 单问题真机触发（kimi 2.1.1，2026-10-22 复测）；多问题真机触发（kimi 2.4.1，2026-11-08，Issue #71） |
| zcode `interaction/requestUserInput` | question | **协议提示语（"Tool … requires user interaction" 格式的 `prompt`）不再当标题**（2026-11-10 起，Issue #102）：命中该格式时取 `questions[0].header`，识别不到该格式时保留 `prompt` 原文（无则仍取 header） | `questions[0].question`；多个问题时按顺序拼接 | `questions[].options[].label`（同一问题下按顺序铺平；`value` 与 `label` 相同）；`questions[]` 逐问条目（header / question / 该问自己的 options，正文为空的条目不进——zcode 的多问题应答按问题正文做键），逐问另带 `multiSelect`（`questions[].multiSelect`）与 `option_details`（`options[].description`） | 真机触发（zcode 3.15.x，2026-10-21 P0；`questions[]` 逐问保留 2026-11-05 增补，实测会话 cs_01m6nhe07 两个问题被合并呈现、应答被 zcode 丢弃后修复） |
| zcode `interaction/requestPermission` | permission | `toolName` | `reason` | `options[].name`（每个选项自带 `response` 对象，放行时原样回给 zcode） | 真机触发（zcode 3.15.3，载荷形态与之前标注「源码推断」时写的完全一致） |

**ACP 提问类与授权类用的是同一个方法**（`session/request_permission`），靠
`toolCall.title` 区分：等于 "AskUserQuestion" 是提问类，其余是授权类（真机
实测：kimi 提问时 title 是 "AskUserQuestion"，授权时 title 是 "Bash"）。
**这条判断只适用于 `session/request_permission`**——表单形态的提问请求
（`elicitation/create`）载荷里没有 `toolCall.title`，一律按提问类处理。

**表单形态（`elicitation/create`）与选项列表形态完全不同**：问题与可选值都在
`requestedSchema` 里——`properties` 的每个字段是一个问题（字段名形如 `q0`、
`q1`），字段里的 `oneOf` 或 `enum` 是这个问题的可选值；同名前缀加 `_custom`
后缀的字段是同一个问题的自由填写入口。归一保留**全部非自由填写字段**：
逐问上报 `questions[]` 条目（单问题也带恰好 1 条，2026-11-10 起），回答按原
字段名逐问写回；旧 `description` 按问题顺序拼接，旧 `options` 按问题顺序铺平。
自由填写字段必须跳过，不能算作独立问题；它也不进选项列表（见上表
opencode 行），逐问自由文本由应答翻译写回该字段、没有该字段的形态走接续。
**取不到可选值时 `options` 为空**（字段里既没有 `oneOf` 也没有 `enum`，也没有
自由填写字段）：客户端无从选择，只能终止本轮——给出任何选项都会被回绝为参数
非法（`-32602`）。

**多选字段（`type` 是 `array`）还没有真机数据**：opencode 的 `question` 工具只
产出单选字段——9 份真实载荷（`requestedSchema.properties` 里只有 `q0`，`type`
是 `string`，与自由填写字段 `q0_custom`）里一次都没有出现过 `type` 是 `array`
的字段。上表里「多选字段取 `items` 里的值」是按 JSON 结构写的防护写法，在
opencode 上还没有对应的真实载荷可以验证，如实记为**待补**——缺的条件是
「opencode 侧要能产出 `type` 是 `array` 的提问字段」。

载荷里的 `sessionId` / `turnId` / `requestId` 等字段不进入归一形态，但需原样保留
以便回指（zcode 的 `requestId` 是它自己生成的应答关联键）。归一形态的
`tool_call_id` 字段：ACP 类请求带 `toolCallId`（排障与日志回指用），zcode 的
归一形态恒为 null。该字段不参与任何去重（去重机制已删除，§7.1.6）。

#### 7.1.3 应答形态

**放行（人工给了答案）**——把答案翻译回该 provider 的应答格式：

| provider / 方法 | 应答格式 | 依据 |
| --- | --- | --- |
| ACP `session/request_permission` | `{"outcome": {"outcome": "selected", "optionId": "<选中的 optionId>"}}` | 真机验证（opencode v2.0.18 / kimi 2.1.1 都按 optionId 选中后继续执行） |
| ACP `session/request_permission`，取消 | `{"outcome": {"outcome": "cancelled"}}` | 规范（ACP 规范定义，本次未真机验证） |
| ACP `session/request_permission`，opencode 的提问授权请求 | `{"outcome": {"outcome": "selected", "optionId": "<allow_once 那项的 optionId>"}}`（baton 自动放行，只放这一次，绝不回 allow_always） | 真机验证（opencode v2.0.22 与 v2.1.2 + `permission.question=ask`：放行后 opencode 继续发提问） |
| ACP `elicitation/create` | 单问题：`{"action": "accept", "content": {"<字段名>": "<答案>"}}`；多问题：`content` 按 `answers` 的顺序包含每个问题字段的答案，如 `{"q0": "<第一问答案>", "q1": "<第二问答案>"}`。逐问 `{choice, text}`（2026-11-10 修订，Issue #102）：`text` 非空且该问有 `_custom` 字段时写 `{<字段名>_custom: text}`（文本优先，选项不再重复写——opencode 两个都填时模型看到自由文本）；该问没有 `_custom` 字段（kimi）时**整体转接续**（逐问答案拼段补发 prompt，§7.1.7）。缺答、答案数量不符或用了其他问题的选项时 `-32602` 回绝；多选字段的值是数组 | 单问题真机验证（opencode v2.0.22 / v2.1.2：工具变 completed，答案回到模型）；多问题字段映射 2026-11-08 按 kimi 2.4.1 真实载荷补齐，kimi 与 opencode 共用 |
| ACP `elicitation/create`，取消 | `{"action": "decline"}`（拒绝）或 `{"action": "cancel"}`（取消） | 规范（ACP 规范定义，本次未真机验证） |
| zcode `interaction/requestUserInput`，单问题 | `{"action": "accept", "content": {"answer": "<答案>"}}`（放弃用 `{"action": "decline"}`） | 真机验证（zcode 3.15.x，2026-10-21 P0：模型收到了答案并继续） |
| zcode `interaction/requestUserInput`，多问题 | `{"action": "accept", "content": {"answers": {"<问题原文>": "<该问答案>", …}}}`（逐问映射，键是问题正文——选项的 `value` 与 `label` 相同）。逐问 `{choice, text}`（2026-11-10 修订，Issue #102）：单选 + 补充 → 「选项\n文本」拼进一个字符串；多选问题 → 字符串数组（原生多选形态，带补充时附加在数组末尾）；纯自由输入 → 文本本身直填（zcode 不认非选项值时由接续 / 新 turn 重发承载，上层语义不变——Issue #102 定稿）。某问缺答或选项不属于该问时 `-32602` 回绝 | 真机验证（2026-11-05，会话 cs_01m6nhe07：裸 `content.answer` 在两问请求里被 zcode 整个丢弃、AskUserQuestion 以 requires user answers 失败；zcode.cjs 的答案提取按问题正文做键、裸 `answer` 仅单问题生效） |
| zcode `interaction/requestPermission` | 选中选项自带的 `response` 对象（如 `{"decision": "allow", "reason": "Approved once"}`），原样回给 zcode | 真机验证（zcode 3.15.3：选中「Allow once」后原样回该选项自带的 `response` 对象，工具照常执行） |

**zcode 授权类的选项数量不是固定的三个**：`build` 模式下是三个（Allow once /
Always allow in this project / Deny）；`guarded` 模式下的高风险命令只有两个
（Allow once / Deny），**没有「Always allow in this project」**——不能假设授权
请求一定带三个选项。

**拒绝（用户拒绝做选择）**——决定命令 `action=decline` 时（2026-11-10 语义
修订，Issue #102）：decline 的语义是「用户拒绝做选择，请用推荐答案继续」，
**不是取消提问**。baton 把它**合成成固定文本应答**（`DECLINE_TEXT` = 「用户
拒绝做选择，请使用推荐答案」）再走 answer 的既有翻译与送达路径——多问题
请求逐问都填这条文本；单问题（或表单带 `_custom` 字段）直达（zcode 进
`content.answer`、opencode 填 `_custom` 字段），kimi 等无自由文本字段的形态
走接续（§7.1.7，同连接补发该文本）。decline 的决定不允许携带
`choice` / `text` / `answers`（server 侧校验拦截，baton 侧恒空）。

provider 的**原生拒绝形态**保留为内部基础件，供三处使用——自由文本应答的
接续（拒绝形态应答 + 同连接补发 prompt）、agent 自行结束请求后的干净退出
（`human_request_closed`，写回的内容 agent 早已丢弃）、ExitPlanMode 模式切换
审批的自动拒绝（§7.1.1 的例外）：

| provider / 方法 | 原生拒绝形态 | 依据 |
| --- | --- | --- |
| ACP `session/request_permission` | `{"outcome": {"outcome": "cancelled"}}` | 规范（ACP 规范定义，未真机验证） |
| ACP `elicitation/create` | `{"action": "decline"}` | 规范（ACP 规范定义，未真机验证） |
| zcode `interaction/requestUserInput` | `{"action": "decline"}` | 形态取自 zcode 源码（§7.1.3 放行行的「放弃用」注记）；decline 分支未真机验证。2026-11-09 起该形态被 `--decline-mode-switch` 自动拒绝使用（§7.1.1 的例外），接续与干净退出也用它 |
| zcode `interaction/requestPermission` | **不支持**：baton 以 `-32602` 回绝 | 该方法没有记载过拒绝形态；授权请求自带 Deny 选项，拒绝靠 `answer` 选中 Deny 项 |

**终止（不允许等待人工）**——用专用错误码应答，见 7.1.4。

放行时各字段的取法（P1 实现）：

- `choice` 是选中的**选项文字**，baton 按选项文字回查 provider 的原始选项条目，
  再取出应答所需的字段（ACP 取 `optionId`；zcode 授权类取 `response` 对象）；
- 选项文字对不上（不在该请求的 `options` 内）→ baton 以 JSON-RPC 标准错误码
  `-32602`（参数非法）应答 agent，agent 走自己的失败路径——不悬挂；
- `text`（补充说明）只在应答格式支持自由文本时送达 agent——zcode 提问类的
  `content.answer` 同时装选项文字与补充说明（中间换行）；ACP 授权类与 zcode
  授权类的应答格式没有自由文本字段（协议 §7.1.3 定的形态），`text` 送不到
  agent；
- **表单形态（ACP `elicitation/create`）的自由文本写进自由填写字段**
  （`<字段名>_custom`）：单问题的整体 `text` 与多问题逐问 `answers[].text`
  同路——有 `_custom` 字段直达填入（选项值必须符合 `requestedSchema`，自由
  文本不在选项值域内），没有的形态走接续（见下表）。

**自由文本应答（`choice` 为空、`text` 非空；多问题为逐问 `answers[].text`）的
分流（2026-11-08 增补，Issue #69；2026-11-10 扩到逐问，Issue #102）**
——baton 按请求形态决定送达方式，server 不感知：

| 请求形态 | 送达方式 | 依据 |
| --- | --- | --- |
| zcode 提问类·单问题 | **直达**：`content.answer` = 纯文本（既有行为，`content.answer` 是自由字符串） | zcode 3.15.x 实测（P0）；2026-11-08 固化为协议承诺 |
| zcode 提问类·多问题 | **直达**：逐问自由文本作为该问 `content.answers` 的值直填 | Issue #102 定稿；zcode 不认非选项值时由接续 / 新 turn 重发承载（上层语义不变） |
| ACP 表单·带 `_custom` 自由填写字段（opencode，单问题整体 text 或多问题逐问 text） | **直达**：`content` 填 `{<字段名>_custom: text}`——server 不需要先选中自由填写选项，baton 直接填入 | opencode v2.1.2 表单原生带 `_custom`；kimi 2.4.1 反查证实不带 `_custom` 的表单无法携带自由文本（反向映射只认逐字等于选项 label 的值，其余防御性丢弃） |
| ACP 表单·无 `_custom`（kimi 单问题或多问题的任一问带 text）与 ACP `session/request_permission` 提问类（kimi） | **接续**：按该方法的拒绝形态应答 agent + 按 §7.1.7 同连接补发 prompt（多问题时逐问答案拼成一段：每问一行「小标题：选择「…」/ 回答「…」」，整段送达） | kimi 两条提问路径的应答格式都没有自由文本字段（2.4.1 包体反查 `elicitationResponseToQuestionAnswers`） |
| 全部授权类（kind=permission） | **不放行**：以 `-32602` 回绝（错误信息注明「授权类请求不支持自由文本应答」）——server 校验之外的双层防御 | 授权的应答必须是选项 |

#### 7.1.7 自由文本应答的接续（2026-11-08 增补，Issue #69；2026-11-11 修订，Issue #120）

无法直达的请求形态（kimi 提问类）收到自由文本应答时，baton 在**本进程、本
连接**内消化「拒绝 + 结束当前轮 + 以用户文本继续」，ACP 轮边界不上报——上
层（server / 界面）看到的是同一个 turn 内「提问 → 用户自由文本（role=user
消息）→ agent 带着上下文继续」：

1. **拒绝应答**：baton 按该请求的拒绝形态应答 agent（挂起解除，拒绝全链路
   既有），`text` 登记为接续待发文本；
2. **主动结束当前轮**（2026-11-11 修订，Issue #120）：登记接续文本后 baton
   **立即发送 `session/cancel` 内部取消当前轮**——agent 以 `cancelled` 收尾，
   模型不再带着「用户未作答」的工具结果继续跑后续工作。此前版本等第一个 ACP
   轮「自然收尾（模型『你未作答』等自发行为）」，现场实测模型会带着未作答结
   论继续干几分钟（cs_01m749m2w75560h0bceaxantpc），期间用户取消还会把接续文
   本一并作废。轮边界照旧**不**上报 `turn_finished`，也不重复上报
   `turn_started`；
3. **接续原文上报**：上报一条 `role=user` 的 `message_chunk`（`content` 为
   单个 text 块，`message_id` 为 baton 合成 ID）——走与 agent 消息同一条
   通道，消费方按既有 user 消息形态呈现；
4. **同连接补发**：对同一会话再发一次 `session/prompt`（接续文本为单文本
   块），第二个 ACP 轮的事件自然流入同一条上报流；
5. **合并收尾**：最终只上报一个 `turn_finished`——`stop_reason` 取末轮、
   `usage` 按 §5.2 的口径合并（token 类键逐轮相加；`used` / `size` / `cost`
   是 agent 侧会话累计值，取末轮）、`duration_ms` 贯穿计算、`turn_started`
   不重复上报。

**重问防护（baton 内聚）**：接续待发窗口内（拒绝已应答、接续 prompt 未发出；
内部取消把窗口压缩到毫秒级，但取消送达前的在途重问仍可能落入）agent 重问 →
baton 对新提问自动按拒绝形态应答、**不上报** `human_request` 事件（用户不被
打扰），上限 2 次；超限恢复挂起上报、等待 server 决定（接续文本仍保留）。
授权类请求不自动拒绝——静默拒绝工具调用不安全，照常挂起上报。

**失败与取消（2026-11-11 修订，Issue #120：区分内部取消与用户取消）**：两种
`cancelled` 结局语义不同——

- **baton 的内部取消**（步骤 2 为回填发起）：接续文本照常注入补发，不算取消；
- **server 下发的用户取消**（`cancel_turn` / SIGTERM）：接续文本作废、turn 按
  既有取消路径收尾；用户取消随时生效并覆盖内部取消（两者竞争时以用户取消为
  准）。进程终止在接续等待期照常生效；接续 prompt 已发出后的取消与普通 turn
  取消一致。
- 补发前的轮以错误（RpcError / 连接断开）收尾时，接续文本作废、turn 按既有
  error 路径收尾。

#### 7.1.4 应答 agent 的专用错误码 `human_request_terminated`

| 项 | 值 |
| --- | --- |
| 数值 | `-32001`（JSON-RPC 服务端错误码段，与 -32601 同类） |
| 消息 | `本环境不允许等待人工，请结束本轮并把问题写进最终回复` |
| 语义 | 本环境不允许等待人工，请结束本轮并把问题写进最终回复 |
| 适用范围 | baton 应答 agent 的反向请求时使用。**不属于 §5.2 的 envelope error 码集合**（那套是 baton 上报 server 的事件码，两套码互不相干） |

实测反应（2026-10-21 的 P0 一轮与 2026-10-22 的复测一轮，均不悬挂）：

| agent / 场景 | 反应 | turn 终态 | 依据 |
| --- | --- | --- | --- |
| kimi，授权类 | 该工具判失败，模型写一句「权限被拒绝」的说明 | `end_turn` | 真机触发（kimi 2.1.1） |
| kimi，提问类 | 该问题被判「取消」（agent 记 warn：`requestPermission (question) failed; dismissing`），工具状态仍是 completed；模型写一句「我已提出问题但你暂时未作答」 | `end_turn` | 真机触发（kimi 2.1.1） |
| opencode，授权类 | 该工具判失败，无后续输出 | `cancelled`（无最终回复） | 真机触发（opencode v2.0.18） |
| opencode，提问类（v2.0.18 – v2.0.21） | 那几个版本没有提问类反向请求：工具直接失败（报 "The user dismissed this question"） | `cancelled` | 真机触发（v2.0.18 / v2.0.21） |
| opencode，提问类（走 `elicitation/create`，v2.0.22 起才有） | 该问题被当成「用户放弃了这个问题」：工具转 `failed`，报 "The user dismissed this question" | `cancelled`（无最终回复） | 真机触发（opencode v2.1.2，2026-10-22 复测：baton 正常产出 `turn_finished`，没有悬挂；v2.0.22 上只确认了提问请求本身） |
| zcode，提问类 | 该工具判失败，**模型把问题原文写进最终回复** | `turn.completed`（成功） | 真机触发（zcode 3.15.x，2026-10-21 P0） |

2026-10-22 那轮只测了 opencode v2.1.2 与 zcode 3.15.3，本机没有装 kimi，
上表 kimi 那两行仍是 2026-10-21 P0 的实测结果（kimi 2.1.1），那一轮没有复测。

**两件容易混的事**（opencode v2.1.2）：

- 「客户端**没有**声明 `elicitation.form`」时，opencode 取消表单、让模型自己拿
  主意（错误信息是 "The question couldn't be shown to the user in this client"），
  终态是 `end_turn`；
- 「客户端**声明了**能力、但用 `-32001` 拒绝应答」时，opencode 把提问当成用户
  放弃，终态是 `cancelled`（上表「走 `elicitation/create`」那一行）。

这两种情形终态不同，不要混。

因此「问题必定到达用户」不能只靠 agent 配合：zcode 会照做，kimi 与 opencode
v2.0.18 – v2.0.21 不会（kimi 提问类被取消时，模型说的是「你暂时未作答」，问题
原文并没有进最终回复）。opencode v2.0.22 起会把提问发出来（走
`elicitation/create`），但用专用错误码终止时（v2.1.2 实测）终态是 `cancelled`，
问题原文同样没有进最终回复。收尾时用 `human_request` 事件里的原文补上（优先取
该 job 最终 assistant 消息，为空或不含问题时用事件的 `title + description`
合成）。

#### 7.1.5 挂起期间的行为（P1 实现）

- **baton 一律挂起**：收到人工请求后不答复 agent（agent 的进程与反向请求的
  应答通道都保持打开），只上报 `human_request` 事件，等 server 的决定命令。
  模板属性不传给 baton——决定点集中在 server 一处；
- **断线不影响挂起**：baton ↔ server 的 WS 断线与 agent 端的等待是两条通道。
  断线后 baton 主动重连（不等下一次发送——挂起时没有新事件可发），按确认位置
  补发暂存缺口（若那条 `human_request` 事件已被确认释放则不重发，server 侧的
  未决请求仍然有效）；未被确认时它会再次到达，server 按 `event_id` 去重并据此
  下发决定命令，挂起的请求照常恢复；
- **agent 自行收尾**：部分 agent 对自己的反向请求有内置超时，等不及就放弃并
  结束本轮。此时 `turn_finished` 先到，baton 释放挂起的请求（不再等人工），
  迟到的 `human_request_resolve` 被幂等回绝（error `bad_params`，不影响 turn）；
- **agent 轮次中途自行结束提问**（2026-11-07 增补，Issue #66）：与上一条不同，
  有的 agent 对提问类反向请求有内置计时器，到点**自动作答并继续执行**——轮次
  不结束，`turn_finished` 的释放路径覆盖不到（已实测：zcode 3.17.x 对
  `AskUserQuestion` 内置 300 秒定时器，到点以空答案 accept 收尾并继续，用户
  迟到提交的答案被 CLI 静默丢弃）。baton 的识别与上报：question 类请求仍挂起
  且未收到决定时，观察到对应的提问工具调用到达终态（zcode 按
  `AskUserQuestion` 的 `tool_call` 终态帧识别；请求没有底层工具调用标识，按
  事件顺序关联，并发多问的极端场景按先后顺序关闭最早挂起的一条）→ 关闭挂起
  项（不再等待、不再写回应答）并上报 `human_request_closed` 事件，server 据此
  撤掉等待态（界面显示「agent 已自行继续」，迟到提交按 409 回绝）。zcode 3.17.x
  上这个计时器另有运行偏好开关（见 §7.1.1 的 zcode 行）：baton 对已验证版本
  显式关闭，提问等待回到无时限形态，本条识别与上报作为防护层保留；
- **baton 侧不设内部超时**：baton 一直等 server 的决定，自己不计时。server 若既
  不下决定也不取消，挂起会一直持续（agent 那边同样在等）。终止由 server 负责——
  步骤级 / turn 级超时到点时终止 baton 进程：先发 SIGTERM，baton 收到后走优雅
  取消，转成 agent 的取消通知（ACP 的 `session/cancel`、zcode 的 `session/stop`）；
  agent 响应后 turn 以 `cancelled` 收尾、挂起的请求随之释放、baton 退出码 0。
  agent 是否理会挂着时的取消通知取决于 agent 实现——不理会时挂起持续，由 server
  强制终止进程（`cancel_turn` 命令走同一条路径）；
- **baton 侧不设内部超时**：baton 一直等 server 的决定，自己不计时。server 若既
  不下决定也不取消，挂起会一直持续（agent 那边同样在等）。终止由 server 负责——
  步骤级 / turn 级超时到点时终止 baton 进程：先发 SIGTERM，baton 收到后走优雅
  取消，转成 agent 的取消通知（ACP 的 `session/cancel`、zcode 的 `session/stop`）；
  agent 响应后 turn 以 `cancelled` 收尾、挂起的请求随之释放、baton 退出码 0。
  agent 是否理会挂着时的取消通知取决于 agent 实现——不理会时挂起持续，由 server
  强制终止进程（`cancel_turn` 命令走同一条路径）；
- **probe 调试模式没有 server 可询问**：人工请求照样上报，但不挂起等待，直接以
  终止语义应答（专用错误码 `-32001`）——agent 不悬挂。模式切换审批请求
  （ExitPlanMode，zcode 固定文案 / ACP toolCall.title）在 probe 下同样被
  `--decline-mode-switch` 自动拒绝（比终止语义应答更早完成，agent 不悬挂，
  见 §7.1.1 的例外）。

#### 7.1.6 重复请求与子代理归属

**重复请求的处理（2026-11-10 第二次修订，Issue #106）**：按等待状态分两半——

- **未决去重（恢复）**：zcode 对未应答的 `interaction/requestUserInput` 会
  **持续重发**同一问题（实测节奏 1/2/4/8s 后稳定每 10s 一次，2 分钟 17 条、
  重发载荷除 requestId / toolCallId 外逐字段一致，之后超时放弃；现场
  cs_01m70v2btm86z17pats6wwdjhy）。同键请求在等待决定期间**共用同一个挂起
  Future、不重复上报**——键取标识键 `(session_id, tool_call_id)`（ACP 类）
  或文本键 `(session_id, kind, title, description)`（zcode，tool_call_id
  恒 null）；决定下来（或 agent 放弃）时所有底层请求一起得到应答。Issue
  #102 曾整体删除该机制并判断触发场景不出现，Issue #106 实测证伪后恢复；
  删除期间的后果：17 条独立挂起里 16 条无人应答（resolve 按 request_id
  只命中一条），turn 永久卡死。
- **决定复用（维持删除）**：决定做出**之后**到达的同键请求不复用上次的
  决定——照常生成新 `request_id`、再次上报、再问一次用户（Issue #102 删除，
  未被 #106 证伪；键随共享条目全部结束而清除，决定后的重发不会误合并）。
- **放弃时全批关闭**：zcode 重试超限放弃提问（AskUserQuestion 工具调用置
  终态）时，baton 关闭**全部**挂起提问（含共用挂起的全部重发条目，各按
  §7.1.3 拒绝形态应答 agent），并以上报列表首条发 `human_request_closed`
  事件——此前只关最早一条，其余条目永久无响应（Issue #106）。

**子代理归属**（2026-11-03 增补，2026-11-04 修订）：`human_request` 事件的
envelope `subagent` 字段按两级解析（§4.1；决策 17）：

1. 请求载荷里能翻译出子代理信号的（`_meta.opencode/child-session`，经补丁
   翻译）直接采用；
2. 载荷缺该信号时（opencode v2.1.2 实测：`elicitation/create` 不带 `_meta`，
   只带子代理 session 前缀的 `toolCallId`，形如 `ses_xxx:call_yyy`；主 agent
   的工具调用 id 是裸 id），取 `toolCallId` 的 session 前缀回退查登记表——
   登记表由本 turn 的 `session/update` 私有信号（子代理 session id → 名称）
   维护，主 agent 的裸 id 查不中，保持 null。

两级都取不到如实 null，不做假归属。

#### 7.1.8 codex 的两套提问机制与异步接续（2026-11-14 增补，Issue #194）

codex 的提问有两条通路，`human_request` 事件复用既有键形（不新增键、
协议版本不变），形态差异全部消化在 baton 内：

- **阻塞式**：`item/tool/requestUserInput` 反向请求（原生只在 Plan 模式
  可用；baton spawn 恒定注入 `-c features.default_mode_request_user_input=true`
  feature 覆盖把它带进默认执行模式，见 providers.md codex 章节）——
  走 §7.1 的既有挂起 / 决定 / 应答模型；
- **异步式**：模型调用 `request_user_input_async` 工具，立即返回
  `accepted`、不产生反向请求，问题只以一个 `delivery=async` 的
  agentMessage item（带结构化 `questions[]`，条目 `{title, options}`、
  title 即问题全文）出现在 item 流里，答复按 codex 原生设计以后续新
  用户消息形式到达。baton 的处理（§7.1.7 接续模式的 codex 版）：
  1. 检测到该 item 即 `turn/interrupt` 打断当前轮（真机实测约 0.1 秒内
     以 interrupted 收尾；轮已自然收尾的竞态下 interrupt 在途无害）；
  2. 轮边界清队（旧轮迟到帧不污染下一轮），窗口内全部异步提问合并成
     一次 `human_request` 上报（kind=question、questions[] 逐问、
     `tool_call_id` 取 item id）并挂起——该 item 不再走普通 assistant
     消息翻译（正文与提问卡片不重复呈现）；
  3. 决定分支：answer / decline（DECLINE_TEXT 合成，§7.1.3 的 Issue #102
     语义）→ 接续文本（多问题逐问一行「标题：答案」）以 role=user 消息
     chunk（`human_input` 标记，§5.2）上报后**同线程** `turn/start` 续发
     ——thread 持久，无须结束或重建会话；terminate 与等待期取消 → 合成
     `turn_finished(cancelled)` 收尾（无反向请求可回 -32001，与 §7.1.4
     的错误码通路不同源）；
  4. 轮边界不上报 `turn_finished`，最终合并一个（`stop_reason` 取末轮、
     usage 按原生增量逐键相加、used / size 取末轮 usage_update、
     `duration_ms` 贯穿）。

挂起中的阻塞式提问与异步提问 item 同时到达的极端组合，异步侧让位
（记日志忽略）——阻塞式为主路径。

## 8. 实现对照

| 协议要素 | 实现位置 |
| --- | --- |
| attach / 命令分发 / 重连 | `baton/upstream/ws.py` |
| binding HTTP | `baton/upstream/http.py` |
| 事件暂存 | `baton/upstream/buffer.py` |
| 状态机 / 命令校验 / SIGTERM | `baton/turn.py` |
| 事件模型 / ULID | `baton/events.py` |
| session_title 事件（zcode 推送翻译 / resume 读标题 / ACP session_info_update） | `baton/providers/zcode/events.py` / `baton/providers/zcode/session.py` / `baton/app.py`（establish 补报）/ `baton/providers/acp/normalizer.py` |
| ACP 会话（resume/load/new/prompt/cancel） | `baton/providers/acp/session.py` |
| 归一化 / 生命周期 | `baton/providers/acp/normalizer.py` |
| 工具行为映射 | `baton/providers/acp/toolmap.py` |
| opencode 差异 | `baton/providers/acp/patches/opencode.py` |
| zcode 事件翻译（含子代理归属） | `baton/providers/zcode/events.py` / `baton/providers/zcode/patch.py` |
| exec 模式 | `baton/providers/exec_mode/` |
| message 聚合 | `baton/output_mode.py` |
| 人工请求（归一 / 决定 / 应答翻译） | `baton/providers/human_request.py` |
| 模式切换审批自动拒绝（--decline-mode-switch，§7.1.1 例外） | `baton/providers/human_request.py`（识别）/ `baton/providers/zcode/session.py` 与 `baton/providers/acp/session.py`（拦截分支） |
| 反向请求的挂起与应答 | `baton/providers/acp/rpc.py`（ACP）、`baton/providers/zcode/session.py`（zcode） |
| 决定命令的接收与分发 | `baton/turn.py` |

测试锚点：`baton/tests/`（golden file：`fixtures/normalizer/`；故障演练：
`test_hardening.py`；mock 全链路：`test_run_e2e.py`；opencode 补丁：`test_opencode_patch.py`；
人工请求：`test_human_request.py` 与 `test_reverse_request_capture.py`）。
