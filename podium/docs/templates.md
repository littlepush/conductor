# 编排模板规范（templates.md）

| 项目 | 内容 |
| --- | --- |
| 状态 | 协议 v4（GitLab #151 定稿：Step 两层模型 + 路由单表 + 内置条目 + origin / deliverables / via 删除）；模板 DSL、静态校验、编排运行期与 human 步骤的权威来源；编排切换桥接见 §7.4；human 步骤的两段式补充输入见 §7.5；agent 人工请求的收尾与异常收尾后的接续见 §8；汇聚见 §2.2 / §3 / §9；2026-11-20 更新：agent 步骤新增 `first_token_timeout_seconds`（首 token 超时的步骤级覆盖，Issue #278 无响应双计时；缺省按候选情况取 180 / 600 秒，另有统一 600 秒的事件间隔超时，两者到点都按 error 收尾并走既有切换判定） |
| 关联 | 设计定稿 GitLab Issue #151；API 端点见 api.md §11 |
| 日期 | 2026-11-12 协议 v4（v2 / v3 迁移口径见 §4.6）；2026-11-18 更新：human 步骤使用逐选项 `input_prompts`，移除固定数值上限，写入校验返回带位置的结构化问题，模板正文与画布通过原始内容比较原子保存；子模板引用、格式化与人工输入的完整规则见对应章节；2026-11-20 更新（GitLab #276）：新增内置 auto_reply 步骤——字段、两条必需路由、按执行实例与接续链隔离的计数、执行记录字段见 §4.4.4，执行摘要见 api.md §4.2c-1 |

模板是编排工作流的声明式定义：步骤 + 转移规则 + 产物声明。一次用户输入
（一个 turn）按模板依次调度多个 provider/agent，上下文由 podium 统一拼接。
模板存于 podium 数据库（唯一权威来源），经 `/api/templates` 管理（api.md §11），
每次覆盖更新版本自增；发布编排 turn 时对模板做完整快照保存到 turn 行（可复现、可排障，已交付）。

无浏览器的 provider 使用的模板说明是 musical 构建产物中的静态 Markdown
（源文件 `musical/frontend/public/conductor-template/SKILL.md`，按
`/web/conductor-template/SKILL.md` 提供；由任务 SKILL 在确需查找、创建或
更新模板时按需引用，见 api.md §10.5 / §11 与 musical/README.md）。该说明是
本规范与 api.md §11 的转述，不复制协议细节。本规范或模板 HTTP 接口变化时，
先更新 api.md §11 与本规范，再在同一变更内同步核对两份静态 SKILL 与文档
检查测试 `podium/tests/test_documented_api_skill.py`（该测试对两份 SKILL 与
两份文档做双向逐项核对，模板 SKILL 的示例正文另用真实写入校验函数检查
可保存性）。

---

## 1. 一个最小模板

```json
{
  "name": "demo",
  "entry": "a",
  "steps": {
    "a": {
      "provider": "opencode",
      "config": "请复述用户的问题，并给出你打算怎么做。",
      "routing": [{"when": true, "to": "end"}]
    }
  }
}
```

含义：turn 进入步骤 a；a 完成后其路由表唯一的无条件规则命中 `to: "end"`，
turn 成功收尾，回复取 a 的执行输出（未配置 final_response 的缺省行为，见
§5）。（没有路由表的步骤本身就是终态步骤——这里显式写出只是示意。）

## 2. 字段全表

### 2.1 模板级字段

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `name` | 字符串 | 是 | 模板名；**不得以 `__` 开头**（双下划线前缀保留给系统隐式模板命名空间） |
| `entry` | 字符串 | 是 | 入口步骤 id，必须是 `steps` 中已声明的步骤 |
| `steps` | 对象 | 是 | 步骤定义表，至少 1 个，无固定数量上限 |
| `final_response` | 对象 | 否 | turn 最终回复取值，只允许 `{"artifact": "<key>"}` 形态（§5） |
| `timeout_seconds` | 正数 / null | 否 | 整个 turn 的总时长上限；超时终止全部在途进程后 turn 失败（error_code=turn_timeout；已交付） |
| `max_parallel` | 正整数 | 否 | 单 turn 并发在途 job 上限（T3 并行交付），缺省 3；formatter job 计入合计口径（§4.3） |
| `on_abnormal_exit` | 字符串 | 否 | turn 异常收尾后用户再输入时的处理方式：`restart`（缺省，新 turn 从入口步骤从头跑）/ `resume`（新 turn 从断开步骤接着跑，产物与循环预算在接续链上继承，§8.5） |
| `max_resume_depth` | 正整数 | 否 | 接续链长度上限（链上的 turn 个数，含新 turn），缺省 3；超出后拒绝接续，不自动重跑（§8.5） |
| `formatter` | 对象 | 否 | 语义格式化退化到 agent job 时共用的执行体（§6.3 选路链）：只允许 `provider`（非空字符串，必填）与 `agent`（可空）两个键；未设置时复用当前步骤自身的 provider 与默认 agent |
| `inputs` | 字符串列表 | 否 | 模板对外声明的输入名（供其他模板以 `sub_template` 步骤引用时映射，§4.4.2）：每项匹配步骤名规则、不重复、不得与模板内任何 outputs 条目名冲突。直接执行该模板时这些名字没有值，内部步骤按缺失省略（§3 的省略规则） |

### 2.2 步骤字段

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | 字符串 | 否 | `agent`（缺省，action 绑定 baton 执行体）/ `human`（human_executor：无限等待用户提交，§7）/ `loop_count_detector`（表达式执行体的封装实例，§4.4——引擎同步求值，内置布尔条目 `loop` 参与路由）/ `for_each`（按列表逐项处理，§4.4.1）/ `sub_template`（调用一个已保存模板作为步骤，§4.4.2）/ `auto_reply`（内置自动回复步骤，§4.4.4——引擎同步求值，内置布尔条目 `auto_reply` 参与路由） |
| `provider` | 字符串 | agent 步骤必填（与 `providers` 二选一） | agent 后端（human / loop_count_detector / for_each / auto_reply 步骤不得声明）。保存时硬校验：缺失或空字符串拒绝写入（Issue #201，校验只在写入时做）；发布与运行期不回退会话缺省值。声明了 `providers` 列表的步骤不得再声明本字段与 `agent` / `thought_level` / `model`（§2.3，两种写法互斥） |
| `providers` | 候选对象列表 | 否（与 `provider` 二选一） | agent 步骤的**多 provider 候选列表**（多 provider 顺序切换，§2.3）：按数组顺序声明多个候选，运行期第一家失败按序切下一家。每项为对象：`provider` 必填非空字符串；`agent` / `model` / `thought_level` 可选覆盖（缺省用该 provider 自身的默认行为）。human / loop_count_detector / for_each / auto_reply 步骤不得声明 |
| `agent` | 字符串 / null | 否（列表写法下不得声明） | 目标主 agent id；缺省用 provider 默认 agent。应使用 provider metadata agents 清单中的 id（区分大小写，显示名不等于 id）；保存和 validate 接口在快照可得时对未知 id 返回 warning，实际可用性由执行结果确定 |
| `workdir` | 字符串 / null | 否 | 步骤工作目录；缺省回退 turn 的 workdir |
| `thought_level` | 字符串 / null | 否 | 语义与发布参数一致（human 步骤不得声明） |
| `model` | 字符串 / null | 否 | 步骤级模型（musical Issue #79，2026-11-09 交付）：值原样透传 baton `--model=`，缺省（null / 缺键）= provider 自身缺省行为定模型；podium 透传不校验值内容，无法生效由 baton 降级 error 事件（turn 不阻断）；human 步骤不得声明 |
| `timeout_seconds` | 正数 / null | 否 | 仅 agent 步骤支持；到点终止进程。human 步骤不能设置此字段，等待时间没有上限 |
| `first_token_timeout_seconds` | 正数 / null | 否 | 仅 agent 步骤支持（Issue #278）：首 token 超时的步骤级覆盖——下发提示词后这么多秒内没有任何 provider 活动就以 `agent_no_response` 错误收尾（job 状态 error，按既有规则切换下一个候选）。缺省（null / 缺键）按候选情况取默认：本步骤还有后续候选 = 180 秒，本 provider 是最后一个候选 = 600 秒。另有事件间隔超时（首个活动后 600 秒无后续活动，同样按 error 收尾），全局统一值，暂无步骤级覆盖。两个计时都在 baton 执行，人工请求挂起期间暂停；与 `timeout_seconds`（整步骤总时长上限，超时取消不切换）互相独立 |
| `default_value` | 字符串 | 否 | 仅 human 步骤支持，必须是已声明 enum 输出的一个值；本字段不启用自动选择 |
| `input_prompts` | 字符串映射 | 否 | 仅 human 步骤支持：enum 值到补充文本提示的映射。人工选中映射中的值时，同一 job 切换到对应提示的补充文本段（§7.5）。不声明 = 单段模式 |
| `max_reply_count` | 整数 | auto_reply 步骤必填 | 最大自动回复次数：取值 0 至 9007199254740991（JavaScript 安全整数上限）；布尔值不算整数。0 表示第一次进入就走 `false`（§4.4.4） |
| `auto_reply_content` | 字符串 | auto_reply 步骤必填 | 自动回复文本：至少包含一个非空白字符；保存原文，不裁剪首尾空白（§4.4.4） |
| `config` | 字符串 | agent / human 步骤必填 | **步骤指令**——模板作者编写的唯一提示词内容，必填且非空（纯空白视为空）；不支持任何变量引用（§3）；for_each / loop_count_detector / sub_template / auto_reply 步骤不得声明 |
| `extra_inputs` | 字符串列表 | 否 | 附加输入声明：读取哪些 artifact key；数组顺序就是 prompt 中的顺序。取不到值的 key 整项省略，其他项的相对顺序不变（见 §3 / §9）。`sub_template` 调用按 §4.4.2 将所选内容追加到子模板的用户输入 |
| `extra_input_titles` | 字符串映射 | 否 | 附加输入标题：key 必须同时出现在本步骤的 `extra_inputs` 中，value 是写入 `# Additional Input: <title>` 的单行标题。未配置的 key 使用 artifact key 作为兼容标题；仅 agent、human 与 sub_template 步骤可声明（§3） |
| `outputs` | 条目列表 | 否 | 产出条目（统一数据模型，§6）：`{"name": …, "format": 结构声明, "update_mode": …, "consume": …}`；name 模板内唯一。条目不带路由表（路由只挂步骤，条件按名引用条目，§4.1）；每个步骤另有一个引擎写入的内置条目 `step_response`（§3），不可声明 |
| `step_response` | 对象 | 否 | 内置原文的配置，只允许 `consume: "always" / "once"`；省略对象、空对象或省略 consume 均为 always。各步骤类型通用，与自定义 outputs 独立；名称、string 格式及 overwrite 不可修改 |
| `template_ref` | 字符串 | sub_template 步骤必填 | 引用的已保存模板名（§4.4.2）。保存时校验该模板存在；被引用模板不能删除，删除接口返回引用位置 |
| `inputs`（步骤级） | 对象 | 否 | 仅 `sub_template` 步骤：从被引用模板声明的输入名（模板级 `inputs`）到本模板 artifact key 的映射，如 `{"task": "each.item"}`。键集合必须与被引用模板声明的输入名完全一致；映射值必须是本模板产物池中存在写入方的 key（§9）。每次调用在进入时按 consume 规则读取并固定快照 |
| `format_retries` | 非负整数 | 否 | 条目加工失败后的修复重试次数，缺省 1；同 job 重跑不新增行（已交付，见 §6.5） |
| `on_human_request` | 字符串 | 否 | agent 步骤运行中收到 agent 发起的人工请求时的处理方式：`pause`（缺省，挂起等待人工应答，同一 turn 从等待处继续，§8.3）/ `terminate`（问题直接作为回复交付给用户，不等待应答）。缺省值由 terminate 改为 pause（Issue #91）：一次提问不该静默终止整个编排，且简单 turn 自 Issue #51 起就是 pause，两条路径的默认行为现在一致。依赖旧默认 terminate 的模板请显式声明该属性。human 步骤不得声明（见 §8）。提问不设总量上限（`max_human_requests` 已废除：agent 与人的交互是正常交互而不是要配给的资源；历史模板残留该字段按未知键忽略） |
| `join` | 字符串 | 否 | 汇聚声明：`all`（缺省，等全部到达才进入，无需显式写）/ `any`（任一到达即进入，T3 并行交付——轮内首个 completed 到达即进入，并取消同轮其余分支；失败 / 取消到达不触发；全部到达均非 completed 时 pending 激活作废并转轮收尾判定）。声明约束：`entry` 步骤不允许声明；可能来源步骤数（只计 entry 可达的 from）少于 2 的步骤声明没有意义，校验拒绝（§9） |
| `mode` | 字符串 | 否 | 执行方式（分流轮的属性，T2 交付 serial、T3 交付 parallel）：`serial`（缺省，轮内分支串行执行）/ `parallel`（该步骤路由评估产生的分流轮内多分支同时在途，受模板级 `max_parallel` 限制）。parallel 模板可声明 `on_abnormal_exit: "resume"`（Task #235 起支持：中断的分流轮按断开步骤组全分支接续，§8.5.2） |
| `routing` | 规则列表 | 否 | 该步骤唯一的出向规则表（§4.1）：有序规则列表，每条 `{"when": true / "otherwise" / [routingCondition, …], "to": …, "continue": bool?}`，routingCondition 按名引用本步骤声明的类型化条目（合取）；无路由表 = 终态步骤 |

### 2.3 agent 步骤的 providers 候选列表（多 provider 顺序切换；已交付）

`providers` 让一个 agent 步骤按顺序声明多个候选 provider，目标是单家的额度不足等运行问题不再中断整个模板流程：

```json
{
  "type": "agent",
  "providers": [
    {"provider": "opencode", "agent": "reviewer"},
    {"provider": "codex"}
  ],
  "config": "Review the change."
}
```

**写法与兼容**：

- 列表写法与旧单候选写法（`provider` + 可选 `agent` / `thought_level` / `model`）互斥，保存校验拒绝混用；缺省（null）的 `providers` 按未声明处理，走旧写法。
- 每项只允许 `provider` / `agent` / `model` / `thought_level` 四个键；`provider` 必填非空字符串，可选覆盖必须是字符串或 null，缺省 = 该 provider 自身的默认行为。
- 同一步骤内候选 provider 不得重复（声明顺序即执行顺序）。已保存模板无需迁移；模板快照保留保存时的写法原样。
- 逐候选的 `agent` 可用性提示沿用步骤级规则：metadata 快照可得且清单非空时，对未知 id 返回 warning；快照缺失时省略提示。字段类型错误仍拒绝保存。

**运行语义**：

- 一次步骤进入按声明顺序**每项至多尝试一次**；第一家默认执行，其 job 结束后按「先看执行原因、再看 job 状态」决定是否切换：
  - **不切换**：用户取消、turn 总超时、并行分支被取消（join=any / fail-fast）、human-request terminate；步骤级超时（job 记为 cancelled 且无上述标记）也不切换——`timeout_seconds` 是整个进入的截止时间，切换不重置。
  - 启动前剩余时间 ≤0 时不启动进程；启动期间到期时保留停止请求，进程登记后立即终止。已运行进程先收到终止信号，5 秒未退出则强制终止，并等待进程回收及终态写入。
  - **切换**：job 状态 `failed`（启动失败等）/ `error`（agent 运行错误，额度不足归此类；无响应双计时到点也归此类——baton 以 `agent_no_response` 错误收尾、退出码 4，Issue #278）/`incomplete`（进程意外退出；服务重启产生的 incomplete 在启动对账时统一处理，接续 turn 从断开步骤重新进入、按 §2.3 的重入规则从第一家开始，不经此路径）。
  - 正常完成（含 `stop_reason=max_tokens` 记 completed 的口径）不切换；提示词组装错误（`prompt_assembly_error`）不切换，直接按步骤失败处理。
- 每次尝试写独立 job 行（同一 `step_id` / `iteration` / 激活记录），jobs 表新增 `attempt_no`（本次进入内 1 起计）与 `previous_job_id`（本次尝试所接替的失败 job）两列；时间线上每次尝试是独立分段，provider 显示该次尝试的实际执行者。
- **只有成功 job 的正文**写入 `<step_id>.step_response`、自定义产物与路由；失败尝试的正文不进产物。
- 模板级 formatter 未声明 provider 时，使用**实际成功的那一家**（切过家后不再是第一个候选）。
- 最后一个候选也失败时，turn 失败信息列出每次尝试的 provider 与失败原因（`step <id> failed (<code>) after N provider attempt(s) (...)`）。
- **步骤重入**（路由回到该步骤）与 `on_abnormal_exit: resume` 的接续 turn（§8.5）都从**第一家重新开始**，不继承上次进行到第几家；同一 provider 的对话槽位仍按现有 binding 规则接续原生会话。
- **切换接续说明**：切到下一家时，podium 在其提示词的独立英文文本块（`# Continuation Note`）中列明前任 provider / 前任 job id / 失败原因与当前 session / turn / step，并给出可直接查询的只读接口地址（turn 详情、前任 job 详情、本 turn 消息、工具快照、事件顺序翻页），要求下一家先核对 podium 记录与工作目录再继续原目标，401 不重试。原任务文本仍是第一个文本块（baton 技能词识别只看第一块）；接续说明计入 `PODIUM_MAX_PROMPT_BYTES` 限制，超限按 `prompt_assembly_error` 失败、不截断。podium 不把前任的完整历史复制进提示词，也不把仅收到接续说明视为步骤成功。
- **入口身份**：编排 turn 的入口 provider 与跨编排身份（§7.4）在发布时取入口 agent 步骤的**第一个候选**（旧写法仍取 `provider`）；执行中切到后面几家不改写已写入的 turn provider，下次发布同一模板解析出同一身份，不额外拼接跨编排背景。

### 2.4 模板 JSON 文件

Web 界面可以把一个已保存模板导出为 UTF-8 JSON 文件，也可以从同一格式创建模板。
除格式标记外，文件只保存模板正文与画布，不会额外写入服务器地址、账号凭证、
provider 安装配置或 metadata。除下表规定的 provider 配置转换外，模板正文的其他字段
与画布保持不变；作者写入这些内容的敏感信息不会被检查或删除，分享前需要自行检查。
下载文件的媒体类型为 `application/json`，
建议文件名为 `<name>.template.json`；导入接受扩展名不区分大小写的 `.json` 文件。

文件顶层只允许以下四个必填字段。文件格式版本与模板 DSL、画布版本分别管理。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `format_version` | 整数 | 当前固定为 `1`；其他值不能导入 |
| `include_provider_settings` | 布尔值 | `true` 表示文件保留 provider 配置；`false` 表示导入时重新选择 |
| `body` | 对象 | 按本节 provider 配置转换规则生成的模板正文；`name` 是非空字符串，`entry` 是字符串，`steps` 是非空对象，其余字段遵循本规范 |
| `canvas` | 对象或 null | 模板画布原值；`null` 表示没有已保存画布，结构见 api.md §11.5 |

`include_provider_settings` 决定文件中 provider 配置的写法：

| 模板位置 | 值为 `true` | 值为 `false` | 导入后的写法 |
| --- | --- | --- | --- |
| agent 步骤的单项配置 | 保留 `provider`、`agent`、`model`、`thought_level` | 删除这四个字段 | 必须选择一个 provider；选回同名 provider 时保留原覆盖值，改选时只写新的 `provider` |
| agent 步骤的 `providers` | 保留候选顺序与每项配置 | 每项替换为 `{}`，保留数量与顺序 | 按原顺序为保留的候选选择 provider；同名时保留该项覆盖值，改选时只写新的 `provider` |
| 显式 `formatter` 对象 | 保留 `provider` 与可选 `agent` | 替换为 `{}` | 选择 provider，或选择 `Use template default` 并删除 `formatter` 声明 |
| 非 agent 步骤、未配置 formatter | 原样保留 | 原样保留 | 不显示 provider 选择页 |

导出不扫描步骤指令、工作目录、产物名或其他普通文本中的 provider 名称。
`providers` 的空对象只表示需要选择的候选位置，不表示可运行配置。导入向导按
`steps` 的文件顺序显示 agent 步骤，并把显式 formatter 放在最后。同一步骤的
候选 provider 不得重复；可以删除多余候选，但至少保留一项，且保留项的原顺序
不能改变。

文件读取先检查 `.json` 扩展名、严格 UTF-8 解码、JSON 语法、四个顶层字段以及
provider 配置对象。`include_provider_settings=true` 时，每个 agent 步骤必须有
非空 `provider` 或非空 `providers` 数组，显式且非 null 的 formatter 必须有非空
`provider`；值为 `false` 时，单项字段必须缺失，候选必须是空对象，显式 formatter
必须是空对象。
两种写法都拒绝单项配置与 `providers` 混用，也拒绝非 agent 步骤携带 provider
配置。错误包含对应 JSON 字段路径。模板名称、路由、引用、产物和画布等业务规则
继续由 api.md §11.4 与 §11.1 的现有写入检查处理，不在文件读取模块重复实现。

下面两个完整文件使用相同的源模板，并由 Web 转换测试固定。第一个文件保留
单项配置、多候选配置和 formatter 配置：

```json
{
  "format_version": 1,
  "include_provider_settings": true,
  "body": {
    "name": "review",
    "entry": "check",
    "steps": {
      "check": {
        "provider": "alpha",
        "agent": "reviewer",
        "model": null,
        "thought_level": "high",
        "config": "Review the proposed change.",
        "routing": [{"when": true, "to": "compare"}]
      },
      "compare": {
        "providers": [
          {"provider": "beta", "agent": null, "model": "large"},
          {"provider": "gamma", "thought_level": null}
        ],
        "config": "Compare the reviews.",
        "routing": [{"when": true, "to": "end"}]
      }
    },
    "formatter": {"provider": "gamma", "agent": null}
  },
  "canvas": null
}
```

第二个文件来自相同源模板，但不包含 provider 配置。单项字段被删除，两个空对象
保留原模板的两个候选位置，空 formatter 对象表示导入时需要确认 formatter：

```json
{
  "format_version": 1,
  "include_provider_settings": false,
  "body": {
    "name": "review",
    "entry": "check",
    "steps": {
      "check": {
        "config": "Review the proposed change.",
        "routing": [{"when": true, "to": "compare"}]
      },
      "compare": {
        "providers": [{}, {}],
        "config": "Compare the reviews.",
        "routing": [{"when": true, "to": "end"}]
      }
    },
    "formatter": {}
  },
  "canvas": null
}
```

## 3. 步骤提示词拼接（固定格式，作者只写任务指令与附加输入标题）

每个 agent 步骤执行时，podium 把完整 prompt 按固定格式拼接。模板作者编写步骤
指令 `config`、`extra_inputs` 与可选的 `extra_input_titles`，不能在 `config` 中
引用运行时变量：

```
# Current Turn Input
{仅本 turn 的起始执行收到的当前输入 N}

# Additional Input: Approved implementation plan
{the current value of key1}

# Additional Input: Current task
{the current value of key2}

# What You Are To Do
{the config text}
```

`extra_inputs defines prompt order. extra_input_titles defines the heading for each selected artifact. Missing artifacts are omitted without changing the order of the remaining inputs.`

每个存在值的附加输入独立生成一个一级标题，不再生成公共 `# Input Data`，也不再
使用 `## <key>`。标题的固定前缀是 `# Additional Input: `，冒号后有一个 ASCII
空格，下一行原样写入 artifact 内容。相邻段之间使用一个空行分隔。

`extra_input_titles` 未包含某个 key 时，使用该 key 作为标题。生成 Markdown 时，
标题中的每个 ASCII 标点都在前面增加一个反斜杠；标题原文和 artifact 内容不改写。
例如配置标题 `Plan [v2]` 时，实际标题是
`# Additional Input: Plan \[v2\]`。显式标题必须是非空、非纯空白的单行字符串，
不能包含控制字符或 Unicode 行分隔符。映射不能包含 `extra_inputs` 之外的 key。
这些规则只在模板创建、更新、导入或 validate 时检查；读取和执行已保存模板时不
重复检查。

步骤改名时，编辑器把已识别的内置 artifact 引用和对应的标题映射 key 一起改名，
标题 value 保持原文；显式 outputs 名称不因步骤改名而变化。子模板展开命名空间时，
输入数组和标题映射 key 使用同一套引用改写。未配置标题的子模板输入仍显示声明时的
本地 key，不使用运行时命名空间。历史 job prompt、输入快照和已经保存的子模板调用
文本保持原文，不按当前模板重新生成。

当前 turn 输入记为 N。发布时保存的 startup path 决定哪些 agent 是本轮起始
执行；只有这些 agent 收到 `# Current Turn Input`。同一条 path 上的后续步骤、回流步骤
和子模板内的后续步骤不重复收到 N。`OriginalRequirement` 是系统提供的只读
输入 O，内容来自该任务首次接受时的用户文本；模板步骤可在 `extra_inputs` 中
显式选择它，无需在模板内声明写入方。O 在子模板内保持原名，不添加调用命名
空间。若起始步骤同时选择 O，且 O 与 N 来自同一个 turn，则只渲染 O 对应的
`# Additional Input:` 段，省略重复的 `# Current Turn Input`。父调用与步骤自身都
选择 `OriginalRequirement` 时也只渲染一份。

附件跟随来源投递：收到 N 的起始执行收到 N 的附件，选择 O 的步骤收到 O 的
附件；同一个来源同时作为 O 和 N 时只附加一次。未选择对应来源的步骤不收到其
附件。

**没有隐式的「上一步骤输出」段**（数据流升级，2026-11-09；v4 更名）：步骤
间数据全部走命名产物。要拿上一个步骤的完整回复，读它的**内置条目**
`<step_id>.step_response`（每个步骤完成时引擎自动把执行输出写为该保留名产
物，缺省长期可读，可通过步骤的 `step_response.consume` 改为按批消费，
无需在 outputs 里声明；前端展示为 StepResponse）；要拿结构化 / 摘取值，读步骤声明的 outputs
条目名。

顺序与省略规则：

- **取不到值的 key 整项省略**（缺失合法）：首跑没有上游产物、回流路径未刷新
  该 key、consume=once 的值已被更早一批读取方消费——这些场景下标题和正文都
  不出现，剩余项仍按 `extra_inputs` 中的相对顺序排列；
- 空字符串是存在的值，保留标题和空正文；本步骤没有 `extra_inputs`，或所有 key
  都取不到值时，不生成任何 `# Additional Input:` 段；
- 拼接结果超过 `PODIUM_MAX_PROMPT_BYTES` → turn 终态失败（`prompt_assembly_error`），不做截断。默认值为 1 MiB，部署时可以调整，设为 `0` 可关闭该限制。
  大内容应在 config 中要求步骤写磁盘、response 只留路径与总结。

**保留名与内置条目**：条目名不得为 `step_response`、不得以 `.step_response`
结尾（保留给引擎写入的内置条目，声明会 400）；每个步骤（三种执行体皆然）的
执行输出在完成时自动写为内置条目 `<step_id>.step_response`（string、
overwrite、缺省 always 可读，前端展示为 StepResponse）。产物名即数据
流：读全文用 `<step_id>.step_response`，读摘要 / 结论用步骤声明的条目名。

接续场景（§8.5）的补充：新 turn 从断开步骤起跑时，该断开步骤是本轮起始执行，
因此收到本次 N；本轮后续步骤不重复收到 N。
断开步骤的输入按自身 `extra_inputs` 声明**非消费地**取接续链上的继承值——断开
步骤拿回的就是它上一环看到的东西（含它当时已消费过的 once 值）。
新格式的子模板调用只恢复显式选择的共享材料，不恢复旧 N。旧任务若只有早期的
文本快照，仍按 `# Saved Call Input` 兼容读取。

返工不需要专门的返工提示词：审查步骤判「需修改」转回上游时，上游声明读
`review-opinion` 条目（consume=once），回流后自然只看到新的审查意见。

## 4. 路由表与终态（协议 v4，GitLab #151）

路由是**步骤的出向行为**：`step.routing` 是该步骤唯一的**有序规则表**，
条件按名引用本步骤声明的类型化条目（自描述），不再按结果分表。一条规则 =
画布上的一根线；一个步骤全部命中规则的目标并集 = 它的出行为。条目与规则
解耦：条目可以不被任何规则引用（纯数据），规则可以不引用任何条目（无条件）。

```json
{
  "review": {
    "config": "审查方案",
    "outputs": [
      {"name": "review-result", "format": {"type": "enum", "values": ["通过", "需修改", "需人工确认"]}}
    ],
    "routing": [
      {"when": [{"output": "review-result", "op": "match", "value": "需修改"}], "to": "design"},
      {"when": [{"output": "review-result", "op": "match", "value": "需人工确认"}], "to": "human_confirm"},
      {"when": [{"output": "review-result", "op": "match", "value": "通过"}], "to": "end"}
    ]
  },
  "design": {
    "config": "设计",
    "routing": [{"when": true, "to": "review"}]
  }
}
```

### 4.1 规则字段

| 字段 | 说明 |
| --- | --- |
| `when` | 三形态：`true`（无条件命中；**只能独占一张表**——纯 always 步骤；混合表的兜底用 otherwise，「条件并行 + 无条件并行」用 to 列表拼写）/ `"otherwise"`（默认规则：此前规则全不命中时生效，每表至多一条且必须最后）/ **routingCondition 列表**（合取：`[{"output": "<本步骤声明的类型化条目名>", "op": …, "value"/"values": …}, …]` 全部原子命中才命中）。原子操作符按条目类型：enum → `match` / `in`（值必须 ∈ 枚举域）；number / boolean / string → `match` / `in`（值类型与条目一致）；list → `contains` / `contains_any`。object 条目与内置条目 `step_response` 不做条件——机械匹配的路由引擎只吃作者声明的类型化判断，自由文本只喂给有理解力的消费者（下游 agent、final_response、人）；按回复内容分流的正确姿势是声明 enum / boolean 提取条目。OR 不进条件内部：同目标多规则（continue 并集）、排序优先级、值级 in / contains_any、otherwise 四个实现位 |
| `to` | 已声明步骤 id（进入该步骤）/ 步骤 id 列表（固定多路分流，命中即同轮激活全部目标，§4.3）/ `"end"`（成功收尾，turn completed）。列表形态不允许为空、不允许重复 id、不允许混入 `"end"` |
| `continue` | 可选布尔，缺省 false。`true` = 命中后继续评估本表后续规则（连续评估，全部命中规则的目标取并集，§4.2）；false = 命中即停本表。约束：声明 `continue` 的规则其 `to` 不得为 `"end"`；默认规则不得声明 `continue`；`when: true` 只能独占一张表（同表不得再有其他 when） |
| `conversation` | 可选 `new` / `reuse`，选择目标步骤的 agent 历史；适用于数组中的每个目标，END 不允许声明。默认 Reuse，旧 `conversation_scope: item` 的兼容规则见 §4.4.3。 |

v2 的顶层 `transitions` 数组、`status` 条件、`to: "failed"`、规则级
`max_loops` / `message`，以及 v3 的条目级 `routing`、`origin` 格式、条目级
`via`、response 文本条件、`[条件…, true]` 混写、detector 字符串字面量、
deliverables 已从协议删除（保存 400 指引改写）；存量模板在服务启动时自动
迁移（§4.6）。

### 4.2 评估语义（for each rule: if match: do; if stop: break）

job 完成后（含全部条目的格式化执行，§6）按**声明序**评估该步骤唯一的规则
表：逐条评估——规则命中激活其目标；命中规则声明 `continue` 则继续看下一
条，否则评估结束；默认规则（otherwise，必然最后）在此前全不命中时命中；
`to: "end"` 命中 = 成功终结，整个评估立即停止。全部命中规则的目标取并集
（同轮同步骤去重）构成激活集合；一条规则都不命中且无默认规则 → turn 失败
（`no_transition`）。格式化失败的条目没有值，引用它的原子不命中（规则落到
otherwise 或整体不命中——「提交失败 → 转人工」路径由作者用 otherwise 表达）。

无任何路由表的步骤 = **终态步骤**：完成即成功终结（分流模板里单个分支走到
成功终态不单独决定 turn 终态——turn 成功收尾 = 全部分支推进完毕且出现过成
功终结且无失败终结，§4.3）。

**生命周期**：action（executor 执行）→ 写内置条目 `step_response` → 逐条
执行条目的格式化（formatter，§6.3）→ 路由单表评估 → 激活目标。三类执行体
（baton / human_executor / expression）在数据上同构：输入 = extra_inputs
注入的产物，输出 = 一份执行输出文本，写入 `<step_id>.step_response`。

### 4.3 三情形异常模型（v3 核心变更）与分流轮调度

「failed」在 v3 里不再是一种流转目标。job 的失败按三种情形处理：

1. **agent 崩溃 / baton 错误码**——不进任何路由表，turn 以机制失败收场
   （错误码取 job 自身，如 `startup_check_failed`；无码时 `step_failed` /
   `step_error` / `step_cancelled`），回复为空，前端错误呈现沿用现行机制；
2. **agent 报错返回**（任务无法继续执行）——同 1，对编排层无差别；
3. **agent 正常完成但业务上无法继续**——这是**判断条目的一个取值**（如
   enum 里加一个「无法继续」值），走正常规则路由（转人工 / 收尾步骤 /
   end）。

情形 1/2 之后的下一次输入由模板级 `on_abnormal_exit` 决定（restart / resume，
§8.5）。agent 步骤级超时（`timeout_seconds`）到点后 job 的状态变为 cancelled，同样按机制
失败收场，不再有 status 路由。

分流轮调度（一次评估产生多个目标时）不变：全部激活目标按激活顺序（表内分
支声明序、分支内 `to` 列表序）排成就绪队列；轮的执行方式由来源步骤 `mode`
决定（serial 一次一支 / parallel 并发，受模板级 `max_parallel` 上限约束，
formatter job 计入合计，同步骤重入排队）：

- **失败快速终止**：任一分支 job 失败（三情形 1/2）或 no_transition → 立即
  取消其余在途分支（含其格式化执行）、剩余未执行激活登记作废 → turn 失败。
- **join 前向等待判定**：步骤进入条件 = 不存在已激活但尚未完成路由评估、
  且其分支指向该步骤的其它步骤。条件分支未激活的路径不产生登记、不阻塞汇
  聚；全部上游被筛选时该步骤不激活、不进入、也不构成失败。
- **到达与渲染**：到达 = 路由命中登记的激活。步骤进入时其全部到达合并为一次
  进入：恰 1 个 completed 到达保持单来源格式；多个 completed 到达用「上游步
  骤输出」标题逐来源小节（同名来源带迭代号）；到达渲染与产物读取规则不变。
- **轮收尾**：全部分支推进完毕且出现过成功终结 → turn 成功收尾；任一失败
  终结 → 立即失败（见上）。
- **join=any**（T3）：轮内首个 completed 到达即让汇聚步骤进入并取消同轮其
  余分支；取消作用域 / 跨轮 pending 作废 / serial+any 语义不变（§4.3 的
  join 字段表）。
- **并行渲染顺序非确定（预期行为）**：多来源小节顺序 = 各分支完成评估的顺
  索；需要确定顺序用串行执行或经产物读取。
- **运行期死锁防护**：分支互相等待成环时 turn 失败（`join_deadlock`）。
- **规则出口作者须知**：每条规则路径的出口收敛到三类——到达汇聚步骤、
  `to: "end"`、终态步骤。覆盖检查（保存响应的 `warnings`，不阻断）：
  enum 与 boolean 条件的字面量 / in 并集必须覆盖全部取值（缺的值点名提示）；
  开放取值条目（string / number / 清单）的表必须有默认规则或 `when: true`
  （独占）；多条
  同目标且不带 continue 的规则仅首条可达（排序即优先级，提示）；detector
  判 false 回 `watch` 的规则声明 `reset` 且 `limit` ≥ 2 时恒判 false 提示
  （Issue #158）；从 entry 不可达的步骤同样提示。

#### 4.3.1 并行分支与人工等待的统计计时

本节只说明 Statistics 如何记录已结束 turn 的耗时；不改变上述分支调度、
`join` 、取消、路由或超时规则。只有 `timing_json.status=complete` 时，
`agent_ms`、`tool_ms` 和 `human_ms` 才是数值并可用于完整统计；
`incomplete` 或 `interrupted` 时三项均为 `null`，不纳入完整耗时分布。

- `wall_ms` 是 turn 从开始执行到进入终态的实际经过时间，包含 agent、
  工具调用、格式化、重试、子模板、人工等待和调度时间。并行 job 的
  持续时间不相加；例如两个分支同时运行 10 秒，只为 `wall_ms` 贡献
  10 秒。旧执行详情中的 `duration_ms` 沿用原有定义，可能累加多个 job 的
  耗时，因此与 `wall_ms` 的定义不同，Statistics 不用它作为任务实际经过时间。
- turn 执行中的每段时间只记入 `agent_ms`、`tool_ms` 或 `human_ms`
  之一。多个分支并行时，按以下顺序判定：只要有分支正在执行 agent，
  该段记为 `agent_ms`；否则，只要有工具调用正在执行，该段记为
  `tool_ms`；只有在没有 agent 或工具继续执行、turn 确实在等待人工输入
  时，才记为 `human_ms`。剩余的启动、调度和结束处理时间记为
  `agent_ms`。当 `timing_json.status=complete` 时，
  `agent_ms + tool_ms + human_ms = wall_ms`。
- `human_ms` 同时包含模板声明的 `human` 步骤等待和
  `on_human_request: "pause"` 产生的阻塞等待。同一 agent 请求人工应答时，
  人工等待优先于该请求的工具外层，不同时累加 `tool_ms`。非阻塞通知不计入
  `human_ms`。agent 退出后仍未解决的阻塞请求保存为 `detached_waits`；
  即使此时没有活动的 agent 执行实例，只要没有其他分支正在执行 agent 或工具，
  该请求从 agent 退出到应答成功写入、请求关闭或 turn 结束之间仍记为
  `human_ms`。
- 示例：A 分支在 0–20 秒等待人工输入，B 分支在 0–10 秒执行 agent、
  10–15 秒执行工具调用，最后 5 秒只剩 A 等待。统计结果是
  `wall_ms=20000`、`agent_ms=10000`、`tool_ms=5000`、`human_ms=5000`，
  而不是把 A 与 B 的时间相加。
- 统计计时与模板超时预算相互独立。所有执行分支都停在已声明的
  `human` 步骤时，模板总时长计时仍按 §7.1 暂停；但人工实际等待的时间
  仍计入该 turn 结束后的 `wall_ms` 和 `human_ms`。agent 发起的人工请求仍按
  §8.3 的超时规则执行。

保留字：`"end"` / `"failed"` 不允许作为步骤名（failed 为兼容旧数据保留拒
收）；`main` / `_main` 是对话槽位保留名；步骤名以 `__formatter` 结尾被拒。

### 4.4 loop_count_detector 步骤（表达式执行体的封装实例；v4 统一）

`type: "loop_count_detector"` 的步骤是**表达式执行体**（引擎内纯内存求
值，不消耗 agent / human 资源，不派进程）的一个封装实例：表达式 =「本
turn 内 `watch` 步骤的执行次数 ≥ `limit`」。字段扁平，只有两个作者声明面：

```json
{
  "id": "loop_check",
  "type": "loop_count_detector",
  "watch": "review",
  "limit": 3,
  "routing": [
    {"when": [{"output": "loop", "op": "match", "value": false}], "to": "design"},
    {"when": [{"output": "loop", "op": "match", "value": true}], "to": "human_confirm"}
  ]
}
```

- **内置布尔条目 `loop`**（v4 统一）：检测器的判断输出 = 求值结果字符串
  写入内置条目 `<step_id>.step_response`（"true"/"false"），再经 **hidden
  formatter**（代码级 string→bool 转换，只绑表达式执行体、不进前端）产出
  第二个内置条目 `<step_id>.loop`（boolean）。路由条件引用裸名 `loop`，
  值用 JSON 布尔——与普通条目的 routingCondition 完全同构，v3 的字符串字面
  量特设规则已删除。**不声明 outputs**（保存拒收）：内置条目是机制固有的，
  不是作者自由度；
- 求值：**本轮执行次数**（`watch` 步骤的累计执行次数 − 该 detector 的轮基
  准）≥ `limit` → `true`，否则 `false`。计数的三个明确口径（Issue #158）：
  (a) 计数挂在 `watch` 步骤的执行次数上，与 detector 自身被进入多少次无
  关；(b) turn 内任何流转都不清零——判 false 转去其他步骤再回来、判 true
  但转移目标含 `watch`，计数都延续；(c) 执行计数沿接续链继承（接续后循环
  上限仍生效）；
- **重置（新一轮循环开始，Issue #158）**：重置 = 把当前累计数定为该
  detector 的新轮基准，此后从零计数。触发通道两个：
  1. **跳出自动重置**（零声明）：detector 判 `true` 且本次转移的全部目标
     都不是 `watch` 步骤（跳出循环体；`to: "end"` 无目标视同跳出）——循环
     结束即计数清零，人工处理完回到循环体后新一轮从零计数，再次达到上限
     仍正确拦截；
  2. **规则级 `reset` 选项**：进入 `watch` 步骤的转移规则可声明
     `"reset": true`——走这条边时，把 `watch` 等于该规则目标的全部
     detector 轮内计数归零。覆盖绕过 detector 的循环重启路径（如「作废重
     来」边直接回循环体）。校验：仅单目标规则可声明、不得与 continue 组
     合、不得指向 `"end"`、目标必须是至少一个 detector 的 `watch`；detector
     自身判 false 回 `watch` 的规则声明 `reset` 不拒收，但 `limit` ≥ 2 时
     轮内计数每轮归零、恒判 false，warnings 提示确认；
- 每次重置事件随转移审计行落库（detail_json 的 `resets` 字段：detector /
  watch / base / kind=auto|explicit），接续 turn 从审计行重建轮基准，重置
  状态跨接续不丢失；job 行 `iteration` 仍为全 turn 单调递增的执行事实，时
  间线与审计口径不变；
- 典型接线：审查判「需修改」→ loop_check；false → 回循环体，true → 人工
  步骤；人工处理完 → 回循环体（无需任何声明——判 true 跳出时已自动重置，
  新一轮从零计数；若人工步骤经由绕过 detector 的路径重启循环，在该路径的
  规则上声明 `reset: true`）；
- 静态校验：detector 只读引擎内部固定状态（有限集、恒有值），全部非法声明
  （watch 不存在 / 指向自身、limit 越界、声明 outputs / 嵌套 condition /
  config / provider / extra_inputs 等）保存时直接拒绝；**不存在运行期求值错
  误路径**；
- 求值记录以完成 job 形态落库（provider=loop_count_detector），时间线与审
  计照常可见；
- **扩展模式**：表达式执行体 + hidden formatter 是可扩展机制——后续新状
  态维度（时间、配额等）以新的执行体实例 / 新的 hidden 转换（string→number
  等）加入，协议与前端零改动。AND 组合靠图拓扑（顺序检测器链）或条件合取
  列表，OR 靠多规则与 fan-out + join。

### 4.4.1 for_each 步骤（按列表逐项处理）

`for_each` 是引擎执行的步骤，不启动 agent，也不调用 formatter。`items` 必须指向唯一的 list 输出条目，且该条目使用 `overwrite`。每次写入 artifact 都产生新的 `version`，即使内容相同。首次进入时，`for_each` 按该条目的 `consume` 规则读取列表，保存列表、版本和当前位置。再次进入时先调用不触发消费的 `check_version(key)`：返回空或与本地版本相同，就继续使用已保存的列表和位置；返回新版本，才重新按 `consume` 规则读取列表，成功后从第 0 项重新开始。如果新版本已被其他读取方消费，保留原状态。内置输出为 `<步骤>.item`（当前元素）、`<步骤>.index`（从 0 开始）、`<步骤>.total`、`<步骤>.has_item`（布尔值）。路由条件使用裸名 `has_item`，必须分别声明 `true` 和 `false`；`false` 可以直接指向 `end`，也可以进入列表结束后执行的步骤，并允许再返回同一个 `for_each`。

```json
{
  "name": "todo-flow",
  "entry": "get_plan_todos",
  "steps": {
    "get_plan_todos": {
      "provider": "opencode",
      "config": "List the planned tasks",
      "outputs": [{"name": "todo_list", "format": {"type": "list", "items": {"type": "string"}}}],
      "routing": [{"when": true, "to": "each"}]
    },
    "each": {
      "type": "for_each",
      "items": "todo_list",
      "routing": [
        {"when": [{"output": "has_item", "op": "match", "value": true}], "to": "coding"},
        {"when": [{"output": "has_item", "op": "match", "value": false}], "to": "merge_request"}
      ]
    },
    "coding": {
      "provider": "opencode",
      "config": "Implement the current task",
      "extra_inputs": ["each.item"],
      "conversation_scope": "item",
      "routing": [{"when": true, "to": "code_review"}]
    },
    "code_review": {"provider": "opencode", "config": "Review the current task", "routing": [{"when": true, "to": "each"}]},
    "merge_request": {
      "provider": "opencode",
      "config": "Merge the changes or request corrections",
      "outputs": [{"name": "mr_done", "format": {"type": "boolean"}}],
      "routing": [
        {"when": [{"output": "mr_done", "op": "match", "value": true}], "to": "end"},
        {"when": [{"output": "mr_done", "op": "match", "value": false}], "to": "coding"}
      ]
    }
  }
}
```

`code_review` 返回 `each`。列表处理完成后，`merge_request` 可以要求 `coding` 返工；返工经过 `code_review` 再进入 `each` 时，由于输入版本未变，仍输出 `has_item=false`，然后再次尝试合并。长度为 N 的列表在没有返工时使逐项处理运行 N 次，`for_each` 求值 N+1 次；额外返回 `for_each` 时，位置停在列表末尾。空列表也进入 `merge_request`。处理步骤失败或取消时不产生回边，下标不前进；`resume` 接续时恢复保存的列表、版本和位置；`restart` 从模板入口重新执行。路径是否结束由普通 routing 决定，模板校验不推断处理路径或列表结束路径的拓扑。

agent 步骤的 `conversation_scope` 可为 `step`（缺省，按步骤复用原对话）或 `item`（每项新对话）。`item` 要求该 agent 的 `extra_inputs` 恰好包含一个 `for_each.item`；同一项返工继续使用相同对话，下一项使用新对话。两种设置都在同一个 Conductor 会话和工作目录中执行。

### 4.4.2 子模板步骤（sub_template，按名称引用已保存模板）

`sub_template` 步骤把另一个已保存模板的完整流程作为一个步骤调用。保存的父模板只记名称引用（`template_ref`）；任务被接受时（直接发布立即写入 turn、忙时入队立即写入排队行，引用读取与快照写入在同一读事务内完成），每个名称引用被替换为该步骤内嵌的完整 `template` 对象，多层引用逐层转换。执行与异常接续只读内嵌副本；被引用模板此后修改或删除不影响已接受的任务及其接续。被引用模板被删除后，用该父模板接受新任务按 `template_ref_missing` 拒绝（引用存在性处理，不做规则校验）。

```json
"work": {
  "type": "sub_template",
  "template_ref": "CodeReview",
  "inputs": {"task": "each.item"},
  "extra_inputs": ["find_problem.step_response"],
  "extra_input_titles": {
    "find_problem.step_response": "Problem description"
  },
  "routing": [{"when": true, "to": "each"}]
}
```

被引用的 `CodeReview` 用模板级 `inputs: ["task"]` 声明输入，内部步骤在 `extra_inputs` 中按名读取；它自己的 `final_response` 规则选出唯一回复。父步骤的写法约束：不得声明 config / provider / providers / agent / thought_level / model / workdir / timeout_seconds / on_human_request / conversation_scope / items / watch / limit / default_value / input_values / input_config / input_prompts；允许声明 `extra_inputs`、`step_response`（consume 配置）、`outputs`、`format_retries`、`join`、`mode` 与 `routing`。

`extra_inputs` independently selects artifacts visible to the calling template. It does not require the called template to declare an input name. At call entry, the engine reads the union of `inputs` mapping sources and `extra_inputs` sources once, following their existing consume rules. Present selected contents become explicit shared materials in array order. Each selected value uses the same `# Additional Input: <title>` format as an ordinary agent step. `extra_input_titles` supplies the title; a missing title uses the declared artifact key without a runtime namespace. `OriginalRequirement` keeps its system name. A source used by both fields is read once and applied to both purposes. Missing values are omitted without changing the relative order of the remaining values.

Every agent step in that call receives the same explicit shared materials as `# Additional Input:` sections. A nested call inherits those materials and appends only its own selections. The current turn input is not part of shared call content; it is delivered separately only to the call's starting execution. The root turn input and sibling calls remain unchanged. The call job saves the complete shared-material snapshot, including the prompt title and whether each entry was inherited or selected by this call, plus a readable text block before the child entry becomes active. Continuation restores that complete snapshot without appending the outer call again. If a configured call has already entered its child flow but the saved snapshot is missing, execution fails with `sub_template_input_missing`; it never reads current parent artifacts again.

When a later turn resumes a saved call, the resumed starting execution receives that turn's N, followed by the restored shared materials. Later agent steps receive only the shared materials. Saved sources are not replaced or reread from current artifacts. Legacy call jobs without the structured snapshot retain the earlier `# Saved Call Input` behavior.

**调用与 agent 历史**：每次进入该步骤都是一次独立调用，内部步骤、输入、产物、转移和激活记录使用独立命名空间（如 `work#1#coding`）。独立调用不要求新建 agent 历史。进入该步骤的 transition 使用 `conversation: "reuse"`（默认）时，各内部 agent 步骤沿用该调用位置上一次使用的各自历史；使用 `conversation: "new"` 时，整个子模板调用改用新的历史，所有内部步骤从新历史开始。子模板内部的 transition 也可以为自己的目标选择 New / Reuse。不同调用位置互不复用；同一个 Conductor session 的后续 turn 可以复用该位置的历史。整个调用仍在同一个 Conductor turn 内运行。

**返回、格式化与失败**：子模板的全部应执行分支结束后，按自己的 `final_response` 配置（缺省取最后执行步骤的输出）取得回复，写为父步骤的内置条目 `work.step_response`。父步骤声明了 `outputs` 时，对这段回复使用普通步骤相同的格式化流程，格式化成功后写入父模板的产物，再评估父步骤的条件路由。格式化重试使用父步骤的 `format_retries`。配置了 LLM endpoint 时使用该通道；否则使用父模板的 `formatter`，未配置时使用 session provider；运行时没有可用 provider 则以 `output_format_error` 失败。内部产物仍不直接暴露给父模板。

子模板失败、取消或超时不产生回复，也不评估成功路由；格式化失败同样停止执行后续路由。输入映射在调用进入时按 consume 规则读取并固定；映射值取不到时省略该输入。复用历史不会复用上一次调用的输入、游标或产物。

**接续**：中断发生时，断开步骤是子模板的内部步骤（或调用的完成步骤）；`resume` / 重启自动接续从该内部步骤继续，同一调用的绑定、游标与产物原样沿用，不重新创建调用；该调用的父步骤 job 行由接续的完成事件标记为完成。

**写入校验（save / validate 接口）**：被引用模板必须存在；映射键集合与被引用模板声明的输入名完全一致；引用链无循环（回到本模板或重复出现任一名称均拒绝）；步骤与路由规则没有固定数量上限。保存被引用模板时，所有直接或间接引用它的父模板按写入后的状态重新校验；删除被引用模板时返回引用位置并拒绝删除。

### 4.4.3 Transition conversation

```json
{"when": true, "to": "work", "conversation": "new"}
```

- `conversation` 只允许 `new` / `reuse`，适用于规则 `to` 中的每个步骤目标；`to: "end"` 不允许声明它。
- `new` 为目标 agent 创建新历史，或为目标 sub-template 创建一组新的内部步骤历史。`reuse` 沿用目标位置最近选定的历史；没有历史时首次创建。human、for_each、loop_count_detector 和 auto_reply 没有 agent 历史，不执行历史切换。
- 未声明时默认 Reuse。旧 agent 步骤的 `conversation_scope: "item"` 在没有显式 transition 设置时继续按原规则运行；显式 `new` / `reuse` 优先于该旧字段。新模板应使用 transition 设置。
- 同一次规则评估中，多个命中规则指向同一目标时仍只产生一次激活；任一命中规则选择 New，则该次激活选择 New。数组目标中的每个 agent / sub-template 独立选择自己的历史。多个来源在 join 合并成一次进入时，使用这些激活记录中最后保存的历史选择，保留其中的 New 效果。
- 历史选择与 transition 的激活记录在一个事务中保存。异常接续读取已经保存的选择，不再次执行 New。新的模板配置不会改变已保存的执行快照。
- 数据库 v24 为激活记录增加 `conversation`，另存目标位置最近的历史及每次子模板调用的历史。升级前尚未完成的子模板调用继续使用原来的历史标识；升级后的新调用按本节规则选择历史。

### 4.4.4 auto_reply 步骤（内置自动回复，引擎同步求值）

`type: "auto_reply"` 的步骤是引擎同步求值的内置步骤：不调用 agent、human
或 formatter，不派进程，也不产生外部回复请求。模板作者声明最大回复次数
`max_reply_count` 与回复文本 `auto_reply_content`；步骤内部维护计数
`replied_count`——进入时若计数小于最大值，输出回复原文并把计数加一；否则
输出空文本并把计数归零。

```json
"auto_reply_gate": {
  "type": "auto_reply",
  "max_reply_count": 2,
  "auto_reply_content": "Please review your question again. Ask for human input only if the available code and context cannot answer it.",
  "routing": [
    {"when": [{"output": "auto_reply", "op": "match", "value": true}], "to": "code_review"},
    {"when": [{"output": "auto_reply", "op": "match", "value": false}], "to": "human_confirm"}
  ]
}
```

- **字段**：本步骤只接受 `type` / `max_reply_count` / `auto_reply_content` /
  `step_response` / `routing` 五个字段，其余字段写入时一律拒收。`replied_count`
  是运行状态，模板作者不能声明，也不属于模板读取结果。`step_response`
  （consume 配置）沿用 §6.7 的现有规则，缺省 always；
- **两个内置产物**：每次完成都覆盖 `<step_id>.step_response`（string）与
  `<step_id>.auto_reply`（boolean、overwrite、always，模板中不得声明或
  修改）。即使输出为空字符串，也必须写入空的 `step_response`，不能留下
  上一轮的回复。路由条件通过裸名 `auto_reply` 引用该布尔值；

| 进入前 `replied_count` | 条件 | `step_response` | `<step_id>.auto_reply` | 完成后 `replied_count` |
| --- | --- | --- | --- | --- |
| 小于 `max_reply_count` | 可自动回复 | `auto_reply_content` 原文 | `true` | 进入前值加 1 |
| 大于等于 `max_reply_count` | 达到上限 | 空字符串 `""` | `false` | 0 |

- **路由**：路由表恰好两条规则，条件分别是 `auto_reply` 的 `true` 与
  `false`，各指向一个已声明步骤或 `end`（两个目标由模板作者选择，顺序不限）；
  不接受无条件规则、`otherwise` 与 `continue`；
- **计数的隔离与接续**：计数按执行实例的步骤 id + 同一 turn 的接续链隔离；
  子模板中的步骤使用展开后的实例 id。全新 turn 从 0 开始；同一 turn 或接续
  turn 再次进入同一实例时沿用计数；不同实例互不影响。第一次或第二次 `true`
  后转去别的步骤再回来，仍沿用此前计数；只在输出 `false` 时归零。当
  `max_reply_count = 2` 时，同一步骤连续三次进入的结果依次为 `true` / 文本 /
  计数 1、`true` / 文本 / 计数 2、`false` / 空文本 / 计数 0，此后再次进入从
  第一种结果重新开始；
- **完成的顺序与事务**：同一实例的多次进入依次完成「读计数、计算、保存 job
  与执行记录、写两个产物、评估路由」——并行分支也遵守该顺序，不能同时读取
  同一个旧值。job 完成状态、执行记录与两个产物在同一数据库事务中提交，提交
  后才评估路由；任一写入失败则整体不提交，恢复执行只读取已完整提交的结果；
- **执行记录**：每次完成写一条现有 job，`provider` 与 `step_type` 为
  `auto_reply`，`status` 为 `completed`。计数只以成功完成的记录为准，失败或
  取消的进入不增加次数；下次进入前的计数从该实例在接续链上最近一次成功完成
  的 job 的 `builtin_completed.payload.output.replied_count_after` 读取（按
  job 的实际完成顺序取最新值），没有记录时为 0。记录字段见
  [api.md §4.2c-1](api.md#42c-1-执行摘要与执行记录模板执行可见性2026-11-15schema-v23)；
- **人工请求边界**：本步骤自身不产生人工请求。上游步骤若在执行中发出人工
  请求并暂停，它尚未完成，因此不会进入本步骤；本步骤不改变 §8 的人工请求
  处理方式。

## 4.5 业务失败与失败处理的写法（v3）

业务上「做不下去」是判断条目的一个取值，用规则表达去留：

```json
{"when": [{"output": "verdict", "op": "match", "value": "无法继续"}], "to": "human_confirm"}
```

转人工 / 收尾步骤，turn 继续走完（完成态收尾，业务结论由条目与
final_response 承载）。v4 不存在 `to: "failed"`：机制失败（崩溃 / 报错 /
取消）不进路由，由 on_abnormal_exit 处理（§4.3 / §8.5）。

### 4.6 存量迁移（服务启动时自动执行，逐条记日志）

| v3 形态 | v4 去向 |
| --- | --- |
| 顶层 `transitions`（v2） | 先按 v2→v3 口径迁到步骤表，再走下行规则 |
| response 表 `when: true` | 独占的 true 表（无损） |
| response 表文本值条件（match / in） | 丢弃（原文不做路由条件；指引改声明 enum / boolean 提取条目） |
| 条目级路由表 | 并入步骤表，when 重写为 routingCondition（output = 条目名）；response 规则在前、条目规则按声明序 |
| 混合表末条非 continue 的 `true` | 改写为 `otherwise`（行为等价） |
| 条目表 continue+true 分支 | 丢弃（无条件并行用 to 列表重写） |
| detector 的 `"true"` / `"false"` 字面量 | `{"output": "loop", "op": "match", "value": true/false}` |
| origin 条目（纯改名：overwrite+always） | 删除条目，引用改写为 `<step_id>.step_response` |
| origin 条目（agent 步骤 append / once） | 转同名 string 提取条目，保留 update_mode / consume（值从全文变提取值，日志提示人工确认） |
| human 步骤 origin 条目 | 一律按纯改名处理（提交文本恒等于 step_response） |
| 条目级 `via` 字段 | 丢弃（通道改由引擎自动选择） |
| `deliverables` 字段 | 丢弃（artifacts 池直接可消费） |
| `<step_id>.response` 引用 | 改写为 `<step_id>.step_response` |

## 5. turn 的最终回复（final_response）

- **缺省**（不配置）：turn 的回复 = 最后执行的 step 输出（格式化执行不算）；
- **`{"artifact": "<key>"}`**：回复取该 key 的 content。典型场景：流程最后一步
  是校验类步骤（其输出对用户无价值），把前面的关键产出存入 key 并引用；
- 一切失败 / 取消 / 中断终态，回复恒为空——失败场景用户需要的是错误码与 job
  历史，不虚构回复；
- **key 空间 = artifacts 池**：声明条目名与内置条目键（如
  `<step_id>.step_response`）皆可引用——内置条目也是普通产物；
- **静态保证**：引用的 key 必须存在写入方（内置条目的写入方 = 产出该执行
  输出的步骤本身），且删除该 key 的全部写入步骤后，entry 不可达任何成功类
  终态路径（`to: "end"` 规则的来源步骤、无路由表的终态步骤）。

## 6. outputs 条目（统一数据模型；v4 修订）

step 的产出 = **内置条目 + `outputs` 条目列表**。每条声明条目是一个命名类型
化值，供路由条件（routingCondition 的 `output` 字段）、后续步骤
（`extra_inputs`）、`final_response` 消费——三个消费口统一引用 artifacts 池
的 key。v4 删除：`origin` 格式（原文由内置条目 `<step_id>.step_response` 承
载，无需再起名）、条目级 `via`（通道由引擎自动选择，§6.3）、条目级
`routing`（路由只挂步骤，§4.1）。

### 6.1 条目形态

```json
"outputs": [
  {"name": "verdict",
   "format": {"type": "enum", "values": ["通过", "需修改"]}, "update_mode": "overwrite"},
  {"name": "result", "format": {"type": "object", "fields": ["approved", "issues[]"]}},
  {"name": "notes", "format": {"type": "string"}, "update_mode": "append"},
  {"name": "review-opinion", "format": {"type": "string"}, "consume": "once"}
]
```

| 键 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `name` | 字符串 | 是 | 条目名，模板内唯一；不得为 `step_response`、不得以 `.step_response` 结尾（保留给内置条目） |
| `format` | 对象 | 是 | 结构声明（§6.2）；human 步骤的条目只允许 enum（提交选项校验，§7） |
| `update_mode` | 字符串 | 否 | `overwrite` 覆盖更新（缺省）/ `append` 增量叠加（累积范围本接续链内，拼接分隔符权威原文 `\n\n---\n\n`） |
| `consume` | 字符串 | 否 | 读取行为（写入方声明，见 §6.7）：`always` 长期可读（缺省）/ `once` 一批读取方消费后即不可见。消费批次身份带 turn 维度（Issue #135）：标记形如 `<turn>#<activation>`，接续链上编号碰撞不会让已消费值复活 |

条目数量不限：一次执行输出可被加工任意多次（1 个 enum 给路由 + N 个结构
化条目给下游 + M 个 string 累积摘要，一次回复多种加工并存）。

### 6.2 format 的类型系统（配置 schema）

| 类型 | 声明字段 | 可选约束 |
| --- | --- | --- |
| `enum` | `{"type":"enum","values":[…]}` | 值非空、不重复 |
| `object` | `{"type":"object","fields":[…]}` | fields 非空；去掉 `[]` 后字段名非空且不重复；结果必须恰好包含声明字段，`[]` 字段为字符串数组，其他字段允许任意 JSON 值。object 不参与路由；需要路由的清单单独声明为 list |
| `number` | `{"type":"number"}` | `min` / `max` 为有限数且 min ≤ max；声明与结果均排除 bool、NaN 和 Infinity |
| `boolean` | `{"type":"boolean"}` | 无 |
| `string` | `{"type":"string"}` | `max_length` 为正整数且排除 bool；按字符数限制结果长度 |
| `list` | `{"type":"list","items":{…}}` | `items` 必填，元素只允许 number / boolean / enum / string 四种标量，递归复用其声明与结果约束（不允许嵌套 list） |

`format.instruction`（可选字符串）：模板作者写给 formatter 的**提取意图说明**。
schema 只表达「结果长什么样」（结构约束），instruction 补上「提取什么」——
formatter 拿到的只有步骤执行输出原文与格式化要求，看不到产出步骤的 config，
提取意图歧义大的条目（string / list 摘取）应在此说明。写法要点：

- **写**：要提取的内容与粒度、要忽略的内容。例如 list 条目：
  `"instruction": "提取待办清单的每个条目，每条只保留一句话说明，忽略开头总结与结尾展望"`；
- **不写**：输出形态约束（类型、枚举域、长度上限由 format 声明负责，重复写没有收益）；
- **注入位置**：两条 formatter 通道（§6.3 ①/②）统一以「补充说明：」行注入
  格式化要求处（结构描述 / JSON Schema 之后，§6.4）；声明为空或纯空白时整行省略。

### 6.3 语义格式化（semantic formatter，通道引擎自动选择）

声明条目的加工统一是**语义格式化**：LLM 按 format 产出类型化值。执行路径不
是模板字段，引擎按配置自动选择（v4 删除条目级 `via`）：

```
① llm endpoint 已配置（llm.json，读取方式与 LLM 标题生成一致）
   → podium 直连 OpenAI 兼容 endpoint：强制 tool_call（submit_formatted_result），
     参数按 format 生成的 JSON Schema 由服务端校验；不支持强制 tool_choice
     时降级 auto 再取围栏块；format.instruction 以「补充说明」行注入用户消息
     （Schema 之后，与通道②同形态）
② 未配置 → 退化起 agent job（普通 baton job，槽位 <step_id>__formatter，
   计入并发合计）：结构化提示词（§6.4）要求 agent 用自带工具把结果 POST 到
   podium 接收端点；podium 按 format schema 校验
   执行体选择：模板级 formatter（provider+agent，§2.1）已设置 → 用之；
   未设置 → 复用当前步骤自身的 provider 与默认 agent
```

两条路径同构：工具调用 + schema 校验 + 提交与正文分离。baton 对 formatter
任务无感知（零改动），模型不再有"在回复特定位置写对格式"的负担。

**formatter 家族**（统一接口：输入 step_response，输出命名类型化值；实现与
绑定是引擎内部概念，模板层无字段）：

| formatter | 绑定 | 取值域强制时机 |
| --- | --- | --- |
| semantic（语义格式化） | agent 步骤声明条目的缺省加工 | 提取后（失败可重试，§6.5） |
| human_enum_choice（提交选项校验） | 仅 human_executor 的 enum 条目 | 提交侧（选项控件 + verdict ∈ 枚举，§7） |
| hidden（代码级转换，首期 string→bool） | 仅表达式执行体（detector 的 loop 条目） | 求值即转换，无失败路径 |

### 6.4 formatter 提示词（权威原文）

formatter job 的提示词按固定结构组装（response 全文 + 任务 + HTTP API + format 要求）：

```
[任务已有输出]
<response 全文>

[你的任务]
针对「任务已有输出」的文本，按「格式化要求」进行格式化信息提取，
并将结果通过 http post，返回给上游服务。提交成功后再给出你的最终回复。

<http api>
POST <server-url>/api/internal/output-submit
Authorization: Bearer <一次性提交令牌>
Content-Type: application/json

请求体必须是如下形态的 JSON（value 为你提取的结果，只提交结果本身）：
{"value": <结果>}

格式化要求为：
<format 声明转写的自然语言描述>
补充说明：<format.instruction——声明为空时整行省略>

* 不要在你的回复正文里输出提取结果，只通过 HTTP 提交
```

提交令牌为 job 级一次性随机串（提示词组装时嵌入）；接收端点是内部端点（认证中间件
双重保护），按令牌关联等待中的 formatter job 并按 format schema 校验，校验不过会把
具体错误回给 agent 当场修正。

通道①（llm endpoint 直连）的用户消息以同一形态注入：`[任务已有输出]` +
`[你的任务]`（任务句 + JSON Schema）之后追加同一「补充说明」行（§6.2 的
instruction 使用要点对两条通道一致）。

### 6.5 失败语义（统一，按通道分野）

两条通道的 `format_retries=N` 均表示首次执行后最多 N 次修复，N 为非负整数，
因此最多执行 1+N 次；每次结果都会检查，包括最后一次。formatter 重跑保持
同一 job_id 和首次 started_at，仅在决定重跑时递增 format_retry_count。

HTTP 提交在有效 token 下拒绝非法值（400 output_format_error），保留当场更正的
机会；首次合法值接受后固定，同值重复提交返回 200，冲突值返回 409
output_already_submitted。formatter 执行结束后令牌注销，迟到提交返回 404
unknown_token。详细请求与响应见 [api.md §11.6](api.md#116-formatter-结果提交)。

| 情况 | 处理 |
| --- | --- |
| 提交缺失（agent 始终未 POST） | 等一个短宽限窗口后本轮失败，纠正提示续接同 session 重跑（预算 = `format_retries`） |
| 提交内容 schema 校验失败 | 校验错误回给 agent 修正（formatter job 当场 / llm_endpoint 重发），重跑预算同上 |
| `llm_endpoint` 的 HTTP / 网络失败 | 直接 `output_format_error`，不消耗重试预算（自运维网关，快速暴露故障） |
| 预算耗尽 | formatter job 失败，turn 以 `output_format_error` 失败；当前不支持按此错误码转移到人工步骤 |

`format_failed` 失败码已移除：不合格结果根本不会写入产物，不存在"不可信结果继续传递"
的问题；所有加工失败使 turn 以 `output_format_error` 失败，不再进入步骤路由。

### 6.6 条目值与磁盘文件的边界

条目值是编排系统内的流转数据（注入后续步骤提示词、最终回复取值、交付），不是用户
文件。需要落盘的内容应在 config 中要求 agent 写文件，条目只存路径与总结。

### 6.7 读取行为 consume（按批消费）

自定义条目在 `outputs[].consume` 配置；内置原文在写入步骤的
`step_response.consume` 配置，两者复用同一消费机制，互不继承。
`step_response` 必须是对象，未知子字段、null 及非法 consume 值均拒收。

例如，一次性的人工意见可这样声明（其余步骤声明略）：

```json
"human_input": {
  "type": "human",
  "config": "请输入补充意见",
  "step_response": {"consume": "once"},
  "routing": [{"when": true, "to": "design"}]
}
```

`design.extra_inputs` 读取 `human_input.step_response` 后，后续循环不再注入
已消费的旧值；人工再次提交后，新值可再次读取。两个独立 human 步骤的输出
分别消费。旧模板不声明配置时保持 always，无需迁移。

如果 review 原文先供 human_confirm 横幅展示，再交给 design 使用，应保持
always；人工横幅会消费 once，不能期待串行下游再读一次（#146）。长期需求
须保存在设计文档或其他持续可读产物中。once 只控制后续输入装配，不清除
消息历史、agent 已有上下文或已转述到其他输出的内容。

最终回复仍为非消费读取，引用已消费的 StepResponse 仍能返回内容；接续起点
的非消费恢复规则不变。detector 的 step_response 可配置，但 loop 布尔条目
始终 always，路由行为不受影响。配置在任务发布快照中固定，保存模板只影响
后续发布的任务；先升级服务端再使用此字段，旧服务端可能忽略未知字段。

- `always`（缺省）：值长期可读——下游任何步骤、任何时候都能读到最新值；
- `once`：值被**一批读取方**消费后即不可见。批 = 首次提示词装配读取该 key
  时**存活的激活集合**（读取方自己 + 当时 pending / running 的并行兄弟——
  并行轮的多个步骤都能读到；同 job 的格式修复重跑也复用同批）。之后新建的
  激活（串行链路的下一次迭代、回流重入的步骤）读不到——提示词按缺失省略；
- 新写入清空消费标记：槽位重新可用（严格交替的返工环里，每次写入的值总能
  被下一批读到）；
- `append + once` 组合：多轮累积、一次取走全量并清空（「汇总全部历史意见做
  终审」场景）；
- 消费只发生在**提示词装配读取**（extra_inputs）；转移条件取值
  （`_extracted_from_outputs` 读本步骤条目）、人工等待横幅快照之外的非装配
  读取不消费（横幅快照本身是消费式的——给人工看过的 once 值视为已投递）；
- 消费是标记不是删除：产物行与内容保留（审计），jobs 行的 `inputs_json`
  记录每次装配读到 / 缺失的 key 清单（排查「这步为什么看不见数据」）。

为什么按「激活集合」而不是调度轮编号：串行链路所有步骤共用 wave 0，轮号
无法区分循环迭代；激活集合在串行与并行下都精确表达「同一批读取方」。

## 7. human 步骤（人工确认节点，已交付）

`type: human` 声明人工确认节点：不声明 provider / agent / thought_level，不
spawn 进程——引擎执行到该步骤时 job 进入 `waiting_human` 等待状态，等待人工
经 API 提交输入后继续推进（§4.10）。静态校验约束：

- outputs 条目只允许 enum（human_enum_choice formatter 的取值域：提交界面
  渲染选项控件、verdict ∈ 枚举由提交侧强制校验；原文由内置条目承载，v4 不
  再支持 origin 条目）；
- 路由条件的值直接取自人工提交的结论选项（无文本提取、无格式修复重跑）；
- 其余规则（转移引用、循环预算、key 路径必经、final_response 图校验）对 human
  步骤一视同仁。

### 7.1 运行期行为（已交付）

- **状态机**：没有默认值或本 turn 未开启自动选择时，job 进入 `waiting_human`；
  turn 保持 `running`，会话保持占用。设置默认值且本 turn 开启自动选择时，
  服务端立即写入该值并完成 job；
- **提交协议**：`POST /api/sessions/{sid}/turns/{tid}/human-input`，提交体
  二选一（Issue #204，2026-11-14，对齐底层协议——原「text 恒必填 + 契约
  步骤双必填」是实现偏离）：声明了 enum 条目的步骤只交
  `{"verdict": "<结论>"}`（必填且 ∈ 枚举，带非空 text → 400）；未声明
  enum 条目的步骤只交 `{"text": "<意见全文>"}`（必填非空，不允许 verdict）；
  无等待中的人工确认（重复 / 迟到提交）→ 409；所选值存在于 `input_prompts` 的
  两段式步骤按等待阶段各收一种（§7.5）；
- **契约值直接取自 verdict**：无文本提取、无格式修复重跑（§4.3 human 例外）；
  自由文本意见需语义路由时，组合「判断步骤」承载（human 无契约输出 → 判断
  步骤的 enum 条目 → 分支）；
- **人工输入物化**：提交成功时「所交内容」写入归因于该 human job 的消息
  （role=user、origin=human——enum 步骤为所交 verdict 值，无 enum 步骤为
  text 全文），引擎完成时写为内置条目
  `<step_id>.step_response`——下游读该保留名、条目值、final_response 统一
  从这些记录取值；
- **等待横幅的输入快照**：声明了 `extra_inputs` 的 human 步骤，进入等待时把
  各 key 的当前值快照写进横幅数据；配置了标题时，每项同时保存可选的
  `prompt_title`（客户端显示标题和来源 key，人工不翻
  消息流即可看到待确认内容）；该读取是消费式的（once 值给人工看过即视为
  已投递），快照后重渲染不重读产物；
- **超时与取消**：human 步骤没有超时限制；所有正在执行的分支都在等待
  human 步骤时，模板总时长计时暂停。取消 API 仍可取消等待；
- **启动恢复例外**：waiting_human 的 job 重启后保持等待（不置 incomplete），
  含该 job 的 turn 保持 running、会话不进入 409；人工提交后引擎从该 job
  接续推进（转移评估起，不重放已执行步骤）。优雅停机同样不取消该形态
  （2026-11-15，Issue #225）：在途 job 全是 declared 等待的 turn 在停机时
  整体跳过，与强杀后重启走同一条恢复例外——正常重启不再把等待中的人工
  确认步骤整轮取消。其余形态（运行中 / agent_question 等待）在优雅停机时
  落 incomplete + server_restarted（Issue #231，见 §8.4），不再是 cancelled。

### 7.2 与 manual_review（turn 边界模式）的选型

- **human 步骤**：流程在同一 turn 内停下等人工，提交后原流程继续——适合
  确认结果是流程分支条件的场景；代价是等待期间会话被占用（D13）；
- **manual_review 终态步骤**：流程正常走完，人工在会话内追加新 turn 继续
  ——适合确认事项复杂、耗时不定的场景；会话立即可用。

### 7.3 组合写法示例（自由文本 → 判断步骤）

```json
{"name": "free-judge", "entry": "note",
 "steps": {
   "note": {"type": "human", "config": "请写明诉求",
            "routing": [{"when": true, "to": "judge"}]},
   "judge": {"provider": "opencode", "config": "请判断诉求能否自动处理",
             "extra_inputs": ["note.step_response"],
             "outputs": [{"name": "verdict", "format": {"type": "enum", "values": ["通过", "需修改"]}}],
             "routing": [{"when": [{"output": "verdict", "op": "match", "value": "需修改"}], "to": "fix"},
                         {"when": [{"output": "verdict", "op": "match", "value": "通过"}], "to": "end"}]},
   "fix": {"provider": "opencode", "config": "请修复"}}}
```

人工只写自由意见（无 verdict）→ 判断步骤声明读 `note.step_response`（人工
提交全文的内置条目），其 enum 条目驱动分支。


### 7.4 编排切换桥接（C6 已交付）

**编排标识** = 模板名 + 本 turn 解析出的 entry 步骤 provider（版本号成分已随模板版本号删除移除，musical Issue #82——模板覆盖更新后编排标识不变，不再触发桥接）。糖化
single（无 `conductor_template` 的普通对话）实现为隐式单步模板，标识特例 =
`__single__:<provider>`（不对接口暴露，仅作内部标识）。

**触发规则**：本 turn 发布时，与上一 turn 的编排标识**不同**即对入口步骤
桥接；相同则不桥接（上下文由对话槽位续接承载）。七种切换情形：
single(A)→single(A) 不桥接（逐字等价现状）；single(A)→single(B) 桥接；
single→编排、编排→single 桥接；编排 T→编排 U 桥接；编排 T→编排 T（entry
provider 相同）不桥接；编排 T→编排 T（entry provider 经 per-turn 覆盖改变）
桥接。

**桥接格式**（入口步骤 prompt，权威原文——用户输入之后、其余段之前插入）：

```
# 上一轮任务的结果
{上一 turn 的 final response 全文；上一轮为失败 / 中断终态时本段整段省略}

# 背景说明
本轮之前的对话由另一个不同的工作流处理，本轮按新的安排执行。
如需了解本轮之前的完整对话历史，可调用 GET {server}/api/sessions/{sid}/messages（分页查询本会话的历史消息）。
```

糖化 single 的桥接 prompt 无「你要做的事情」段（即：用户输入 + 上一轮任务
的结果 + 背景说明）。桥接段受 `PODIUM_MAX_PROMPT_BYTES` 限制约束。

**历史消息记录口径**：桥接 turn 落库的 user 消息记录**用户原始输入**；
`prompt_json` 与实际下发的 prompt 为桥接全文——历史 API（GET /messages）
呈现用户原话，agent 收到桥接 prompt，二者解耦。

**槽位与等价性**：糖化 single 不桥接时 prompt 与既有 single 对话**逐字等
价**（块原样下发）；槽位恒为 main（无 `--conversation`），跨 turn 续接与
现状一致。

### 7.5 按选项补充输入（input_prompts）

human 步骤可用 `input_prompts` 为各 enum 选项分别声明补充文本提示。选择映射中
的值后，同一个 job 进入第二次等待；选择未映射的值时仍按单段方式完成。
不声明该字段时，提交体、横幅、产物与路由行为均不变。

```json
"human_confirm": {
  "type": "human",
  "config": "请针对本轮审查过程中提出的意见进行人工确认",
  "default_value": "同意，使用推荐方案",
  "input_prompts": {
    "需要修改": "请说明需要修改的内容",
    "不同意": "请说明不同意的原因"
  },
  "extra_inputs": ["review.step_response"],
  "outputs": [{"name": "confirm_result",
               "format": {"type": "enum", "values": ["同意，使用推荐方案", "需要修改", "不同意"]}}],
  "routing": [
    {"when": [{"output": "confirm_result", "op": "in", "value": ["需要修改", "不同意"]}], "to": "design", "reset": true},
    {"when": [{"output": "confirm_result", "op": "match", "value": "同意，使用推荐方案"}], "to": "design"}
  ]
}
```

**声明规则**（写入时校验，§9）：

- human 步骤最多声明一个 enum 输出条目；
- `input_prompts` 必须是非空对象；每个键都属于该 enum 的值域，每个提示都是
  非空字符串；
- `default_value` 不得是 `input_prompts` 中的键，因为自动选择不能代替人工输入；
- `input_prompts` 只允许出现在 `type: human` 步骤上。

**运行语义**（同一个 job 内两次等待）：

- **选择段**：job 进入 `waiting_human`，横幅形态 = declared·verdict（现状），
  等待载荷多一个 `phase: "choice"` 标记（单段步骤不带该字段，客户端按
  缺失处理为单段）；
- **提交 verdict ∈ input_prompts 的键集合**：按现行逻辑写 enum 条目产物、物化所选值
  消息（origin=human，归属本 job）；**job 不完成、引擎不被唤醒**，等待载荷
  切换为补充文本段（`kind="input"`、`options=[]`、`title=input_prompts[verdict]`、
  `phase="input"`，inputs = 第一段快照条目（原顺序）+ 所选值条目（name =
  enum 条目名，content = 所选值）——不重读产物，第一段快照的读取是消费式
  的）；接口应答 `202 {"status": "waiting_input"}`，job 状态保持
  `waiting_human`，turn 保持 `running`；
- **提交 verdict 不在 input_prompts 中**：现行单段完成路径（完成 job + 唤醒），
  行为不变；
- **补充文本段**：横幅自动变为 declared·input（主输入区接管，Issue #204
  的现有形态），只收 `{"text": "<全文>"}`（必填非空，交 verdict → 400）；
  提交后物化文本消息（hu_ 消息 id）、完成 job、唤醒引擎（重启后无等待者时
  走既有恢复路径）；
- **完成后的产物与路由**：`<step_id>.step_response` = 本 job 最后一条
  human 消息（走了文本段的取文本全文，没走的取所选值——沿用 job 响应文本
  的取值规则）；enum 条目产物 = 所选值（选择段提交时已写入，中途取消也
  留存供排查）；路由评估一次，条件引用 enum 条目（与单段步骤相同，引擎
  的等待创建与唤醒逻辑零改动）；文本段收尾后 `reset` 等规则声明照常生效；
- **自动选择（default_value）**：default 不是映射键，现行自动选择路径
  原样可用（不等待、立即完成）；
- **取消 / 重启 / 接续**：两段中都可取消（waiting_human 的现行处理）；第二
  段期间重启，等待载荷已是文本段形态，直接续等文本；`on_abnormal_exit:
  resume` 时断开步骤是本步骤的，重跑从选择段开始（与旧两步写法的「只重跑
  文本步骤」相比重跑范围变大，人工重点一次即可，属已知差异）。

**与旧两步写法的等价性**：下游读所选值请读 enum 条目名，读补充文本请读
`<step_id>.step_response`；`outputs[].consume` / `step_response.consume`
按需设 once 即可复刻旧写法的消费行为。自由文本要驱动路由时仍按 §7.3 组合
判断步骤（本节的路由恒按所选值评估）。旧记录中的合法
`input_values` / `input_config` 组合会在启动事务中转换为逐值映射；无法明确转换
的记录保持原样，编辑后需按新字段保存。

## 8. agent 发起的人工请求与异常收尾后的接续（已交付）

agent 运行中可能自己发起需要人应答的请求（授权或提问）。baton 收到后一律挂起
（不应答 agent）并上报 `human_request` 事件，podium 按**步骤属性**
`on_human_request` 下发决定——决策点集中在 podium，baton 不感知模板属性。

### 8.1 步骤属性

| 取值 | 含义 |
| --- | --- |
| `pause`（缺省） | job 挂起等待人工应答；应答后同一 turn 从等待处继续执行（§8.3） |
| `terminate` | turn 进入终态，问题作为回复交付给用户，不等待应答 |

- 只能声明在 agent 步骤上；human 步骤不得声明（§7 的人工确认节点本来就等人，
  没有这层选择）；
- 缺省值由 terminate 改为 pause（Issue #91）：terminate 作为隐式默认时，模板
  作者不知道这个属性的一次提问会静默终止全部后续步骤、turn 还显示 completed；
  简单 turn 自 Issue #51 起就是 pause，两条路径的默认行为现在一致。依赖旧行为
  （提问即终止）的模板必须显式声明 `on_human_request: "terminate"`；
- 简单 turn（无模板）没有这层选择，固定按 `pause` 处理：提问挂起等待人工应答
  （等待、取消、重启置 incomplete 都走 §8.3 与 §4.2 的既有路径）；
- 提问不设次数上限（`max_human_requests` 已废除）：`pause` 下每一问都等待
  人工应答，重发（断线重连后 baton 重发同一条请求）不重复进等待。

### 8.2 terminate 的收尾规则

1. **turn 终态 = `completed`，`stop_reason=human_request`，无错误码**——流程
   语义上走到了「把问题交给用户」，不算出错；
2. **turn 回复固定取问题原文**：优先取该 job 的最终 assistant 消息（里面含
   问题时直接用）；agent 没写、或没把问题写进回复时，用 `human_request` 事件的
   `title` + `description` 合成（事件里有完整问题原文，不依赖 agent 配合）；
3. **`final_response` 规则在该 stop_reason 下不适用**——配了
   `{"artifact": "<key>"}` 的模板同样交付问题原文，不交付产物。提问的步骤没
   达成目标（产出只是问题），该步骤不写产物、不做转移评估，流程停在该步骤。

收尾判定排在 job 状态判定之前：agent 收到终止错误码后崩溃（job 记 failed）
时，问题依然交付给用户——turn 仍收尾为 `completed` + `stop_reason=human_request`，
不按失败收尾。

**terminate 未生效的例外**（Issue #91）：终止应答只是以专用错误码回答提问请求，
agent 结束本轮靠自觉，podium 不强制。若 terminate 决定送达后 agent 又发起了
新的工具调用（实测 kimi 会把终止应答当成「用户放弃回答」继续干活），podium
清除残留的终止标记——turn 按 agent 自报的 `stop_reason` 收尾、照常做转移评估
与产物写入，不再把这次结束误判成提问终止关闭。合规的 agent 收到终止应答后
只会写一条最终消息就关闭，终止收尾行为不变。

> 实测依据（2026-10-21 真机，opencode v2.0.18 / kimi 2.1.1 / zcode 3.15.x，
> 明细见 `baton/docs/providers.md` 的「实测记录：agent 发起的人工请求」一节）：
> 三个 agent 收到 baton 的终止错误码后都不悬挂，但配合程度不同——zcode 把问题
> 原文写进最终回复，kimi 只写一句「权限被拒绝」，opencode 没有任何输出。
> 因此「用事件原文合成回复」是「问题必达用户」的保证，不只是备用的手段。

### 8.3 pause 的等待语义

`pause` 时 job 挂起等人工应答，**进程不退出**：baton 进程与 agent 子进程都保持
存活，baton 与 agent 的应答通道保持打开，答案能直接送到正在等待的 agent。

**等待怎么结束**（只有三种方式）：

| 方式 | 结果 |
| --- | --- |
| 人工应答 | 答案透传给 agent，agent 继续执行，job 最终 `completed`，流程照常推进 |
| 终止 | 步骤级 / turn 级超时、用户取消、提问次数超限——进程被终止，job 结束，turn 按对应状态结束 |
| agent 自行收尾 | 有的 agent 对自己的反向请求有内置超时，等不及就放弃并结束本轮——`turn_finished` 先到，等待解除，迟到的应答请求被幂等回拒（无害） |

**等待期间看得见的状态**（接口形态见 api.md §4.2f）：

| 对象 | 状态 |
| --- | --- |
| turn | `status=running`（等待不算退出）、`stop_reason` 为空；会话被占用（发起新 turn 返回 409） |
| job | `status=waiting_human`、`wait_kind=agent_question`、`waiting_request` 是问题原文与选项 |

`wait_kind` 是两类等待的区分依据：`declared` = 模板声明的人工步骤等待（§7），
`agent_question` = agent 请求暂停（本文）。客户端判断「需要人工介入」看的是
job 的等待状态，**不是 turn 状态**——turn 表没有任何等待相关字段，等待期间
turn 状态恒为 `running`。

**应答载荷**：`{"choice": "<选项>", "text": "<可选补充>"}`。`choice` 必须属于
该请求的 `options`（否则 400，校验风格同 verdict 枚举）。应答语义是「回答
agent 的提问」（透传）：**不**产生 origin=human 消息、**不**做契约校验、
**不**参与转移判定——答案只给这个 agent。

**提交端点按等待类型分成两条路径**（同一个 `POST …/human-input` 端点）：

| 等待类型 | 处理 |
| --- | --- |
| `declared` | 现状路径：契约校验 + text 物化为 origin=human 消息 + job 写 completed + 唤醒等待器 |
| `agent_question` | 透传路径：choice ∈ options 校验 + job 回写 running + 下发 `human_request_resolve`（action=answer） |

**提问不设次数上限**（`max_human_requests` 已废除）：`pause` 下 podium 对
每一条 `human_request` 事件都进等待，不计数、不配额。同一 turn 内登记过
的请求标识（断线重连后 baton 重发的同一条请求）不重复进等待；重发时若有
尚未送达的应答会补发（应答不因 WS 断开丢失）。

**断线重连**：baton 与 podium 的 WS 断开不影响 agent 端的挂起（不同通道）。
断开窗口内未被确认的 `human_request` 事件留在 baton 暂存里，重连后按确认位置
补发，podium 按 `event_id` 去重——等待状态不因 WS 抖动丢失；断开期间提交的
回答在 baton 重连后补发。

**重启恢复的不对称**（两类等待的差别就在这里）：

| 等待类型 | 有没有进程 | 重启后 |
| --- | --- | --- |
| `declared` | 没有进程 | 保持等待，turn 继续 `running`，人工仍可提交 |
| `agent_question` | 有进程 | 置 `incomplete`（进程必然死了），后续接续方式属维度二 |

`pause` 等待不属于异常收尾——等待期间 turn 仍在进行中，`on_abnormal_exit`
不参与（该属性属维度二）。

### 8.4 异常收尾标记

人工请求收尾计入**异常收尾**（流程没走完，可接续）。标记落在 turn 行的既有列
上（`status` / `stop_reason` / `error_code`），不新增数据层字段：

| turn 终态 | 异常收尾种类 | 说明 |
| --- | --- | --- |
| `cancelled` | 取消 | 用户取消 |
| `failed` | 机制失败（步骤 job 失败 / 超时取消等，§4.3 情形 1/2） | 流程走不下去 |
| `incomplete` | 未完成 | 进程重启导致（强杀后由启动恢复写入；优雅停机时由停机路径自行写入同一形态，Issue #231——服务重启不是用户决定，不落 cancelled） |
| `completed` + `stop_reason=human_request` | 人工请求收尾 | §8.2 |

v3 不再产生 `error_code=terminated`（显式失败终止目标已删除）；历史行的
该分类规则保留用于旧数据读取。

### 8.5 异常收尾后的接续（resume）

turn 异常收尾（§8.4）之后，用户在同一个会话里再输入一次，模板用
`on_abnormal_exit` 声明这次输入怎么处理：

| 取值 | 含义 |
| --- | --- |
| `restart`（缺省） | 新 turn 从入口步骤从头跑（现状行为；不声明该属性的模板行为完全不变） |
| `resume` | 新 turn 从断开步骤接着跑，产物与循环预算在接续链上继承 |

本属性只管**用户再次输入**。服务层重启后的启动自动接续不读本属性：重启是
基础设施事件、不是用户决定，恢复一律尝试从断开步骤接续（Issue #234）；接续使用原执行快照；有断开步骤时从该步骤继续，接续链超限时停止恢复，不从头跑，详见 podium architecture 文档的「启动自动接续」一节。

#### 8.5.1 触发条件

同一模板的异常执行使用上一轮保存的 `template_json`，接续后将同一份快照保存到新 turn。模板编辑只影响新流程，不比较当前模板与旧快照。具体规则：

1. 原执行快照声明 `on_abnormal_exit: "resume"`；
2. 会话内**最近一个** turn 是异常收尾（§8.4 的四种）；
3. 存在**断开步骤**；
4. 请求选择同一模板名称，步骤、provider、提示词、路由和限制均使用原执行快照；
5. 接续链长度未超原快照的上限（`max_resume_depth`，缺省 3）。

超限或原快照缺失时，直接发布返回 409 `resume_unavailable`，不创建 turn 或 job；启动恢复记录错误并跳过。排队请求已被接受，出队时记录无 job 的失败 turn，错误码为 `resume_unavailable`，保留原快照和接续关系，后续排队请求也不能绕过限制。

上轮正常结束、显式终止、无断开步骤、选择其他模板，或原快照声明 restart 时，新流程使用本次请求的模板。要明确使用最新模板重新开始，可在新 session 发布。例如：流程 A 运行时修改模板，A 失败后继续仍使用旧配置；新 session 中启动流程 B 才使用新配置。

（历史上还有第 6 条「断开步骤声明的产物 key 在链上都有值」；该守卫已随
omit-if-missing 规则移除——没有值的 key 是合法提示词，不是坏接续。）

#### 8.5.2 断开步骤

断开步骤 = 异常收尾时**目标未达成**、且尚有后续路径（路由表至少一条分支
进入步骤）的步骤。目标未达成有五种情形：job 失败 / job 取消 / job 未完成 /
job 完成但因人工请求终止（产出只是问题原文，步骤的业务目标没达成）/
job 完成但该步骤的输出处理没有完成（Issue #282：agent 已成功退出，结构化
提取或结构化产物写入失败——引擎在失败发生处在该 job 行记 `output_failed=1`，
恢复判断读这个保存的标记，不把 completed 当成目标已达成）。

**job 是否 completed 不是判据，目标是否达成为判据**。因此：

- 停在终态步骤（没有路由表）的 turn 不可接续；
- job 正常完成、只是全部路由表未命中（`no_transition`）而失败的 turn，
  目标已达成，同样不可接续。

**输出处理失败但无法定位接续步骤时，明确拒绝接续而不是静默重跑**：上一环
turn 的失败码为 `output_format_error`、却推不出任何断开步骤（旧行没有标记、
或失败步骤没有后续路径）时，按 §8.5.1 返回 409 `resume_unavailable`，不把
已完成的执行当成新流程从入口重跑。

**断开步骤组（Task #235）**：parallel 分流轮被中断时，轮内**所有**目标未
达成且尚有后续路径的分支都是断开步骤——接续计划携带主断开步骤（推导优先
级不变）加其余断开分支（extra starts），引擎把它们全部重新放入就绪队列、
各归原波。已完成的分支绝不重跑；被中断分支的部分 agent 输出不可恢复，该分
支整体重跑（与串行接续同语义）。

T2 分流扩展：**存在未消费 pending 激活的目标步骤也算断开步骤**（voided
忽略）——分支间隙中断（全部 job 已终态，但分流轮里还有未进入的分支激活）
也可接续，不误判 restart；断开步骤是汇聚步骤时，其输入按声明的 key 沿接续链继承，激活
登记重建多来源（只含 completed 到达，voided 忽略；汇聚步骤多次进入时按
进入边界取最近一轮的到达，历史到达不重复渲染）。

#### 8.5.3 接续怎么跑
接续 turn 从断开步骤重新进入时，步骤的 providers 候选从第一家重新开始（§2.3），不继承上一 turn 已尝试到第几家；候选的原生会话仍按现有 binding 规则查找。


- 用户新输入产生**新 turn 对象**，turn 行记 `resumed_from = <上一环 turn id>`，
  形成一条显式的接续链（两条 turn 记录都在，关联可查）；
- 引擎**不从入口步骤开始，从断开步骤起**：
  - 断开步骤的 job **重跑**（它上一次没达成目标，重跑是接续的语义要求）；
  - 三段拼接：「用户输入」= 本次新输入（通常含人工答案）；若恢复到旧子模板调用，
    后接 `# Saved Call Input` 和该调用保存的原任务及选入内容。本 turn 后续进入的
    agent 步骤也携带本次输入，已在本 turn 新建的调用不重复拼接。附加输入按
    断开步骤自身 `extra_inputs` 声明**非消费地**读接续链上的继承值（断开
    步骤拿回的正是它上一环看到的东西，含它当时已消费过的 once 值；没有隐式的
    来源 job 输出段，需要上游全文就读 `<step_id>.step_response`）；
  - terminate 场景下提问步骤自己的输出（问题原文）不进入重跑拼接——provider
    相同时由对话槽位续接承载（agent 记得自己问过什么），provider 不同时不带入；
  - 断开步骤之后的路径照常按转移规则推进；
  - 上一环 turn 里**全部未消费的 pending 激活都恢复进就绪队列**（按登记
    顺序，等待集合一并按激活登记重建）：起跑步骤自己的旧激活行由起跑项
    消费（补标 entered），兄弟分支的旧激活逐条恢复执行——不会只恢复第一
    条而静默丢掉其余分支；
  - **已进入但未完成的分支按断开步骤组全部重入**（Task #235）：每个断开
    分支各得一个起跑项、归属原波（波模式按分流来源步骤推导），输入同样
    非消费快照读取；重入不登记新激活行，for_each 游标不受影响。已知近似
    （沿用 T3 移交结论 R2/R5）：重建波的父子关系记为空，接续后再触发
    join=any 的子树取消时，取消范围不含这些重建波——结果仍正确收尾，仅
    取消范围不完整。

#### 8.5.4 产物与循环预算的继承

- **产物跨 turn 继承**（仅限接续链内）：断开步骤声明的 key 取接续链上最近一次
  写入的值；链上没有值的 key 按 omit-if-missing 规则省略（首跑 / 返工入口的
  合法形态，不是坏接续——旧版「缺值即 restart」的防御检查已随该规则移除）。
- **append 的累积范围是「本接续链内」**（原先是「本 turn 内」）：接续链是同一
  逻辑流程的分段执行，append 产物在链上连续累积。
- **循环预算跨接续连续消耗**：预算按接续链上**全部环节**的转移审计累计重建
  （与既有恢复路径同一机制：按 `step_id + matched` 重建计数）。逐环只取最近
  一环会丢掉更早环节的计数，因此必须累计。
- **「路径必经」的静态保证在接续场景下依然成立**：模板结构未变，写入者仍在
  本模板内，只是实际执行发生在链上的前一个 turn。

#### 8.5.5 接续链长度上限

`max_resume_depth` 是模板级配置，缺省 3。接续链长度 = 链上的 turn 个数
（含新 turn）：链上已有 1 个 turn 时接上第 2 个，接上第 3 个；再往后超出上限，
拒绝接续并说明上限，不创建入口步骤。此限制仍统计链上的全部 turn（包括取消），不等于失败次数；修改当前模板的上限不会改变已有执行快照。

#### 8.5.6 断开步骤是 human 步骤时

重新进入等待：用户新输入**不自动当作**该步骤的提交——human 步骤的人工提交
走既有端点与契约校验（§7）。

#### 8.5.7 与 restart 的边界

| | 接续（resume） | 重来（restart） |
| --- | --- | --- |
| 流程产物 | 接续链内继承（append 在链上连续累积） | 新 turn 从零开始（引擎只读本 turn 的产物） |
| 循环预算 | 链上全部环节累计继承 | 清零（每 turn 独立计数） |
| job 链 | 链上多条记录，经 `resumed_from` 显式关联 | 断成两条独立记录（新 turn 从 seq 1 重新记，旧 turn 留存可查） |
| 步骤执行 | 断开步骤及其之后的步骤重跑 | 入口步骤起全部步骤重跑 |
| agent 对话记忆 | 保留（同 provider 槽位续接） | 保留（同 provider 槽位续接） |
| 消息历史 | 跨 turn 保留 | 跨 turn 保留 |

restart 重放流程但**不销毁上下文**：会话记忆（对话槽位）与磁盘文件都在，旧
turn 全部记录可查询；重置的只有流程级的状态——循环预算、产物进入新流程的
范围、未完成的中间执行。

#### 8.5.8 多步骤混配的生效规则与限制

- **模板级统一生效**：`on_abnormal_exit` 整个模板只有一个取值，对所有步骤的
  异常收尾一视同仁。
- **已知限制（明示）**：模板级续接方式**不能按步骤区分**——模板作者无法表达
  「提问步骤 terminate 后接续、其他步骤失败后从头来」。如确有此需求，用两个
  模板拆分承载（提问所在模板 + 后续模板，经编排切换桥接衔接）；逐步骤续接
  策略属模型扩展，不列入本期范围。

## 9. 校验规则速查（违例 400 template_invalid）

| 类别 | 规则 |
| --- | --- |
| 结构 | `entry` 必须是已声明步骤；`to` 只允许已声明步骤 id / 步骤 id 列表 / `"end"`；顶层 `transitions` 与 `deliverables` 拒收；从 entry 可达至少一个终态路径；步骤与路由规则没有固定数量上限；`"end"` / `"failed"` 为保留步骤名 |
| 命名 | 步骤名以小写字母开头，后续只含小写字母、数字或下划线，不设固定长度上限；不得为保留字 `main` / `_main` / `failed`，不得以 `__formatter` 结尾；模板名不得以 `__` 开头 |
| 路由 | `when` 三形态：`true` **只能独占一张表**；`"otherwise"` 每步骤至多一条、必须位列最后、不得声明 `continue`；条件引用本步骤声明的非 object 条目，操作符与值类型必须匹配；列表操作数非空且不重复，不设固定数量上限；规则级 `reset` 的约束见 §4.4 |
| 指令 | `config` 必填且非空（纯空白视为空） |
| 读写 | `extra_inputs` 的每个 key 必须存在写入方（outputs 条目名，或某已声明步骤的内置条目 `<step_id>.step_response` / detector 的 `<step_id>.loop` / auto_reply 步骤的 `<step_id>.auto_reply`），系统输入 `OriginalRequirement` 例外；key 不得重复，数组顺序是 prompt 顺序。`extra_input_titles` 必须是对象，只能引用同一步骤 `extra_inputs` 中的 key；标题必须是非空单行字符串，不能包含控制字符或 Unicode 行分隔符。条目名模板内唯一；`update_mode` 只允许 `overwrite` / `append`；`consume` 只允许 `always` / `once`。**没有路径必经要求**（缺失合法、循环回流合法，读取时取不到值即省略） |
| final_response | 只允许 `{"artifact": key}`；key 必须在 artifacts 池内（含内置条目）；删除写入步骤后 entry 不可达成功类终态路径 |
| outputs | 条目名非空唯一、不得为 `step_response` 且不得以 `.step_response` 结尾；format 必须是合法结构声明对象；条目级 `via` / `routing` 与字符串 `origin` 拒收 |
| format | `type` 六种；enum 值非空不重复；number `min ≤ max`；string `max_length` 为正整数；list `items` 必填且元素类型只允许四种标量，条件值按其元素类型检查 |
| 执行体 | `formatter` 只允许 `provider`（非空字符串）与 `agent`（可空）两个键（语义格式化退化路径的执行体，§6.3） |
| human | 不得声明 provider / providers / agent / thought_level / model；最多一个 enum 输出条目；`input_prompts` 是 enum 值到非空提示的非空映射，`default_value` 不能是映射键，且该字段不得出现在其他步骤类型上 |
| auto_reply | 只接受 `type` / `max_reply_count` / `auto_reply_content` / `step_response` / `routing` 五个字段，其余拒收（§4.4.4）；`max_reply_count` 是 0 至 9007199254740991 的整数，布尔值不算整数；`auto_reply_content` 至少含一个非空白字符、保存原文；路由恰好两条规则，条件分别为 `auto_reply` 的 `true` 与 `false`、目标为已声明步骤或 `end`，不接受无条件规则、`otherwise` 与 `continue`；其他步骤的条目名不得等于本模板中任一 auto_reply 步骤的内置产物名 `<step_id>.auto_reply`（与内置布尔产物冲突即拒收，随实例 id 检查，不设全局保留字） |
| providers | agent 步骤专属（human / loop_count_detector / for_each / auto_reply 声明拒收）；必须是非空对象数组；每项只允许 `provider` / `agent` / `model` / `thought_level` 四个键，`provider` 必填非空字符串且同一步骤内不重复，可选覆盖必须是字符串或 null；与四个单字段（provider / agent / thought_level / model）互斥，混用拒收；声明 providers 的步骤逐候选提示未知 agent id（metadata 快照可得时仅返回 warning，规则同步骤级 §2.2）。`providers: null` 视为未声明（旧写法） |
| 人工请求 | `on_human_request` 只允许 `terminate` / `pause`；human 步骤不得声明（`max_human_requests` 已废除，残留字段按未知键忽略） |
| 接续 | `on_abnormal_exit` 只允许 `restart` / `resume`；`max_resume_depth` 必须是正整数 |
| 汇聚 | `join` 取值只允许 `all` / `any`；`entry` 步骤不允许声明 `join`；可能来源步骤数（只计 entry 可达的 from）少于 2 的步骤声明 `join` 拒绝（不可达步骤的规则不计入来源数） |
| 分流 | `to` 列表非空、无重复 id、不混 `"end"`；`continue` 必须是布尔；声明 `continue` 的规则其 `to` 不得为 `"end"`；fan-out 模板必须显式声明 `final_response`；loop_count_detector 的 `limit` 与模板级 `max_parallel` 必须是正整数；其余约束见 §4.4 |
| 子模板 | `sub_template` 步骤的引用、输入映射与引用链在写入时检查；`extra_inputs` 可选择调用方可见的产物，不要求被引用模板声明同名输入，`extra_input_titles` 使用同一组 key；展开后的步骤和规则没有固定数量上限；更新被引用模板会复检父模板，删除被引用模板会返回引用位置并拒绝删除 |
| 删除语义 | 删除步骤时，目标列表包含被删步骤的路由规则整条移除（目标不可分割）；单目标规则只移除该目标。final_response 的可达性检查沿用删除语义（成功类终态路径必须经过写入方） |
| 其他 | `timeout_seconds` / `first_token_timeout_seconds` / `format_retries` / `max_parallel` / loop_count_detector 的 `limit` 取值范围见表 |

## 10. 完整示例（dev-pipeline，对应用户真实场景）

```json
{
  "name": "dev-pipeline",
  "entry": "archer",
  "final_response": {"artifact": "plan"},
  "formatter": {"provider": "opencode"},
  "steps": {
    "archer": {
      "provider": "opencode", "agent": "archer",
      "config": "请依据用户诉求产出规划方案，写入工作区文档，并给出方案摘要。",
      "outputs": [{"name": "plan", "format": {"type": "string"}}],
      "routing": [{"when": true, "to": "clara_review"}]
    },
    "clara_review": {
      "provider": "opencode", "agent": "clara",
      "config": "请审查方案，给出结论。",
      "extra_inputs": ["plan"],
      "extra_input_titles": {"plan": "Implementation plan"},
      "outputs": [{"name": "verdict", "format": {"type": "enum", "values": ["通过", "需修改", "需人工确认"]}}],
      "routing": [
        {"when": [{"output": "verdict", "op": "match", "value": "需修改"}], "to": "archer"},
        {"when": [{"output": "verdict", "op": "match", "value": "通过"}], "to": "cody"},
        {"when": [{"output": "verdict", "op": "match", "value": "需人工确认"}], "to": "manual_review"}
      ]
    },
    "cody": {
      "provider": "opencode", "agent": "cody",
      "extra_inputs": ["plan", "clara_code_review.step_response"],
      "extra_input_titles": {
        "plan": "Implementation plan",
        "clara_code_review.step_response": "Code review"
      },
      "config": "Read the implementation plan and complete the requested work. Apply the code review if it is present.",
      "routing": [{"when": true, "to": "clara_code_review"}]
    },
    "clara_code_review": {
      "provider": "opencode", "agent": "clara",
      "config": "请 review 当前分支相对 main 的全部代码改动，给出结论与修改意见。",
      "outputs": [{"name": "code_verdict", "format": {"type": "enum", "values": ["通过", "需修改", "需人工确认"]}}],
      "routing": [
        {"when": [{"output": "code_verdict", "op": "match", "value": "需修改"}], "to": "cody"},
        {"when": [{"output": "code_verdict", "op": "match", "value": "通过"}], "to": "saber"},
        {"when": [{"output": "code_verdict", "op": "match", "value": "需人工确认"}], "to": "manual_review"}
      ]
    },
    "saber": {
      "provider": "opencode", "agent": "saber",
      "config": "开发已完成并通过代码审查。请完成分支提交与 MR 流程，并输出交付说明。",
      "outputs": [{"name": "delivery_report", "format": {"type": "string"}}],
      "routing": [{"when": true, "to": "verify"}]
    },
    "verify": {
      "provider": "opencode", "agent": "saber",
      "config": "请执行最终验证：运行构建与全部测试，确认交付可用。",
      "outputs": [{"name": "final_verdict", "format": {"type": "enum", "values": ["通过", "不通过"]}}],
      "routing": [
        {"when": [{"output": "final_verdict", "op": "match", "value": "通过"}], "to": "end"},
        {"when": [{"output": "final_verdict", "op": "match", "value": "不通过"}], "to": "manual_review"}
      ]
    },
    "manual_review": {
      "provider": "opencode", "agent": "saber",
      "extra_inputs": ["plan"],
      "extra_input_titles": {"plan": "Implementation plan"},
      "config": "本次工作流已停止自动推进，进入人工确认环节。请汇总当前各步骤进展、已有方案与需人工确认的事项，输出情况说明。",
      "routing": [{"when": true, "to": "end"}]
    }
  }
}
```

要点：

- 返工循环由 enum 取值显式表达（需修改 → 上游），循环上限用
  `type: "loop_count_detector"` 检测步骤显式声明（§4.4）——需要上限时在回边
  与循环体之间插入 loop_check，未达到回循环体、达到上限转人工；
- 人工汇报步骤 manual_review 是业务收尾：完成后 `to: "end"` 成功收尾，汇总
  内容即 turn 回复（final_response 未覆盖它的场景取缺省「最后执行的 step
  输出」）；
- saber job 崩溃 / 报错不进路由：turn 机制失败收场（§4.3 情形 1/2），
  `on_abnormal_exit` 决定下次输入行为；
- 非相邻依赖：即使流程走了两轮返工，cody 经 `extra_inputs: ["plan"]` 读到的
  也是 archer 最新一次的方案（overwrite 模式）；
- final_response：流程存在人工旁路（需人工确认 → manual_review 直接收尾，
  不经 saber），`delivery_report` 不在全部成功路径上（可达性校验拒收）——
  turn 回复取入口步骤的 `plan`（写入方 = entry，恒在成功路径上）；
  `delivery_report` 仍作为 saber 的数据条目存在（下游与审计可读）；
- enum 取值域全覆盖：三个判定步骤的条件字面量都覆盖全部取值，保存无警告
  （覆盖检查是提示级，缺值会点名）。

### 10.1 固定分流示例（to 列表，竞争模式）

```json
{
  "name": "compete-serial",
  "entry": "brief",
  "final_response": {"artifact": "chosen"},
  "steps": {
    "brief": {"provider": "…", "agent": "archer", "config": "请把用户诉求整理成候选方案任务书。",
              "routing": [{"when": true, "to": ["plan_a", "plan_b"]}]},
    "plan_a": {"provider": "…", "agent": "cody", "extra_inputs": ["brief.step_response"], "extra_input_titles": {"brief.step_response": "Planning brief"}, "config": "Use the planning brief to prepare a conservative proposal.",
               "outputs": [{"name": "proposal_a", "format": {"type": "string"}}],
               "routing": [{"when": true, "to": "judge"}]},
    "plan_b": {"provider": "…", "agent": "faker", "extra_inputs": ["brief.step_response"], "extra_input_titles": {"brief.step_response": "Planning brief"}, "config": "Use the planning brief to prepare an alternative proposal.",
               "outputs": [{"name": "proposal_b", "format": {"type": "string"}}],
               "routing": [{"when": true, "to": "judge"}]},
    "judge": {"provider": "…", "agent": "clara", "extra_inputs": ["proposal_a", "proposal_b"],
              "extra_input_titles": {"proposal_a": "Proposal A", "proposal_b": "Proposal B"},
              "config": "Compare the two proposals and select the better one.",
              "outputs": [{"name": "verdict", "format": {"type": "enum", "values": ["已选定", "全部不合格"]}},
                          {"name": "chosen", "format": {"type": "string"}}],
              "routing": [
                {"when": [{"output": "verdict", "op": "match", "value": "已选定"}], "to": "end"},
                {"when": "otherwise", "to": "manual_review"}
              ]},
    "manual_review": {"provider": "…", "agent": "hoster",
                      "config": "候选方案全部不合格，请汇总缺陷供人工处理。",
                      "routing": [{"when": true, "to": "end"}]}
  }
}
```

要点：judge 读取固定分流分支的产物是合法的（删除语义按"目标列表规则整条
移除"口径检查）；judge 的路由表是步骤级单表（已选定 → end、默认 →
manual_review）。业务收尾 manual_review 完成即成功收尾。

### 10.2 标签路由示例（contains + continue，数据决定子集）

```json
{
  "name": "tag-dispatch",
  "entry": "analyze",
  "final_response": {"artifact": "final"},
  "steps": {
    "analyze": {"provider": "…", "agent": "archer", "config": "请分析诉求，命中的检查项在标签清单里列出。",
                "outputs": [{"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}],
                "routing": [
                  {"when": [{"output": "tags", "op": "contains", "value": "风险"}], "continue": true, "to": "risk_check"},
                  {"when": [{"output": "tags", "op": "contains", "value": "合规"}], "continue": true, "to": "compliance_review"},
                  {"when": "otherwise", "to": "summarize"}
                ]},
    "risk_check": {"provider": "…", "agent": "hugo", "config": "请做风险排查。",
                   "routing": [{"when": true, "to": "summarize"}]},
    "compliance_review": {"provider": "…", "agent": "clara", "config": "请做合规审查。",
                          "routing": [{"when": true, "to": "summarize"}]},
    "summarize": {"provider": "…", "agent": "hoster", "config": "Summarize the available review results.",
                  "outputs": [{"name": "final", "format": {"type": "string"}}]}
  }
}
```

路由条件引用独立的清单条目 `tags`（object 条目不做条件——需要路由的字段
单独声明条目）。若无论结论如何都要归档（必执行规则），把归档目标并入各条
件的 to 列表（如 `{"when": [tags ∋ 风险], "continue": true, "to":
["risk_check", "archive"]}`）——v4 的 `when: true` 只能独占一张表，无条件
并行不再与条件混写。

## 11. 错误码

| code | 含义 | 来源 |
| --- | --- | --- |
| `template_invalid` | 模板静态校验失败（message 为全部违例说明） | 模板创建 / 更新 |
| `prompt_assembly_error` | 三段拼接结果（含条目提示词）超过 `PODIUM_MAX_PROMPT_BYTES`；默认 1 MiB，`0` 关闭 | 运行期（已交付） |
| `output_format_error` | 条目加工失败：提交缺失 / 校验失败且重试预算耗尽，或语义格式化直连路径的 HTTP 失败（不耗预算） | 运行期（已交付） |
| `artifact_overflow` | 条目内容（含 append 累计）超过 `PODIUM_MAX_ARTIFACT_BYTES`；默认 2 MiB，`0` 关闭 | 运行期（已交付） |
| `artifact_missing` | 读取未写入的条目 key（静态校验的运行期防御） | 运行期（已交付） |
| `artifact_not_found` | 声明了条目但 job 无 assistant 消息可写入 | 运行期（已交付） |
| `provider_missing` | 步骤无法解析出 provider | 运行期（已交付） |
| `sub_template_snapshot_missing` | sub_template 步骤缺少内嵌模板副本（快照损坏的运行期防御） | 运行期 |
| `sub_template_input_missing` | configured sub-template call entered its child flow without the saved assembled user input | 运行期 |
| `template_ref_missing` | 接受任务时名称引用无法解析（被引用模板已删除） | 任务发布（api.md §4.1 / §4.2） |
| `no_transition` | 步骤完成后路由规则全部未命中且无默认规则 | 运行期（v3） |
| `join_deadlock` | 分流分支互相等待成环、无法推进（错误信息列出等待中的步骤及其阻塞来源） | 运行期（T2 分流交付） |
| `step_failed` / `step_error` / `step_cancelled` | 步骤 job 机制失败（v3 三情形 1/2，不路由；有自身错误码时以 job 的错误码为准） | 运行期（v3） |
| `turn_timeout` | 编排 turn 超过模板总时长上限 | 运行期（已交付） |
| `engine_error` | 引擎内部异常的统一收尾 | 运行期（已交付） |
