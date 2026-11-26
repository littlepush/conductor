# podium 架构（S6 定稿）

| 项目 | 内容 |
| --- | --- |
| 文档状态 | 随实现维护；API 规则见 [api.md](api.md)，模板规则见 [templates.md](templates.md)。文末记录为历史变更，不覆盖当前协议。 |
| 代码版本 | podium 0.1.0（S0-S6 全阶段合入后的 main） |
| 权威性 | 架构与实现的权威描述；与早期设计文档冲突时以本文为准 |

## 1. 定位与总体形态

podium（讲台）是 conductor 生态的本地服务端：对下按冻结协议（[baton 上报协议 v1](../../baton/docs/report-protocol-v1.md)）托管 baton 子进程（每 turn 一个进程），对上提供 HTTP + WebSocket 接口（会话 / 任务发布 / 实时订阅 / 历史查询 / provider 能力）。

- 单进程 asyncio；aiohttp（HTTP + WS 同端口，默认 `0.0.0.0:4099`）；aiosqlite（SQLite WAL，默认 `$HOME/.conductor/podium/podium.db`）；
- Web 界面由 workspace 成员 musical 提供（React + Vite，静态产物经 sys.path 探测发现），由 podium 挂载在 `/web/` 路径前缀下；
- 日志 `$HOME/.conductor/podium/logs/podium.log`，5 MiB × 3 轮转；控制台只输出人类可读的启动 / 关停信息；
- 交付形态：PyInstaller onedir 目录（`podium.spec`，可执行文件与运行依赖一起分发），由 uv workspace 成员 `podium/` 构建。

## 2. 模块树（实际代码）

```
podium/
├── pyproject.toml            # Workspace dependencies: aiohttp, aiosqlite, baton; podium entry point
├── README.md
├── docs/                     # 本文档与 api.md（S6 定稿）
├── src/podium/
│   ├── __init__.py           # __version__
│   ├── __main__.py           # python -m podium（PyInstaller 入口）
│   ├── cli.py                # serve 子命令：参数 / 环境变量解析 → asyncio.run(serve)
│   ├── config.py             # 配置合并（参数 > 环境变量 > 默认值），home 推导，webroot 推导（显式 > $home/share/web > musical 探测）/ cors_origin
│   ├── server.py             # Application 组装、路由表、生命周期（启动恢复 / 优雅关停；on_shutdown 主动断开长连接 + 关闭总预算）；W4 开发跨域，W12 /web 前缀静态托管（/ 与 /web 归一跳转）与统一 404 兜底通配
│   ├── appkeys.py            # aiohttp AppKey/RequestKey 集中定义（设计树外新增，见偏差表）
│   ├── auth.py               # 访问控制中间件：health 放行 → 内部端点 D15+D16 → 对外 D5
│   ├── bus.py                # 进程内分发总线（订阅者对象 + 溢出回调）
│   ├── aggregator.py         # §5.5 聚合规范服务端实现 + tool_call 快照映射
│   ├── turn_manager.py       # 发布 / 登记 / 取消 / 启动恢复 / 关停（执行委托 conductor.jobs / engine）；publish_or_enqueue 统一发布入口与终态排空钩子；关停标记（发布入口拒绝 + 队列排空抑制 + 编排取消标记）
│   ├── queue_manager.py      # 排队队列管理（设计 §4）：入队 / 排空 / 立刻执行（抢占）/ 撤销 / 优先标记 / 出队失败收尾
│   ├── conductor/            # 编排执行体（WBS C0–C3）
│   │   ├── engine.py         # 编排状态机：三段拼接 → 就绪队列调度（T2 分流轮：扫描式取用 / join 前向等待 / 轮收尾 / 死锁防护）→ 契约提取 → 转移评估（操作符体系 / continue 连续评估）→ 终态（C3；T2 分流交付）
│   │   ├── jobs.py           # JobRunner：按 job 粒度 spawn / 监控 / 对账 / 冲刷（含格式修复重跑框架）
│   │   ├── templates.py      # 编排模板静态校验（WBS C0）
│   │   ├── renderer.py       # 步骤提示词与逐项附加输入标题 / formatter 提示词 / 执行环境信息块（格式见 templates.md §3，环境块见 api.md §10.5）
│   │   ├── contracts.py      # 输出契约：追加措辞 / 确定性提取 / 条件求值（WBS C3）
│   │   ├── human_request.py  # agent 人工请求：步骤属性取值 + 问题原文合成 + pause 等待规则（提问次数上限 / 应答校验）
│   │   ├── turn_exit.py      # turn 终态分类：异常收尾的判定与种类（含 to:"failed" 的排除）
│   │   ├── resume.py         # 异常收尾后的接续：模板属性取值 + 断开步骤推导 + 接续链读取（产物 / 转移审计）+ 接续判定
│   │   ├── formats.py        # Format declarations, result checks, JSON Schema, English descriptions
│   │   └── artifacts.py      # Accepted artifact storage (overwrite / append / 2 MiB)
│   ├── store.py              # 仓储层（唯一碰 SQL）：业务表 + meta 元信息表读写（含 queued_tasks 排队表与 create_failed_turn 收尾）
│   ├── db.py                 # aiosqlite 连接 + schema 初始化 + schema_version
│   ├── ids.py                # ULID（与 baton 同规格独立实现）+ cs_/tn_/cmd_/sub_/qu_ 前缀
│   ├── logging_setup.py      # 轮转文件日志 + 人类可读启动信息 + 访问日志（不含查询串）
│   ├── metadata_service.py   # provider metadata 采集编排（单 provider 采集原语 + 拼装读取 + collect_full 并发全量；Issue #184）
│   ├── metadata_refresher.py # metadata 后台增量调度（Issue #184）：预热 / 1h 巡检兜底 / 可用性翻转单点重采 / 手动强刷排队 + 失败退避（60→120→240→600s）+ collecting 名单；workers 恒起，巡检受 config 开关控制
│   ├── provider_monitor.py   # provider 可用性定期探测（Issue #178）：30s 一轮本地探测，翻转广播 providers_changed 帧；每轮把最新快照喂给 metadata 调度器（翻转单点重采，不再删行，Issue #184）
│   ├── llm_title.py          # 会话标题 LLM 生成（2026-11-06）：llm.json 每次创建会话时重新读取 + OpenAI 兼容 /chat/completions 客户端 + 创建期后台任务；title_source='llm' 只覆盖截断派生标题，provider 标题或用户改名先到则丢弃（api.md §4.1/§4.3）
│   ├── extensions.py         # 扩展配置的文件存储（api.md §19）：skills 包解包校验 / 全量替换 / 读取；staging 暂存目录生命周期与启动清理
│   ├── provisioning.py       # 扩展配置同步编排（api.md §21）：取布局（metadata config_layout）→ manifest 计算（AGENTS.md 目标分离 / 覆盖机制 / ledger 差集 / 清理指令）→ 暂存材料 → spawn baton sync → 结果入库 → ledger 按 (provider, kind) 记账；互斥 + 待重跑合并
│   ├── serializers.py        # 行序列化（DB 行 → API/推送帧；internal 与 api 共用）
│   ├── textutil.py           # 文本块拼接纯函数（core 与 api 共用）
│   ├── uploads.py            # W11：附件上传存储生命周期（暂存区 / 发布时归属重写 UploadStore.claim / 级联删除 / 24 小时定时清理）
│   ├── ws_client.py          # /ws/client 实时订阅（hello/subscribe/推送/慢消费者断开）；关停登记表与 close_all
│   ├── ws_shutdown.py        # 关停主动断开的共用常量（关闭码 1001 / 原因 / 单连接 3 秒上限），ws_client / baton_ws / terminal 共用
│   ├── terminal.py           # W9：/ws/terminal 服务器终端通道（PTY 子进程生命周期、input/resize/output/exit 帧协议、并发上限与环形缓冲背压）；关停 close_all（快照并发关闭 1001）
│   ├── remote/               # conductor 总代理服务接入（work item 288，architecture.md §11）：settings / credentials / protocol / connector / manager / api
│   ├── internal/
│   │   ├── baton_ws.py       # /ws/baton：attach 校验 / prompt 时机 / 事件摄取去重 / 人工请求决定下发（模板步骤与无模板轮次缺省都是 pause 等待，显式声明 terminate 时按终止收尾）；关停登记表与 close_all
│   │   └── binding.py        # binding GET/PUT（冻结路径）
│   └── api/
│       ├── errors.py         # 统一错误形态与分页解析
│       ├── serializers.py    # 会话组装 + 发布参数解析（text|prompt / workdir 校验）
│       ├── sessions.py       # POST 创建（必带首 turn）/ 列表 / 详情 / PATCH 重命名 / DELETE 级联（W11：连带移除会话上传目录）
│       ├── uploads.py        # W11：POST /api/uploads（multipart 多文件 → 暂存区，50 MiB 上限，文件名清洗与重名后缀）
│       ├── fs.py             # workdir 文件接口（W6，只读）：列目录 / 读内容、路径包含校验、截断与二进制检测
│       ├── stats.py          # 用量与任务耗时统计（W7）：GET /api/stats 只读聚合（定义见 api.md §14）
│       ├── turns.py          # 追加（忙时入队，双形态 202）/ 列表 / 详情 / 取消（历史查询在 history）
│       ├── queue.py          # 排队队列：GET 列表 / POST run（抢占）/ DELETE 撤销
│       ├── opened_sessions.py # 已打开会话清单：GET 全量 / POST 登记（INSERT OR IGNORE，首开时间与位置不变）/ DELETE 移除；删除会话随级联清理
│       ├── history.py        # messages / tool_calls / events 查询
│       ├── providers.py      # providers 三接口（路由；采集在 metadata_service）
│       ├── mcp.py            # MCP 服务器 CRUD（api.md §17；两层校验 + 覆盖机制）
│       ├── agents_md.py      # AGENTS.md 段落（api.md §18：全局段 + 差异段）
│       ├── skills.py         # 技能包（api.md §19：zip 上传 / 在线创建 / SKILL.md 在线编辑 / 全量替换）
│       └── sync.py           # 同步触发与状态（api.md §21：202 触发 / 轮询查询）
└── tests/
    ├── conftest.py           # 临时 home / 进程内起停 / 会话与事件构造工具
    ├── fake_baton.py         # 受控 baton 替身（对账矩阵 / metadata 采集用）
    ├── test_config_cli.py    # S0：配置矩阵 / health / SIGTERM / 访问日志脱敏
    ├── test_auth.py          # S1：D15 回环 + D16 令牌全矩阵
    ├── test_binding.py       # S1：binding 语义 + 重启持久化
    ├── test_baton_ws.py      # S1：attach 矩阵 / prompt 时机 / 去重 / 大帧 / 令牌生命周期
    ├── test_turn_manager.py  # S1：对账矩阵 / spawn 失败 / 启动恢复 / 并发互斥 / agent 透传
    ├── test_auth_api.py      # S2：对外鉴权矩阵（Basic/Bearer/?token=）
    ├── test_api_sessions.py  # S2：创建 / 校验 / 列表详情 / 级联删除 / 并发互斥
    ├── test_api_turns.py     # S2：追加 / 缺省不刷新 / 归属校验 / 取消矩阵
    ├── test_aggregator.py    # S3：聚合规范（同源用例 + DB 级唯一索引回归）
    ├── test_history_api.py   # S3：§7.2 逐字链路 / 回显并存 / 兜底冲刷
    ├── test_ws_client.py     # S4：订阅生命周期 / 三类帧 / 慢消费者 / 重连补洞
    ├── test_metadata_api.py  # S5：缓存 / 合并 / 兜底优先级 / 归一
    ├── test_web_static.py    # W4 / W12：/web 前缀静态托管 / musical 探测 / 归一跳转 / 统一 404 兜底 / 静态鉴权豁免 / 开发跨域
    ├── test_api_stats.py     # W7：stats 七组指标口径断言（环比 / 补零 / daily_days 语义 / formatter_count / available=false）
    ├── test_usage_pipeline.py # W7：usage 键级累加（同 job 重跑形态）与 TURN 面板数据就绪
    ├── test_uploads.py       # W11：存储生命周期单测（文件名清洗 / 重名后缀 / 归属判定 / claim 重写 / 24 小时清理）
    ├── test_api_uploads.py   # W11：POST /api/uploads（多文件 / 50 MiB 拒绝 / 鉴权）/ 级联删除 / 启动清理
    ├── test_terminal.py      # W9：/ws/terminal 全流程（输入回显 / resize / 退出）/ 进程回收 / 鉴权矩阵 / 并发上限 / 环形缓冲丢旧 / 慢消费者断开
    ├── test_api_opened_sessions.py # 已打开会话清单：登记 / 倒序 / 重复登记位置不变 / 移除 / 校验矩阵 / 删除会话级联清理
    ├── fake_sync_baton.py     # baton sync 受控替身（同步编排测试：读 manifest 生成结果信封）
    ├── test_extensions.py     # 扩展配置存储层：schema v12 迁移 / 六张新表 CRUD / zip 校验矩阵 / staging
    ├── test_provisioning.py   # 同步编排：manifest 计算纯函数 / fake sync e2e（自动触发 / 在途合并 / partial 恢复 / 暂停豁免 / 全零目标）
    ├── test_api_extensions.py # 五组 API（api.md §17–§21）：校验矩阵 / PATCH 语义 / 202 触发 / 状态查询
    ├── test_shutdown.py      # 关停修复回归（T1 进程内多连接关闭 / T2 在途 turn 收尾 / T3 关停标记与入口防护 / T4 对账汇合上限 / TerminalManager.close_all）
    └── e2e/
        ├── test_e2e_baton.py # S1 起：真实 baton + fake agent 全链路写入
        └── test_upload_lifecycle.py # W11：上传 → 发布归属重写（简单 / 编排 / 排队出队）三处一致 + 拼接段引用最终路径
```

职责边界一句话：`api/` 与 `ws_client` 只面向客户端；`internal/` 只面向 baton；`conductor.jobs.JobRunner` 是唯一 spawn 与对账的地方（turn_manager 委派执行并管 turn 生命周期）；`store` 是唯一碰 SQL 的地方；`aggregator` / `bus` / `serializers` / `textutil` 是纯逻辑。

### 共用 prompt 规则与 API 查询

Podium 显式依赖工作区 baton 包，只从 `baton.protocol.prompt` 导入输入规则，
不会因此初始化 provider。原有 `turn_manager.validate_prompt_blocks` 和
`InvalidPromptBlock` 导入名称保留为同一函数与异常类型的别名。发布、追加和
入队入口使用同一规则；读取、调度与 baton run 不另建资源类型白名单。

`api.ownership.owned_turn` 为 turn 与 history 接口共用会话归属查询，继续在
资源缺失或不属于路径中的会话时返回 404。Store 的
resume_waiting_agent_job 与 leave_waiting_agent_job 保留各自业务名称，
共用 `_clear_waiting_agent_job` 的状态条件与 SQL；只有 waiting_human 且
wait_kind=agent_question 的 job 会返回 running。

### 格式接收、重试与停止请求

`formats.py` 是六种格式的语义实现。模板创建、更新和 validate 经 templates
调用声明检查；HTTP output-submit 和 LLM 响应经 Engine 调用结果检查。结果
合法后才交给 artifacts 存储，读取和调度路径不重复检查模板规则。

Engine 持有 formatter 是否重试及预算的判断；JobRunner 执行请求的重跑，保持
job_id 与首次 started_at，并保存 format_retry_count。JobRunner 不再另设隐含
重试上限，每次执行结果都交给 Engine 判断。

Engine 为每次步骤进入设置候选共享的单调时钟截止时间。JobRunner 的
stop_requested 在 spawn 前和登记进程后都生效；终止入口先发终止信号，
5 秒未退出则强制终止并等待回收。步骤超时、分支取消和 turn 超时经同一入口
停止任务；用户取消仍保留原有命令及信号升级流程，同时记录停止请求，
保证取消发生在 spawn 期间也不会遗漏进程。停止请求会阻止 formatter 重跑。步骤超时的 job 记为 cancelled；启动超时
（Issue #229：running 后迟迟收不到 `session_started`，见 §4 启动护栏）的 job 记为
failed(startup_timeout)；用户取消、
turn 超时和分支取消仍按既有退出码与事件矩阵记录 job 状态（信号终止可为
incomplete），turn 的最终状态分别由取消、总超时或分支规则决定。

## 3. 组件协作（发布全链路）

```
客户端 ──HTTP POST /api/sessions──▶ api/sessions ──▶ turn_manager.publish_turn
                                        │ 锁内：查会话 → 查在途 → 插 turn 行 + 隐式 _main job 行 + user 消息
                                        │ turn 帧（pending）广播
                                        ▼
                    conductor.jobs.JobRunner.run_job（隐式 _main job）
                                        │ spawn baton run（argv + BATON_AUTH_TOKEN + 回环 server-url）
                                        │ turn 帧（running）
                                        ▼
baton ──WS /ws/baton（Bearer turn 令牌）──▶ internal/baton_ws
                                        │ attach 校验（协议/session/令牌归属/在途 job 的 provider/instance 映射）
                                        │ attach_ack → 收 session_started → 下发 prompt 命令
                                        │ 事件：event_id 去重落库（按 job_id 归因）→ 聚合器喂入 → bus 扇出
                                        │        message_chunk → 聚合（键切换闭合即落库+message 帧）
                                        │        tool_call → 快照覆盖写
                                        │        turn_finished → 冲刷聚合 + 先行置态
                                        ▼
baton 进程退出 ──▶ JobRunner 监控 ──▶ 等事件流排空（连接摘除）→ 兜底冲刷聚合（按 job 归因）→ 退出码对账（§6.4 矩阵）
                                            → 终态落库 → turn 帧（终态）→ 释放映射/令牌/锁
```

客户端实时订阅：`/ws/client` 连接即发 hello → subscribe 登记 → bus 按 session/turn/server 三个作用域扇出 event/message/turn/queue 帧 → 慢消费者（队列 1000 溢出）发 slow_consumer 帧后断开。服务器作用域（2026-11-08，api.md §7）承载会话列表变更通知：session 与 opened-sessions 的 API 操作在写库成功后经 `bus.publish_server` 发 `sessions_changed` / `opened_sessions_changed` 帧（手动改名发 `session_title` 帧 source=user），只送达订阅了 `scope:"server"` 的连接——Web 界面多端侧栏靠它实时同步（通知帧不带条目快照，客户端重拉列表 / 清单）。

排队调度（设计 §4，queued tasks）：`turn_manager.publish_or_enqueue` 是统一
发布入口——锁内查在途：忙（或队列非空）→ 写入 `queued_tasks` 表并广播
queue{enqueue} 帧；空闲且队列空 → 走既有无锁内核直接发布。排空（QueueManager）
有三个触发点：① turn 终态钩子（简单 turn 在 `TurnManager._finalize`、编排
turn 在 `Engine._finalize_turn`，均经 `drain_queue` 取会话锁）；② 发布入口的
空闲竞态分支（终态落库与排空之间的窗口，保 FIFO）；③ 启动排空（D14 恢复之后，
对「有排队且无在途」的会话各排空一次）。出队 = 删行 + 以存储参数复用无锁内核
走正常发布流程；立刻执行（run_now）忙时置内存态优先标记并触发既有取消，撤销
（withdraw）删行。**服务关停期间**：终态钩子的排空被关停标记抑制
（`drain_locked` 入口直接返回 False，不删行、不发布），排队行保留至下次
启动排空（Q5 行所述「优雅关停期间终态钩子会排空队列」的副作用随之消除，
见偏差表关停修复行）。

### 3.5 扩展配置同步链路（api.md §17–§19）

用户经 Web UI / API 编辑扩展配置（MCP 服务器 / AGENTS.md / skills）→
写表成功后 API 调度自动同步（异步，202 语义不受影响）→
`provisioning.py` 取布局（经 MetadataService 读 baton 的 config_layout 静态
声明）→ `compute_manifest` 纯函数计算 manifest（AGENTS.md 公共目标与 provider 目标分离、MCP 覆盖
机制的「各家最终值」、skills 单一清单、ledger 差集 remove、清理指令、
未知名字与零范围 warning、空配置零目标）→ 生成 staging/<run_id>/ 暂存材料
（manifest + skills 包）→ spawn `baton sync --manifest …
--json`（baton 无状态翻译执行，写入语义见 baton/docs/provisioning.md）→
结果写 sync_runs + 按 (provider, kind) 更新 provision_ledger（键缺席保持
原样）→ 删除暂存目录。触发共三处（变更后自动 / 启动 / 手动），互斥 +
待重跑合并；同步结果经 `GET /api/sync` 查询，不做 WS 推送。

## 4. turn 状态机与退出码对账

执行模型（T3 并行交付）：编排 turn 内的步骤推进为**分流轮调度（运行集合 +
完成事件驱动）**——转移评估（操作符体系 + continue 连续评估）命中的全部
目标按激活顺序排成就绪队列，引擎以扫描式取用推进（join 前向等待判定、跨轮
合并渲染、轮收尾判定、运行期死锁防护 `join_deadlock`）；来源步骤声明
`mode: "parallel"` 的轮进入运行集合并发执行（受模板级 `max_parallel` 上限
约束、formatter 计入、同步骤重入排队），serial 轮保持一次一支。
失败快速终止与 `join: "any"` 的取消作用域见 templates.md §4.3。
详见 templates.md §4。

```
pending ──spawn 成功──▶ running ──┬─ turn_finished(end_turn) + exit 0 ──▶ completed
   │                              ├─ turn_finished(cancelled) + exit 0 ─▶ cancelled
   │                              ├─ turn_finished(error) ────────────▶ error
   │                              ├─ exit 4 ──────────────────────────▶ error（error_message=baton stdout / stderr 尾巴≤4KB，Issue #57：stdout 是"agent 会话建立失败"原文所在；两路均空时落一句固定兜底说明）
   ├─ spawn 失败 ──────────────────▶ failed（error_code=spawn_failed）
   │                              ├─ exit 2 ──▶ failed（startup_check_failed + stdout 优先取原因，stderr 备选，皆空给固定说明，≤4KB）
   │                              ├─ exit 3 ──▶ failed（attach_rejected）
   │                              ├─ running 超 180s 无 session_started ─▶ failed（startup_timeout，主动终止；Issue #229）
   └─ 进程退出且排空后仍无 turn_finished / exit 130 / 其他 ──▶ incomplete
启动恢复（D14）：起监听前把全部非终态 turn 置 incomplete（error_code=server_restarted）
```

启动护栏（Issue #229）：`session_started` 是建立成功、prompt 已（或即将）
下发的唯一信号。job 运行 180 秒仍未收到时，JobRunner 主动终止该 job 并落
failed(`startup_timeout`)（用户取消先到则保持取消语义，不覆盖 `stop_cause`）。
180 秒刻意高于 baton 的建立阶段上限（120 秒）：新版 baton 的干净失败
（exit 4 + error 事件）先到，这道检查是旧版 baton 与事件丢失时的第二道防线。
同一 job 的格式修复重跑每轮重新计时。

退出码对账之前先等 baton 的事件流排空：进程退出被观测到（`proc.wait()` 返回）
并不代表 `turn_finished` 事件已经处理完——事件帧可能还留在 socket 里等着被读。
服务端的 WebSocket 连接是在事件循环收尾时摘除的，连接摘除就等于这条连接上的
帧全部处理完，所以等连接摘除即可（等待有上限，连接异常时不把对账卡死）。
上面状态机图里的「无 turn_finished」指的是**排空等待结束（上限 2 秒）之后仍然没有**
——不然会把「还没处理」当成「没有」，读到的 `stop_reason` 是空，退出码 0 会被误判
成 `incomplete`，模板里按 `cancelled` 做的转移就不命中。

人工请求收尾（agent 运行中发起人工请求，podium 按步骤属性下发 terminate 决定）：
baton 挂起上报 `human_request` → podium 下发决定 → baton 以专用错误码应答
agent → agent 收尾 → turn 收尾为 `completed` + `stop_reason=human_request`
（无错误码），回复取问题原文；流程停在提问的步骤（规则见 templates.md §8）。
该收尾计入异常收尾（判定见 conductor/turn_exit.py）。

pause 等待（步骤声明 `on_human_request: "pause"`）：baton 挂起上报
`human_request` → podium 把 job 从 `running` 改成 `waiting_human`
（`wait_kind=agent_question`，请求原文写进 `waiting_request_json`）→
人工经 human-input 端点提交 → podium 下发 `human_request_resolve`
（action=answer）→ baton 把答案翻译回 agent → agent 继续执行 → job
`completed`，流程照常推进。**进程不退出**（挂起不是退出）：等待期间 turn
保持 `running`，会话被占用。等待信息只在 `waiting_human` 状态有意义，job 进
终态即清空（规则见 templates.md §8.3）。

启动恢复按等待类型分流（两类等待的差别就在有没有进程）：

| 等待类型 | 有没有进程 | 重启后 |
| --- | --- | --- |
| `declared`（模板声明的人工步骤等待） | 没有 | job 与 turn 保持等待（turn 继续 `running`），人工仍可提交 |
| `agent_question`（agent 提问触发的等待） | 有 | job 与 turn 置 `incomplete`（error_code=server_restarted） |

优雅停机按等待类型分流，且一律写「中断」不写「取消」（2026-11-15，Issue
#225 / #231——服务重启不是用户决定，落库形态与强杀后重启完全一致）：

- turn 在途 job 全是 declared 等待（无进程、无对账）时整体跳过（不置停止
  标记、不唤醒等待者），行原样存活到下一次启动，由上表的恢复例外接着保持
  等待，人工照常提交；
- 其余 turn（有进程或 agent_question 等待）通过取消标记停住引擎推进，但
  句柄同时带 `shutdown_requested`：终态写 incomplete + error_code=
  server_restarted（job 同形，等待信息清空），启动自动接续与强杀重启走
  同一条路。此前优雅停机把这些 turn 写成 cancelled——与用户主动取消无法
  区分，恢复与自动接续都无从下手。
- 简单 turn（无编排句柄）同样落 interrupted（Issue #242）：停机时 ctx 带
  `shutdown_requested`，收尾把 baton 退出上报的 cancelled（优雅取消）或
  信号杀出的 incomplete 统一覆写为 incomplete + server_restarted——优雅
  停机与强杀对一切 turn 形态留下相同数据；用户已在取消中的 turn 不覆写
  （stop_cause=user_cancel 优先）。

启动自动接续（2026-11-15，Issue #225 / #231；接续语义修订 Issue #234；Task
#235 起 parallel 波全分支接续）：启动恢复的批量标记完成后，选取「incomplete +
server_restarted 且为该会话最新一条 turn」的记录（同时覆盖强杀后由恢复写入
的、与优雅停机自行写入的两种来路；更早的中断 turn 用户已发过新输入的不再接
续）。监听就绪且启动排空完成时，对每个受影响会话自动发布一条 `continue`
输入（与用户手打「继续」同一通路）——模板 turn **一律尝试接续**：发布带
`startup_recovery` 标记，`decide_resume` 不读 `on_abnormal_exit`（服务重启是
基础设施事件，不是用户决定；该属性只管用户再次输入的处理）。接续的客观条件
改为使用原执行快照：存在断开步骤时继续，接续链超限或快照缺失时记录错误并跳过；被中断的 parallel 分流轮按断开步骤组**全分支接续**
（Task #235）。简单 turn 在同一会话上继续。跳过条件：会话重新忙碌（保留下
来的 declared 等待、或启动排空刚接手的排队行）、模板已删除；单会话失败只记
日志不中断循环。`PODIUM_AUTO_CONTINUE` 环境变量（`0` / `false` / `no` /
`off`）整体关闭。

异常收尾后的接续（模板声明 `on_abnormal_exit: "resume"`，Task #235 起
parallel 模板同样可声明）：用户在会话内再次输入时，podium 先判定能不能接续
（原快照声明 / 上一环 turn 异常收尾 / 有断开步骤 / 选择同一模板 / 接续链未超原快照上限，全部满足才接续），接续则新 turn 记 `resumed_from` 指向上一环 turn、
引擎从断开步骤起跑（parallel 波从断开步骤组全分支起跑），
产物与循环预算按接续链继承。当前模板的修改不影响该流程；超限或原快照缺失时拒绝继续，不自动重跑。新 session、不同模板或已正常结束的流程使用本次请求的模板。判定与语义见 templates.md §8.5 与 api.md §4.2g。

## 5. 数据模型与写入时机

当前共有29张表（28张业务表和 `meta` 元信息表），数据库版本为
`meta.schema_version=30`。完整定义以 `podium/src/podium/db.py` 为准。本节说明
任务执行、耗时统计和删除会话时使用的主要字段；其他表的接口语义见
api.md 与 templates.md。

> schema 演进（启动时按版本号守卫自动迁移，可重复执行）：
> - 1 → 2（2026-10-19，C0）：新增编排 4 表；`turns` 建新表复制（加 `mode` /
>   `template_name` / `template_version` / `template_json` / `response_text`，
>   provider 解除 NOT NULL）；`bindings` 建新表复制（主键扩展 conversation
>   槽位）；`messages` / `events` 加 `job_id` 归因列。
> - 2 → 3（2026-10-19，C4）：`idx_messages_dedup` 唯一索引纳入 `job_id`
>   （编排 turn 内不同 job 的 message_id 可能相同，按 job 归因共存）。
> - 3 → 4（2026-10-21，P1.5）：`jobs` 加 `wait_kind`（等待类型：`declared`
>   = 模板声明的人工步骤等待 / `agent_question` = agent 提问触发的等待）与
>   `waiting_request_json`（等待中的人工请求原文：kind / title /
>   description / options）；`turns` 加 `resumed_from`（接续链上指向的
>   上一环 turn）。三列都可空，旧行 NULL 即缺省值，不改存量数据。
> - 4 → 5（2026-10-25，编排汇聚 T1）：新增 `job_activations` 表（激活
>   登记：turn_id / seq / wave_seq / source_job_id / target_step_id /
>   state / created_at）。纯新表，不碰存量数据。
> - 5 → 6（2026-10-26，会话内任务排队队列）：新增 `queued_tasks` 表
>   （queue_id 主键 / session_id / provider / agent / thought_level /
>   workdir / prompt_json / template_name / template_version /
>   template_json / created_at + 会话索引）。纯新表，不碰存量数据。
> - 6 → 7（2026-10-27，Issue #21）：`sessions` / `turns` / `jobs` / `queued_tasks`
>   各加可空 `model` 列（模型选择参数）。不改存量数据。
> - 7 → 8（2026-10-29，Issue #51）：`tool_calls` 加可空 `subagent` 列（工具调用
>   快照的归属子代理）。
> - 8 → 9（2026-11-03，事件流模型）：`events` 加 `step_id`（所属步骤，旧数据按
>   job 回填）；删除 `tool_calls` 表（事件流的重复投影，读取方已移除）。
> - 9 → 10（2026-11-03，统计归档）：新增 `stats_turns_archive` /
>   `stats_jobs_archive`（删除会话不回收已产生的用量统计）。
> - 10 → 11（2026-11-04）：新增 `opened_sessions` 表（已打开会话清单跟服务端走）。
> - 11 → 12（2026-11-06，扩展配置统一管理）：新增 `mcp_servers` /
>   `agents_md_sections` / `skills` / `custom_agents` / `provision_ledger` /
>   `sync_runs` 六表（api.md §17–§21）。纯新表，不碰存量数据。
> - 12 之后（2026-11-06，会话标题 LLM 生成）：**无 schema 变更**——
>   `sessions.title_source` 是自由文本列，新增取值 `'llm'`（自建 LLM 端点在
>   创建会话时后台生成的标题，只覆盖 `'derived'`；api.md §4.1/§4.3），
>   配置在 `$PODIUM_HOME/llm.json` 文件（不在数据库）。
> - 13 → 14（2026-11-07，Issue #65）：删除 `custom_agents` 表（自定义 agent
>   功能整体移除），并清掉 `provision_ledger` 里 `kind='agents'` 的行。
>   已分发到 `~/.config/opencode/agents/` 的文件不清理，由用户自行处理。
> - 29 → 30（2026-11-24，Task #292）：`turns` 增加可空 TEXT 字段
>   `timing_state_json` 与 `timing_json`；`stats_turns_archive` 增加可空 TEXT
>   字段 `turn_id`、`timing_json` 与 `provider_usage_json`。旧行保持 NULL，
>   不根据历史事件重新计算耗时。迁移在新增列之后创建条件唯一索引
>   `idx_stats_turns_archive_turn_id`，仅限制非 NULL 的 `turn_id`。

### 5.1 执行编号与任务耗时

- `JobRunner._execute_once` 每次启动进程时生成一个 UUID `launch_id`。进程成功
  启动后，`Store.start_job_execution` 在同一事务中更新 turn、job 和
  `timing_state_json`。同一 job 的首个执行编号为1，其他 job 也各自从1开始；
  新的 `launch_id` 使用该 job 当前最大编号加1。进程未成功启动时不保存实例，
  也不占用执行编号。相同 `launch_id` 的重复写入沿用原编号。
- `timing_state_json.instances` 使用 `job_id:execution_index` 作为键，并保存
  `launch_id`、`baton_instance`、活动状态、工具调用和人工请求。WebSocket 先于
  runner 写入时也使用当前上下文的同一 `launch_id`，因此两条路径不会分配两个
  编号。首次 attach 将 `baton_instance` 绑定到已有实例；同一进程的 WebSocket
  重连保留原 `launch_id`、`execution_index` 和 `baton_instance`，不登记新执行。
  格式修复启动新进程时才生成新的 `launch_id` 和下一个执行编号。
- 工具事件、人工等待和执行结束都携带已分配的 `execution_index`，并与对应业务
  写入在同一数据库事务中更新计时状态。启动恢复把活动实例标为
  `interrupted`，不计算进程停止期间无法观察的时间。恢复后启动新进程时，从已
  保存的最大编号继续分配；旧连接的重复或迟到事件不能重新激活旧实例，也不能
  改记到新实例。任务进入终态时生成 `timing_json`并清除
  `timing_state_json`；缺少开始边界或事件配对时保存 `incomplete`摘要。
- 删除会话时，turn摘要、按 provider 汇总的用量和 job数量先写入统计表，再删除
  详细记录，全部操作使用同一事务。`stats_turns_archive.turn_id`保存原 turn ID，
  仅用于防止同一任务被重复写入统计归档；它不是外键，不恢复会话关系，也不作为
  业务查询标识。重复归档使用
  `ON CONFLICT(turn_id) WHERE turn_id IS NOT NULL DO NOTHING`；只有本次新增了
  turn归档记录的任务才新增对应的 `stats_jobs_archive`行，因此任务数和 job数
  不会因相同 `turn_id`重复增加。旧归档记录的 `turn_id`可以为 NULL。

| 数据 | 写入时机 | 说明 |
| --- | --- | --- |
| sessions + turns(pending) + user 消息 | 发布请求内（锁内同步） | 202 返回前完成，历史立即可见；编排 turn 另带模板快照（template_json） |
| jobs / artifacts / job_transitions | 编排引擎按步骤推进写入（C3）；pause 等待时 job 的 `wait_kind` 与 `waiting_request_json` 在进入等待时写入，等待解除或 job 进终态时清空 | job 行（step / formatter 两类）、产物（overwrite / append）、转移评估审计 |
| job_activations | 编排引擎每次转移命中写入一行（与转移审计行同一事务提交，两笔要么都在、要么都不在）；进入步骤时 state 从 `pending` 补为 `entered`（`voided` 自 T2 分流使用：失败终止 / 死锁防护时队列摘除的未进入激活） | 激活登记：进入步骤的权威记录（轮编号 wave_seq 与来源 job）；接续重建与审计查询以此为准。T2 起 wave_seq 承载分流轮语义：轮仅由分流评估创建（目标列表规则命中或连续评估多命中），单目标到达归属来源 job 所在轮（entry 首 job 为 wave 0） |
| events 原始行 | 每条首次出现的事件 | `event_id` UNIQUE 兜底去重，seq 保序；按 `job_id` 归因 |
| messages（agent 产出） | 聚合闭合时（键切换 / message_end / turn_finished / 进程退出冲刷） | 单缓冲聚合，闭合一次性落库；`ended_at=NULL` = 未闭合；按 `job_id` 归因；同键（message_id + role + subagent + job_id）二次闭合不报错，改为合并追加内容块（zcode 交错输出下的重放防御，Issue #51） |
| bindings | PUT + session_started 冗余补记 | 双通道互为冗余 |
| turns 终态 | turn_finished 先行置态 + 进程退出对账（权威） | `finished_at` 取退出时刻；人工请求收尾另由引擎写终态与回复（completed + stop_reason=human_request）；同一次终态写入保存 `timing_json`并清除 `timing_state_json` |
| stats_turns_archive / stats_jobs_archive | 删除空闲会话时，在删除详细记录之前写入 | 保留任务用量、provider用量、最终耗时和 job数量；按非 NULL `turn_id`避免同一任务重复统计 |
| turns.resumed_from | 发布新 turn 时（接续判定通过才写） | 接续链上指向的上一环 turn 标识；不是接续出来的 turn 为 NULL（判定见 templates.md §8.5） |
| metadata_snapshots | 单 provider 采集成功后（逐条目行 + baton 版本行 `__version__`；旧全量行已退役，启动清理） | 软 TTL 3600s（stale-while-revalidate：过期仍可读，后台调度器保鲜，Issue #184）；refresh=true 异步强刷 |
| queued_tasks | 发布请求在会话忙（或队列非空）时写入（锁内同步，202 返回前完成）；出队与撤销都是删行 | 排队行的存在性即等待状态（行在 = 在等）：存已解析的发布参数 + 用户原始输入的 prompt 块 + 入队时冻结的模板快照；会话级联删除时一并清掉 |
| turns（failed，出队失败） | 排队任务出队后发布失败时由排空逻辑经 `store.create_failed_turn` 显式构造（与 user 消息同一事务） | `error_code=dequeue_failed`；不经发布路径，让失败可见于历史而不是无声消失 |

## 6. 安全模型

- **内部端点**（/ws/baton + binding）：双层防护——D15 回环来源校验（只认 `request.remote`，不信任任何请求头，IPv4-mapped IPv6 归一化）+ D16 turn 级 Bearer 令牌（spawn 注入 `BATON_AUTH_TOKEN`，恒定时间比对在途全集，命中即预关联 turn）；失败：WS 握手 403（终态）/ binding 401。T3：TurnManager 的会话活跃映射多值化（会话 → 在途上下文集合——编排占位 + 各分支 job 上下文），attach 按令牌归属的 job 校验，取消 / turn 超时 / 优雅关停对该 turn 的全部在途进程多播，人工等待器按 job 存放（双分支同时 pause 各自应答）。
- **对外 API**：Basic 与 API Token（Bearer 头 / `?token=`）任一放行；未配置放行 + 启动警告；`/api/health` 永不鉴权；
- **终端端点**（W9，`/ws/terminal`）：**默认开启、跟随全局鉴权、无终端专属限制**——不设功能开关、不强制配置凭证，鉴权校验与全部对外端点走同一个中间件（不增不减）。安全由部署侧外部接入层（ingress）保障。**风险说明**：终端是任意命令执行能力，无凭证启动时 `/ws/terminal` 等于对监听地址开放无鉴权 shell——启动日志在既有「鉴权关闭」警告之外追加终端专属风险提示行，README 鉴权一节有同款显著警告（告知义务的落点）；生产部署必须配置凭证或经外部接入层限制；
- **静态资源**（W4 / W12，`/web/` 前缀路径，含 `/`、`/web` 归一跳转与统一 404 兜底）：不鉴权——界面本身不含数据，全部数据经 `/api` 与 `/ws` 按既有策略鉴权；开发跨域（`--cors-origin`）只作用于 `/api/*`，预检请求在鉴权中间件之前应答；
- **脱敏**：访问日志不含查询串（`?token=` 不落日志）；令牌不落日志不落数据库；prompt 全文不入日志（入 messages 表属业务数据）。

## 7. 实施偏差回写表（逐阶段）

| 阶段 | 偏差 / 决策 | 说明 |
| --- | --- | --- |
| S0 | 骨架与设计一致 | config 三级合并、轮转日志、health、SIGTERM 优雅关停均按 §6.7 落地，无偏差 |
| S1 | **新增 `appkeys.py`**（设计模块树外） | aiohttp AppKey/RequestKey 集中定义，路由模块与组装方共用同一批键对象，避免循环导入——集中管理的工程决策（审阅确认合理） |
| S1 | 信号处理自装 stop event | 不用 AppRunner 的 GracefulExit 抛异常方式——异常从事件循环层传播不经过协程，无法保证「先打印关停信息、再收尸关库」顺序 |
| S1 | `store.update_turn` 列名白名单 | 动态拼列前强校验 `TURN_UPDATABLE_COLUMNS`（审阅提示落实，防未知列注入） |
| S2 | `api/serializers.py` 拆分 | 发布参数解析（text\|prompt 二选一 / workdir 存在性）与行序列化分离；S4 行序列化进一步收敛至顶层 `serializers.py` |
| S2 | 发布入口锁内校验会话存在性 | `SessionNotFound` → 404；与 DELETE 共用 D13 锁，HTTP 层闭环「并发删除/追加严格串行」 |
| S2 | `/api/turns*` 显式 404 | 统一错误形态的 404 JSON（评审决策 8 的对外体现） |
| S3 | **新增 `textutil.py`**（设计树外） | `text_content` 从 api.serializers 挪入，消除 turn_manager（core）→ api 的依赖倒挂（审阅提示落实） |
| S3 | 聚合器单缓冲 | 与 baton `output_mode.MessageAggregator` 行为逐一对齐（同源用例验证）；「同 message_id 而 role 变化」靠键切换闭合产出多行，唯一索引含 role 保证共存 |
| S3 | user prompt 在 `open_turn` 锁内落库 | 设计 §7.3「发布请求内同步」的落地位置（S2 先行实现，S3 归并语义） |
| S4 | bus 订阅者对象化 | 设计仅述「有界队列」；实现为 `Subscriber`（队列 + `on_overflow` 回调），溢出由连接层发 slow_consumer 帧后断开；`enqueue` 须调注入回调而非基类空方法（测试捕获的缺陷，已修） |
| S4 | **新增顶层 `serializers.py`**（设计树外） | internal 推送帧与 api 历史接口共用行序列化，消除 internal → api 跨层依赖 |
| S4 | `CommandChannel` 协议 | `ActiveTurn.connection` 从 `Any` 收敛为协议类型（`send_json`），`BatonConnection` 实现（审阅提示落实） |
| S5 | **新增 `metadata_service.py`**（设计树把采集放在 api/providers） | 采集编排（缓存 / 合并 / 子进程 / 兜底）与路由拆分：采集可独立单测，路由只做 HTTP 语义 |
| S5 | 缓存行双轨 | 全量形态写「全量行（payload=完整信封）+ 逐条目行」；单 provider 形态只写条目行——防止全量请求命中单条目残缺信封（实现中被测试捕获的语义缺陷，已修） |
| S5 | `metadata_unavailable` / `metadata_failed` 边界精确化 | 设计 §6.6 字面把「子命令执行失败」归 unavailable；实现为：**无法启动子进程** → unavailable，**启动了但无合法输出** → failed（同 502，错误码粒度对排障更有用，实现优于设计字面，api.md 已按实现表述） |
| #184 | **metadata 异步增量采集（缓存先行）** | 全量接口改为逐条目行拼装（stale-while-revalidate，永不现场 spawn），单 provider 采集是唯一 spawn 形态（退役串行全量子进程，实测 ~20s）；新增 `metadata_refresher` 后台调度（启动预热 / 1h 巡检 / 翻转单点重采 / 手动强刷四层 + 失败退避 + 并发 3），落库即广播 `metadata_updated` 帧；providers_changed 翻转不再删行（改单点重采）；provisioning 改走 `collect_full()`（并发单点 + 拼装，名单探测失败才 failed）；软 TTL 与巡检对齐 3600s；baton 零变更 |
| S6 | 打包 `podium.spec` | 与 baton.spec 同款形态（入口 `__main__`，pathex=src）；onedir 目录产物 `dist/podium/`（可执行文件 `dist/podium/podium`）本地安装验证通过 |
| C0 | **新增 `podium/src/podium/conductor/`（templates / renderer）** | 编排模板静态校验与四段式拼接（设计 §5.2 conductor 模块树落地）；schema v1→v2 迁移（新表 + turns/bindings 建新表复制） |
| C1 | **JobRunner 抽取（行为保持）** | turn_manager 的 spawn / 监控 / 对账 / 冲刷抽到 `podium/src/podium/conductor/jobs.py` 按 job 粒度执行；简单 turn 产生隐式 `_main` job，messages / events 按其 job_id 归因；attach 校验改为「与当前在途 job 的 provider 一致」（简单 turn 等价现状）；`reconcile_exit` 等执行侧符号从 turn_manager 迁到 jobs（原导入路径重导出保持可用）；启动恢复扩展为非终态 turn 与非终态 job 一并置 incomplete |
| C1 | 格式修复重跑的执行框架先行 | `JobRunner.run_job` 的同 job 重跑循环与 `format_retry_count` 落库已就位；重跑前统一重置可变执行态（stop_reason / process / baton_instance），started_at 取首次开始时间（重跑不覆盖）；重跑的触发判定（输出契约解析）与**纠正提示增量下发、prompt_history_json 记录、usage 累加**（§4.3(2) 完整语义）随 C3 交付（`retry_decider` 接线处，C1 恒不触发） |
| C3 | **编排引擎与对外契约落地** | `podium/src/podium/conductor/engine.py`（状态机：四段拼接 → 逐步调度 → 契约提取 → 转移评估 → 终态）+ `contracts.py`（追加措辞权威原文 / marker-json 确定性提取 / 条件求值）+ `artifacts.py`（overwrite / append 权威分隔符 / 2 MiB 超限 / format 运行期校验）；发布体 `conductor_template`（模板 404 / 步骤缺 provider 400 指名 / 快照到 turn 行）；turn 详情扩展（mode / response / jobs / deliverables）；`?provider=` / `?mode=` 过滤；jobs / artifacts 查询端点；WS job 帧；步骤级与 turn 级超时；取消传播；usage / 时长按 job 累加 |
| C3 | **C1 遗留接线点全部闭合** | 重跑触发判定（`run_job` 每调用级 `retry_decider` 参数，避免并发编排互相覆盖）：契约解析失败 → 纠正提示增量下发（`ctx.prompt_blocks` 替换，同槽位续接）+ `prompt_history_json` 记录；预算耗尽 → job `failed(output_format_error)`；formatter 的解析校验与失败归属（`format_failed` 不走转移规则）同机制实现；usage 累加在 baton_ws 的 turn_finished 处理中并入 job 行既有值 |
| C3 | 重跑与取消的收口方式 | 重跑循环不取消执行协程（wait_for 会丢对账落库）：步骤级超时 / turn 级超时改为「终止进程 → 等任务自然收口」，配合句柄标记（user_cancel_requested / deadline_exceeded）在 job 对账后停止推进——步骤超时按 cancelled 可被转移条件路由，turn 超时落 failed(turn_timeout) |
| C4 | **端到端与打包验证** | 新增 WS 版受控 baton（fake_baton_ws.py：真实 /ws/baton 通道 + 槽位脚本轮次），e2e 走通 dev-pipeline（成功含返工 / 失败终止 / 取消 / 超时四路径）；PyInstaller 打包 podium + baton 并以二进制完成编排链路安装验证；模板静态校验放宽 agent 步骤 provider 可省略（§4.5 会话缺省回退的前置） |
| C4 | **schema v3：messages 去重索引纳入 job_id** | e2e 发现：编排 turn 内不同 job 的 message_id 可能相同（各 agent 会话独立生成），旧唯一索引 (turn, message_id, role, subagent) 误判冲突；重建为含 ifnull(job_id,'') 的五列索引（迁移按版本守卫自动执行） |
| C6 | **single 归一与编排切换桥接** | simple turn 实现为糖化的隐式单步模板（标识 `__single__:<provider>`）：同 provider 连续 single 的 prompt 块原样下发（与既有 single 对话逐字等价）；跨编排切换（编排标识 = 模板名 + 版本 + entry provider，标识不同）时入口 prompt 经桥接段获得上一轮交付（用户输入 + 上一轮任务的结果 + 背景说明含历史查询指引，权威原文见 templates.md §7.4）；编排 turn 的 provider 列统一记 entry provider（消除 NULL）；?provider= 过滤对全部 turn 生效；mode 字段废弃标注（迁移期保留） |
| P1.5 | **schema v4：加三列可空字段** | `jobs.wait_kind` / `jobs.waiting_request_json` / `turns.resumed_from`——agent 发起的人工请求与异常收尾后的接续共用（P3 写前两列、P4 写第三列）；存量库启动时按版本号守卫自动加列，旧行 NULL 即缺省值，无破坏性迁移；本阶段只建列结构不写数据，取值随 P3 / P4 阶段写入 |
| P3 | **pause 等待落地（两类等待按 wait_kind 分流）** | 步骤属性 `on_human_request` 放开 `pause`（静态校验只允许 terminate / pause；提问不设次数上限，`max_human_requests` 已废除，重发只做去重不重复进等待）；job 进 `waiting_human`（`wait_kind=agent_question`，请求原文写 `waiting_request_json`），等待期间进程不退出、turn 保持 running；human-input 端点按 `wait_kind` 分成两条路径（declared 现状路径 / agent_question 透传路径：choice ∈ options 校验 + job 回写 running + 下发 action=answer）；已处理请求按 turn + job 登记（重发不重复进等待，不计数）；启动恢复按 `wait_kind` 分流（declared 保持等待，agent_question 置 incomplete）；序列化层加 `waiting_request_json` → `waiting_request` 的解析映射 |
| P4 | **异常收尾后的接续（resume）落地** | 新增 `conductor/resume.py`：模板属性 `on_abnormal_exit`（restart 缺省 / resume）与 `max_resume_depth`（接续链长度上限，缺省 3）；断开步骤推导（目标未达成且尚有出向转移，`to:"failed"` 的显式失败终止不列入）；接续使用原执行快照（原快照声明 / 上一环 turn 异常收尾 / 有断开步骤 / 选择同一模板 / 接续链未超上限；超限拒绝接续，不重跑）；`turns.resumed_from` 写上一环 turn；引擎支持从断开步骤起跑（四段拼接的用户输入取本次新输入，上一步骤输出取进入断开步骤那条规则的来源 job 输出，额外补充的信息按声明的 key 取链上的继承值）；产物跨 turn 继承与 append 的累积范围修订为「本接续链内」；Task #235 扩展：parallel 分流轮中断后按断开步骤组全分支接续（计划携带 extra starts，引擎逐分支重入原波），parallel+resume 的静态校验禁令解除 |
| Q1 | **schema v6：新增 queued_tasks 表** | 会话内任务排队队列的存储层（纯新增表，不碰存量数据）；`ids.py` 加 `new_queue_id`（qu_ 前缀）；store 加排队 CRUD（FIFO：created_at + rowid 稳定序）与级联删除扩展 |
| Q2 | **发布入口拆无锁内核（行为保持）** | `open_turn` / `publish_orchestrated_turn` 拆出 `_open_turn_locked` / `_publish_orchestrated_locked`（公开方法取 D13 锁后调用，登记逻辑逐字迁移）；内核支持预生成 turn_id（dequeue 帧先于 pending 帧）；全量既有测试零修改通过 |
| Q3 | **QueueManager 与调度完整链路** | 新增 `queue_manager.py`（入队 / 排空 / run_now 抢占 / withdraw / 优先标记生命周期 / 出队失败经 create_failed_turn 收尾）；`publish_or_enqueue` 统一发布入口（含「空闲但队列非空」的 FIFO 竞态分支）；`_finalize` 与 `Engine._finalize_turn` 末尾终态钩子；启动排空（server_base_url 就绪后，出队桥接载荷需要它——设计字面为「起监听之前」，实现为 base_url 就绪后的次优位置，语义等价且与锁串行不引入竞态）；DELETE 会话清除优先标记；bus 的 turn_id 改可选（会话作用域 queue 帧扇出） |
| Q4 | **API 与 WS 接线（破坏性变更）** | `api/queue.py`（GET 列表全量无分页 + preferred 合并 / POST run 三形态 202：pending / preempting / failed / DELETE 撤销）；`append_turn` 改走 publish_or_enqueue 双形态响应——**忙时 409 session_busy 改为 202 入队**（api.md §1.2 / §4.2 已标注）；会话详情加 `queued_count`（列表接口不携带，避免恒为 0 的假数据）；provider / workdir 缺省回退与编排步骤 provider 检查保持 API 层 pre-lock 权威路径，入口内解析仅作防御性兜底 |
| P5 | **模板数据流升级：显式命名产物与按批消费（schema v17，破坏性变更）** | 步骤间数据统一走命名产物：删除隐式「上一步骤输出 / 上游步骤输出」段，装配改三段式（用户输入 / 输入信息 / 你要做的事情），extra_inputs 取不到值即省略；每个步骤完成时自动写保留名产物 `<step_id>.response`（条目名禁用 `.response` 后缀）；outputs 条目新增 `consume`（always 缺省 / once——按「首次读取时刻存活的激活集合」定批，并行兄弟与同激活重跑可读、之后新建激活不可见，标记不删行；append+once 攒批一次取走）；jobs 加 `inputs_json` 输入快照；人工等待横幅带输入快照（消费式读取）；静态校验删「路径必经」、保留写入声明存在性；接续重入按快照非消费读取（resume 删除上游重建机制与缺失阻断）；提交端点按声明写 consume。为什么按激活集合而非调度轮编号：串行链路全部步骤共用 wave 0，轮号区分不了循环迭代 |
| #270 | **附加输入顺序与标题** | P5 的产物读取和 consume 行为不变；`extra_inputs` 数组继续作为唯一顺序，新增 `extra_input_titles` 保存每个所选 artifact 的标题。`renderer.render_additional_input` 统一生成 `# Additional Input: <title>`，普通 agent 步骤与子模板追加内容共用该函数；缺失 artifact 整项省略，未配置标题时使用声明 key。`templates.py` 只在写入入口检查标题和映射关系；engine 负责读取内容、保留数组顺序，并把可选的 `prompt_title` 写入 job 与 human 等待快照。历史 prompt 和已保存的子模板调用文本不重新组装；协议全文见 templates.md §3 与 §4.4.2 |
| Q5 | **e2e 四路径与文档同步** | fake_baton_ws 全链路：主路径（入队期间队列 item 为用户原始输入、出队后桥接含上一轮 response_text——get_last_turn 语义经队列透明）/ 抢占（等待 attach 完成后再 run，保证取消走命令路径）/ 撤销（历史无残留）/ 重启（持久化行 + 启动排空；优雅关停期间终态钩子会排空队列，故用持久化行构造确定性场景）；本文与 api.md / README.md 按 §9 演进规划更新 |
| W2 | **会话列表在途摘要（G2）** | `store.list_sessions` 改为每会话关联一条在途 turn：SELECT 列表时用标量子查询（按 created_at 取最新一条，不变量被破坏也不会让会话重复出现破坏分页）带出 `_active_turn_id`，再按 id 集合一次性批量取 turn 行，返回 (会话行, 在途 turn 行或 None)；列表项 `active_turn` 与详情同口径（完整序列化快照，无在途为 null；`queued_count` 仍仅详情携带）；新增 `store.touch_session_activity`，`updated_at`（最近任务活动时间）两个刷新点落在 `_open_turn_locked` / `_publish_orchestrated_locked`（turn 发布）与 `TurnManager._finalize` / `Engine._finalize_turn`（turn 终态），出队失败经 `create_failed_turn` 直接建终态 turn 的路径一并刷新；重命名不刷新（W1 口径不变） |
| P0 / W3 | **附件路径拼接（G3）与 step job prompt_json 形态变更** | 下发侧把 `file://` 附件路径拼成附加说明文本块追加在初始块列表之后（`textutil.append_attachment_hint`，简单 / 编排 / 排队出队共用发布内核，纠正提示与 formatter 不附加；长度保护覆盖 prompt + 附加段合计）；**偏差**：编排 step job 的 `prompt_json` 由提示词纯文本改为下发块列表 JSON（`kind='step'` 统一记加工后的初始块列表，与简单 turn 的隐式 `_main` job 同口径——job 行 = 下发全文；`formatter` 与人工确认节点仍为纯文本，db.py 列注释已写明）；变更理由：job 行须能复现实际下发内容（api.md §10.4 口径），job 全文不进 API 帧、无既有消费方受影响 |
| W4 | **Web 静态托管与开发跨域（G4）** | `--webroot` / `PODIUM_WEBROOT`：推导顺序为显式配置 → `$home/web`（存在）→ 打包内置 web（`podium.spec` 构建时经同名环境变量把前端产物打进二进制，运行时经 `sys._MEIPASS` 自动发现）；都不存在则不挂载 + 启动日志说明（既有部署零影响）；静态通配路由（`/{tail:.*}`）注册在全部 API / WS 路由之后，handler 再显式排除 `/api`、`/ws` 前缀（双保险）；静态资源不鉴权（auth 中间件对 `/api`、`/ws` 之外的路径直接放行）；`--cors-origin` / `PODIUM_CORS_ORIGIN` 缺省关闭，只作用于 `/api/*`（响应含错误形态统一加头，预检 204 在鉴权中间件之前应答）；打包二进制（含打进的前端产物）本地安装验证通过。**更新（2026-10-31，M-5）**：「打包内置 web」一路已移除——`podium.spec` 的 `PODIUM_WEBROOT` 内嵌机制删除，musical 成为与 podium 独立发布、独立安装的产物；PyInstaller 发布形态的界面走 `$PODIUM_HOME/share/web`（安装脚本从包内 `musical/` 目录复制）或显式 `--webroot`，详见 api.md §12.3 |
| W6 | **workdir 文件接口（G6，只读）** | 新增 `api/fs.py`：`GET …/fs`（列目录，含隐藏文件、目录在前同类型按名称排序、单层 2000 条截断标注）与 `GET …/fs/content`（2 MiB 截断 + truncated 标记、前 8 KiB NUL 嗅探二进制、UTF-8 优先解码失败按 latin-1 备用并标注）；路径包含校验统一在 `_resolve_in_root`：根与请求路径都 resolve（跟随符号链接），越界 400 `path_outside_workdir`；不存在 / 类型不符 404、PermissionError 403；鉴权走既有对外中间件（Basic / Token / `?token=`）；workdir 外目标路径（tool_call 场景）服务端一律拒绝，前端置灰另行验证 |
| W7 | **用量与任务耗时统计（G7）** | `api/stats.py` 提供 `GET /api/stats` 只读聚合。`daily_days=7|30` 作用于所有按日期统计的字段；sessions 是请求时的当前状态。token 只累计 complete v2 任务，并分别报告 complete、partial、unavailable、unverified 数量；provider 数值按 job 的实际 provider 汇总。耗时返回完整任务的累计值、每日值、nearest-rank P50/P95 和固定区间分布，同时报告 incomplete、interrupted、unreported 与进行中数量。store 读取任务用量、provider 用量、最终计时摘要和已删除会话的统计记录；窗口筛选在 SQL 中完成，分组与求和在 Python 中完成，不依赖 SQLite JSON 函数。完整字段与等式见 api.md §14。 |
| W8 | **转移记录查询（G8）** | 新增 `GET /api/sessions/{sid}/turns/{tid}/transitions`（只读，`job_transitions` 审计表；条目 `{id, from_job_id, step_id, matched, detail, next_step_id, created_at}`，`detail_json` 解析为对象，matched 为首个命中规则下标、无命中 null）；store 加 `list_job_transitions_page`（id 升序分页 + total），既有全量版 `list_job_transitions_by_turn` 保留给引擎接续用；归属校验同既有嵌套端点（tid 不属于该会话 → 404） |
| W11 | **附件上传与存储生命周期（G11）** | 新增顶层 `uploads.py`（设计树写在 api/uploads.py）：归属重写挂在 turn_manager 的两个发布内核（core 层），放 api 层会造成 core → api 依赖倒挂（与 S3 textutil.py 同因）——存储生命周期与纯函数收在 core 层 `uploads.py`，HTTP 端点在 `api/uploads.py`；`UploadStore.claim` 在查在途之后、插行之前执行（会话忙不搬运文件；暂存缺失不写入任何行，API 层转 400 指名文件）；排队出队复用无锁内核自动获得归属重写（入队记录原始块）；`aiohttp client_max_size` 由默认 1 MiB 提到 50 MiB + 1 MiB（应用级上限，对全部端点生效——常规请求体远小于此，行为不变；api.md §15 已注明）；暂存清理为进程内 asyncio 任务（启动一次 + 每 24 小时），按 upload_id 目录 mtime 判定，无数据库登记；DELETE 会话在 store 级联之外连带移除 `uploads/sessions/<sid>/`（api 层经 config.home 推导，store 保持只碰 SQL） |
| W12 | **musical 接入（/ 前缀改 /web、webroot 查找顺序重构）** | Web 界面由 workspace 成员 musical 提供（React + Vite 构建，产物随 musical 包安装到 `conductor/musical`，经 sys.path 扫描探测发现）；静态通配路由由 `/{tail:.*}` 改为 `/web/{tail:.*}`，`GET /` 由返回 index.html 改为 302 跳 `/web/`，`GET /web`（无尾斜杠）显式注册 302 归一（aiohttp 通配模式要求字面斜杠）；webroot 推导顺序改为 显式 > `$home/share/web`（存在）> musical 探测（第一个含 index.html 的 `conductor/musical`，覆盖可编辑安装 / wheel / PyInstaller 三种形态，删除原 `sys._MEIPASS/web` 特例——`_MEIPASS` 本身在 sys.path 上被探测统一命中）；`podium.spec` datas 目标 `web` → `conductor/musical`（构建时 `PODIUM_WEBROOT` 指向 `musical/src/conductor/musical`）；路由表末尾新增统一 404 兜底通配（静态只挂 /web/ 前缀后根层级未知路径不再落 aiohttp 默认纯文本 404，「统一错误形态」语义保持）；前端 hash 路由（`#/session/:sid`、`#/settings/...`），服务端无需路径回退；api.md §12 已重写。**更新（2026-10-31，M-5）**：musical 探测现仅覆盖可编辑安装与 wheel 安装两种形态（PyInstaller 内嵌已随 `podium.spec` 的 `PODIUM_WEBROOT` 机制一并移除，不再有 `_MEIPASS` 命中），发布安装走 `$PODIUM_HOME/share/web` 或显式 webroot |
| W9 | **服务器终端通道（G9，默认开启）** | 新增顶层 `terminal.py`（PTY 通道与路由同层，WS 模块都在顶层）：`pty.fork()` 建子进程（`$SHELL` 缺省 `/bin/sh`，cwd `$HOME`），非阻塞主 fd 挂 `loop.add_reader` / `add_writer` 双向转发；`TerminalManager` 进程内并发登记（缺省 4，握手 503 `terminal_limit`）；背压不复用 /ws/client 订阅队列——出站独立环形缓冲 1 MiB 丢旧补提示行 + 单次发送 30 秒停滞即断开回收；回收对齐 baton 补充通道收尾规则（关主 fd + SIGHUP/SIGTERM → 3 秒宽限后仍不退出则 SIGKILL，waitpid 在线程执行器收尸）；waitpid 放线程执行器而非 asyncio 子进程监视器（不引入 child watcher 依赖，Python 3.12+ 该 API 已弃用）；macOS / Linux 多线程进程 fork 的弃用警告就地忽略（子进程只做 chdir + execvpe）；单帧上限 16 MiB 适用 §1.4 不另设；Windows 不在本期（非 POSIX 返 501）；鉴权零终端专属代码——auth 中间件对 /ws/* 统一处理；未配置凭证启动时 `_lifecycle` 在既有「鉴权关闭」警告之外追加终端专属风险提示行（告知义务） |
| W10 | **job 纠正提示历史查看（G10）** | `GET …/jobs/{job_id}?include=prompt_history`（对照 tool_calls `?include=raw` 先例，默认不含）：`job_to_api` 加 `include_prompt_history` 开关参数，`prompt_history_json` 解析为字符串数组（一次格式修复重跑 = 一条，按追加顺序），库里 NULL（从未纠正）时为 `[]`；仅 job 详情端点支持，jobs 列表与 WS job 帧不含；改动集中在序列化开关与单端点，无存储变更 |
| W9 修复 | **终端子进程改 login shell 启动（Issue #5）** | `spawn()` exec 的 argv[0] 加前导横杠（`["-" + os.path.basename(shell)]`）——argv[0] 前导横杠是各 shell 共同遵守的 login shell 约定（dash(1) 明述参数 0 以 `-` 开头视为 login shell；bash(1) INVOCATION、zsh(1) 同述），/etc/profile、~/.profile、~/.zprofile 等登录启动文件随之执行，macOS 上 path_helper（/etc/paths）执行后 `$PATH` 与系统终端一致。login / 非 login 是面向用户的可见行为差异：api.md §16 已把 login shell 语义**定稿**写明（补齐设计未覆盖点的语义决定，不是可回退的实现细节）。baton 由 `asyncio.create_subprocess_exec` 拉起，与本问题无关，未改动 |
| ENV-HINT | **执行环境信息块（所有下发 prompt 的隐式追加）** | `renderer.append_environment_hint` 在四个下发构造点（简单 turn 含糖化桥接分支 / 编排 step / formatter / output-submit 修复重跑）统一把环境信息块追加在块列表末尾（附件段之后）：session / turn 标识（编排 job 含「当前步骤」行，provider 取步骤级解析结果）+ 只读 HTTP 查询引导，让底层 agent 能自助回查完整上下文；无开关、baton 纯透传、协议零改动，权威文案与口径见 api.md §10.5。注入一律在 job 行落库之前（job 行 = 下发全文口径不变）；turn 行 / 用户消息 / user_input 事件仍存用户原始输入；重跑的 prompt_history_json 只审计纠正提示原文；编排路径环境块计入 1 MiB 预算（注入在长度检查之前）。**形态对齐**：formatter job 的 `prompt_json` 由纯文本改为下发块列表 JSON（W3 偏差表中「formatter 仍为纯文本」的口径自此作废），人工确认节点仍为纯文本（无 agent，不注入） |

| 关停修复（2026-10-29 问题报告） | **关闭流程重构：on_shutdown 主动断开 + 分段上限 + 总预算强退** | 根因：`/ws/client`、`/ws/terminal` 长连接使 aiohttp `server.shutdown` 两段 60 秒等待叠加（实测 123 秒）。修复：① `create_app` 注册 `on_shutdown` 回调（每步独立异常隔离），按「客户端订阅连接 → 终端会话 → baton 回收与对账 → 残留 baton 连接」顺序主动关闭（关闭码 1001，遍历前做集合快照）；② `AppRunner` 显式 `shutdown_timeout=5`；③ `shutdown_gracefully` 置关停标记（新任务入口全拦截：发布 3 入口 + `resume_orchestrated_turn` 抛 `ServerShuttingDown` → API 503 `server_shutting_down`（append / human-input / queue run 三端点）；`QueueManager.drain_locked` / `run_now` 抑制出队，排队行保留至启动排空）、编排 turn 置 `user_cancel_requested`（引擎不再推进新步骤，终态 cancelled）、对账任务汇合加上限 10 秒；④ `serve()` 总预算 45 秒，超时记 critical 日志后 `os._exit(1)`；⑤ 控制台先打印 `podium stopping`（含在途任务数），`podium stopped` 移到清理完成后。验收：挂 2 个 `/ws/client` 发 SIGTERM 10 秒内退出（修复前 123 秒） |

## 8. 与 baton 的依赖边界

`append_environment_hint` 在每次下发前统一追加英文异步工作执行规则，随后追加
执行环境信息块。简单 turn、编排步骤、formatter 和修复重跑共用这一函数；
baton 原样转发文本块。用户输入保持第一块，job 的 `prompt_json` 保存完整下发
内容，turn 的原始输入不变。执行规则要求主 agent 在当前 turn 内等待自己启动的
异步工作，不改变 baton 的进程生命周期（见 api.md §10.5）。

podium **不 import** baton 包（测试亦不 import——聚合对齐用同源用例数据而非跨包引用）；只 spawn `baton` 可执行文件（`--baton-exec` / `PODIUM_BATON_EXEC` / PATH 查找），交互全部经冻结协议：WS attach / 命令 / 事件 + binding HTTP。baton 侧要求：含 D16 令牌支持（S1 前置合入）、`--agent` 参数（决策 11）与 `--thought-level` 参数（W5；podium 以 `--thought-level=<value>` 等号形式拼接透传发布请求的 `thought_level`，无法生效由 baton 降级 error 事件）。

## 9. 实测记录规范

本节管的是 podium 的实测记录：本文、api.md、templates.md 里写的实测结论按下面
四条来写。baton 的文档里有同一份规范（`baton/docs/providers.md` 的「实测记录
规范」一节），两边要求一致。

- **凡涉及 agent 行为的结论，必须写明被测版本号**；「不存在」要写成「在
  vX.Y.Z 上不存在」。agent 升级常常就改掉这类行为，不带版本号的否定结论会变成
  误导后人的说法——P0 关于「opencode 的提问类工具在 ACP 下不产生反向请求」的
  结论就是这样写进权威文档的，实际只对 v2.0.18 – v2.0.21 成立（v2.0.22 起
  opencode 改走 `elicitation/create` 发提问）；
- 版本之间行为不一致时**按版本分行记录**，不要合并成一行；
- 没有真机数据的结论写「待补验」，并注明补验缺什么条件；
- 依据列里出现「真机触发」时，同一行必须有版本号——「真机触发」只说明「在这个
  版本上跑过」，不说明「在所有版本上都这样」，不写版本号的话，这一档表达的信息
  量和「源码推断」差不了多少。

要写的版本号是**被测 agent 的版本号**；结论同时依赖 baton 的行为时，把 baton 的
版本号一并写上。

## 10. 部署与安装

podium 的正式安装方案（独立安装脚本 + 用户级系统服务 + `share/web` 布局）见
[installer/README.md](../../installer/README.md)；macOS 应用与 DMG 见 [stand/README.md](../../stand/README.md)。本节只摘要与本
文相关的事实；安装脚本不属于 podium 包，§2 模块树不包含它们。

### 10.1 发布包结构

`installer/make-release.sh` 在构建机上把产物组装成自包含发布包（目标机器
不需要 Python / Node / uv）：

```
conductor-<版本>-<平台>-<架构>/
├── podium / baton       # PyInstaller onedir 应用目录（可执行文件在目录内部；内部仍内置一份 web 资产）
├── web/                 # web 资产外置一份（musical 构建产物 + 版本标记）
├── install.sh / uninstall.sh    # macOS / Linux
│                        # （Windows 包内为 install.ps1 / uninstall.ps1 / podium-start.ps1）
└── README.txt           # 三步上手：解压 → 安装 → 打开 http://127.0.0.1:4099/web/
```

### 10.2 安装后的目录布局

```
~/.local/bin/podium、baton        # 安装脚本部署的二进制（覆盖前留 .old 可回退）
$PODIUM_HOME（默认 ~/.conductor/podium）
├── podium.db / logs/ / uploads/  # 运行数据（与本地开发共用同一套）
├── share/web/                    # 安装时复制的 web 资产（podium 管理，升级覆盖刷新）
└── podium.env / podium-start.ps1 # 凭证文件与 Windows 启动器（按平台生成）
```

服务配置显式传 `--webroot <home>/share/web`；即使服务配置丢了该参数，webroot
自动查找顺序（显式 > `$home/share/web` > musical 探测）也能命中。本地开发
（`uv run podium serve`）不建 `share/web`，自动走到 musical 探测一级，开发
与安装两种形态互不干扰。

### 10.3 三平台用户级服务矩阵

| 项目 | macOS | Linux | Windows |
| --- | --- | --- | --- |
| 服务载体 | LaunchAgent | systemd 用户单元 | 计划任务（登录时触发，隐藏窗口） |
| 服务名 | `org.example.conductor.podium` | `podium.service` | `ConductorPodium` |
| 配置文件 | `~/Library/LaunchAgents/org.example.conductor.podium.plist`（0600，凭证内嵌 EnvironmentVariables） | `~/.config/systemd/user/podium.service` + `<home>/podium.env`（0600，凭证） | 任务定义 + `<home>\podium.env`（ACL 限当前用户）+ `<home>\podium-start.ps1`（启动器） |
| 开机自启 / 崩溃重启 | RunAtLoad / KeepAlive | default.target / Restart=on-failure | ONLOGON / 不支持自动重启（文档写明限制） |
| 凭证是否进进程命令行 | 否（三平台统一：启动命令只有 --home / --webroot / --port） | 否 | 否 |

服务方式启动的进程不读 `~/.profile`（依据
[baton/docs/providers.md](../../baton/docs/providers.md) 的服务环境约束），
服务配置写入安装时的 PATH 快照并显式指定 `PODIUM_BATON_EXEC` 绝对路径。
安装参数表、升级与卸载流程、Windows 无自动重启与无优雅停止信号的限制、
Linux linger 开启方法等细节见 `installer/README.md`。

### 10.4 installer/ 职责

- `install.sh` / `install.ps1`：环境检查（端口占用身份判定，区分自身服务
  与外来进程）→ 二进制部署 → 数据目录初始化 → web 资产复制 → 凭证载体
  生成 → 服务配置生成与注册 → 注册后健康检查，共八步；幂等可重跑，兼作
  升级手段；
- `uninstall.sh` / `uninstall.ps1`：对称清理（停止注销服务、删配置）；数据
  目录默认保留，`--purge` 二次确认后删除；
- `make-release.sh`：从构建产物组装发布包（§10.1）。

## 11. 远程访问连接器（work item 288）

podium 可以选择接入 conductor 总代理服务：同一账号在 conductor 网站 /
iOS 登录后，经 conductor 转发访问这台 podium。**默认完全关闭**——不启用
时 podium 与原先行为完全一致，不需要任何账号。conductor 侧的权威协议
（账号 API、数据库、隧道与帧格式、错误与安全规则）见
[`conductor/docs/api.md`](../../conductor/docs/api.md)；本机管理接口的
接口定义见 api.md §22。

### 11.1 模块与职责

代码位于 `src/podium/remote/`（路由装配见 server.py，应用键
`KEY_REMOTE`）：

| 模块 | 职责 |
| --- | --- |
| `settings.py` | 持久化 `<home>/remote.json`：`remote_enabled` / `conductor_url` / `device_id` / `service_id` / `account_email`；**不含令牌**；原子写、0600 |
| `credentials.py` | 设备令牌存储：macOS 走登录 Keychain（`security` 命令），其他平台为 `<home>/remote-credentials.json`（0600）；以数据目录为键，多实例互不共享 |
| `protocol.py` | `/connect/v1` 二进制帧编解码（4 字节大端头长 + JSON 头 + 数据区）、请求 / 响应头白名单、代理路径规则（见 §11.3） |
| `connector.py` | 出站隧道会话与重连循环；HTTP / WebSocket 转发到本机 |
| `manager.py` | 账号状态机：设备授权轮询、授权写入持久化设置、退出登录、隧道起停、`connection_status` 推导 |
| `api.py` | 本机管理端点 `/api/conductor/*`（api.md §22）+ 回环守卫中间件 |

### 11.2 连接与生命周期

- 仅当 `remote_enabled=true` 且已持有设备授权时，podium **主动**向
  `wss://{conductor}/connect/v1` 发起 WebSocket（`Authorization: Bearer
  <设备令牌>`）；握手后发送 `hello`（携带本机 WebSocket 单消息上限），收到
  `ready` 才开始接收代理请求。双方每 20 秒 ping；断线按
  1/2/4/8/16/30 秒 + 随机抖动重连，**断线不影响本地 API**。
- 登录走浏览器设备授权：本机接口发起 → 用户在已登录 conductor 的浏览器
  确认 → podium 轮询拿批准载荷（设备 id / 服务 id / 设备令牌 / 账号邮箱）
  写入持久化设置。授权载荷只消费一次；丢失响应时用户重新发起。
- conductor 在握手时回答 401（设备被删除 / 令牌撤销）→ podium 清除本机
  授权并回到 `login_required`。退出登录：先由 conductor 确认删除设备与
  服务，再清除本机状态；conductor 不可达时保留授权（503）供重试。
- 持久化设置跨重启恢复：升级重启后用原设备令牌重连，服务编号不变。

### 11.3 转发规则（连接器侧执行的部分）

- 只转发 `/api/*` 公共路径（排除 `/api/internal/*` 与本机
  `/api/conductor/*`）、`/web/*` 静态文件（仅 GET/HEAD）、`/ws/client` 与
  `/ws/terminal` 两条 WebSocket；路径含反斜杠、空段（`//`）、`.` / `..`
  段一律拒绝；conductor 侧另有解码前（原始路径）的同名检查，两侧共同执行
  设计文档 §4 的路径规则。
- 本机目标固定为 `http://127.0.0.1:{port}`；请求头只带白名单头 + 连接器
  设置的本地 Basic / API Token + 强制 `Accept-Encoding: identity`，远端
  传来的 Host / Cookie / Authorization / 转发头一律丢弃，查询串中的
  `token` 参数（含按百分号编码写成该名的参数）删除、其余参数保持原顺序
  （§7.2，远程凭证不得以查询参数进入本机）；响应头按白名单透传
  （`X-Podium-Cache` 等保留，`Set-Cookie` / 连接级头丢弃），`Location`
  先把指向本机的绝对 URL 改写为本地相对路径（conductor 侧再加 `/p/{服务}` 前缀）。
  本机响应保持原样转发：客户端不自动解压响应体（原始字节与
  `Content-Encoding` 头一起走），也不跟随 3xx 重定向（状态与 `Location`
  原样进入 `response_start`）。
- HTTP 请求 / 响应体分块传输（单帧 ≤ 1 MiB）。连接器本机侧每个请求每
  方向排队上限 8 MiB（到顶先暂停读本机，回落到 4 MiB 以下恢复）——这是
  连接器自身的内存保护；远程客户端停止消费时由 conductor 放弃该请求流并
  以 `cancel` 通知连接器停止发送（conductor 不暂停隧道读取），持续读取的
  下载不受响应体总量限制。WebSocket 整消息逐条转发（每帧恰一条客户端
  消息，方向内严格保序，写完才读下一条）。
- 请求级失败以 `error` 帧上报（`upstream_error` / `protocol_error` /
  `upstream_timeout`），conductor 映射为对应 HTTP 状态；帧协议违约关闭
  整条会话并进入重连。空闲超时（每阶段 120 秒）由 conductor 执行，
  以 `cancel` 通知连接器中止本机请求。

### 11.4 与本地安全模型的关系

远程身份在 conductor 校验（网站会话 / iOS 令牌），podium 保留原有本地
认证策略；连接器对本机请求附加的只是 podium 自己的 Basic / API Token
（未配置则不带）。本机管理端点在通用凭证认证**之前**做回环来源检查
（中间件链第一位），来自外网的请求即使凭证正确也被拒绝；
`/api/conductor/*` 永远不会经隧道转发回本机（代理排除 + 连接器路径
校验双重排除）。
