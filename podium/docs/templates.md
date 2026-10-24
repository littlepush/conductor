# 编排模板规范（templates.md）

| 项目 | 内容 |
| --- | --- |
| 状态 | C5 交付（模板 DSL、静态校验、编排运行期与 human 步骤的权威来源；编排切换桥接见 §7.4，C6 交付）；agent 人工请求的收尾与异常收尾后的接续见 §8；汇聚（join 声明与多来源渲染结构）见 §2.2 / §3 / §9，编排汇聚 T1 交付 |
| 关联 | 设计文档《Conductor 编排能力设计》§4 / §8；API 端点见 api.md §11 |
| 日期 | 2026-10-17（T1 汇聚增量更新：2026-10-25） |

模板是编排工作流的声明式定义：步骤 + 转移规则 + 产物声明。一次用户输入
（一个 turn）按模板依次调度多个 provider/agent，上下文由 podium 统一拼接。
模板存于 podium 数据库（唯一权威来源），经 `/api/templates` 管理（api.md §11），
每次覆盖更新版本自增；发布编排 turn 时对模板做完整快照保存到 turn 行（可复现、可排障，已交付）。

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
      "artifact": {"name": "out"}
    }
  },
  "transitions": [{"from": "a", "when": {"status": "completed"}, "to": null}]
}
```

含义：turn 进入步骤 a；a 完成后命中 `to: null` 规则，turn 成功收尾，回复取
a 的输出（未配置 final_response 的缺省行为，见 §5）。

## 2. 字段全表

### 2.1 模板级字段

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `name` | 字符串 | 是 | 模板名；**不得以 `__` 开头**（双下划线前缀保留给系统隐式模板命名空间） |
| `entry` | 字符串 | 是 | 入口步骤 id，必须是 `steps` 中已声明的步骤 |
| `steps` | 对象 | 是 | 步骤定义表，1–16 个 |
| `transitions` | 列表 | 否 | 转移规则列表，至多 64 条（缺省为空列表） |
| `deliverables` | 字符串列表 | 否 | 交付物清单（key 列表）；每个 key 必须存在写入声明 |
| `final_response` | 对象 | 否 | turn 最终回复取值，只允许 `{"artifact": "<key>"}` 形态（§5） |
| `timeout_seconds` | 正数 / null | 否 | 整个 turn 的总时长上限；超时取消当前 job 后 turn 失败（error_code=turn_timeout；已交付） |
| `on_abnormal_exit` | 字符串 | 否 | turn 异常收尾后用户再输入时的处理方式：`restart`（缺省，新 turn 从入口步骤从头跑）/ `resume`（新 turn 从断开步骤接着跑，产物与循环预算在接续链上继承，§8.5） |
| `max_resume_depth` | 整数 | 否 | 接续链长度上限（链上的 turn 个数，含新 turn），1–10，缺省 3；超出后按 restart 处理（§8.5） |
| `formatter` | 对象 | 否 | 声明了 format 的步骤共用的格式化执行者：只允许 `provider`（非空字符串，必填）与 `agent`（可空）两个键；缺省使用步骤自身的 provider 与默认 agent（§6.3） |

### 2.2 步骤字段

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | 字符串 | 否 | `agent`（缺省，现有全部步骤）或 `human`（人工确认节点；静态约束见 §7；等待 / 提交协议属 C5 交付（已交付，见 §7）） |
| `provider` | 字符串 | agent 步骤必填 | agent 后端（human 步骤不得声明） |
| `agent` | 字符串 / null | 否 | 目标主 agent id；缺省用 provider 默认 agent |
| `workdir` | 字符串 / null | 否 | 步骤工作目录；缺省回退 turn 的 workdir |
| `thought_level` | 字符串 / null | 否 | 语义与发布参数一致（human 步骤不得声明） |
| `timeout_seconds` | 正数 / null | 否 | 步骤级超时；缺省不限时；到点终止进程，job 收口为 cancelled，转移条件可按 status=cancelled 路由（已交付） |
| `config` | 字符串 | 是 | **步骤指令**——模板作者编写的唯一提示词内容，必填且非空（纯空白视为空）；不支持任何变量引用（§3） |
| `extra_inputs` | 字符串列表 | 否 | 额外输入声明：读取哪些 key，按声明顺序注入拼接的「额外补充的信息」段（§3） |
| `output` | 对象 | 否 | 输出契约：`{"type": "marker", "name": …, "pattern": …}` 或 `{"type": "json", "name": …, "fields": […]}`（§6.1） |
| `artifact` | 对象 | 否 | 产物写入声明：`name`（key，模板内唯一）、`update_mode`（`overwrite` 覆盖更新=缺省 / `append` 增量叠加）、`format`（可选，§6.2） |
| `format_retries` | 整数 | 否 | 格式修复重试次数，0–2，缺省 1；同 job 重跑不新增行（已交付，见 §6.1 修复机制） |
| `on_human_request` | 字符串 | 否 | agent 步骤运行中收到 agent 发起的人工请求时的处理方式：`terminate`（缺省，问题直接作为回复交付给用户，不等待应答）/ `pause`（挂起等待人工应答，同一 turn 从等待处继续，§8.3）。human 步骤不得声明（见 §8） |
| `max_human_requests` | 整数 | 否 | 同一步骤内允许的人工请求次数，1–10，缺省 3；超出后 podium 不再等待，直接下发终止决定（§8.3）。human 步骤不得声明 |
| `join` | 字符串 | 否 | 汇聚声明：`all`（缺省，等全部到达才进入，无需显式写）/ `any`（任一到达即进入——保留取值，属第三层"并行"能力，尚未交付，静态校验拒绝）。声明约束：`entry` 步骤不允许声明；可能来源步骤数（只计 entry 可达的 from）少于 2 的步骤声明没有意义，校验拒绝（§9） |

## 3. 四段式提示词拼接（固定格式，作者只写第四段）

每个步骤执行时，podium 把发给 agent 的完整 prompt 按固定格式拼接。模板作者
只编写步骤指令 `config` 与「读写哪些 key」的声明，不编写、也无法引用任何
运行时数据的内容：

```
# 用户输入
{本次 turn 的用户输入全量，每个步骤恒定携带}

# 上一步骤输出
{触发本次转移的来源 job 的最终消息全文}

# 额外补充的信息
## <key1>
{key1 的 artifacts 当前值全文}

## <key2>
{key2 的 artifacts 当前值全文}

# 你要做的事情
{config 原文}
```

省略规则：

- **入口步骤**（turn 内第一个 job）没有来源 job → 「上一步骤输出」**整段省略**（不留空标题）；
- **多来源**（步骤声明 join 的汇聚形态，一次进入有多个到达来源，大于 1 时）：
  第二段标题改为「上游步骤输出」，按到达顺序每个来源一个 `## <步骤名>` 小节、
  渲染该来源输出全文（排版方式与「额外补充的信息」段的多 key 一致）；
  来源等于 1 时保持上面的现状格式（单来源，无小节）。现行串行引擎每次进入
  只有一个来源，多来源格式为汇聚能力（join）预留的结构；
- 本步骤没有 `extra_inputs` 声明 → 「额外补充的信息」**整段省略**；多个 key 按
  `extra_inputs` 声明顺序排列，每个 key 一个 `## <key>` 子标题，渲染 content 全文；
- 拼接结果超过 **1 MiB** → turn 终态失败（`prompt_assembly_error`），不做截断。
  大内容应在 config 中要求步骤写磁盘、response 只留路径与总结。

接续场景（§8.5）的补充：新 turn 从断开步骤起跑时，「用户输入」是本次新输入，
「上一步骤输出」是进入断开步骤那条规则的来源 job 输出（断开步骤恰是入口步骤
时没有来源，该段按上面的入口省略规则整段省略），「额外补充的信息」按断开步骤
自身 `extra_inputs` 声明逐个取接续链上的继承值。

返工不需要专门的返工提示词：审查步骤判「需修改」转回上游时，上游收到的
「上一步骤输出」段就是审查意见全文。需要区分首次与重入行为时，在 config 里
写给 agent 看的自然语言条件（例如「若上一步骤输出是审查意见，请按意见修订方案」）。

## 4. 转移规则与终态

### 4.1 规则字段

```json
{"from": "clara_review", "when": {"output.verdict": "需修改"}, "to": "archer", "max_loops": 2}
```

| 字段 | 说明 |
| --- | --- |
| `from` | 必填，必须是已声明步骤 id |
| `when` | `"otherwise"` 或对象；对象的键只允许 `status`（值 ∈ completed/failed/error/cancelled）与 `output.<名>`（名与值必须匹配 from 步骤自身声明的输出契约）。多键为 AND。本期条件语义仅等值比较 |
| `to` | 三类取值：已声明步骤 id（进入该步骤）/ `null`（成功收尾，turn completed）/ `"failed"`（失败终止，turn 直接 failed，可选 `message` 字符串写入错误信息） |
| `max_loops` | 可选，1–10，缺省 3。循环预算按规则计数；预算耗尽的规则直接视为不命中（不报错），继续评估后续规则 |

评估规则：job 到终态后，取该步骤声明的转移规则**按声明顺序**逐条评估，首条
命中即生效。**`otherwise` 每步骤至多一条，且必须位列该步骤转移规则的最后一
条**（校验强制）。全部不命中（无 `otherwise`）→ 运行期 turn 失败
（`no_transition`）——静态校验只保证结构合法与「entry 可达某个终态路径」，
不保证运行期所有路径都有命中规则；需要全路径处理时为步骤补 `otherwise`。

终态步骤 = 没有转移规则的步骤：其 job 完成即 turn 成功收尾。

`"failed"` 是步骤命名的保留字（防与失败终止取值混淆）；`main` / `_main` 是
对话槽位保留名；步骤名以 `__formatter` 结尾被拒（该后缀保留给格式化执行的
槽位命名）。

### 4.2 两种失败处理写法（勿混淆）

```json
{"from": "verify", "when": "otherwise", "to": "manual_review"}
```
转移去失败处理步骤——turn 继续走人工汇报流程，回复不为空。

```json
{"from": "verify", "when": "otherwise", "to": "failed", "message": "最终校验未通过"}
```
直接失败终止——turn 立即失败（`error_code=terminated`），回复为空，用户从
job 历史与错误信息定位问题。

## 5. turn 的最终回复（final_response）

- **缺省**（不配置）：turn 的回复 = 最后执行的 step 输出（格式化执行不算）；
- **`{"artifact": "<key>"}`**：回复取该 key 的 content。典型场景：流程最后一步
  是校验类步骤（其输出对用户无价值），把前面的关键产出存入 key 并引用；
- 一切失败 / 取消 / 中断终态，回复恒为空——失败场景用户需要的是错误码与 job
  历史，不虚构回复；
- **静态保证**：引用的 key 必须存在写入声明，且删除该 key 的全部写入步骤后，
  entry 不可达任何成功类终态路径（`to: null` 规则的来源步骤、无转移规则的
  终态步骤；`to: "failed"` 终态路径不计入——失败终止的回复本就为空）。

## 6. 产物（artifact）、输出契约与格式化

### 6.1 输出契约（output）

| 类型 | 声明 | 机器可读约定 |
| --- | --- | --- |
| `marker` | `{"type":"marker","name":"verdict","pattern":"通过|需修改|需人工确认"}` | 回复末尾追加单独一行 `VERDICT: <值>`，值取自 pattern 枚举 |
| `json` | `{"type":"json","name":"result","fields":["approved","issues[]"]}` | 回复末尾追加一个 ```json 围栏块，块内为恰好含声明字段的对象 |

**marker 枚举必须使用目标 agent 的原生结论用词**（例如 clara 的原生用词是
「通过 / 需修改 / 需人工确认」，不要发明英文代号），让 agent 最容易遵照执行。
对系统规范明确禁止任何附加输出的 agent，不应声明输出契约——改用 `status`
条件等无契约手段路由。转移条件引用写法：`{"output.verdict": "通过"}`。

**podium 自动追加的格式要求**：在四段拼接结果末尾追加以下权威原文（追加不改写）——

```
---（编排系统附加，不改变你的任何输出规范）---
请在完成你的全部正常输出之后，于回复最末尾追加单独一行，格式为「VERDICT: 结论」。
结论只能从以下取值中选择：<枚举以「 / 」分隔>。此行仅供流程调度使用。
```

json 契约同款结构（末尾追加 ```json 围栏块 + 字段清单 + 「此块仅供流程调度使用」）。

**格式修复重跑（已交付）**：解析失败 → 同 job 重跑（不新增 job 行，
format_retry_count 递增，纠正提示以增量消息经同一对话槽位续接下发：
「你上一次回复的结尾缺少流程调度所需的标记，不改变你已输出的内容，请重新给出
完整回复，并按系统附加要求在结尾追加标记。」）；预算耗尽 → job
failed(output_format_error)，可被 status 条件或 otherwise 路由。prompt 全文与
每次纠正提示记录在 job 的 prompt_history_json（复现与审计）。

### 6.2 产物写入声明（artifact）

- `name` 即 key，模板内唯一；
- `update_mode`：`overwrite` 覆盖更新（缺省，读取者拿到最新一次）或 `append`
  增量叠加（累积范围是本 turn 内；拼接分隔符权威原文：`\n\n---\n\n`）；
- `format`：可选的格式化声明。不声明 → response 原样存入；声明 → 由 formatter
  把 response 格式化后存入（JSON 文本形态）。

### 6.3 format 的类型系统（配置 schema）

| 类型 | 声明字段 | 可选约束 |
| --- | --- | --- |
| `number` | `{"type":"number"}` | `min` / `max`（含边界值；min ≤ max） |
| `boolean` | `{"type":"boolean"}` | 无 |
| `enum` | `{"type":"enum","values":[…]}` | `values` 必填、非空、不重复 |
| `string` | `{"type":"string"}` | `max_length`（1–65536） |
| `list` | `{"type":"list","items":{…}}` | `min_items` / `max_items`；`items` 必填，元素只允许 number / boolean / enum / string 四种标量（不允许嵌套 list） |

`format.instruction`（可选字符串）：模板作者写给 formatter 的补充指令——需要
调用 API/工具取证的格式化在这里说明。

### 6.4 formatter 提示词（权威原文）

声明了 format 的步骤，其 job 完成后由引擎追加一个格式化执行（独立 job，槽位
`<step_id>__formatter`，执行者见模板级 `formatter` 配置）。提示词由 podium 按
声明生成：

```
# 待格式化的原始内容
{该次 step 执行的 response 全文}

# 格式化要求
{由 format 声明生成的结构说明，见下方生成规则}

# 你要做的事情
请把「待格式化的原始内容」整理为「格式化要求」所描述的结果。
{format.instruction——可选的补充指令，声明为空时此行整行省略}
你的输出必须且只能以一个 ```json 围栏代码块结尾，块内为符合要求的结果本身（不包裹解释文字、不使用变量名）。
```

结构说明的生成规则（schema → 文本，逐类型）：

| 类型 | 生成文本 |
| --- | --- |
| `number` | `一个数字`；声明边界时为 `一个数字（≥ min / ≤ max）`（按声明取舍） |
| `boolean` | `一个布尔值：true 或 false` |
| `enum` | `以下枚举值之一：v1、v2、…`（逐个列出全部值） |
| `string` | `一个字符串`；声明 `max_length` 时为 `一个字符串（最长 N 个字符）` |
| `list` | `一个 JSON 数组，元素为 <items 的类型说明按上述规则展开>`；声明项数边界时追加 `（≥ n 项 / ≤ m 项）`（按声明取舍） |

formatter 提示词与四段拼接一样受 1 MiB 上限约束：超过即失败
（`prompt_assembly_error`），不做截断。待格式化的 response 本就写入 artifact
的有体积上限管理（2 MiB），正常不会触及该限制。

**formatter 的解析、修复重跑与失败行为（已交付）**：formatter 输出取最后一个
```json 围栏块 → 解析 → 对照 format schema 逐项校验；失败 → 同 formatter job
重跑（纠正提示含具体校验错误）；耗尽或 formatter 执行失败 → turn
failed(format_failed)，**不走转移规则**（产物数据契约已破坏，不把不可信结果
继续传递）；成功 → 格式化结果以 JSON 文本写入产物（formatted=1，format 声明
快照随行保存）。

### 6.5 artifact 与磁盘文件的边界

artifact 只承载 response（原文或格式化结果），**与文件系统无关**（不读取、不
引用磁盘文件）。需要产出大体积内容的步骤，应在 config 中要求「把完整内容写
入磁盘文件，response 里只写路径与简短总结」——下游经「额外补充的信息」段拿到
路径与总结后自行读取文件。**只有声明为 artifact 的中间结果才能被非相邻步骤读
取**；只留在消息文本里的内容只有相邻的下一步骤能看到。

## 7. human 步骤（人工确认节点，已交付）

`type: human` 声明人工确认节点：不声明 provider / agent / thought_level，不
spawn 进程——引擎执行到该步骤时 job 进入 `waiting_human` 等待状态，等待人工
经 API 提交输入后继续推进（§4.10）。静态校验约束：

- 只允许声明 marker 输出契约（json 契约对人工提交无意义）；
- 转移条件 `output.verdict` 的值直接取自人工提交的结论选项；
- 其余规则（转移引用、循环预算、key 路径必经、final_response 图校验）对 human
  步骤一视同仁。

### 7.1 运行期行为（已交付）

- **状态机**：`pending → waiting_human → completed`，不经过 running；turn 保持
  `running`、会话保持占用（D13：等待期间该会话无法发起新 turn——已知限制，
  应为 human 步骤配置 `timeout_seconds` 或改用 turn 边界模式）；
- **提交协议**：`POST /api/sessions/{sid}/turns/{tid}/human-input`，body
  `{"text": "<意见全文>", "verdict": "<结论>"}`。`text` 必填非空；声明了
  marker 契约的步骤 `verdict` 必填且必须 ∈ 枚举（否则 400）；未声明契约的
  步骤不允许提交 verdict；无等待中的人工确认（重复 / 迟到提交）→ 409；
- **契约值直接取自 verdict**：无文本提取、无格式修复重跑（§4.3 human 例外）；
  自由文本意见需语义路由时，组合「判断步骤」承载（human 无契约输出 → 判断
  步骤的 marker 契约 → 分支）；
- **人工输入物化**：提交成功时 text 全文写入归因于该 human job 的消息
  （role=user、origin=human）——下游「上一步骤输出」、artifact、
  final_response 统一从该记录取值；
- **超时与取消**：步骤级 `timeout_seconds` 到点无人提交 → job cancelled，
  转移条件按 `status=cancelled` 路由（如自动终止或转降级分支）；turn 级
  `timeout_seconds` 对等待状态照常生效（模板总时长需覆盖预期的人工等待
  时长）；取消 API → 当前 job 与 turn 均 cancelled；
- **启动恢复例外**：waiting_human 的 job 重启后保持等待（不置 incomplete），
  含该 job 的 turn 保持 running、会话不进入 409；人工提交后引擎从该 job
  接续推进（转移评估起，不重放已执行步骤）。

### 7.2 与 manual_review（turn 边界模式）的选型

- **human 步骤**：流程在同一 turn 内停下等人工，提交后原流程继续——适合
  确认结果是流程分支条件的场景；代价是等待期间会话被占用（D13）；
- **manual_review 终态步骤**：流程正常走完，人工在会话内追加新 turn 继续
  ——适合确认事项复杂、耗时不定的场景；会话立即可用。

### 7.3 组合写法示例（自由文本 → 判断步骤）

```json
{"name": "free-judge", "entry": "note",
 "steps": {
   "note": {"type": "human", "config": "请写明诉求"},
   "judge": {"provider": "opencode", "config": "请判断诉求能否自动处理",
             "output": {"type": "marker", "name": "verdict", "pattern": "通过|需修改"}},
   "fix": {"provider": "opencode", "config": "请修复"}},
 "transitions": [
   {"from": "note", "when": {"status": "completed"}, "to": "judge"},
   {"from": "judge", "when": {"output.verdict": "需修改"}, "to": "fix"},
   {"from": "judge", "when": {"output.verdict": "通过"}, "to": null},
   {"from": "fix", "when": {"status": "completed"}, "to": null}]}
```

人工只写自由意见（无 verdict）→ 判断步骤的「上一步骤输出」即人工意见全文，
其 marker 契约驱动分支。


### 7.4 编排切换桥接（C6 已交付）

**编排标识** = 模板名 + 版本 + 本 turn 解析出的 entry 步骤 provider。糖化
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
的结果 + 背景说明）。桥接段受 1 MiB 拼接上限约束。

**历史消息记录口径**：桥接 turn 落库的 user 消息记录**用户原始输入**；
`prompt_json` 与实际下发的 prompt 为桥接全文——历史 API（GET /messages）
呈现用户原话，agent 收到桥接 prompt，二者解耦。

**槽位与等价性**：糖化 single 不桥接时 prompt 与既有 single 对话**逐字等
价**（块原样下发）；槽位恒为 main（无 `--conversation`），跨 turn 续接与
现状一致。

## 8. agent 发起的人工请求与异常收尾后的接续（已交付）

agent 运行中可能自己发起需要人应答的请求（授权或提问）。baton 收到后一律挂起
（不应答 agent）并上报 `human_request` 事件，podium 按**步骤属性**
`on_human_request` 下发决定——决策点集中在 podium，baton 不感知模板属性。

### 8.1 步骤属性

| 取值 | 含义 |
| --- | --- |
| `terminate`（缺省） | turn 进入终态，问题作为回复交付给用户，不等待应答 |
| `pause` | job 挂起等待人工应答；应答后同一 turn 从等待处继续执行（§8.3） |

- 只能声明在 agent 步骤上；human 步骤不得声明（§7 的人工确认节点本来就等人，
  没有这层选择）；
- 模板不声明该属性时行为与现状完全一致（回归保证）；
- 简单 turn（无模板）没有这层选择，缺省就是 `terminate`；
- 提问次数上限用 `max_human_requests` 配（步骤级，1–10，缺省 3），只在
  `pause` 下有意义——见 §8.3。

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

**提问次数上限**：由 podium 计数（每次收到 `human_request` 事件计一次），
步骤级用 `max_human_requests` 配（1–10，缺省 3）。同一 turn 内同一步骤的多次
提问共用一个额度，不同步骤各自计数；断线重连时 baton 重发的同一条请求不重复
计数。超过上限后 podium 直接下发 `action=terminate`（不再等待），实际走
terminate 的收尾路径。

**断线重连**：baton 与 podium 的 WS 断开不影响 agent 端的挂起（不同通道）。
`human_request` 事件在 baton 的暂存缓冲内，重连后整体重发，podium 按
`event_id` 去重——等待状态不因 WS 抖动丢失；断开期间提交的回答在 baton 重连后
补发。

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
| `failed`（`error_code` 不是 `terminated`） | 步骤失败 | 流程走不下去 |
| `incomplete` | 未完成 | 进程重启导致 |
| `completed` + `stop_reason=human_request` | 人工请求收尾 | §8.2 |

`to:"failed"` 规则的显式失败终止（`error_code=terminated`）**不算**异常收尾
——那是模板作者显式声明的「此路不通」。

### 8.5 异常收尾后的接续（resume）

turn 异常收尾（§8.4）之后，用户在同一个会话里再输入一次，模板用
`on_abnormal_exit` 声明这次输入怎么处理：

| 取值 | 含义 |
| --- | --- |
| `restart`（缺省） | 新 turn 从入口步骤从头跑（现状行为；不声明该属性的模板行为完全不变） |
| `resume` | 新 turn 从断开步骤接着跑，产物与循环预算在接续链上继承 |

#### 8.5.1 触发条件

以下条件全部满足才接续，任一不满足即按 restart 处理（用户新输入照常从入口
步骤从头跑）：

1. 模板声明 `on_abnormal_exit: "resume"`；
2. 会话内**最近一个** turn 是异常收尾（§8.4 的四种）；
3. 存在**断开步骤**；
4. **模板快照一致**：新输入解析出的模板与上一环 turn 存的模板快照完全一致
   （模板被修订过就不接续——旧流程不接续，避免快照可复现性被破坏）；
5. 接续链长度未超上限（`max_resume_depth`，缺省 3）；
6. 断开步骤声明的产物 key 在接续链上都有值。

#### 8.5.2 断开步骤

断开步骤 = 异常收尾时**目标未达成**、且尚有后续路径（至少一条声明的出向
转移）的步骤。目标未达成有四种情形：job 失败 / job 取消 / job 未完成 /
job 完成但因人工请求终止（产出只是问题原文，步骤的业务目标没达成）。

**job 是否 completed 不是判据，目标是否达成为判据**。因此：

- 停在终态步骤（没有出向转移）的 turn 不可接续；
- job 正常完成、只是没有命中任何转移规则（`no_transition`）而失败的 turn，
  目标已达成，同样不可接续。

#### 8.5.3 接续怎么跑

- 用户新输入产生**新 turn 对象**，turn 行记 `resumed_from = <上一环 turn id>`，
  形成一条显式的接续链（两条 turn 记录都在，关联可查）；
- 引擎**不从入口步骤开始，从断开步骤起**：
  - 断开步骤的 job **重跑**（它上一次没达成目标，重跑是接续的语义要求）；
  - 四段拼接：「用户输入」= 本次新输入（通常含人工答案）；「上一步骤输出」=
    上一环 turn 转移审计里进入断开步骤那条规则的来源 job 输出（断开步骤恰是
    入口步骤时没有来源，该段整段省略，与 §3 一致）；「额外补充的信息」= 按断开
    步骤自身 `extra_inputs` 声明逐个取接续链上最近一次写入的值（不是全量注入）；
  - terminate 场景下提问步骤自己的输出（问题原文）不进入重跑拼接——provider
    相同时由对话槽位续接承载（agent 记得自己问过什么），provider 不同时不带入；
  - 断开步骤之后的路径照常按转移规则推进。

#### 8.5.4 产物与循环预算的继承

- **产物跨 turn 继承**（仅限接续链内）：断开步骤声明的 key 取接续链上最近一次
  写入的值；某个声明的 key 在链上确实没有值时，接续条件不满足，按 restart
  处理（防御性检查，正常不会发生）。
- **append 的累积范围是「本接续链内」**（原先是「本 turn 内」）：接续链是同一
  逻辑流程的分段执行，append 产物在链上连续累积。
- **循环预算跨接续连续消耗**：预算按接续链上**全部环节**的转移审计累计重建
  （与既有恢复路径同一机制：按 `step_id + matched` 重建计数）。逐环只取最近
  一环会丢掉更早环节的计数，因此必须累计。
- **「路径必经」的静态保证在接续场景下依然成立**：模板结构未变，写入者仍在
  本模板内，只是实际执行发生在链上的前一个 turn；运行期由「声明的 key 在链
  上没有值 → 按 restart 处理」这条防御检查补上。

#### 8.5.5 接续链长度上限

`max_resume_depth` 是模板级配置，缺省 3。接续链长度 = 链上的 turn 个数
（含新 turn）：链上已有 1 个 turn 时接上第 2 个，接上第 3 个；再往后超出上限，
按 restart 处理。防的是「失败 → 接续 → 再失败 → 再接续」无限循环。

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
| 结构 | `entry` 必须是已声明步骤；`from` 必须是已声明步骤；`to` 只允许已声明步骤 id / `null` / `"failed"`；从 entry 可达至少一个终态路径（终态步骤、`to:null` 规则或 `to:"failed"` 规则）；步骤数 ≤ 16、转移数 ≤ 64 |
| 命名 | 步骤名匹配 `^[a-z][a-z0-9_]{0,31}$`，不得为保留字 `main` / `_main` / `failed`，不得以 `__formatter` 结尾；模板名不得以 `__` 开头 |
| otherwise | 每步骤至多一条，且必须位列该步骤转移规则的最后一条 |
| 指令 | `config` 必填且非空（纯空白视为空） |
| 条件 | `when` 键只允许 `status` / `output.<名>` / `"otherwise"`；`output.*` 必须匹配 from 步骤自身声明的契约（名与值） |
| 读写 | `extra_inputs` 的每个 key 必须存在写入声明，且删除该 key 的全部写入步骤后 entry 不可达读取步骤（路径必经）；artifact key 模板内唯一；`update_mode` 只允许 `overwrite` / `append` |
| final_response | 只允许 `{"artifact": key}`；key 必须有写入声明；删除写入步骤后 entry 不可达成功类终态路径 |
| 契约 | marker 的 pattern 为 `|` 分隔的非空枚举；json 的 fields 非空 |
| format | `type` 五种；enum 值非空不重复；number `min ≤ max`；string `max_length` ∈ [1, 65536]；list `items` 必填且元素类型只允许四种标量；`min_items ≤ max_items` |
| 执行者 | `formatter` 只允许 `provider`（非空字符串）与 `agent`（可空）两个键 |
| human | 不得声明 provider / agent / thought_level；只允许 marker 契约 |
| 人工请求 | `on_human_request` 只允许 `terminate` / `pause`；human 步骤不得声明；`max_human_requests` 必须是 1–10 的整数（human 步骤不得声明） |
| 接续 | `on_abnormal_exit` 只允许 `restart` / `resume`；`max_resume_depth` 必须是 1–10 的整数 |
| 汇聚 | `join` 取值只允许 `all` / `any`；`any` 是保留取值（属第三层能力，尚未交付），静态校验拒绝；`entry` 步骤不允许声明 `join`；可能来源步骤数（只计 entry 可达的 from）少于 2 的步骤声明 `join` 拒绝（不可达步骤的规则不计入来源数） |
| 其他 | `deliverables` 的 key 必须有写入声明；`timeout_seconds` / `max_loops` / `format_retries` 取值范围见表 |

## 10. 完整示例（dev-pipeline，对应用户真实场景）

```json
{
  "name": "dev-pipeline",
  "entry": "archer",
  "deliverables": ["plan", "delivery_report"],
  "final_response": {"artifact": "delivery_report"},
  "formatter": {"provider": "opencode"},
  "steps": {
    "archer": {
      "provider": "opencode", "agent": "archer",
      "config": "请完成方案设计：完整方案写入 .opencode/plans/ 目录，回复中给出方案摘要与文档路径。若上一步骤输出是审查意见，请按意见修订方案。",
      "artifact": {"name": "plan", "update_mode": "overwrite"}
    },
    "clara_review": {
      "provider": "opencode", "agent": "clara",
      "extra_inputs": ["plan"],
      "config": "上一步骤输出是一份设计方案（「额外补充的信息」段给出了方案摘要与文档路径，需要全文时自行读取文档）。请审阅该方案，给出结论与修改意见。",
      "output": {"type": "marker", "name": "verdict", "pattern": "通过|需修改|需人工确认"},
      "artifact": {"name": "review_verdict", "format": {"type": "enum", "values": ["通过", "需修改", "需人工确认"]}}
    },
    "cody": {
      "provider": "opencode", "agent": "cody",
      "extra_inputs": ["plan"],
      "config": "「额外补充的信息」段给出了最新方案的摘要与文档路径，请读取文档后按方案实施开发与自测。若上一步骤输出是代码审查意见，请按意见修改代码。"
    },
    "clara_code_review": {
      "provider": "opencode", "agent": "clara",
      "config": "请 review 当前分支相对 main 的全部代码改动，给出结论与修改意见。",
      "output": {"type": "marker", "name": "verdict", "pattern": "通过|需修改|需人工确认"}
    },
    "saber": {
      "provider": "opencode", "agent": "saber",
      "config": "开发已完成并通过代码审查。请完成分支提交与 MR 流程，并输出交付说明。",
      "artifact": {"name": "delivery_report"}
    },
    "verify": {
      "provider": "opencode", "agent": "saber",
      "config": "请执行最终验证：运行构建与全部测试，确认交付可用。",
      "output": {"type": "marker", "name": "verdict", "pattern": "通过|不通过"}
    },
    "manual_review": {
      "provider": "opencode", "agent": "saber",
      "extra_inputs": ["plan"],
      "config": "本次工作流已停止自动推进，进入人工确认环节。请汇总当前各步骤进展、已有方案与需人工确认的事项，输出情况说明。"
    }
  },
  "transitions": [
    {"from": "archer", "when": {"status": "completed"}, "to": "clara_review"},
    {"from": "clara_review", "when": {"output.verdict": "需修改"}, "to": "archer", "max_loops": 2},
    {"from": "clara_review", "when": {"output.verdict": "通过"}, "to": "cody"},
    {"from": "clara_review", "when": {"output.verdict": "需人工确认"}, "to": "manual_review"},
    {"from": "clara_review", "when": "otherwise", "to": "manual_review"},
    {"from": "cody", "when": {"status": "completed"}, "to": "clara_code_review"},
    {"from": "clara_code_review", "when": {"output.verdict": "需修改"}, "to": "cody", "max_loops": 2},
    {"from": "clara_code_review", "when": {"output.verdict": "通过"}, "to": "saber"},
    {"from": "clara_code_review", "when": {"output.verdict": "需人工确认"}, "to": "manual_review"},
    {"from": "clara_code_review", "when": "otherwise", "to": "manual_review"},
    {"from": "saber", "when": {"status": "failed"}, "to": "manual_review"},
    {"from": "saber", "when": {"status": "completed"}, "to": "verify"},
    {"from": "verify", "when": {"output.verdict": "通过"}, "to": null},
    {"from": "verify", "when": "otherwise", "to": "failed", "message": "最终校验未通过"},
    {"from": "manual_review", "when": {"status": "completed"}, "to": "failed", "message": "自动推进已停止，已由人工汇报步骤汇总进展，转入人工处理"}
  ]
}
```

要点：

- 返工循环：clara 判「需修改」回 archer，预算 2 次；预算耗尽后该规则不再命中，
  由 `otherwise` 默认规则转人工汇报步骤；
- 人工汇报步骤只汇报、不写产物：`delivery_report` 已由 saber 写入，产物 key 在
  模板内必须唯一（§9），所以 manual_review 不再写它。它只读 `plan`
  （`extra_inputs`）来汇总进展——人工介入时 saber 可能还没跑，`delivery_report`
  未必有值。完成后走 `to: "failed"` 失败终止（§4.2 的第二种写法）：turn 失败、
  回复为空，汇总内容在 job 记录与消息历史里查；
- 非相邻依赖：即使流程走了两轮返工，cody 经 `extra_inputs: ["plan"]` 读到的
  也是 archer 最新一次的方案（overwrite 模式）；
- final_response：流程最后一步是校验类步骤 verify，有价值的回复是 saber 的
  交付报告——turn 回复取 `delivery_report`；verify 不通过走 `to: "failed"`
  失败终止，回复为空、错误信息为「最终校验未通过」；
- otherwise 规则必须位列每步骤规则的最后一条（示例即按此写法）。

## 11. 错误码

| code | 含义 | 来源 |
| --- | --- | --- |
| `template_invalid` | 模板静态校验失败（message 为全部违例说明） | 模板创建 / 更新 |
| `prompt_assembly_error` | 四段拼接结果（含契约追加文本）超过 1 MiB | 运行期（已交付） |
| `output_format_error` | 输出契约解析失败且格式修复重试预算耗尽 | 运行期（已交付） |
| `format_failed` | formatter 解析 / 校验耗尽或 formatter 执行失败 | 运行期（已交付） |
| `artifact_overflow` | 产物内容（含 append 累计）超过 2 MiB | 运行期（已交付） |
| `artifact_missing` | 读取未写入的产物 key（静态校验的运行期防御） | 运行期（已交付） |
| `artifact_not_found` | 声明了产物但 job 无 assistant 消息可写入 | 运行期（已交付） |
| `provider_missing` | 步骤无法解析出 provider | 运行期（已交付） |
| `no_transition` | 步骤终态后无任何命中规则且无 otherwise | 运行期（已交付） |
| `terminated` | `to: "failed"` 失败终止规则命中 | 运行期（已交付） |
| `turn_timeout` | 编排 turn 超过模板总时长上限 | 运行期（已交付） |
| `engine_error` | 引擎内部异常兜底 | 运行期（已交付） |
