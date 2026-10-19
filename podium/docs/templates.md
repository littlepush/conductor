# 编排模板规范（templates.md）

| 项目 | 内容 |
| --- | --- |
| 状态 | C0 交付（模板 DSL 与静态校验的权威来源；运行期行为标注待后续阶段） |
| 关联 | 设计文档《Conductor 编排能力设计》§4 / §8；API 端点见 api.md §11 |
| 日期 | 2026-10-17 |

模板是编排工作流的声明式定义：步骤 + 转移规则 + 产物声明。一次用户输入
（一个 turn）按模板依次调度多个 provider/agent，上下文由 podium 统一拼接。
模板存于 podium 数据库（唯一权威来源），经 `/api/templates` 管理（api.md §11），
每次覆盖更新版本自增；发布 turn 时对模板做完整快照保存到 turn 行（快照机制
随编排发布交付，属后续阶段）。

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
| `timeout_seconds` | 正数 / null | 否 | 整个 turn 的总时长上限；超时取消当前 job 后 turn 失败（运行期行为待后续阶段） |
| `formatter` | 对象 | 否 | 声明了 format 的步骤共用的格式化执行者：只允许 `provider`（非空字符串，必填）与 `agent`（可空）两个键；缺省使用步骤自身的 provider 与默认 agent（§6.3） |

### 2.2 步骤字段

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | 字符串 | 否 | `agent`（缺省，现有全部步骤）或 `human`（人工确认节点；执行机制与提交协议属后续阶段交付，静态约束见 §7） |
| `provider` | 字符串 | agent 步骤必填 | agent 后端（human 步骤不得声明） |
| `agent` | 字符串 / null | 否 | 目标主 agent id；缺省用 provider 默认 agent |
| `workdir` | 字符串 / null | 否 | 步骤工作目录；缺省回退 turn 的 workdir |
| `thought_level` | 字符串 / null | 否 | 语义与发布参数一致（human 步骤不得声明） |
| `timeout_seconds` | 正数 / null | 否 | 步骤级超时；缺省不限时（运行期行为待后续阶段） |
| `config` | 字符串 | 是 | **步骤指令**——模板作者编写的唯一提示词内容，必填且非空（纯空白视为空）；不支持任何变量引用（§3） |
| `extra_inputs` | 字符串列表 | 否 | 额外输入声明：读取哪些 key，按声明顺序注入拼接的「额外补充的信息」段（§4.2） |
| `output` | 对象 | 否 | 输出契约：`{"type": "marker", "name": …, "pattern": …}` 或 `{"type": "json", "name": …, "fields": […]}`（§6.1） |
| `artifact` | 对象 | 否 | 产物写入声明：`name`（key，模板内唯一）、`update_mode`（`overwrite` 覆盖更新=缺省 / `append` 增量叠加）、`format`（可选，§6.2） |
| `format_retries` | 整数 | 否 | 格式修复重试次数，0–2，缺省 1（运行期行为待后续阶段） |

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
- 本步骤没有 `extra_inputs` 声明 → 「额外补充的信息」**整段省略**；多个 key 按
  `extra_inputs` 声明顺序排列，每个 key 一个 `## <key>` 子标题，渲染 content 全文；
- 拼接结果超过 **1 MiB** → turn 终态失败（`prompt_assembly_error`），不做截断。
  大内容应在 config 中要求步骤写磁盘、response 只留路径与总结。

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

（podium 自动追加的格式要求原文与格式修复重跑机制属运行期行为，随引擎阶段
交付本节补全。）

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

（格式化的解析、修复重跑与失败行为属运行期，随引擎阶段交付本节补全。）

### 6.5 artifact 与磁盘文件的边界

artifact 只承载 response（原文或格式化结果），**与文件系统无关**（不读取、不
引用磁盘文件）。需要产出大体积内容的步骤，应在 config 中要求「把完整内容写
入磁盘文件，response 里只写路径与简短总结」——下游经「额外补充的信息」段拿到
路径与总结后自行读取文件。**只有声明为 artifact 的中间结果才能被非相邻步骤读
取**；只留在消息文本里的内容只有相邻的下一步骤能看到。

## 7. human 步骤（静态约束）

`type: human` 声明人工确认节点：不声明 provider / agent / thought_level，不
spawn 进程，等待人工经 API 提交输入（等待状态、提交协议与运行期行为属后续
阶段交付）。静态校验约束：

- 只允许声明 marker 输出契约（json 契约对人工提交无意义）；
- 转移条件 `output.verdict` 的值直接取自人工提交的结论选项；
- 其余规则（转移引用、循环预算、key 路径必经、final_response 图校验）对 human
  步骤一视同仁。

## 8. 校验规则速查（违例 400 template_invalid）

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
| 其他 | `deliverables` 的 key 必须有写入声明；`timeout_seconds` / `max_loops` / `format_retries` 取值范围见表 |

## 9. 完整示例（dev-pipeline，对应用户真实场景）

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
      "config": "本次工作流已停止自动推进，进入人工确认环节。请汇总当前各步骤进展、已有产物与需人工确认的事项，输出情况说明。",
      "artifact": {"name": "delivery_report"}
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
    {"from": "verify", "when": "otherwise", "to": "failed", "message": "最终校验未通过"}
  ]
}
```

要点：

- 返工循环：clara 判「需修改」回 archer，预算 2 次；预算耗尽后该规则不再命中，
  由 `otherwise` 默认规则转人工汇报（turn 不直接失败）；
- 非相邻依赖：即使流程走了两轮返工，cody 经 `extra_inputs: ["plan"]` 读到的
  也是 archer 最新一次的方案（overwrite 模式）；
- final_response：流程最后一步是校验类步骤 verify，有价值的回复是 saber 的
  交付报告——turn 回复取 `delivery_report`；verify 不通过走 `to: "failed"`
  失败终止，回复为空、错误信息为「最终校验未通过」；
- otherwise 规则必须位列每步骤规则的最后一条（示例即按此写法）。

## 10. 错误码

| code | 含义 | 来源 |
| --- | --- | --- |
| `template_invalid` | 模板静态校验失败（message 为全部违例说明） | 模板创建 / 更新 |
| `prompt_assembly_error` | 四段拼接结果超过 1 MiB | 运行期（待后续阶段） |
| `no_transition` | 步骤终态后无任何命中规则且无 otherwise | 运行期（待后续阶段） |
| `terminated` | `to: "failed"` 失败终止规则命中 | 运行期（待后续阶段） |
