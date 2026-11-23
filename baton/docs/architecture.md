# baton 架构（已定稿）

> 状态：**P6 定稿 + metadata 扩展（M1–M5 已落地）**。本文是《baton 框架设计》
> v4.5 第 2～4 章的落地版；实施偏差已在 §5 逐条回写。协议细节见
> [report-protocol-v1.md](report-protocol-v1.md)（唯一权威规范，已冻结）；
> metadata 能力探测契约见 [metadata.md](metadata.md)。

## 1. 定位与核心模型

baton 是 conductor 的 **agent wrapper**：对接各种 agent（每个 agent 即一种
provider，优先走 ACP 协议），把有差异的输入输出**归一化**成统一事件流后上报给
本地 server。

- 用户只接触 server / web ui / 移动端，永远不直接使用 baton（无界面、一切从简）；
- **所有 provider 的对外行为必须一致**：相同业务含义的输入必须得到相同结构的事件、
  命令与处理结果。问题报告里举出的 provider 只是发现问题的例子；修复和测试必须检查
  所有具有相同能力、共用这段处理的 provider，不能只修举例的一个。provider 原生协议
  确有差异时，差异只留在接入代码里，并在协议文档写清转换规则；
- **turn 是服务端对象**：一次 prompt 输入到 agent 最终返回；turn id 不下发 baton
  （turn = baton 进程 = WS 连接）；
- **每 turn 一个独立 baton 进程**，进程完成该 turn 后退出，无常驻进程；
- **baton 零存储**：正式模式不落任何本地状态（日志与 debug 缓存是明确例外，
  归 `~/.conductor/baton/`）；跨 turn 上下文靠 server 侧 binding +
  agent 自身会话持久化维持；
- 换 provider = 换 binding 键 = 天然 miss → 新会话；切回旧 provider → 旧 binding
  命中 → 接续其上下文。binding 键自 C2 起为 `(chat_session_id, provider,
  conversation)` 三元组（对话槽位，`--conversation` 可选参数；缺省 main 走既有
  冻结路径，行为不变）——同 provider 的不同槽位各自独立续接（编排场景每步骤
  一个槽位，见协议 v1 §4）。

编排模板的 agent 步骤默认仍用步骤 id 作对话槽位。设置 `conversation_scope: item` 时，Podium 将原始 turn、步骤 id、`for_each` 步骤 id 和当前下标组合后生成符合 32 字符限制的槽位名，并经现有 `--conversation` 参数传给 baton。同一项内返工使用同一槽位；下一项使用新槽位。baton 的 binding 键和存储结构不变。

**子模板调用与历史选择（2026-11-17）**：内部步骤的执行记录和产物仍使用命名空间步骤 id，例如 `work#1#coding`。Podium 单独保存 transition 的 `conversation: new/reuse` 选择：默认复用该调用位置内部各步骤最近的历史，New 才新建一组历史。内部 transition 也能单独重建某个步骤的历史。异常接续恢复已保存的选择，不再次重建。Podium 生成符合 32 字符限制的槽位名，通过现有 `--conversation` 参数传给 baton；baton 的 binding 键和存储结构不变。

**多 provider 候选（2026-11-14）**：编排模板的 agent 步骤可声明 `providers` 候选列表，Podium 在第一家失败后按序改用下一家重新 spawn。对各 provider 的 binding 互相独立这一点不变——换候选 provider 就是换 binding 键，新 provider 开新会话；两家的原生会话标识互不导入。任务接续由 Podium 完成：接手尝试的提示词附一段英文接续说明（前任 provider / job id / 失败原因与当前 session / turn / step），指引用它通过 Podium 的只读查询接口（turn 详情、job 详情、消息、工具快照、事件顺序）和工作目录核对现状后继续原目标。baton 对该说明纯透传，报告协议不新增命令，退出码对账矩阵不变（切不切换由 server 依据本节语义判定，baton 无感知）。

## 2. 模块划分（实际代码树）

```
baton/src/baton/
├── __main__.py            # PyInstaller 打包入口
├── cli.py                 # run / probe / providers / doctor / metadata / sync 六命令
├── app.py                 # 启动序列编排（run / probe / doctor / providers / metadata / sync）
├── provision.py           # 扩展配置同步：布局表（三家 × 四维度）+ MCP 格式翻译器 + 写入引擎（docs/provisioning.md）
├── catalog.py             # 准入闸门：内置 catalog + 安装校验 + 本地覆盖 + metadata_collectors 声明 + default_mode / auth_probe / auth_method / metadata_acp_args 机制字段
├── config.py              # 参数 > 环境变量（BATON_SERVER_URL）> 本地覆盖（~/.config/baton/baton.toml）
├── debugcache.py          # probe 的本地 binding 缓存（~/.conductor/baton/debug/）
├── events.py              # 事件模型唯一权威定义（envelope + ULID + 枚举）
├── logging_setup.py       # 轮转日志（5MiB × 3，~/.conductor/baton/logs/）
├── output_mode.py         # message 模式聚合（§2.8 同源规范）
├── turn.py                # 单 turn 状态机 + 父进程死亡检测 + SIGTERM 入口
├── protocol/              # Shared data rules; no provider initialization
│   └── prompt.py          # Prompt write validation and text rendering
├── metadata/              # 能力探测（baton metadata，只读、零存储；契约见 docs/metadata.md）
│   ├── model.py           # 数据模型与 JSON 序列化唯一权威定义 + 归一 / 截断公共实现
│   ├── collector.py       # MetadataCollector 协议 + 按声明路由（六通道）+ 通道错误类型
│   ├── acp_collector.py   # ACP 主通道（复用协议层三件套，不走 Provider/Session；声明式 authenticate 注入）
│   ├── opencode_server.py # opencode 补充通道（临时 serve 实例 + HTTP API）
│   ├── zcode_rpc.py       # zcode 主通道（spawn app-server，create 应答 settings 快照）
│   ├── zcode_fs.py        # zcode 补充通道（skills/commands 磁盘发现，models 走共享层；frontmatter 解析走公共层）
│   ├── kimi_fs.py         # kimi 补充通道（skills 磁盘发现：用户级双目录 + 启用插件）
│   ├── cursor_fs.py       # cursor 补充通道（skills 磁盘发现：CLI 内置技能目录）
│   ├── skill_md.py        # SKILL.md frontmatter 解析（含块标量）与技能目录扫描的公共实现（kimi-fs / zcode-fs / cursor-fs 共用）
│   ├── merge.py           # 多通道合成规则纯函数（类别权威 + 并集补齐 + 来源标注）
│   └── render.py          # 人类可读 / JSON 双格式渲染
├── upstream/
│   ├── ws.py              # WS 通道：attach / 命令分发 / 断线重连（按确认位置最小重叠补发）
│   ├── http.py            # binding 查询 / 写回（短退避重试）
│   └── buffer.py          # 未确认事件暂存（写确认即释放；上限 10000，超限放弃）
└── providers/
    ├── base.py            # Provider / AgentSession 协议 + kill_child_sync + build_turn_usage
    ├── registry.py        # mode → Provider 路由（acp | exec | zcode | cursor）+ mode 感知安装探测
    ├── kimi_login.py      # kimi 登录态离线探测（auth_probe 分派实现）
    ├── cursor_login.py    # cursor 登录态离线探测（macOS Keychain 条目存在性，不读凭据）
    ├── kimi_telemetry.py  # kimi 本地遥测补充：wire.jsonl 偏移快照与 usage.record 增量累加（providers.md「本地遥测补充」）
    ├── process_io.py      # Shared stderr line consumption for cursor and exec
    ├── human_request.py   # 人工请求：归一形态 / 决定处理 / 应答翻译（协议 §7.1）
    ├── acp/
    │   ├── transport.py   # 子进程 + stdio 行帧（PDEATHSIG 注册、坏行不炸、可选 env 注入）
    │   ├── rpc.py         # JSON-RPC Future 关联 / 反向请求应答（人工请求挂起等决定命令）
    │   ├── handshake.py   # initialize 能力探测 / 恢复策略按优先级选择
    │   ├── session.py     # resume / load（吞 replay）/ new / prompt / cancel + 人工请求上报
    │   ├── normalizer.py  # 归一化核心（messageId / block_index / tool 生命周期）
    │   ├── toolmap.py     # 通用映射表 + shell 命令语义分析（action / targets）
    │   └── patches/       # 兼容补丁（opencode / kimi）+ 注册表
    ├── zcode/             # zcode app-server 私有方言（无 ACP 支持；详见 providers.md）
    │   ├── resolve.py     # 启动链路解析（入口 / node 候选 / provider 表环境变量）
    │   ├── account.py     # 账号快照 push + 运行时凭据应答 + 加密凭据库读取
    │   ├── disk_models.py # 磁盘模型清单与档位词表（用户自配第三方 provider 两层；session 与 metadata 共享来源）
    │   ├── modes.py       # 执行模式词表（plan/build/edit/guarded/yolo）
    │   ├── project_token.py # OAuth 登录态换取项目令牌（urllib 同步；进程内缓存）
    │   ├── events.py      # zcode session/event → ACP 形态 update 翻译层 + 后台任务卡
    │   └── session.py     # create / resume / subscribe / setModel 档位梯子 / send + 人工请求上报
    ├── cursor/            # cursor print stream-json 私有方言（详见 providers.md「cursor provider」）
    │   ├── events.py      # stream-json 事件 → ACP 形态 update 翻译层（含 usage 五分类）
    │   └── session.py     # print 进程托管（stdin prompt / --resume / 取消杀进程）
    └── exec_mode/
        ├── runner.py      # 无状态异常保护（子进程 + 超时 + 退出码映射）
        └── parsers.py     # plain / jsonl
```

职责边界：`catalog` 准入；`app` 编排；`upstream/*` 只管与 server 通信；
`acp/transport + rpc` 纯协议层；`normalizer + patches` 归一化层；`events` 模型
唯一定义；`turn.py` 状态机与进程存活。

### 2.1 共用逻辑与 provider 边界

`protocol.prompt` 只依赖标准 Python 类型。Podium 和 probe 的写入入口调用其中
的 prompt 校验；run 只检查命令身份、状态和必要字段，不重复块类型规则。
Cursor 与 exec 的纯文本输入使用其中的 prompt_text，保留文本原文及资源 URI。

`metadata.model.parse_named_commands` 处理 opencode HTTP commands 和 zcode
slashCommands 共用的 name/description 形态；不同采集协议的请求与其他字段解析
仍留在各自采集器。`providers.process_io.drain_stderr_lines` 共用 stderr 读取、
解码与取消行为，各调用处仍决定错误报告截取哪些行。

Codex 和 zcode 调用 `HumanRequestGate.await_decision` 处理登记、等待、清理以及
answer/decline/terminate/closed 的分流；实际应答格式由各 provider 的 translator
决定。ACP 有独立的应答与接续流程，继续保留。provider 的构造、start 和 close
是各自的生命周期接口，短小的初始化、二进制解析调用和 RPC 关闭操作保留，
避免引入只服务于相同语句的继承结构。

## 3. 核心流程（已实现）

### 3.1 run 全生命周期（主链路）

```
spawn（server 按 turn）→ 自检（2）→ WS attach（被拒 3）→ binding GET
→ [命中] resume / load（吞 replay）  [miss] new + PUT 写回
→ session_started 上行 → server 下发 prompt 命令 → turn_started
→ chunk / tool_call / plan …（流式，单出口顺序）
→ turn_finished → 优雅关闭 WS → 退出（0 / 4）
```

### 3.1b 人工请求往返（agent 反向发起需要人应答的请求）

```
agent 反向请求（session/request_permission / interaction/requestUserInput /
interaction/requestPermission）
→ baton 挂起（不应答 agent）+ 上行 human_request 事件
→ server 下发 human_request_resolve 命令
→ action=answer：把选项与补充说明翻译成该 provider 的应答格式，agent 继续执行
→ action=terminate：以专用错误码 -32001 应答，agent 收尾
```

provider 声明之外的方法一律回「方法不存在」（-32601），行为与实现前一致。
细节见协议文档 `report-protocol-v1.md` §7.1。

### 3.2 写确认与断线重连

事件先入暂存（只保留未确认帧）→ server 每持久化一批事件后下发 `ack` 命令
（携带已持久化的最大 `event_id`；批次内出现消息闭合边界立即确认，长时间无
闭合边界按最小间隔 1s 节流）→ baton 收到即释放对应暂存帧，连接健康时暂存量
始终很小，长 turn 不会触顶。发送失败触发重连（指数退避 1s/倍增/60s 上限/抖动）
→ 重连成功重新 attach（同一 `baton_instance`）→ 按 attach_ack 的 `last_event_id`
先释放已确认帧，**只补发缺口（先于新事件）**→ server 按 `event_id` 去重。
旧 server 不带确认位置时退回整体重发。暂存超上限（server 长时间未确认的真
异常）→ 尽力上报 `buffer_overflow` + 合成收尾 → 退出码 4。

连接断了就主动重连，不等下一次发送——挂起中的人工请求场景必需：agent 在等
答复，baton 这时没有新事件可发。

### 3.3 取消 / 崩溃 / 恢复

- **取消**（cancel_turn 命令或 SIGTERM）→ `session/cancel` →
  `turn_finished(cancelled)` → 优雅关闭 → 退出码 0；
- **agent 崩溃** → error + 合成 `turn_finished(error)` → 退出码 4；binding 保留；
- **baton 被杀** → server 按退出码对账标记 turn 不完整 → 重派新 turn
  （binding 命中自动接续）；
- **server 死亡** → 父进程死亡检测（prctl 尽力 + 轮询 getppid）→ 同步终止 agent
  → baton 退出码 4，无孤儿（PDEATHSIG 内核兜底）。

### 3.4 metadata 采集（能力探测，只读零存储）

按 catalog 条目的 `metadata_collectors` 声明分流到采集通道（首个是主通道），
合成按「类别权威 + 并集补齐 + 来源标注」。两类接入：

- **opencode 双通道**：ACP 主通道 spawn `opencode acp` → initialize（agentInfo）
  → session/new（`available_commands_update` 通知先于应答到达，独立收集；
  configOptions → models / primary agents / thought_levels，currentValue 标默认
  档）；补充通道 spawn 临时 `opencode serve --stdio --port 0`（随机密码经环境
  变量注入）。kimi 的命令通知晚于 session/new 应答到达，主通道带 1.5 秒等待
  窗口（详见 providers.md 实测记录）；→ 首行 url → Basic auth 拉四端点（models 轮询至非空；agents /
  skills / commands）。models / commands 以 ACP 为基线，subagent 与 skills 只
  来自补充通道，thought_levels 主通道非空时只采信主通道，隐藏 agent 剔除；
  主通道模型条目 variants 为空时由补充通道同 id 条目字段级补齐。
- **zcode 双通道**：主通道 zcode-rpc spawn app-server → 推账号快照
  （provider/updateAccountConfig，与 run 链路共用 account 模块的推送助手）→
  session/create，解析 settings（models / 档位 / mode 词表 / slashCommands）；
  模型清单以主通道为唯一权威，推送未生效时为空并如实警告。补充通道 zcode-fs
  纯磁盘发现：skills 四层扫描（用户级 / 共享 agents 目录 / 启用插件最新版本 /
  项目级），commands 为 skills 的 `$` 前缀投影，models 两层磁盘并集
  （config.json / provider_config.json，均为用户自配第三方 provider）；
  内置静态套餐目录不进清单（Issue #38）。

scope 两视角：缺省用
中立目录（只加载全局配置），`--workdir` 项目叠加；spawn cwd 与协议 location
恒一致。退出码：单 provider 0/2/4、全量恒 0。契约与超时参数详见
[metadata.md](metadata.md)。

## 4. 配置与部署形态

- 启动参数只传 id 类短字段（`--provider` / `--session` / `--workdir` /
  `--server-url` / `--agent`（可选，mode 型条目 id，省略 = provider 默认）/
  `--thought-level`（可选，取值 = metadata `thought_levels` 值域；省略 = 不调整；
  无法生效时降级上报 error 事件，不阻断 turn）/
  `--model`（可选，Issue #21，取值 = metadata `models` 条目 id
  `provider_id/model_id` 形态；省略 = provider 自身缺省行为；ACP 通道经
  configOptions category=model 的 set_config_option 下发，zcode 通道经
  session/setModel 降级梯子注入，codex 通道下发前还原成原生裸名（只认裸名，
  Issue #179），exec 模式恒降级留痕；无法生效时降级上报
  model_apply_failed error 事件，不阻断 turn）/
  `--conversation`（可选，C2 增补：对话槽位，binding 读写按槽位寻址——main 走
  既有冻结路径，其余槽位走带槽位形态；缺省不传 = 主槽 main，行为与旧版逐字一致；
  重复传值 / 取值不合法在参数解析阶段拒绝）/
  `--first-token-timeout`（可选，Issue #278，正的秒数：下发提示词后这么多秒
  内没有任何 provider 活动就按 agent_no_response 错误收尾；缺省不传 = 不启用）/
  `--event-gap-timeout`（可选，Issue #278，正的秒数：第一个活动之后相邻活动
  的最大间隔，超过按 agent_no_response 错误收尾；缺省不传 = 不启用；两个计时
  都由 server（podium）按步骤的 provider 候选情况算值下发，baton 只执行；
  人工请求挂起期间计时暂停，决定送达即恢复）/
  `--new-session`（可选，Issue #289，true/false 形态：跳过 binding 查询、恒按
  miss 打开会话——provider 走各自的新建路径（codex 即 thread/start），新
  native 会话 id 经 resumed=="new" 的既有路径写回并覆盖旧值。供 podium 在
  启动失败（任务从未执行）后的一次备用尝试使用；缺省 false，普通运行仍恢复
  已存会话）），prompt 内容经 WS 命令下发；
- sync 命令参数（扩展配置同步，docs/provisioning.md §3）：`--manifest`（必传，
  podium 生成的同步材料）+ `--provider`（可多次，限定范围）+ `--dry-run`（算
  动作不写盘）+ `--json`（机器可读结果）+ `--home`（`~` 展开基准，测试与隔离
  用）。定位说明：**不连 server、不 spawn 任何 agent**，纯本地文件操作；退出码
  0 全部成功 / 2 manifest 不存在或非法 / 4 有目标写入失败；
- probe 命令参数与 run 对齐（`--agent` 属补缺：当初评审决策 11 只给 run 实现，
  probe 遗漏；`--thought-level` / `--model` 同步支持，错误语义与 run 完全一致）；
- 本地覆盖（`~/.config/baton/baton.toml`）：仅允许覆盖 command / 追加
  extra_args / 设置 output_mode，不能新增 catalog 外 provider；
- 交付形态：PyInstaller onedir 应用目录（`dist/baton/`，可执行文件 `dist/baton/baton`），由 server 按 turn spawn；
- 日志：`~/.conductor/baton/logs/baton.log`（5MiB × 3 轮转）；
- 环境变量：`BATON_SERVER_URL`（server 地址）、`BATON_AUTH_TOKEN`（可选，
  spawn 注入的 turn 级传输层鉴权令牌，协议 v1「传输层鉴权」节）、`BATON_HOME`（本地数据根，
  默认 `~/.conductor`，测试与多环境隔离用；metadata 的中立探测目录
  `baton/metadata-sandbox/` 也归此根，见 §3.4）。

## 5. 实施偏差回写（与设计文档的差异，均已确认接受）

| # | 偏差 | 说明 |
| --- | --- | --- |
| 1 | WS 端点路径 `/ws/baton` | 设计未定路径命名；P6 冻结为正式契约（协议 §1） |
| 2 | binding PUT 线形态 | body `{"agent_session_id": …}`，按 §2.3 契约实现 |
| 3 | 补丁第 1 层接线时点 | P1 审阅修复（dc30d27）完成 normalizer 接线，P2 补 catalog compat_patch 三态匹配（设计原计划 P3），含测试 |
| 4 | targets 生命周期细化 | 随新的完整 rawInput 快照重算（绝不回退）——opencode 流式 rawInput 实测驱动，v4.5 已回写设计 |
| 5 | `session_started` 由 app 产出 | 设计归启动序列，实现与设计一致；probe 不产该事件（打印等价信息） |
| 6 | `mock server` 为 aiohttp 单端口 | 测试基建，实现 server 侧三前提 + 对账建模 |
| 7 | 环境变量 `BATON_HOME` / `BATON_CONFIG` 未引入 CONFIG | 本地数据根可挪（多环境隔离）；本地覆盖文件路径固定 |
| 8 | PDEATHSIG 双保险 | agent 子进程 spawn 时注册（内核兜底）+ 父死回调同步 kill_child（用户态），P5 审阅修复引入 |
| 9 | plan / usage / notice 事件提前 | plan 随 P1 归一化落地（1:1 透传）；usage/notice 在 P2 落地 |
