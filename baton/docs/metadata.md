# metadata 协议（能力探测）

> baton metadata 命令的对外契约与实现规则。`--json` 输出是 **server / 程序
> 消费的稳定契约**——开发阶段字段直接增删、不做逐次版本化，`baton_version`
> 随正式发版统一调整（当前 1.0.0）。
> 设计来源：《baton metadata 能力探测设计》v1.6（仓库外计划文档）。

## 1. 命令形态

```bash
baton metadata                                  # 全量形态：遍历全部 catalog 条目，退出码恒 0
baton metadata opencode                         # 单 provider 形态：退出码 0 / 2 / 4
baton metadata opencode --workdir /path/to/x    # 项目视角（叠加该目录的项目级配置）
baton metadata opencode --json                  # JSON 信封（默认人类可读）
```

## 2. JSON 契约（`--json`）

顶层信封：

```json
{
  "baton_version": "1.0.0",
  "generated_at": "2026-10-16T16:02:14+08:00",
  "providers": [ /* 每个 provider 一条，见下 */ ]
}
```

成功条目（键序即契约顺序）：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `provider` | string | catalog 条目名 |
| `ok` | bool | 采集是否成功 |
| `config_layout` | object \| null | 同步布局的静态声明（扩展配置统一管理，见 docs/provisioning.md §布局表）：agents_md / mcp / skills 三个维度，值为 `{path, write_mode}`（mcp 另有 `format` / `key_path`），不支持的维度为 null；**成功与失败条目都携带**（纯静态产出，与采集是否成功无关）；路径保留 `~` 原样，由消费方展开 |
| `agent` | `{name, version}` | initialize 提炼的 agentInfo（可能为 null） |
| `scope` | `{mode, workdir}` | 采集视角：`global`（中立目录，workdir=null）或 `project`（workdir=绝对路径） |
| `duration_ms` | int \| null | 采集全程耗时 |
| `models` | ModelEntry[] | 可用模型 |
| `agents` | AgentEntry[] | 主 agent + 子代理 |
| `skills` | SkillEntry[] | 技能清单 |
| `commands` | CommandEntry[] | 斜杠命令 |
| `thought_levels` | ThoughtLevelEntry[] | 推理力度档位（采集时缺省模型的档位选择器；换模型后的档位差异看 `models[].variants`） |
| `warnings` | string[] | 降级与异常提示（如补充通道不可用） |

失败条目（与成功条目同构地放进 `providers` 数组；同样携带 `config_layout`）：

```json
{ "provider": "x", "ok": false,
  "config_layout": { "agents_md": { "path": "…", "write_mode": "whole-file" }, "…": "…" },
  "error": { "code": "agent_start_failed", "message": "…" },
  "warnings": [] }
```

```json
{ "provider": "x", "ok": false,
  "error": { "code": "agent_start_failed", "message": "…" },
  "warnings": [] }
```

五类条目字段（**裁剪原则：只服务「能力发现」，不含大对象**）：

| 条目 | 字段 | 裁剪掉的内容 |
| --- | --- | --- |
| ModelEntry | `id`（= `provider_id/model_id`）、`provider_id`、`model_id`、`name`、`default`、`variants`、`source` | cost / limit 等内部细节 |
| AgentEntry | `id`、`name`、`kind`（primary / subagent）、`description`、`source`；`default` 仅 primary 且有默认标记时出现，子代理省略该键 | permissions / request 权限矩阵 |
| SkillEntry | `id`、`name`、`description`、`source` | content 正文、path 内部路径 |
| CommandEntry | `name`、`description`、`source` | —— |
| ThoughtLevelEntry | `value`、`name`、`source`；`default` 仅默认档出现（其余档位省略该键） | settings 等内部细节 |

**排序约定（契约的一部分）**：五类条目统一按标识符字典序——models / agents /
skills 按 `id`、commands 按 `name`、thought_levels 按 `value`。两次采集的输出
可直接 diff，测试可精确断言。

`source` 字段标注每条数据的来历（= 产出它的通道名，见 §4），消费方可追溯。

## 3. 人类可读格式（默认输出）

分节布局：标题行 + 五节 + warning 行，例如（实测样例摘录）：

```
== provider: opencode（OpenCode 2.0.18）视角: project（workdir: /Users/x/conductor）用时 2.2s ==

[models] 20 个（默认 kimi-code-plan-cn/kimi-for-coding）
  kimi-code-plan-cn/k3                         kimi-code-plan-cn/Kimi K3
  opencode/big-pickle                          Big Pickle  [opencode-server]

[agents] 13 个（主 agent 4 / 子代理 9）
  build    主      Build：The default agent. …
  archer   子代理  archer：软件架构师，负责编写设计和规划文档  [opencode-server]

[skills] 8 个
  glab-cli  Gitlab 使用手册，…  [opencode-server]

[commands] 2 个
  init  guided AGENTS.md setup

[thought_levels] 4 个（默认 default）
  default  default
  high     high
  low      low
  max      max

[config] 同步布局（静态声明，路径保留 ~）
  AGENTS.md  ~/.config/opencode/AGENTS.md  整文件重写
  MCP        ~/.config/opencode/opencode.jsonc  键级合并  format=opencode-jsonc  key=mcp
  skills     ~/.agents/skills  目录对齐

(warning) 补充通道不可用时的降级提示行
```

规则（与实现一致）：

- **排序例外**：人类可读仅 agents 一节按「主 agent → 子代理」分组、组内字典序；
  其余四类与 JSON 同序（都是标识符字典序，thought_levels 按 `value`）。
- **[thought_levels] 节**：位于 commands 节之后；默认档标在节头
  （`（默认 <value>）`），行 = `value` + `name`。语义 = 采集会话缺省模型的
  档位选择器；换模型后的档位差异看 `models[].variants`。
- **[config] 节**：位于 thought_levels 节之后（成功条目才有五节，本节随后；
  失败条目只有错误文本与 warning 行）。每维度一行：标签 + 路径 + 写入方式
  （整文件重写 / 键级合并 / 目录对齐），MCP 维度追加 format 与 key；不支持
  的维度显示「不支持」。内容来自布局表静态声明（§7），与采集无关。
- **来源标注**：凡来源通道不是主通道（acp）的条目，行尾标注通道实名
  （如 `[opencode-server]`）；主通道条目不标注。
- **文本归一与截断**：所有展示文本字段（含 command 的 name）采集时换行与
  连续空白折叠为单个空格（归一层，JSON 与人类可读同源）；人类可读侧再按
  每字段 160 字符显示截断、超长以 `…` 结尾（截断层，**JSON 侧不截断**，
  server 拿完整值）。
- **结尾换行**：两种格式统一由 app 层驱动，输出恒恰好一个换行（管道重定向
  与终端行为一致）。

## 4. 双通道采集与合成规则

catalog 条目按 `metadata_collectors` 声明采集通道（有序，首个是**主通道**，
成败决定退出码；其余是**补充通道**，失败降级为 warning）：

```python
# catalog.py
"opencode": ProviderEntry(..., metadata_collectors=("acp", "opencode-server"))
```

| 类别 | 主通道（acp） | 补充通道（opencode-server） | 合成规则 |
| --- | --- | --- | --- |
| models | `configOptions[category=model]` 选项 + currentValue（默认） | `/api/model` 全量（轮询至非空；variants 解析对象数组取 `id`，字符串数组兼容） | ACP 为基线，补充通道按 id 并集补齐；重复项以 ACP 为准（含 default 标记）；**例外**：主通道条目 variants 为空时用补充通道同 id 条目字段级补齐（主通道有值不覆盖；多个补充通道同 id 且均有 variants 时，取通道列表顺序的最后一个） |
| agents | `configOptions[category=mode]` → primary（含默认标记） | `/api/agent` 过滤 hidden → primary + subagent | primary 并集补齐；subagent 只来自补充通道；隐藏 agent 不输出 |
| skills | ——（ACP 无此概念） | `/api/skill` 全量 | 只采信补充通道；主通道独立运行时为空列表 |
| commands | `available_commands_update` 通知 | `/api/command` | ACP 为基线按 name 并集补齐（该通知是可选行为，缺失时不视为权威结论） |
| thought_levels | `configOptions[category=thought_level]` 选项（currentValue 标默认档） | ——（无此来源） | 只采信主通道（ACP 是唯一来源，镜像 skills 的规则）；按 value 字典序 |

补充通道的实现：每次采集启动**临时** opencode server（`serve --stdio
--port 0`，随机密码经 `OPENCODE_PASSWORD` 环境变量注入，不复用常驻实例、
不触碰 auth.json），HTTP Basic auth（用户名 `opencode`）拉四个 HTTP 端点；收尾
关 stdin + SIGTERM + 3s 兜底 kill，子进程注册 PDEATHSIG 不留孤儿。

opencode v2.0.18 实测注记：端点返回信封形态 `{"location": {...}, "data":
[...]}`，采集层统一解包取 `data`（裸 list 形态保留兼容）；`/api/model` 冷
启动可能先返回空，轮询至非空。

zcode 双通道注记（Issue #38）：模型清单以主通道（账号快照推送后的
`settings.model.available`）为唯一权威；zcode-fs 只补 skills / commands 与
个人自配第三方 provider 模型，内置静态套餐目录（builtinProviderModelRules）
是所有可能套餐的超集，不代表用户可用，不进清单。

kimi 双通道注记（Issue #64）：skills 无 ACP 来源（主通道结构性恒空），
补充通道 kimi-fs 负责产出 skills——扫描 kimi 专属目录
（`$KIMI_CODE_HOME/skills/`，缺省 `~/.kimi-code/skills/`）与跨工具共享目录
`~/.agents/skills/`（目录与扁平两种形态），并解析启用插件的技能（id 带
`<插件id>:` 前缀，对齐 kimi 会话内的限定名）；主通道 acp 照常产 models /
agents / commands / thought_levels。

traex 双通道注记（0.216.0）：主通道 `traex-acp` 复用 ACP
initialize / session/new，但 TraeX 把已加载 skills 与内置命令一起放在
`available_commands_update`；采集器按 input hint
`Optional skill instructions` 分类，故该主通道可以同时产出 skills 与
commands。补充通道 `traex-models` 执行只读的 `traex debug models`，
用 `config_name` 对齐 ACP model id，并补齐每个模型的 reasoning variants。

## 5. scope 语义（全局 / 项目）

- **不传 `--workdir`**：两个通道都以**中立目录**为 location——
  `$BATON_HOME/baton/metadata-sandbox/`（自动创建并保持为空；「中立」=
  不属于任何项目的空目录，agent 只加载全局配置）。输出
  `scope.mode = "global"`、`scope.workdir = null`。
- **传 `--workdir`**：**先 `Path.resolve()` 为绝对路径**再进采集（相对 cwd
  会导致子进程目录切换后参数解析歧义），输出 `scope.mode = "project"`、
  `scope.workdir = 绝对路径`。
- **spawn cwd 与协议 location 一致**：ACP 通道 spawn 的 cwd = `session/new`
  的 `cwd` 参数；补充通道 spawn serve 的 cwd 即 location——两者恒等于采集
  视角目录。
- 假设前提：opencode 的项目级配置发现从 cwd 向上找 `.opencode` 至项目根；
  中立目录不在任何项目内。实测确认：项目级 `.opencode/agent|skill` 叠加
  生效（+1 agent / +1 skill 实验见 providers.md §实测）。

## 6. 退出码矩阵

| 场景 | 单 provider 形态 | 全量形态 |
| --- | --- | --- |
| 采集完成（含补充通道降级为 warning） | 0 | 0 |
| provider 未收录 / 未安装 / 未声明采集 / 未知通道名 | 2 | 条目 `ok=false` 标注，遍历不中断，恒 0 |
| 主通道失败（spawn 失败 / 超时 / 应答错误 / 总截止到期） | 4 | 同上 |

全量形态是能力盘点，盘点本身不因个别条目缺失而失败；失败条目带
`ok=false` + `error{code, message}`。退出码 2 配 `--json` 时同样输出完整
信封（单个 ok=false 条目，与全量形态同构）；不带 `--json` 时仅输出人类
可读错误文本。

error.code 映射（两条路径分工，容易混淆，特此点明）：

| code | 触发点 | 场景 |
| --- | --- | --- |
| `metadata_not_supported` | app 层前置检查 | 条目的 `metadata_collectors` 为空（未声明采集） |
| `startup_check_failed` | `build_metadata_collectors` 抛 StartupCheckError 的兜底 | 实际只会在「未知通道名」时触发（开发阶段写错声明）；另有 catalog 未命中 / 未安装（app 层 `prepare_entry`） |
| `agent_start_failed` | 采集器抛 MetadataCollectError | spawn 失败 / initialize、session/new 超时 / 错误应答 / HTTP 401 等 |
| `deadline_exceeded` | `_collect_provider` 总截止 | 主通道在总截止内未完成 |

## 7. 通道名与 catalog 声明对照

| 通道名 | 实现模块 | 角色 | 声明值 |
| --- | --- | --- | --- |
| `acp` | `metadata/acp_collector.py` | 主通道 | `"acp"`（条目声明 auth_method 时建会话前先 authenticate；cursor 另需 metadata_acp_args 声明采集 argv） |
| `opencode-server` | `metadata/opencode_server.py` | 补充通道 | `"opencode-server"` |
| `zcode-rpc` | `metadata/zcode_rpc.py` | 主通道 | `"zcode-rpc"`（create 前推账号快照） |
| `zcode-fs` | `metadata/zcode_fs.py` | 补充通道 | `"zcode-fs"`（skills/commands + 用户自配第三方 provider 模型） |
| `kimi-fs` | `metadata/kimi_fs.py` | 补充通道 | `"kimi-fs"`（skills：用户级双目录 + 启用插件，磁盘发现） |
| `cursor-fs` | `metadata/cursor_fs.py` | 补充通道 | `"cursor-fs"`（skills：CLI 内置技能目录 `~/.cursor/skills-cursor/`，磁盘发现；共享目录 `~/.agents/skills/` 不被 cursor 识别，不扫） |
| `codex-rpc` | `metadata/codex_rpc.py` | 主通道 | `"codex-rpc"`（model/list + skills/list） |
| `traex-acp` | `metadata/traex_acp.py` | 主通道 | `"traex-acp"`（ACP 设置 + commands / loaded skills 分类） |
| `traex-models` | `metadata/traex_models.py` | 补充通道 | `"traex-models"`（debug models 补逐模型 variants） |

未知 / 未实现的通道名在 `build_metadata_collectors` 报 StartupCheckError
（退出码 2）。

注意：`config_layout` 字段不来自任何通道——它是布局表（`provision.py` 的
CONFIG_LAYOUTS）的静态产出，在 app 层统一附加到每个条目上（含 ok=false 条目），
与上表的采集通道无关。

## 8. 超时参数表

| 环节 | 默认值 | 超时语义 |
| --- | --- | --- |
| ACP initialize | 10s | 超时 = 主通道失败（`agent_start_failed`） |
| ACP session/new | 10s | 同上 |
| TraeX debug models | 15s | 补充通道失败 → 降级 warning |
| serve 首行 url 就绪 | 10s | 超时 = 补充通道失败 → 降级 warning |
| `/api/model` 轮询 | 间隔 0.5s、总上限 5s | **非空即就绪**；到上限仍空 → **接受空列表**并降级 warning（「/api/model 轮询 Ns 仍为空，模型清单可能不完整」），不报错 |
| 单次 HTTP 请求 | 10s | 超时 = 补充通道失败 → 降级 warning |
| **每 provider 总截止** | **20s**（wall clock，覆盖全部通道） | 主通道未完成 → `deadline_exceeded`（单 provider 退出码 4）；补充通道未完成 → 降级 warning；在途采集被取消、子进程立即回收。总截止值可注入（测试用小值） |

各环节超时只是总截止前的内部裁剪手段，不构成总时长保证。

## 9. 第二阶段规划

接入其他 ACP agent：catalog 条目声明 `("acp",)` 即可获得 models /
primary agents / commands 的采集能力（skills 恒空，如实输出）——这正是
「统一入口 + 分流」预留的扩展点。kimi 已随 kimi-fs 补充通道具备 skills
采集（Issue #64）；后续 ACP agent 的 skills 采集按该 agent 专属的磁盘布局
另配补充通道。
