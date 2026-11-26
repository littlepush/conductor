# podium API 手册（S6 定稿）

| 项目 | 内容 |
| --- | --- |
| 文档状态 | 定稿（**podium API 的唯一权威源**，自 S6 起接替设计文档 §8）；2026-10-17 更新：发布参数新增 `thought_level`（W5）；2026-10-26 更新：会话内任务排队队列（queued tasks，§4.2h）——**破坏性变更：忙时 POST turns 由 409 改为 202 入队**；2026-10-26 更新：新增会话重命名 `PATCH /api/sessions/{sid}`（§4.3），并约定 `sessions.updated_at` 口径（最近任务活动时间，重命名不刷新）；2026-10-26 更新：会话列表项新增 `active_turn`（在途 turn 快照，§4.3，G2）；2026-10-27 更新：新增服务器终端通道 `WS /ws/terminal`（§16，G9）；2026-10-29 更新：会话对象（列表与详情同口径）新增 `last_turn_status`（该会话最新 turn 的状态，§4.3，Issue #12）；2026-10-31 更新：§12 同步 musical 独立成包——podium.spec 内嵌机制移除，sys.path 探测只剩开发工作区与 wheel 安装两种形态；2026-11-03 更新：会话列表 `GET /api/sessions` 新增 `?q=` 服务端全局搜索（title / session_id 子串匹配，§4.3）；同日更新：删除会话不再回收统计——统计列先归档进 `stats_*_archive`（schema v10，§4.4 / §14.1）；2026-11-04 更新：新增已打开会话清单 `GET/POST/DELETE /api/opened-sessions`（§4.6，schema v11）——侧栏「已打开」清单跟服务端走，任何浏览器连到本 podium 看到同一份清单；2026-11-06 更新：会话标题动态更新——baton 新事件 `session_title` 落库 + §7 新增 `S→C session_title` 专用帧（会话作用域，标题实际变更才发）；sessions 表新增 `title_source`（schema v12：derived / user / provider），手动改名置 `user`、此后 agent 侧标题不再覆盖（§4.3）；同日更新：会话对象（列表与详情同口径）新增 `last_turn_created_at`（该会话最新一条 turn 的发布时刻，turn 结束不刷新，§4.3）——Web 界面侧栏按它做「最后输入时间」排序；2026-11-06 更新：新会话标题可选由自建 LLM 端点生成（配置文件 `$PODIUM_HOME/llm.json`，每次创建会话时重新读取，改完即对下一个新会话生效、无需重启，§4.1）；`title_source` 新增 `llm` 取值与到达顺序口径——provider 标题为主：provider 先到则 LLM 结果丢弃、LLM 先到则 provider 后到仍覆盖（§4.3）；§7 `session_title` 帧的 `source` 增加 `llm`；2026-11-07 更新：新增新建会话的上次选择记忆 `GET /api/last-selected`（§4.7，schema v15）——`POST /api/sessions` 成功时自动记录 provider / agent / thought_level / model / conductor_template，任何浏览器连到本 podium 看到同一份记忆 |2026-11-08 更新：会话对象（列表与详情同口径）新增 `waiting_human`（在途 turn 有 waiting_human 的 step job 时为 true，§4.3）——等待人工是 job 级状态、turn 行在等待期间保持 running，状态列读不出等待；前端侧栏等待圆环以它为服务端读数；2026-11-08 更新：多端会话列表实时同步——/ws/client 新增服务器作用域订阅（subscribe 三选一，`scope:"server"`）与 `sessions_changed` / `opened_sessions_changed` 两个 S→C 通知帧（§7）；手动改名成功后补发 `session_title` 帧（source 增加 `user` 取值，§4.3）；已打开清单的登记 / 移除广播 `opened_sessions_changed` 帧（§4.6）；2026-11-09 更新：所有下发给 agent 的 prompt 末尾统一隐式追加执行环境信息块（session / turn /（编排 job）步骤标识 + 只读 HTTP 查询引导，无开关，§10.5）；formatter job 的 `prompt_json` 由纯文本对齐为下发块列表 JSON（§10.5 存储口径） ；| 文档状态 | 定稿（**podium API 的唯一权威源**，自 S6 起接替设计文档 §8）；2026-10-17 更新：发布参数新增 `thought_level`（W5）；2026-10-26 更新：会话内任务排队队列（queued tasks，§4.2h）——**破坏性变更：忙时 POST turns 由 409 改为 202 入队**；2026-10-26 更新：新增会话重命名 `PATCH /api/sessions/{sid}`（§4.3），并约定 `sessions.updated_at` 口径（最近任务活动时间，重命名不刷新）；2026-10-26 更新：会话列表项新增 `active_turn`（在途 turn 快照，§4.3，G2）；2026-10-27 更新：新增服务器终端通道 `WS /ws/terminal`（§16，G9）；2026-10-29 更新：会话对象（列表与详情同口径）新增 `last_turn_status`（该会话最新 turn 的状态，§4.3，Issue #12）；2026-10-31 更新：§12 同步 musical 独立成包——podium.spec 内嵌机制移除，sys.path 探测只剩开发工作区与 wheel 安装两种形态；2026-11-03 更新：会话列表 `GET /api/sessions` 新增 `?q=` 服务端全局搜索（title / session_id 子串匹配，§4.3）；同日更新：删除会话不再回收统计——统计列先归档进 `stats_*_archive`（schema v10，§4.4 / §14.1）；2026-11-04 更新：新增已打开会话清单 `GET/POST/DELETE /api/opened-sessions`（§4.6，schema v11）——侧栏「已打开」清单跟服务端走，任何浏览器连到本 podium 看到同一份清单；2026-11-06 更新：会话标题动态更新——baton 新事件 `session_title` 落库 + §7 新增 `S→C session_title` 专用帧（会话作用域，标题实际变更才发）；sessions 表新增 `title_source`（schema v12：derived / user / provider），手动改名置 `user`、此后 agent 侧标题不再覆盖（§4.3）；同日更新：会话对象（列表与详情同口径）新增 `last_turn_created_at`（该会话最新一条 turn 的发布时刻，turn 结束不刷新，§4.3）——Web 界面侧栏按它做「最后输入时间」排序；2026-11-06 更新：新会话标题可选由自建 LLM 端点生成（配置文件 `$PODIUM_HOME/llm.json`，每次创建会话时重新读取，改完即对下一个新会话生效、无需重启，§4.1）；`title_source` 新增 `llm` 取值与到达顺序口径——provider 标题为主：provider 先到则 LLM 结果丢弃、LLM 先到则 provider 后到仍覆盖（§4.3）；§7 `session_title` 帧的 `source` 增加 `llm`；2026-11-07 更新：新增新建会话的上次选择记忆 `GET /api/last-selected`（§4.7，schema v15）——`POST /api/sessions` 成功时自动记录 provider / agent / thought_level / model / conductor_template，任何浏览器连到本 podium 看到同一份记忆 |2026-11-08 更新：会话对象（列表与详情同口径）新增 `waiting_human`（在途 turn 有 waiting_human 的 step job 时为 true，§4.3）——等待人工是 job 级状态、turn 行在等待期间保持 running，状态列读不出等待；前端侧栏等待圆环以它为服务端读数；2026-11-08 更新：多端会话列表实时同步——/ws/client 新增服务器作用域订阅（subscribe 三选一，`scope:"server"`）与 `sessions_changed` / `opened_sessions_changed` 两个 S→C 通知帧（§7）；手动改名成功后补发 `session_title` 帧（source 增加 `user` 取值，§4.3）；已打开清单的登记 / 移除广播 `opened_sessions_changed` 帧（§4.6） |；2026-11-09 更新：**删除模板版本号**（musical Issue #82）——不做模板版本切换 / 历史变更记录，version 没有消费方：模板对象与全部 CRUD 响应不再含 `version`（§11），编排 turn 快照标识 `conductor_template` 简化为 `{name}`（§4.2），编排身份改为模板名 + entry provider（§4.11.3，模板覆盖更新后不再触发桥接、对话槽位自然续接），schema v17 迁移删除 templates.version 列（turns / jobs / queued_tasks 的 template_version 列保留为废弃占位，不再读写） |；2026-11-09 更新：**编排步骤支持步骤级 model**（musical Issue #79，补齐「模型选择由步骤配置承载」的实现通道）——模板 DSL 步骤新增 `model` 键（字符串 / null，agent 步骤可选，human 步骤禁止声明），值原样透传 baton `--model=`，缺省（null / 缺键）= provider 自身缺省行为；musical 检查面板 Target 区新增 Model 下拉；2026-11-09 更新：新增模板校验接口 `POST /api/templates/validate`（§11.4，模板校验单点化，musical Issue #92）——与保存完全同一套检查（共享检查序列）、不保存、不做重名检查，musical 模板编辑器以此替代前端本地校验实现；`warnings` 扩展两条全量提示（entry 不可达步骤、有出向规则但缺 otherwise/always，§11 前言） | | |；2026-11-09 更新：**新增模板画布资源**（模板画布优化，schema v18）——画布形态（节点位置 / 视口 / 连线连接点与走向偏移）独立于规则体持久化（`template_canvas` 表，api.md §11.4），`GET/PUT /api/templates/{name}/canvas`（404 区分 `canvas_not_found` 与 `not_found`，结构违例 400 `canvas_invalid`），`DELETE /api/templates/{name}` 同事务级联删除画布记录 |；2026-11-11 更新（Issue #120 人工应答留痕）：`agent_question` 路径的 human-input 提交成功后，答案全文物化为归因于等待 job 的消息（role=user / origin=human，内容为逐问「小标题：选择「…」，补充「…」」拼装，decline 为固定自动回复文本），并即时广播 `message` 帧；baton 的 §7.1.7 接续原文 chunk（`human_input` 标记）在该提交已物化时不再重复落库与转发（podium 摄取处判内存标记，等待期重启丢失标记时退化成两条记录）。此前该路径不物化消息——消息区域看不到用户交了什么；2026-11-11 更新：会话对象（列表与详情同口径）新增 `first_template_name`（该会话第一个 turn 的模板名，无则 null，§4.3，Issue #115）——模板模式会话 `default_provider` 为 null（模板模式锁死服务商选择，创建请求不带 provider 且该列只在创建时写入），前端侧栏元信息行首段以它作为回退展示 |；2026-11-12 更新（协议 v4，GitLab #151）：turn 详情删除 `deliverables` 字段（deliverables 从模板协议废除，artifacts 池直接可消费）；模板 DSL 的 v4 变更（路由单表挂步骤 + routingCondition 合取、内置条目 `<step_id>.step_response`、origin / 条目级 via / deliverables 删除、detector 布尔条目 loop）见 templates.md——模板 CRUD 接口形态不变；human-input `declared` 路径行为不变；；2026-11-11 更新：**新增自定义皮肤库**（musical Issue #123，schema v19）——外观页自定义皮肤跟服务端走：`GET/POST /api/custom-skins`、`PUT/DELETE /api/custom-skins/{id}` 四端点（§4.8，错误码新增 400 `skin_invalid` / 409 `skin_exists`），`custom_skins` 表存 16 个颜色变量的完整快照 JSON；§7 新增服务器作用域 S→C `custom_skins_changed` 通知帧（不带条目快照，客户端重拉为准）；皮肤文件导入 / 导出为纯前端能力，不涉及本手册接口；2026-11-13 更新（Issue #158）：模板 DSL 路由规则新增 `reset` 声明（loop_count_detector 计数重置，规则见 templates.md §4.4）——保存与 POST /api/templates/validate 的共享校验序列同步拒收非法声明（非布尔 / 非单目标 / 指向 end / 与 continue 组合 / 目标不是任何 detector 的 watch），warnings 新增 detector 判 false 回 watch 且 limit ≥ 2 时恒判 false 的提示 2026-11-13 更新（Issue #178 provider 可用性实时同步）：podium 新增后台定期探测（30 秒一轮，spawn baton `providers list --json` 纯本地探测）——任一 provider 可用性翻转时广播 §7 的 `providers_changed` 帧并失效对应 metadata 快照（下次 `GET /api/metadata` 强制重采），前端 provider / model 下拉对「后装 provider」秒级可选  | | |2026-11-13 更新（Issue #184 metadata 异步增量采集）：`GET /api/providers/metadata` 改为缓存拼装（stale-while-revalidate，永不现场采集）——响应头 `X-Podium-Cache` 取值改为 hit / stale / empty，响应体恒带 `collecting` 名单，`refresh=true` 改为异步强刷（立即返回旧值，后台重采）；§7 新增 S→C `metadata_updated` 帧（单 provider 重采落库即发）；缓存软 TTL 300→3600 秒，后台调度四层（启动预热 / 小时巡检 / 翻转单点重采 / 手动强刷）+ 失败退避；providers_changed 翻转不再删除快照行；metadata 系 502 错误码收窄为仅单 provider 接口（全量接口恒 200）；旧全量缓存行退役（启动清理，新增 baton 版本行 `__version__`）；2026-11-14 更新（Issue #201 校验只在写入时做）：**破坏性变更**——agent 步骤 `provider` 由「可省略（回退会话缺省值）」改为**模板保存时必填**（§11，非法模板拒绝写入数据库）；发布路径（POST /api/sessions、POST turns，含忙时入队）**不再校验模板步骤**，删除「仍缺 → 400 指名步骤」「缺 provider 且会话无缺省 → 400」两条语义（模板查无仍是 404）；引擎步骤级与 formatter 的会话缺省 provider 回退同步删除，存量旧模板步骤缺 provider 时该步骤执行以 `provider_missing` 失败（执行结果，不是校验）；2026-11-14 更新（Issue #204，人工步骤提交语义对齐协议）：human-input `declared` 路径提交体改为**二选一**——声明 enum 输出条目的步骤只收 `{verdict}`（必填且 ∈ 枚举，带非空 `text` → 400），未声明的步骤只收 `{text}`（必填非空，带 `verdict` → 400，原规则不变）；提交成功的物化消息内容改为「所交内容」（enum 步骤物化 verdict 值、无 enum 步骤物化 text 全文），`step_response` 内置条目与时间线回显统一取物化消息——原「text 恒必填 + 契约步骤 text/verdict 双必填」是 C5 实现对协议意图的偏离，本次回归（破坏性变更：契约步骤旧提交体 `{text, verdict}` 会被 400 拒收，musical 前端同批改造） |；2026-11-14 更新（多 provider 候选，agent 步骤顺序切换）：模板 DSL agent 步骤新增 `providers` 候选列表（与四个单字段互斥，字段规则与运行语义见 templates.md §2.3）——保存与 `POST /api/templates/validate` 共享同一套写入校验（非空数组、逐项四键、provider 非空且同步骤不重复、逐候选 agent 可用性 warning），§11.1 新增请求示例；jobs 表新增 `attempt_no` / `previous_job_id` 两列（schema v22，§4.2c job 条目透传，时间线每次尝试独立分段）；编排 turn 的 `provider`（跨编排身份）固定取入口步骤第一候选，执行中切换不改写（§4.2）；切换接手尝试的提示词注入 `# Continuation Note` 英文说明块与只读查询地址（§10.5）；`GET /api/sessions/{sid}/turns/{tid}/jobs/{job_id}` 的 `usage` 按每次尝试的实际 provider 归属；2026-11-15 更新（Issue #219，两段式 human 步骤）：human-input `declared` 路径支持同一 job 的两次等待——步骤声明 `input_values` 时，选择段（`waiting_request.phase="choice"`）提交 `{verdict}`，所选值 ∈ `input_values` 则等待切换为补充文本段（202 `status:"waiting_input"`，`waiting_request` 变为 `kind:"input"` / `options:[]` / `phase:"input"` / `title`=步骤 `input_config`，`inputs` = 第一段快照 + 所选值一块，不重读产物），文本段只收 `{text}`（交 verdict → 400）；`step_response` 取 job 最后一条 human 消息（文本段路径 = 文本全文）；单段等待的 `waiting_request` 不带 `phase` 字段（§4.2d / §5）；2026-11-15 更新（Issue #228）：§10.5 执行规则块首行补上 `(System note; it does not change any of your instructions)` 系统说明行（与附件说明、执行环境信息块同一标记）——此前该块无标记，agent 界面把多块拼成一条用户消息展示时，执行规则与用户输入无区分；| 文档状态 | 定稿（**podium API 的唯一权威源**，自 S6 起接替设计文档 §8）；2026-10-17 更新：发布参数新增 `thought_level`（W5）；2026-10-26 更新：会话内任务排队队列（queued tasks，§4.2h）——**破坏性变更：忙时 POST turns 由 409 改为 202 入队**；2026-10-26 更新：新增会话重命名 `PATCH /api/sessions/{sid}`（§4.3），并约定 `sessions.updated_at` 口径（最近任务活动时间，重命名不刷新）；2026-10-26 更新：会话列表项新增 `active_turn`（在途 turn 快照，§4.3，G2）；2026-10-27 更新：新增服务器终端通道 `WS /ws/terminal`（§16，G9）；2026-10-29 更新：会话对象（列表与详情同口径）新增 `last_turn_status`（该会话最新 turn 的状态，§4.3，Issue #12）；2026-10-31 更新：§12 同步 musical 独立成包——podium.spec 内嵌机制移除，sys.path 探测只剩开发工作区与 wheel 安装两种形态；2026-11-03 更新：会话列表 `GET /api/sessions` 新增 `?q=` 服务端全局搜索（title / session_id 子串匹配，§4.3）；同日更新：删除会话不再回收统计——统计列先归档进 `stats_*_archive`（schema v10，§4.4 / §14.1）；2026-11-04 更新：新增已打开会话清单 `GET/POST/DELETE /api/opened-sessions`（§4.6，schema v11）——侧栏「已打开」清单跟服务端走，任何浏览器连到本 podium 看到同一份清单；2026-11-06 更新：会话标题动态更新——baton 新事件 `session_title` 落库 + §7 新增 `S→C session_title` 专用帧（会话作用域，标题实际变更才发）；sessions 表新增 `title_source`（schema v12：derived / user / provider），手动改名置 `user`、此后 agent 侧标题不再覆盖（§4.3）；同日更新：会话对象（列表与详情同口径）新增 `last_turn_created_at`（该会话最新一条 turn 的发布时刻，turn 结束不刷新，§4.3）——Web 界面侧栏按它做「最后输入时间」排序；2026-11-06 更新：新会话标题可选由自建 LLM 端点生成（配置文件 `$PODIUM_HOME/llm.json`，每次创建会话时重新读取，改完即对下一个新会话生效、无需重启，§4.1）；`title_source` 新增 `llm` 取值与到达顺序口径——provider 标题为主：provider 先到则 LLM 结果丢弃、LLM 先到则 provider 后到仍覆盖（§4.3）；§7 `session_title` 帧的 `source` 增加 `llm`；2026-11-07 更新：新增新建会话的上次选择记忆 `GET /api/last-selected`（§4.7，schema v15）——`POST /api/sessions` 成功时自动记录 provider / agent / thought_level / model / conductor_template，任何浏览器连到本 podium 看到同一份记忆 |2026-11-08 更新：会话对象（列表与详情同口径）新增 `waiting_human`（在途 turn 有 waiting_human 的 step job 时为 true，§4.3）——等待人工是 job 级状态、turn 行在等待期间保持 running，状态列读不出等待；前端侧栏等待圆环以它为服务端读数；2026-11-08 更新：多端会话列表实时同步——/ws/client 新增服务器作用域订阅（subscribe 三选一，`scope:"server"`）与 `sessions_changed` / `opened_sessions_changed` 两个 S→C 通知帧（§7）；手动改名成功后补发 `session_title` 帧（source 增加 `user` 取值，§4.3）；已打开清单的登记 / 移除广播 `opened_sessions_changed` 帧（§4.6）；2026-11-09 更新：所有下发给 agent 的 prompt 末尾统一隐式追加执行环境信息块（session / turn /（编排 job）步骤标识 + 只读 HTTP 查询引导，无开关，§10.5）；formatter job 的 `prompt_json` 由纯文本对齐为下发块列表 JSON（§10.5 存储口径） ；| 文档状态 | 定稿（**podium API 的唯一权威源**，自 S6 起接替设计文档 §8）；2026-10-17 更新：发布参数新增 `thought_level`（W5）；2026-10-26 更新：会话内任务排队队列（queued tasks，§4.2h）——**破坏性变更：忙时 POST turns 由 409 改为 202 入队**；2026-10-26 更新：新增会话重命名 `PATCH /api/sessions/{sid}`（§4.3），并约定 `sessions.updated_at` 口径（最近任务活动时间，重命名不刷新）；2026-10-26 更新：会话列表项新增 `active_turn`（在途 turn 快照，§4.3，G2）；2026-10-27 更新：新增服务器终端通道 `WS /ws/terminal`（§16，G9）；2026-10-29 更新：会话对象（列表与详情同口径）新增 `last_turn_status`（该会话最新 turn 的状态，§4.3，Issue #12）；2026-10-31 更新：§12 同步 musical 独立成包——podium.spec 内嵌机制移除，sys.path 探测只剩开发工作区与 wheel 安装两种形态；2026-11-03 更新：会话列表 `GET /api/sessions` 新增 `?q=` 服务端全局搜索（title / session_id 子串匹配，§4.3）；同日更新：删除会话不再回收统计——统计列先归档进 `stats_*_archive`（schema v10，§4.4 / §14.1）；2026-11-04 更新：新增已打开会话清单 `GET/POST/DELETE /api/opened-sessions`（§4.6，schema v11）——侧栏「已打开」清单跟服务端走，任何浏览器连到本 podium 看到同一份清单；2026-11-06 更新：会话标题动态更新——baton 新事件 `session_title` 落库 + §7 新增 `S→C session_title` 专用帧（会话作用域，标题实际变更才发）；sessions 表新增 `title_source`（schema v12：derived / user / provider），手动改名置 `user`、此后 agent 侧标题不再覆盖（§4.3）；同日更新：会话对象（列表与详情同口径）新增 `last_turn_created_at`（该会话最新一条 turn 的发布时刻，turn 结束不刷新，§4.3）——Web 界面侧栏按它做「最后输入时间」排序；2026-11-06 更新：新会话标题可选由自建 LLM 端点生成（配置文件 `$PODIUM_HOME/llm.json`，每次创建会话时重新读取，改完即对下一个新会话生效、无需重启，§4.1）；`title_source` 新增 `llm` 取值与到达顺序口径——provider 标题为主：provider 先到则 LLM 结果丢弃、LLM 先到则 provider 后到仍覆盖（§4.3）；§7 `session_title` 帧的 `source` 增加 `llm`；2026-11-07 更新：新增新建会话的上次选择记忆 `GET /api/last-selected`（§4.7，schema v15）——`POST /api/sessions` 成功时自动记录 provider / agent / thought_level / model / conductor_template，任何浏览器连到本 podium 看到同一份记忆 |2026-11-08 更新：会话对象（列表与详情同口径）新增 `waiting_human`（在途 turn 有 waiting_human 的 step job 时为 true，§4.3）——等待人工是 job 级状态、turn 行在等待期间保持 running，状态列读不出等待；前端侧栏等待圆环以它为服务端读数；2026-11-08 更新：多端会话列表实时同步——/ws/client 新增服务器作用域订阅（subscribe 三选一，`scope:"server"`）与 `sessions_changed` / `opened_sessions_changed` 两个 S→C 通知帧（§7）；手动改名成功后补发 `session_title` 帧（source 增加 `user` 取值，§4.3）；已打开清单的登记 / 移除广播 `opened_sessions_changed` 帧（§4.6） |；2026-11-09 更新：**删除模板版本号**（musical Issue #82）——不做模板版本切换 / 历史变更记录，version 没有消费方：模板对象与全部 CRUD 响应不再含 `version`（§11），编排 turn 快照标识 `conductor_template` 简化为 `{name}`（§4.2），编排身份改为模板名 + entry provider（§4.11.3，模板覆盖更新后不再触发桥接、对话槽位自然续接），schema v17 迁移删除 templates.version 列（turns / jobs / queued_tasks 的 template_version 列保留为废弃占位，不再读写） |；2026-11-09 更新：**编排步骤支持步骤级 model**（musical Issue #79，补齐「模型选择由步骤配置承载」的实现通道）——模板 DSL 步骤新增 `model` 键（字符串 / null，agent 步骤可选，human 步骤禁止声明），值原样透传 baton `--model=`，缺省（null / 缺键）= provider 自身缺省行为；musical 检查面板 Target 区新增 Model 下拉；2026-11-09 更新：新增模板校验接口 `POST /api/templates/validate`（§11.4，模板校验单点化，musical Issue #92）——与保存完全同一套检查（共享检查序列）、不保存、不做重名检查，musical 模板编辑器以此替代前端本地校验实现；`warnings` 扩展两条全量提示（entry 不可达步骤、有出向规则但缺 otherwise/always，§11 前言） | | |；2026-11-09 更新：**新增模板画布资源**（模板画布优化，schema v18）——画布形态（节点位置 / 视口 / 连线连接点与走向偏移）独立于规则体持久化（`template_canvas` 表，api.md §11.4），`GET/PUT /api/templates/{name}/canvas`（404 区分 `canvas_not_found` 与 `not_found`，结构违例 400 `canvas_invalid`），`DELETE /api/templates/{name}` 同事务级联删除画布记录 |；2026-11-11 更新（Issue #120 人工应答留痕）：`agent_question` 路径的 human-input 提交成功后，答案全文物化为归因于等待 job 的消息（role=user / origin=human，内容为逐问「小标题：选择「…」，补充「…」」拼装，decline 为固定自动回复文本），并即时广播 `message` 帧；baton 的 §7.1.7 接续原文 chunk（`human_input` 标记）在该提交已物化时不再重复落库与转发（podium 摄取处判内存标记，等待期重启丢失标记时退化成两条记录）。此前该路径不物化消息——消息区域看不到用户交了什么；2026-11-11 更新：会话对象（列表与详情同口径）新增 `first_template_name`（该会话第一个 turn 的模板名，无则 null，§4.3，Issue #115）——模板模式会话 `default_provider` 为 null（模板模式锁死服务商选择，创建请求不带 provider 且该列只在创建时写入），前端侧栏元信息行首段以它作为回退展示 |；2026-11-12 更新（协议 v4，GitLab #151）：turn 详情删除 `deliverables` 字段（deliverables 从模板协议废除，artifacts 池直接可消费）；模板 DSL 的 v4 变更（路由单表挂步骤 + routingCondition 合取、内置条目 `<step_id>.step_response`、origin / 条目级 via / deliverables 删除、detector 布尔条目 loop）见 templates.md——模板 CRUD 接口形态不变；human-input `declared` 路径行为不变；；2026-11-11 更新：**新增自定义皮肤库**（musical Issue #123，schema v19）——外观页自定义皮肤跟服务端走：`GET/POST /api/custom-skins`、`PUT/DELETE /api/custom-skins/{id}` 四端点（§4.8，错误码新增 400 `skin_invalid` / 409 `skin_exists`），`custom_skins` 表存 16 个颜色变量的完整快照 JSON；§7 新增服务器作用域 S→C `custom_skins_changed` 通知帧（不带条目快照，客户端重拉为准）；皮肤文件导入 / 导出为纯前端能力，不涉及本手册接口；2026-11-13 更新（Issue #158）：模板 DSL 路由规则新增 `reset` 声明（loop_count_detector 计数重置，规则见 templates.md §4.4）——保存与 POST /api/templates/validate 的共享校验序列同步拒收非法声明（非布尔 / 非单目标 / 指向 end / 与 continue 组合 / 目标不是任何 detector 的 watch），warnings 新增 detector 判 false 回 watch 且 limit ≥ 2 时恒判 false 的提示 2026-11-13 更新（Issue #178 provider 可用性实时同步）：podium 新增后台定期探测（30 秒一轮，spawn baton `providers list --json` 纯本地探测）——任一 provider 可用性翻转时广播 §7 的 `providers_changed` 帧并失效对应 metadata 快照（下次 `GET /api/metadata` 强制重采），前端 provider / model 下拉对「后装 provider」秒级可选  | | |2026-11-13 更新（Issue #184 metadata 异步增量采集）：`GET /api/providers/metadata` 改为缓存拼装（stale-while-revalidate，永不现场采集）——响应头 `X-Podium-Cache` 取值改为 hit / stale / empty，响应体恒带 `collecting` 名单，`refresh=true` 改为异步强刷（立即返回旧值，后台重采）；§7 新增 S→C `metadata_updated` 帧（单 provider 重采落库即发）；缓存软 TTL 300→3600 秒，后台调度四层（启动预热 / 小时巡检 / 翻转单点重采 / 手动强刷）+ 失败退避；providers_changed 翻转不再删除快照行；metadata 系 502 错误码收窄为仅单 provider 接口（全量接口恒 200）；旧全量缓存行退役（启动清理，新增 baton 版本行 `__version__`）；2026-11-14 更新（Issue #201 校验只在写入时做）：**破坏性变更**——agent 步骤 `provider` 由「可省略（回退会话缺省值）」改为**模板保存时必填**（§11，非法模板拒绝写入数据库）；发布路径（POST /api/sessions、POST turns，含忙时入队）**不再校验模板步骤**，删除「仍缺 → 400 指名步骤」「缺 provider 且会话无缺省 → 400」两条语义（模板查无仍是 404）；引擎步骤级与 formatter 的会话缺省 provider 回退同步删除，存量旧模板步骤缺 provider 时该步骤执行以 `provider_missing` 失败（执行结果，不是校验）；2026-11-14 更新（Issue #204，人工步骤提交语义对齐协议）：human-input `declared` 路径提交体改为**二选一**——声明 enum 输出条目的步骤只收 `{verdict}`（必填且 ∈ 枚举，带非空 `text` → 400），未声明的步骤只收 `{text}`（必填非空，带 `verdict` → 400，原规则不变）；提交成功的物化消息内容改为「所交内容」（enum 步骤物化 verdict 值、无 enum 步骤物化 text 全文），`step_response` 内置条目与时间线回显统一取物化消息——原「text 恒必填 + 契约步骤 text/verdict 双必填」是 C5 实现对协议意图的偏离，本次回归（破坏性变更：契约步骤旧提交体 `{text, verdict}` 会被 400 拒收，musical 前端同批改造） ；同日更新：接续支持 parallel 分流轮全分支重入（Task #235）——parallel 模板可声明 on_abnormal_exit=resume，被中断的分流轮恢复时按断开步骤组全分支接续（§4.2g）|；2026-11-14 更新（多 provider 候选，agent 步骤顺序切换）：模板 DSL agent 步骤新增 `providers` 候选列表（与四个单字段互斥，字段规则与运行语义见 templates.md §2.3）——保存与 `POST /api/templates/validate` 共享同一套写入校验（非空数组、逐项四键、provider 非空且同步骤不重复、逐候选 agent 可用性 warning），§11.1 新增请求示例；jobs 表新增 `attempt_no` / `previous_job_id` 两列（schema v22，§4.2c job 条目透传，时间线每次尝试独立分段）；编排 turn 的 `provider`（跨编排身份）固定取入口步骤第一候选，执行中切换不改写（§4.2）；切换接手尝试的提示词注入 `# Continuation Note` 英文说明块与只读查询地址（§10.5）；`GET /api/sessions/{sid}/turns/{tid}/jobs/{job_id}` 的 `usage` 按每次尝试的实际 provider 归属；2026-11-15 更新（Issue #219，两段式 human 步骤）：human-input `declared` 路径支持同一 job 的两次等待——步骤声明 `input_values` 时，选择段（`waiting_request.phase="choice"`）提交 `{verdict}`，所选值 ∈ `input_values` 则等待切换为补充文本段（202 `status:"waiting_input"`，`waiting_request` 变为 `kind:"input"` / `options:[]` / `phase:"input"` / `title`=步骤 `input_config`，`inputs` = 第一段快照 + 所选值一块，不重读产物），文本段只收 `{text}`（交 verdict → 400）；`step_response` 取 job 最后一条 human 消息（文本段路径 = 文本全文）；单段等待的 `waiting_request` 不带 `phase` 字段（§4.2d / §5）；2026-11-15 更新（Issue #225 重启接续）：① 优雅停机不再取消 declared 等待——在途 job 全为 declared 等待的 turn 停机时整体跳过，重启后按 §4.10.3 恢复例外保持等待、人工仍可提交（此前正常重启会把该轮整轮置 cancelled）；② 新增启动自动接续——启动恢复后对每个被重启中断的会话自动发布一条 `continue` 输入（模板 turn 按 `on_abnormal_exit` 接续或从头跑；跳过重新忙碌的会话与已删除模板；`PODIUM_AUTO_CONTINUE` 环境变量关闭，见 §12.1）；③ `waiting_request` 新增 `request_id` 字段（agent 提问等待带 baton 侧请求编号，declared 等待恒为空字符串；客户端以此绑定等待与其 human_request 记录，Issue #226）；2026-11-15 更新（Issue #231 停机写中断不写取消）：优雅停机对非保留 turn（有进程 / agent_question 等待）终态改写 incomplete + error_code=server_restarted（job 同形、等待信息清空），与强杀后重启完全一致——cancelled 只留给用户主动取消；启动自动接续的选取改为「incomplete + server_restarted 且为该会话最新一条 turn」，同时覆盖停机自行写入与恢复写入两种来路，用户已发过新输入的旧中断不再接续；2026-11-20 更新（Issue #276，内置 auto_reply 步骤）：job 条目 `step_type` 新增 `auto_reply` 取值；`execution_summary` 新增 auto_reply 类型（§4.2c-1）；`builtin_completed` 记录新增 auto_reply 类型，`output` 为固定四字段对象——空字符串是已记录的结果、与 null 不同（DSL 全文见 templates.md §4.4.4）；2026-11-20 更新：新增运行期界面目录设置 `GET / PUT /api/settings/webroot`（§12.5，work item #271）——桌面 Settings → Debug 页在进程运行期间临时切换 Web 界面静态目录，两个值只存进程内状态，重启后按启动配置恢复；2026-11-21 更新：job 条目新增 `output_failed`（schema v29，Issue #282）——该步骤 agent 完成后的输出处理没有完成时为 1，agent 自身成功退出不变；接续判断据此不把该 job 当成目标已达成，输出处理失败但推不出接续步骤时返回 409 `resume_unavailable` 而不是静默从入口重跑（§4.2c / §4.2g）；2026-11-21 更新（Issue #281，无浏览器交互 SKILL）：环境信息块（§10.5）在 Server URL 行后新增静态使用说明地址行——agent 按需 `GET /web/conductor-api/SKILL.md` 获取创建子任务会话、读取结果与回答人工请求的使用说明（文件来自 `musical/frontend/public/conductor-api/`，随 musical 构建产物经 `/web/` 静态路由提供，自定义 webroot 无此文件时返回 404）；查询引导改为同时列出只读地址与该 SKILL 地址

| 基地址 | `http://<host>:<port>`，默认 `0.0.0.0:4099` |
| 时间 | 全部 ISO 8601 UTC 毫秒（`2026-10-16T08:30:12.345Z`） |

## 1. 通用约定

### 1.1 鉴权（D5）

| 路径 | 策略 |
| --- | --- |
| `GET /api/health` | **永不鉴权、不限来源** |
| `/ws/baton`、binding（`/sessions/{sid}/providers/{provider}/binding`） | 内部端点：不要求用户凭证，双层防护（见 §2） |
| 其余 `/api/*`、`/ws/client`、`/ws/terminal` | 配置了凭证时要求 **Basic** 或 **API Token**，任一通过即放行；都未配置 → 放行（启动时日志有警告；终端端点在无凭证时另有专属风险警告行，见 §16） |

- Basic：`Authorization: Basic base64(user:password)`（`--auth-user` / `--auth-password` 或 `PODIUM_AUTH_USER` / `PODIUM_AUTH_PASSWORD`）；
- API Token：`Authorization: Bearer <token>`（`--api-token` / `PODIUM_API_TOKEN`）；**WebSocket 浏览器带不了自定义头时，支持 `?token=<api_token>` 查询参数**（该参数不会落进访问日志——访问日志只记方法、路径、状态码、耗时，不含查询串）；
- 鉴权失败：`401 {"error":{"code":"unauthorized","message":…}}`；配置了 Basic 时附带 `WWW-Authenticate: Basic realm="podium"`。

### 1.2 错误形态

```json
{"error": {"code": "…", "message": "…"}}
```

| HTTP | code | 场景 |
| --- | --- | --- |
| 400 | `bad_request` | 参数缺失 / text 与 prompt 同给 / workdir 不存在或为临时目录 / prompt 块白名单 |
| 400 | `path_outside_workdir` | 文件接口请求路径解析后落在会话工作目录之外（只允许工作目录内的相对路径，见 §13） |
| 401 | `unauthorized` | 鉴权失败 |
| 404 | `not_found` | 会话 / turn 不存在、turn_id 归属不符、metadata 无条目 |
| 409 | `session_busy` | **仅删除会话时返回**（会话有在途 turn，先取消再删）；发布 / 追加忙时不再返回此错误——改为入队（§4.2h） |
| 409 | `resume_unavailable` | 原执行快照缺失或无法找到可继续步骤；未创建新 turn，使用新 session 才会启动最新模板 |
| 409 | `turn_not_cancellable` | 取消已终态 turn |
| 502 | `metadata_failed` / `metadata_timeout` / `metadata_unavailable` | metadata 采集失败（**仅单 provider 接口**；全量接口改为缓存拼装恒 200，边界见 §6，Issue #184） |
| 503 | `server_shutting_down` | 服务关停窗口内的发布 / 立刻执行 / 人工接续提交（§4.2 / §4.2h / §5） |
| 403 | `forbidden` | 内部端点非回环来源 / WS 握手令牌缺失或无效 |
| 400 | `template_invalid` | 编排模板静态校验失败（§11，违例说明随 message 返回） |
| 409 | `template_exists` | 创建模板时重名（§11） |
| 400 | `skin_invalid` | 自定义皮肤校验失败：name / base_skin / colors 违例（§4.8，问题随 message 返回） |
| 409 | `skin_exists` | 创建 / 改名自定义皮肤时重名（§4.8） |

### 1.3 分页

列表接口统一 `?limit=`（默认 50，无固定单页上限）与 `?offset=`，响应 `{"items": […], "total": N}`。

### 1.4 WS 帧上限

三个 WebSocket 端点（`/ws/baton`、`/ws/client`、`/ws/terminal`）单帧默认限制
均为 **16 MiB**，由 `PODIUM_WEBSOCKET_MAX_MESSAGE_BYTES` 调整，设为 `0` 可关闭
podium 内的限制。外部代理仍可能限制帧大小。

## 2. 内部端点与安全模型（D15 + D16）

内部端点（`/ws/baton` 与 binding）不要求**用户**凭证，但受双层防护：

1. **D15 回环来源校验**：仅放行 `127.0.0.1` / `::1`。判定**只取传输层对端地址（`request.remote`）**，**不读 `X-Forwarded-For` 等任何请求头**（外部一行即可伪造，信任它则本层形同虚设——有红线回归测试）；IPv4-mapped IPv6 形态（`::ffff:127.0.0.1`，双栈 `--host` 配置下的合法形态）归一化后放行。非回环 → 403。
2. **D16 turn 级令牌**：podium 每 turn spawn baton 时生成一次性随机令牌（256 位熵，不落库不落日志），经环境变量 `BATON_AUTH_TOKEN` 注入。baton 的 WS 握手与 binding 请求以 `Authorization: Bearer <token>` 出示；服务端对在途 turn 令牌全集恒定时间比对（`hmac.compare_digest`），命中即完成「连接 → turn」预关联（attach 校验时再复核 session / provider 一致性）。失败：WS 握手 **403**（baton 视为终态，退出码 3）/ binding **401**。令牌生命周期与 turn 绑定：断线重连同进程同令牌有效，turn 结束即作废。

对外 API 的鉴权（Basic / Token）与内部端点令牌**互不相通**：拿着用户凭证访问内部端点同样被拒。

## 3. 健康检查

```bash
curl http://127.0.0.1:4099/api/health
```

```json
{"status": "ok", "version": "0.1.0", "protocol": 1, "baton_version": "1.0.0"}
```

## 4. 会话与任务（全嵌套范式，评审决策 7-10）

session 是聚合根；turn 的一切读写经 `/api/sessions/{sid}/turns…` 层级导航，**`/api/turns` 路径不存在**（任意 `/api/turns*` → 404）。

### 4.1 创建会话（必带首个 turn）

```bash
curl -X POST http://127.0.0.1:4099/api/sessions \
  -H 'Content-Type: application/json' \
  -d '{"provider": "opencode", "workdir": "/path/to/project", "text": "把安装步骤整理成表格"}'
```

- body：`{provider, workdir, text? | prompt?, agent?, thought_level?, model?}`
  - `provider` / `workdir` 必填（workdir 须为存在的目录，且不能是临时目录——/tmp、$TMPDIR、/var/tmp、$HOME/.agents/tmp/ 与旧版项目下的 .opencode/tmp/ 一律 400，避免一次性目录写进会话缺省值后失效），并成为**会话缺省值**；
  - `text`（便捷字符串）与 `prompt[]`（结构化块，仅允许 `text` / `resource_link`
    两类；`resource_link` 带可选 `name` = 附件原始文件名，网页端发送时由上传
    响应的 `name` 写入（§15）——服务端不校验该字段，旧客户端不带 `name` 照常
    接受，baton 发给 ACP agent 前会从 uri 补文件名）**二选一**，同给 400；
  - 文本允许以 `/技能名` 开头（musical 输入框 `/` 技能选择的产物，用户的原始
    输入）：服务端**原样存储、转发与入队，不做任何解析**；baton 执行期对首个
    text 块开头的分词做成员校验并按 provider 翻译（zcode 改写为 `$技能名`），
    详见 baton 文档 report-protocol-v1.md §3 与 providers.md；
  - `agent` 可选 = metadata 中 **mode 型（primary）条目的 id**（含 `default` 标记者即 provider 默认；补充通道的 subagent 条目 id 传入会被 baton exit 2 拒绝）；省略 = provider 默认，podium 透传不校验；
  - `thought_level` 可选字符串 = provider 的推理力度档位值（合法取值见 metadata
    `thought_levels`）；省略 = 不调整；podium 只校验非空字符串、值内容不校验
    （透传），无法生效时 baton 上报 `thought_level_apply_failed` error 事件降级，
    **turn 不阻断**；
  - `model` 可选字符串（Issue #21）= metadata `models` 条目的 id（
    `provider_id/model_id` 形态）；与 provider / workdir 同列**会话缺省值**（
    `default_model`）；仅对**单一 turn** 生效——本 turn 带 `conductor_template`
    （编排发布）时忽略（编排 turn 的模型选择由步骤配置承载，发布参数不消费），
    取值形态只校验非空字符串、值内容不校验（透传），无法生效时 baton 上报
    `model_apply_failed` error 事件降级，**turn 不阻断**；省略且会话亦无缺省
    值 = 不传，baton 按 provider 自身缺省行为定模型
  - `conductor_template` 可选（C3）= 编排模板名（api.md §11 创建）。出现即本
    turn 为**编排 turn**（`mode=orchestrated`）：`provider` 可省略——agent 步骤
    的 provider 由模板步骤声明（保存时必填校验，Issue #201），发布路径不校验
    模板步骤、步骤也不再回退会话缺省值；发布时对模板做完整快照
    保存到 turn 行（`template_json`，不对接口返回）。快照内的
    `sub_template` 步骤（templates.md §4.4.2）携带内嵌模板副本（引用读取
    与快照写入在同一读事务内完成）；任一名称引用无法解析（被引用模板
    已删除）时拒绝接受任务：`400 template_ref_missing`。异常接续的新
    turn 沿用上一 turn 的原快照，不重新读取模板表。C6 收敛：编排 turn 的
    `provider` 字段统一记录**入口（entry）步骤解析出的 provider**（不再为
    null）；多 provider 候选的入口步骤取**第一个候选**（2026-11-14，
    templates.md §2.3——执行中切换不改变本值，跨编排身份稳定）；simple turn（无 `conductor_template`）实现为糖化的隐式单步模板
    （标识 `__single__:<provider>`，对外行为与既有 single 对话逐字等价）。
    跨编排切换（编排标识变化）时入口 prompt 经**桥接段**获得上一轮交付——
    触发规则与格式见 templates.md「编排切换桥接」。
  - `auto_choose_enabled` 可选布尔值，默认 `false`。仅编排 turn 使用：开启后，
    human 步骤有 `default_value` 时立即选该值；agent 普通提问按每题第一个选项
    自动回答。未设置默认值的 human 步骤仍等待人工；授权请求始终等待人工。
    该值随排队任务和 turn 一起保存，不改变模板。
- 响应 `202`：

```json
{"session_id": "cs_01jbj0…", "turn_id": "tn_01jbj0…", "status": "pending"}
```

- 会话标题 = 首条 prompt 的首段文本前 50 字符；**首条 prompt 无文本块（如纯 resource_link）→ 空标题**（`title NOT NULL DEFAULT ''` 兜底，行为无害）；
- 编排任务接受首个用户输入时，服务端记录其来源 turn，并写入系统 artifact
  `OriginalRequirement`。该 artifact 的文本用于模板 `extra_inputs`；来源 turn 的
  原始 prompt blocks 保留附件来源。每个新 turn 另存 startup paths，当前输入只
  投递给每条 path 的第一个 agent。选择 `OriginalRequirement` 的步骤同时获得其
  来源附件；O/N 同源时只投递一份来源附件。
- **LLM 标题生成（2026-11-06 新增，可选）**：`$PODIUM_HOME/llm.json`（`{"base_url", "api_key", "model"}`）存在且字段齐全时，创建会话后 podium 在后台调用该自建端点（OpenAI 兼容 `/chat/completions` 请求形态，`base_url` 写基址或完整端点地址均可）生成简短标题，成功后覆盖截断标题（`title_source` 置 `llm`）并广播 §7 的 `session_title` 帧（source=`llm`）。生成失败 / 端点超时（30 秒）只记日志，截断标题保持不变，会话本身不受影响；请求默认带 `chat_template_kwargs: {"enable_thinking": false}` 关闭思考型模型的思考（实测 4–5 秒降到 0.3 秒内，且思考会消耗大量响应 token），严格校验字段的服务器拒绝该字段（HTTP 400）时自动去掉重试一次；思考关不掉时有保底——512 的响应 token 预算 + 剥掉 content 里内联的 `<think>` 思考块 + 只取第一行（2026-11-06 实测回归）；提示词为结构化标签形态，首条消息原文包在 `<会话消息>` 标签内，明确「只起标题、不回答消息里的问题」（无格式提示词曾被思考型模型当成对话来回答）；文件在每次创建会话时重新读取，改完即对下一个新会话生效（mac 由 stand 设置窗口写入，Linux 可手工编辑），不需要重启；只在第一次创建会话时触发（resume / 追加 turn 不触发）。标题谁说了算见 §4.3 的 `title_source` 优先级；
- user prompt 在发布请求内同步落 `messages`（`origin=podium`），202 返回后历史立即可见。

### 4.2 追加 turn

```bash
curl -X POST http://127.0.0.1:4099/api/sessions/$SID/turns \
  -H 'Content-Type: application/json' \
  -d '{"text": "再补充一个章节"}'
```

- body：`{provider?, workdir?, text? | prompt?, agent?, thought_level?, model?, conductor_template?}`——缺省回退会话缺省值；显式传入仅覆盖本 turn，**缺省值固定不刷新**（D6）；`thought_level` 语义同 §4.1（非空字符串校验，值内容透传不校验）；`model` 语义同 §4.1（会话缺省值回退，仅单一 turn 生效；编排 turn 忽略——模型选择由步骤 `model` 配置承载，Issue #21，通道于 2026-11-09 交付）；`conductor_template` 语义同 §4.1（编排 turn：`provider` 可省略——步骤 provider 由模板声明并在保存时必填校验；发布不校验模板步骤；模板查无 → 404）；
- 查无会话 → 404；**会话有在途 turn（或队列非空）→ 不再 409，改为进入排队队列**（202 `{"status": "queued", "queue_id": …}`，见 §4.2h）；会话空闲且队列空 → 直接执行，响应 `202 {"turn_id": "…", "status": "pending"}`（双形态响应，§4.2h）；
- **服务关停**：关停窗口内收到发布请求 → 503 `server_shutting_down`（§1.2），不写入排队行。

### 4.2a turn 列表过滤（C3）

```
GET /api/sessions/{sid}/turns?provider=fake     # 按 provider 匹配全部 turn（C6 收敛：编排 turn 统一记 entry provider）
GET /api/sessions/{sid}/turns?mode=orchestrated # 按模式过滤：single | orchestrated（其它值 400；mode 字段已废弃标注，迁移期保留）
```

`?provider=` 与 `?mode=` 可组合使用，语义为 AND（如
`?provider=fake&mode=single` = 该 provider 的单一 turn）。列表项与详情
同口径，同样含 `steps_total`（口径见 §4.2b）。

### 4.2b turn 详情扩展（C3）

`GET /api/sessions/{sid}/turns/{tid}` 在既有字段之上新增：

| 字段 | 说明 |
| --- | --- |
| `mode` | `single` / `orchestrated`（**已废弃标注**：迁移期保留，最终移除——模式区分由编排标识承载） |
| `template_name` | 编排 turn 的模板快照标识（simple turn 实现为糖化隐式模板 `__single__:<provider>`，仅作内部标识，不对接口暴露；`template_version` 随版本号删除废弃，列保留为占位） |
| `provider` | C6 收敛：全部 turn 统一记录 entry 步骤解析出的 provider（编排 turn 不再为 null） |
| `response` | 终态回复（C3）：成功终态按模板 `final_response` 规则计算（缺省 = 最后执行的 step 输出；`{"artifact": key}` = 该产物 content）；失败 / 取消 / 中断终态为 `null` |
| `stop_reason` | turn 结束的原因；`human_request` 是 podium 自己的判定值（agent 提问后按 terminate 收尾，见 templates.md §8.2），agent 自己上报的 stop_reason 是另一个来源；等待期间为空 |
| `error_message` | 失败 / 出错终态的原因文本：baton exit 2（启动自检失败）优先取 stdout 尾巴（baton 把"启动自检失败：<原因>"打在 stdout，Issue #90——此前只读 stderr，启动失败原因全部落空），stdout 为空再取 stderr 尾巴，两路皆空落一句固定说明"baton 退出码 2，未采集到错误输出（stdout / stderr 均为空）"；exit 4（turn 出错）优先取 stdout 尾巴exit 4（turn 出错）优先取 stdout 尾巴（baton 把"agent 会话建立失败：<原因>"打在 stdout，Issue #57——podium 不再把 stdout 设为丢弃），stdout 为空再取 stderr 尾巴（≤4KB，strip 后为空则落一句固定兜底说明"baton 退出码 4，未采集到错误输出（stdout / stderr 均为空）"，不再为 `null`；Issue #49——exit 4 此前全空，界面只能显示 unknown）；其余终态为 `null` |
| `resumed_from` | 接续链上指向的上一环 turn 标识；不是接续出来的 turn 为 `null`（接续判定规则见 §4.2g） |
| `wait_kind` | 等待类型：`declared`（模板声明的人工步骤等待）/ `agent_question`（agent 提问触发的等待）；不在等待中为 `null`（见 §4.2f） |
| `waiting_request` | 等待中的人工请求原文（问题原文与选项）；不在等待中为 `null`（见 §4.2f） |
| `steps_total` | 步骤总数 m（STEP n/m 的分母）：编排 turn = **模板快照 steps 总数**（含未执行步骤，human 步骤计入；序列化时从 template_json 快照求值，无数据库列，模板改版不影响历史 turn）；简单 turn 恒为 `1`。分子 n（不重复的已执行步骤数）由前端从 jobs 计算：仅对顶层 `kind='step'` 的 job 按 `step_id` 去重计数；带 `#` 命名空间的子模板内部步骤不计入分子（formatter job 是步骤的格式化执行，不算独立步骤；同一步骤多次迭代 / 返工只计 1） |
| `usage` | turn 用量汇总（W7）：编排 turn = **各 job 的 usage 键级累加**（含 formatter job；格式修复重跑并入同一 job 行后再汇总）；简单 turn = `turn_finished` 上报值。键集合随 provider 而定：`input_tokens` / `output_tokens` / `cache_read_tokens` / `cache_write_tokens` / `reasoning_output_tokens`（token 数，五类互斥；`cache_read_tokens` 为 2026-11-06 新增键，`cache_write_tokens` / `reasoning_output_tokens` 同日补入）、`used` / `size` / `cost`（上下文占用），agent 不提供时整体为 `null`。TURN 面板的 tokens in / out 直接读本字段（无数据时前端隐藏该两行；汇总口径见 §14） |
| `jobs` | 全部 job 行（`GET …/jobs` 同源；含 step 与 formatter 两类） |

### 4.2c jobs / artifacts 查询（C3）

```
GET /api/sessions/{sid}/turns/{tid}/jobs           # {"items": […], "total": N}，seq 升序
GET /api/sessions/{sid}/turns/{tid}/jobs/{job_id}  # 单个 job（含 kind=step|formatter、format_retry_count、output、usage；?include=prompt_history 附加纠正提示历史，W10）
GET /api/sessions/{sid}/turns/{tid}/jobs/{job_id}/execution-records   # 该 job 的执行记录分页 + legacy（模板执行可见性，见下方「执行记录」条）
GET /api/sessions/{sid}/turns/{tid}/artifacts      # 产物列表（按名排序）
GET /api/sessions/{sid}/turns/{tid}/artifacts/{name}
GET /api/sessions/{sid}/turns/{tid}/transitions    # 转移评估记录（分页，id 升序 = 评估顺序，W8）
```

- job 条目：`{job_id, turn_id, session_id, kind, step_id, iteration, seq, provider, agent, conversation, status, exit_code, error_code, error_message, output, usage, format_retry_count, duration_ms, started_at, finished_at, created_at, inputs, attempt_no, previous_job_id, output_failed}`（`inputs` 是本次装配读到 / 缺失的 key 清单 `[{name, present, prompt_title?}]`；配置了附加输入标题时保存 `prompt_title` 原文，旧记录和未配置标题的条目没有该字段；无装配的 job 为 null）（`prompt_json` / `prompt_history_json` 不返回，复现走库内排障）。`attempt_no` / `previous_job_id`（2026-11-14，多 provider 候选）：agent 步骤切换 provider 后的每次尝试是独立 job 行——`attempt_no` 是本次步骤进入内的尝试序号（1 起计，步骤重入重新从 1 开始），`previous_job_id` 指向本次尝试所接替的那次失败尝试（首尝为 null）；非 agent 步骤的 job 与两列加入前的存量行均为 null，客户端按「null = 非候选尝试」读。`output_failed`（2026-11-21，schema v29，Issue #282）：该步骤 agent 完成后的输出处理（结构化提取 / 结构化产物写入）没有完成时为 1——引擎在失败发生处写入，agent 自身的成功退出（status / exit_code）不变；0 = 未失败，schema v29 前的存量行读 0。该标记是接续判断的依据（§4.2g / templates.md §8.5.2），不是 job 执行失败。**执行可见性字段（2026-11-15）**：`step_type`（`agent` / `human` / `for_each` / `loop_count_detector` / `auto_reply`；job 创建时从 turn 模板快照写入，存量行为 null——读取时由 turn 已存快照推导，仍无证据则 null，客户端显示 `Step` 且不得按 provider 猜类型；formatter job 由 `kind` 标识、优先于本字段）、`execution_revision`（该 job 的最大持久 record_index，无记录为 0）、`input_availability`（`recorded` / `legacy` / `unavailable`）、`execution_summary`（按 `summary.type` 分形的只读事实摘要，见 §4.2c-1）、`execution_data_ready`（布尔值；该 job 已有 `job_status="completed"` 的转移记录时为 true，此记录在该步骤的产物写入后保存）。列表、详情与 WS job 帧同源，前端不得用旧 REST 响应覆盖更高 `execution_revision` 的 job。时间线上每次尝试是独立分段，分段头的 `provider` 即该次尝试的实际执行者；**job 详情例外（W10）**：`GET …/jobs/{job_id}?include=prompt_history`（默认不含）附加 `prompt_history`——`prompt_history_json` 解析为字符串数组（一次格式修复重跑的纠正提示 = 一条，按追加顺序排列），从未纠正（库里 NULL）时为 `[]`；jobs 列表接口与 WS job 帧不含该字段；
- 等待中的 job 另带两个字段：`wait_kind`（等待类型）与 `waiting_request`（等待中的人工请求原文，见 §4.2f）；
- artifact 条目：`{name, job_id, formatted, format, update_mode, consume, version, consumed_at, content, created_at}`（`consume` 是写入方声明的读取行为 always/once；`version` 每次写入都更新；`consumed_at` 只在 once 值已被消费时携带）；
- 转移评估条目：`{id, from_job_id, step_id, matched, detail, next_step_id, created_at}`——`matched` 是首个命中分支的全局扁平下标（无命中为 null）；`detail` 是评估明细对象（v3 起 `{job_status, tables: [{result, branches: [{index, when, to, matched}]}]}`，按表分组逐分支记录，可回答「join 为何不等某条路径」；旧记录的 `rules` 形态读取时原样保留）；
- 归属校验同 §5：tid 不属于该会话 / job 或产物不存在 → 404。

### 4.2c-1 执行摘要与执行记录（模板执行可见性，2026-11-15，schema v23）

模板每个步骤 job 的「到底发生了什么」按事实落库为执行记录（`job_execution_records`
表），并在 job 条目上给出摘要与可用性标记，供前端时间线渲染。读路径只消费已写入
的事实，不做任何校验；形状与引用校验只存在于写入入口——独立入口
`insert_execution_record`，以及几个事务性写入方法（`insert_job` 的 job 行 + 首条
记录同事务、`append_prompt_dispatch_records` 的装配 + 发送记录对、
`complete_human_job` 的完成 + 应答记录、`switch_waiting_human_request` 的两段式
切换记录对），校验通过后经共享的原始插入落行。各入口共同保证：`record_index`
从 1 起严格连续（无空洞），发送动作必须引用同 job 更早的装配记录，人工应答必须
引用同 job 更早的请求且 phase 一致。记录在写入时已定型，端点对旧库（schema v22
前）存量 job 自动降级到 legacy 输入。

```
GET /api/sessions/{sid}/turns/{tid}/jobs/{job_id}/execution-records?after=0&limit=50
→ 200 {"items": […], "next_after": <下一页起点 record_index>,
        "has_more": <同一快照内是否还有更多>, "revision": <快照最大 record_index>,
        "legacy": <legacy 输入对象或 null>}
```

**分页与快照**：`after` 取上一页最后一条的 `record_index`（0 = 从头），`limit` 缺省
50、超过 100 的值收敛到 100，`items` 按 `record_index` 升序。`revision` 与 `has_more`
在同一次读取（同一事务）里得出——`revision` 是该 job 当时的最大持久 record_index
（与 job 条目 `execution_revision` 同源），翻页期间新写入的记录落在快照之后，不会
混进当次分页。`next_after` 在空页时回显请求的 `after`。`job.execution_revision` 是
增量订阅的依据：WS job 帧带来更大的修订号时，客户端按 `after = 已读最大
record_index` 拉增量页即可。

**`input_availability` 三态**：`recorded` = 该 job 有执行记录，输入详情走记录；
`legacy` = 无记录但可从 job 行恢复（见下）；`unavailable` = 两者皆无（如 agent
步骤尚未装配 prompt；formatter 的原始 prompt 落库时嵌了提交凭证、事后不可恢复，
legacy 只给 unavailable 原因、不提供原文）。

**`execution_summary`**（只读事实摘要，`summary.type` 分形）。该字段恒为对象、
不返回 null——至少携带公共字段 `type` 与 `availability`；`type` 无法定型的步骤
（如快照缺失的存量 job）为 `unknown`，只有公共字段。各类型里证据缺失的事实字段
（值本身）一律 null，不用 0 / false 冒充；两个 `*_truncated` 字段例外——它们是
恒为布尔的截断标记，无内容时即 `false`（没有截断发生），是否「无答案」看对应的
preview 值是否为 null。按类型：

- agent / formatter：`latest_prompt_record_index`、`prompt_state`（`prepared` =
  装配待发送；`dispatch_attempted` = 发送动作已发生（≠ provider 收到了）；
  `legacy` = 只有旧库 prompt 落库（可显示历史 prompt）；`unavailable` = 装配证据
  不存在）、`repair_count`（格式修复次数）、`input_count`（装配时齐备的输入数）；
- human：`request_record_index` / `phase` / `request_preview`（+`request_preview_truncated`）、
  `answer_source` / `answer_preview`（+`answer_preview_truncated`，只统计对当前
  问题的应答——两段式切换后旧段的选择不算）、`outcome`（`waiting_choice` /
  `waiting_input` / `answered` / `selected_automatically`（source=default 的自动
  选择）/ `cancelled` / `unavailable`）；
- loop_count_detector：`watch`（被观察步骤的 step_id）、`limit`、`count`、`reached`；
- for_each：`source_name` / `source_version`（清单产物名与快照版本）、`index` /
  `total` / `has_item`（当前项下标从 0 起计，前端显示 +1）；
- auto_reply：`max_reply_count`、`replied_count_before` / `replied_count_after`
  （非负整数或 null）、`auto_reply`（本次路由判断的布尔值或 null）、
  `step_response`（本次输出文本或 null）——事实字段只从保存的
  `builtin_completed` 记录取值；记录缺失时为 null，空字符串仍是已记录的
  结果（达到上限时 `step_response` 为 `""`，与 null 不同）。DSL 见
  [templates.md §4.4.4](templates.md#444-auto_reply-步骤内置自动回复引擎同步求值)。

**记录条目**：`{id, job_id, record_index, record_type, created_at, payload}`，
`record_index` 在 job 内从 1 起单调递增。各 `record_type` 的 payload（写入口定型）：

- `prompt_prepared`：`{purpose: "initial"|"format_retry", blocks: [{type, …}],
    redactions: [对象…]}`——装配好的下发 prompt 的**显示副本**：块文本原样保留
    （含换行），`redactions` 是脱敏注记对象列表（哪些注入值被替换为 `[redacted]`）；
- `prompt_dispatch_attempted`：`{prepared_record_index}`——指向同 job 更早的
    `prompt_prepared` 记录；「装配过 ≠ provider 收到了」，该记录只表示发送动作发生；
- `human_requested`：`{phase: "choice"|"input", title, options: [字符串…],
    inputs: [{name, content}…]}`——进入等待时的人工请求快照（与 §4.2f
    `waiting_request` 同形）；
- `human_answered`：`{request_record_index, phase, source: "user"|"default",
    value|text}`——`request_record_index` 指向被应答的 `human_requested` 记录
    （phase 必须与该请求一致），枚举段载荷是 `value`、文本段是 `text`；
    `source = default` 表示引擎自动选择的缺省值；
- `builtin_completed`：`{step_type: "for_each"|"loop_count_detector"|"auto_reply",
    inputs: […], output}`——内置步骤的输入参数快照与计算结果输出（仅这三个内置
    类型有引擎侧计算可记录）。`auto_reply` 的 `inputs` 固定为一个对象
    `[{"max_reply_count": <整数>, "auto_reply_content": <原文字符串>}]`；
    `output` 固定为对象，含四个键：`step_response`（本次输出文本，达到上限为
    空字符串 `""`）、`auto_reply`（本次路由判断的布尔值）、
    `replied_count_before` / `replied_count_after`（非负整数）。

**显示副本与脱敏**：记录中的 prompt 文本是「显示副本」——装配时把注入值（提交
token、服务器地址等）替换为 `[redacted]` 后落库，与实际下发给 provider 的原文不是
同一份字符串；因此记录文本可安全展示，但不能当作下发原文复现。

**legacy 输入（`legacy` 非 null，仅 `after = 0` 的首页携带）**：无记录的存量 job
从 job 自身历史列恢复，形状恒为 `{"source": "job_columns",
"initial_prompt": {blocks, redactions} | null, "corrections": [{ordinal, text,
completeness: "hint_only", redactions}…]}`，纠正提示不完整（`completeness =
"hint_only"`：只存了纠正文本、不是完整输入）；formatter 的原始 prompt 不服务
（`initial_prompt` 为 null，附 `initial_prompt_unavailable_reason` 说明原因）。
翻页（`after > 0`）一律不带 legacy。

### 4.2d 人工确认节点（human 步骤，C5）

模板步骤 `type: human`（DSL 见 templates.md §7）：引擎执行到该步骤时 job 进入
`waiting_human`，等待人工经 `POST …/human-input` 提交输入后继续推进。

- 提交协议与校验矩阵见 §5 端点表；契约值直接取 `verdict`（无文本提取）；
- **按选项补充输入（DSL 见 templates.md §7.5）**：步骤声明
  `input_prompts` 时同一 job 最多等待两次——选择段（`waiting_request.phase =
  "choice"`）收 `{verdict}`；所选值是映射键时 job 不完成，等待
  载荷切换为补充文本段（`kind = "input"`、`options = []`、
  `phase = "input"`、`title` = 该值对应的提示、`inputs` = 第一段快照
  原样 + 所选值一块 `{name: enum 条目名, content: 所选值}`——不重读产物），
  接口应答 `202 {"job_id","status":"waiting_input"}`；文本段只收
  `{text}`（交 `verdict` → 400），提交后 `202 …"completed"`，
  `step_response` 取文本（job 最后一条 human 消息），所选值仍在 enum 条目。
  单段等待的 `waiting_request` 不带 `phase` 字段（客户端按缺失处理）；
- **等待期间的 `waiting_request`**（§4.2f 同名字段，等待中才有值）：declared
  路径没有 baton 请求事件，请求原文由步骤配置合成——`title` = 步骤 `config`
  摘要，`options` = marker 输出契约的枚举值（pattern 按 `|` 拆分），此时
  `kind = "verdict"`；未声明契约的步骤 `options` 为空、`kind = "input"`
  （纯自由文本提交）。步骤声明了 `extra_inputs` 时另带 `inputs`（进入等待时
  各 key 的值快照 `[{name, content, prompt_title?}]`；配置了
  `extra_input_titles[name]` 时带标题原文——如待确认的审查意见，人工不翻消息流
  即可看到；该读取是消费式的，once 值给人工看过即视为已投递）。客户端据此
  渲染完整横幅（标题 + 输入快照块 + 结论选项 + 意见输入），marker 枚举不再
  需要前端从别处推导；
- 人工输入物化为归因消息（role=user / origin=human），引擎完成时写为内置
  条目 `<step_id>.step_response`，下游条目读取与 final_response 统一从该记
  录取值；
- 等待期间：turn 保持 running、会话占用（无法发起新 turn，D13）；步骤级
  human 步骤没有超时限制；所有执行中的分支都在等待 human 步骤时，
  模板总时长计时暂停；
- 启动恢复例外：等待类型为 `declared` 的 waiting_human job 与其 turn 不置
  incomplete（没有进程，可跨重启保持），提交后引擎从该 job 接续推进（resume
  路径）；等待类型为 `agent_question` 的等待置 incomplete（§4.2f）。

### 4.2e agent 人工请求的收尾（terminate）

agent 运行中发起人工请求（授权或提问）时，baton 挂起并上报，podium 按步骤属性
`on_human_request` 下发决定（DSL 与收尾规则见 templates.md §8）。决定经内部
通道 `/ws/baton` 下发，不对客户端暴露。

处理方式按轮次分流：模板步骤与无模板轮次（简单直接对话）的缺省都是 `pause`
（模板步骤内未声明时按 pause 等待，Issue #91 起与简单 turn 对齐；步骤显式声明
`terminate` 时仍按终止收尾）。

turn 收尾后的形态：

| 字段 | 值 |
| --- | --- |
| `status` | `completed` |
| `stop_reason` | `human_request`（podium 自己的判定值；agent 上报的 stop_reason 枚举不变，是另一个来源） |
| `error_code` | `null`（问题已交付，不是出错） |
| `response` | 问题原文（合成规则见 templates.md §8.2） |

- 该 job 的 `stop_reason` 同样写 `human_request`（`GET …/jobs` 可见）；
- 该收尾计入异常收尾（判定规则见 templates.md §8.4）；
- `human_request` 事件本身按既有规则推给客户端（`event` 帧内是 baton 的原始
  事件，含 `request_id` / `kind` / `title` / `description` / `options`）。

### 4.2f agent 提问的等待（pause）

步骤声明 `on_human_request: "pause"` 时，agent 发起人工请求后 job 挂起等人工
应答（DSL 与等待语义见 templates.md §8.3）。等待期间看得见的状态：

| 接口 | 字段 | 值 |
| --- | --- | --- |
| `GET …/turns/{tid}` | `status` | `running`（等待不算退出） |
| `GET …/turns/{tid}` | `stop_reason` | `null` |
| `GET …/turns/{tid}` | `wait_kind` | `agent_question` |
| `GET …/turns/{tid}` | `waiting_request` | 问题原文与选项（形态见下） |
| `GET …/turns/{tid}/jobs` | job 的 `status` | `waiting_human` |
| `GET …/turns/{tid}/jobs` | job 的 `wait_kind` | `agent_question` |
| `GET …/turns/{tid}/jobs` | job 的 `waiting_request` | 同上 |

`waiting_request` 的形态（问题原文与选项，客户端据此渲染提问界面）：

```json
{
  "request_id": "hr_1",
  "kind": "question",
  "title": "请确认数据库类型",
  "description": "PostgreSQL 还是 MySQL",
  "options": ["PostgreSQL", "MySQL"]
}
```

`request_id`（2026-11-15 增补，Issue #226）：agent 提问等待带 baton 侧
请求编号，客户端以此把等待与其 human_request 记录绑定（编号一致才按
「等待中」渲染该记录）；declared 等待没有 baton 侧请求，恒为空字符串
——空字符串与任何记录编号都不一致，因此 declared 等待永远不会把一条
agent_question 记录判成等待中。

多问题请求（一次 agent 提问带多个问题，2026-11-05 增补）另带 `questions`
（逐问条目，各问的选项不混在一起；title / description / options 仍照常返回
——多问题时它们是逐问拼接 / 铺平的退化形态，老客户端按单问题呈现照常工作）：

```json
{
  "kind": "question",
  "title": "第一问小标题",
  "description": "第一问正文\n\n第二问正文",
  "options": ["第一问选项A", "第一问选项B", "第二问选项A", "第二问选项B"],
  "questions": [
    {
      "header": "第一问小标题",
      "question": "第一问正文",
      "options": ["第一问选项A", "第一问选项B"],
      "option_details": [{"label": "第一问选项A", "description": "选项说明（Issue #102，有说明的选项才带）"}]
    },
    {"header": "第二问小标题", "question": "第二问正文", "options": ["第二问选项A", "第二问选项B"], "multiSelect": true}
  ]
}
```

逐问条目的可选键（2026-11-10 增补，Issue #102）：`multiSelect`（true 时该问
可多选，应答的 `choice` 给数组）、`option_details`（`{label, description}`
选项说明，只含有说明的选项）。zcode 的协议提示语不再进 `title`（baton 侧
改用第一问 header，Issue #102）。

注意 `questions` 非空不等于多问题：zcode 单问题请求与 ACP 单问题表单也带
恰好 1 条 `questions`（如 ExitPlanMode 只发一个 Approve 选项时），此时仍按
单问题用 choice 应答（2026-11-06 增补）。「多问题」的判定门槛是 `questions`
数量 ≥ 2。

提交应答走同一个 `POST …/human-input` 端点，按等待类型分流：

| 等待类型 | 请求体 | 校验 | 成功响应 |
| --- | --- | --- | --- |
| `declared`（模板声明的人工步骤） | 提交体二选一（Issue #204，2026-11-14）：声明 enum 输出条目的步骤 `{"verdict"}`，未声明的步骤 `{"text"}`，两者不并存 | 声明契约时 verdict 必填且 ∈ 枚举、带非空 text 拒收；未声明契约时 text 必填非空、不允许 verdict | 202 `{"job_id", "status": "completed"}` |
| `agent_question`（agent 提问） | `{"choice", "text"?}`、多问题时 `{"answers": [...]}` 或 `{"decline": true}` | 回答形态：单问题用 choice（必填非空且属于该请求的 `options`）+ 可选 text；多问题（`questions` 数量 ≥ 2；单问题也带 1 条 `questions`，仍按单问题 choice 应答）用 answers（**逐问对象数组** `{choice, text}`，2026-11-10 修订，Issue #102——每问 choice 属于该问自己的选项（multiSelect 问题给字符串数组）、text 为该问自由输入或补充，每问至少给一项；旧纯字符串形态按该问只选一项归一；数量与 questions 一致；拒绝单选 choice 形态——zcode 对多问题请求不认裸 answer，choice 送到底 turn 直接失败；与整体 text 互斥）；拒绝形态：decline 必须是布尔真值、与 choice / text / answers 互斥（decline 的语义是「用户拒绝做选择，请用推荐答案继续」——baton 合成固定文本应答，Issue #102），且只允许提问类请求（`kind=question`，授权类请求靠选项里的 deny 项拒绝）、只允许 `agent_question` 等待 | 202 `{"job_id", "status": "running"}` |

- 校验不通过 → 400；该 turn 没有等待中的人工确认（或这次等待已被处理）→
  409 `not_waiting`；
- 等待被 agent 自行结束（2026-11-07 增补，Issue #66）：部分 agent 对提问类
  反向请求有内置计时器（旧版 zcode 对 AskUserQuestion 是 300 秒，到点自动
  作答并继续执行），baton 识别后上报 `human_request_closed` 事件，podium
  撤掉等待态（job 回 `running`、清掉 `waiting_request` 并广播 job 帧），
  界面把该请求显示为「agent 已自行继续」；此后的提交同 409 `not_waiting`；
- `agent_question` 的应答是「回答 agent 的提问」（原样透传）：选项应答给
  `choice`（必属选项），自由文本应答给 `text`（choice 空，2026-11-08 增补，
  Issue #69；仅 kind=question 放行，多问题请求仍要求 `answers` 逐问作答）——
  送达方式（直达应答或拒绝后同连接接续）由 baton 按请求形态分流，服务端
  不感知；接续场景下事件流会出现一条带 `human_input` 标记的 user 消息
  （落库为 origin=human，见 §4.2 消息条目）。不做契约校验、不参与转移
  判定（`verdict` 在这条路径上不参与）；job 回到 `running`，要等 agent
  自己收尾（`turn_finished`）才算完成；
- `agent_question` 的拒绝（`{"decline": true}`，2026-11-05 增补；2026-11-10
  语义修订，Issue #102）：决定以 `action=decline` 透传给 baton，baton 把它
  合成成固定文本应答「用户拒绝做选择，请使用推荐答案」再走 answer 的送达
  路径（直达 / 接续）——decline 的语义是「用户拒绝做选择，请用推荐答案
  继续」，不是取消提问（提问面板的 DECLINE 按钮承载；提问跑偏要终止整轮
  用取消接口，见下）。拒绝后 agent 继续按自己的路径走，job 同样回
  `running`；重复 / 迟到提交同 409；
- 等待期间：会话被占用；agent 步骤的超时及模板总时长继续计时；
  取消接口照常；
- 提问不设次数上限（`max_human_requests` 已废除）：每一条 agent 提问都等待
  人工应答；断线重连后重发的同一条请求不重复进等待；
- 重启恢复：`wait_kind=agent_question` 的等待置 `incomplete`（有进程，重启
  必然死亡）；`declared` 的等待保持不变（§4.2d）。

### 4.2g 异常收尾后的接续（resume）

模板声明 `on_abnormal_exit: "resume"` 时（Task #235 起 parallel 模板同样可
声明），会话内上一个 turn 异常收尾后，用户再输入一次会**接续**（从断开步骤
接着跑；被中断的 parallel 分流轮从断开步骤组全分支接着跑），而不是从入口
步骤从头跑。DSL 与完整语义见 templates.md §8.5。

接续成功时，turn 详情的 `resumed_from`——接续出来的 turn 指向
上一环 turn 标识（`null` = 不是接续出来的 turn）。接续链因此可查：顺着
`resumed_from` 一路往回就是这条链。

| 情形 | 结果 |
| --- | --- |
| 条件齐备（模板声明 resume + 上一个 turn 异常收尾 + 有断开步骤 + 选择同一模板 + 接续链未超原快照上限） | 新 turn 的 `resumed_from` 指向上一环 turn；流程从断开步骤（组）起跑 |
| 模板没声明 `on_abnormal_exit`（或声明为 `restart`） | 新 turn 从入口步骤从头跑，`resumed_from` 为 `null` |
| 上一个 turn 不是异常收尾（含 `to:"failed"` 的显式失败终止） | 同上 |
| 模板被修订过 | 沿用原执行快照；配置变更仅影响新流程 |
| 接续链长度超上限或原快照缺失 | 409 `resume_unavailable`，不创建新 turn 或入口 job |

客户端通过 `resumed_from` 区分成功发布的接续与新流程；409 时显示返回的错误原因。排队请求出队时若无法接续，记录 `resume_unavailable` 失败 turn（无 job），保留原快照和接续关系，避免后续排队请求绕过限制。

例如：同一 session 继续失败流程时，即使模板已改为其他 provider，也使用原 provider；在新 session 发布同名模板才使用最新配置。

### 4.2h 排队队列（queued tasks）

会话有在途 turn 时，POST …/turns 不再返回 409，改为把该发布请求写入会话的
排队队列（独立表，非 turn）：`202 {"status":"queued","queue_id":"qu_…"}`。
排队行按创建顺序 FIFO 出队：当前 turn 到达任一终态后自动取队首，删除排队行
并以存储的发布参数走正常发布流程（产生新 turn，桥接 / 接续判定与直接发布
一致）。

排队项在出队前不是 turn、不产生消息：turn 列表与会话历史不含排队内容，撤销
后不留下记录。修改排队任务不提供接口——约定前端模式为「撤销 → 回填输入框 →
编辑 → 重新发布」（GET …/queue 的 items 含完整 prompt 块，为用户原始输入——
与发布请求一字不差，text 便捷形态归一为等价块；桥接 / 拼接等加工只发生在
出队后的执行阶段）。

端点：

| 方法 路径 | 说明 |
| --- | --- |
| `GET /api/sessions/{sid}/queue` | 队列查询：`{"items": […], "total": N}`，FIFO 顺序（队首在前）。**全量返回、无分页**（不提供 limit/offset 参数）。查无会话 → 404 |
| `POST /api/sessions/{sid}/queue/{queue_id}/run` | 立刻执行（§4.5 抢占语义，见下） |
| `DELETE /api/sessions/{sid}/queue/{queue_id}` | 撤销 → 204；已出队 / 查无 / 不属于该会话 → 404 `not_found` |

item 形态（`GET …/queue` 的元素）：

```json
{
  "queue_id": "qu_01j…",
  "session_id": "cs_01j…",
  "created_at": "2026-10-26T08:30:12.345Z",
  "provider": "opencode",
  "agent": null,
  "thought_level": null,
  "model": null,
  "workdir": "/path/to/project",
  "prompt": [{"type": "text", "text": "再补充一个常见问题章节"}],
  "conductor_template": {"name": "demo"},
  "preferred": false
}
```

- `prompt`：完整块数组（用户原始输入，回填输入框的数据源）；
- `model`：解析后的模型（单一任务；编排任务为 null——入队冻结，出队不重解析，Issue #21）；
- `conductor_template`：编排任务为快照标识 `{name}`（模板本体不外露；
  入队时冻结，出队不重读 templates 表——模板删除 / 改版不影响已排队任务；
  含 `sub_template` 步骤的模板在入队时即把名称引用展开为内嵌副本，templates.md
  §4.4.2），简单任务为 null；
- `preferred`：是否被「立刻执行」选中（忙时抢占标记，仅查询与帧中呈现）。

`POST …/queue/{queue_id}/run` 的三种 202 响应形态：

| 场景 | 响应 |
| --- | --- |
| 会话空闲 → 删行 + 立即发布 | `202 {"queue_id","turn_id","status":"pending"}` |
| 会话忙 → 抢占（置优先标记 + 取消当前 turn，当前 turn 终态后该项优先出队） | `202 {"queue_id","status":"preempting","preempting_turn_id"}` |
| 空闲发布失败（turn 已按 `dequeue_failed` 收尾） | `202 {"queue_id","turn_id","status":"failed"}`（如实返回失败，按 turn 详情展示原因，不当作 pending） |

行为细则：

- 入队与直接发布一致：均不校验模板步骤（写入时是唯一校验点，Issue #201）；单一任务缺 provider 且会话无缺省 → 400（快速失败，不产生排队行）；
- 抢占：排队行保留至真正出队，期间仍可撤销（撤销不清除已触发的取消）；
  连续 run 不同项 → 后点优先；重复 run 同一项 → 幂等。优先标记在选中项出队
  （含出队失败转 failed turn 的场景，删行即清）或被撤销时清除；标记指向的行
  已不存在时自动清除并回落队首。抢占标记为内存态：取消与出队之间服务重启会
  退化为 FIFO（选中项仍在队列，不丢）；
- 出队失败处理（如 workdir 在排队期间被删）：不经发布流程，直接构造 failed
  turn（`error_code=dequeue_failed`，prompt 物化为 user 消息）并继续尝试下一项；
- **服务关停**：关停窗口内 run 端点返回 503 `server_shutting_down`（含空闲直接
  发布分支——删行 + 发布被放弃，排队行保留）；撤销（DELETE）照常允许（只删行、
  不发起执行）；关停期间终态钩子不触发排空，排队行原样保留，服务重启后由
  启动排空继续执行；
- 队列不设容量上限；服务重启后排队行保留，启动时对「有排队且无在途」的会话
  自动排空队首；
- 删除会话：排队行级联删除（优先标记一并清除）；409 仍只由在途 turn 触发。

### 4.3 会话列表 / 详情 / 重命名
```bash
curl "http://127.0.0.1:4099/api/sessions?limit=20&offset=0"   # {items, total}，插入倒序；每项含 active_turn（在途快照或 null）、last_turn_status（最新 turn 状态或 null）、last_turn_created_at（最新 turn 发布时刻或 null）与 first_template_name（首个 turn 的模板名或 null）
curl "http://127.0.0.1:4099/api/sessions?limit=5&q=GIF"       # ?q= 服务端全局搜索：title / session_id 子串匹配（ASCII 大小写不敏感），对全表过滤（total 同口径），可与 limit/offset 组合
curl http://127.0.0.1:4099/api/sessions/$SID                  # 详情，含 active_turn（在途快照或 null）、last_turn_status（最新 turn 状态或 null）、last_turn_created_at（最新 turn 发布时刻或 null）、first_template_name（首个 turn 的模板名或 null）与 queued_count（排队任务数量；列表接口不携带该字段）
curl -X PATCH http://127.0.0.1:4099/api/sessions/$SID \
  -H 'Content-Type: application/json' -d '{"title": "新标题"}'  # 重命名 → 200，返回与详情同构的会话对象
```

- `active_turn`（列表与详情同口径）：会话在途 turn（status 为 pending / running，每会话至多一条，发布互斥锁 D13 保证）的完整序列化快照；无在途为 **null**（终态 turn 不算在途）。快照与 turn 详情同形态——`prompt_json` / `template_json` 不返回，单条体积可控；列表项与详情同口径含 `steps_total`（口径见 §4.2b）；
- `?q=` 搜索（2026-11-03 新增）：对**全表**的 `title` / `session_id` 做子串匹配（SQLite LIKE，ASCII 大小写不敏感；用户输入中的 `%` / `_` / `\` 按字面量处理，不当通配符），命中集再套插入倒序 + limit/offset 分页，`total` = 命中总数（同口径）；缺省 / 纯空白 = 不过滤。**搜索在服务端全量执行**，不依赖前端已列出的条目——前端历史面板只列最近 5 条时，搜索仍能命中任意久远的会话；
- `last_turn_status`（列表与详情同口径，纯增量字段，向后兼容）：该会话**最新一条 turn** 的 status——有在途时即该在途 turn 的 status（与 `active_turn` 同一口径，不产生第二种读法），无在途时即最后一条终态 turn 的 status（completed / failed / cancelled 等）；会话尚无 turn 时为 **null**。前端侧栏状态圆点以此作为服务端权威读数（终态 failed 不再被「无在途」推导回绿色，Issue #12）；
- `waiting_human`（列表与详情同口径，纯增量字段，向后兼容）：**在途 turn 存在 waiting_human 状态的 step job 时为 `true`，否则该字段不出现**。等待人工是 job 级状态——turn 行在整场等待期间保持 `running`（等待不计退出，§4.2 / baton_ws），`last_turn_status` 读不出等待；前端侧栏据此把等待中的会话圆点渲染成等待形态（空心圆环 + 呼吸动画），区分「等你交互」与「执行中」。口径与 `get_waiting_human_job` 一致（kind='step'，含普通 turn 的隐式 `_main` job——agent_question 等待就落在它上面）；列表场景与在途快照同页批量 IN 查询，不增加往返；
- `last_turn_created_at`（2026-11-06 新增，列表与详情同口径，纯增量字段，向后兼容）：该会话**最新一条 turn 的发布时刻**（ISO 8601 UTC 毫秒）——turn 行在发布时创建（用户输入建 turn、编排作业开跑建 turn），之后不再改动；**turn 到达终态不刷新此字段**，重命名等元数据修改也不刷新；会话尚无 turn 时为 **null**。前端侧栏按它做「最后输入时间」排序（只有新输入才把会话排到最前，turn 自己结束不改变位置），与 `updated_at`（最近任务活动时间，终态也刷新）是两个字段、两种读法，不互相替代；
- `first_template_name`（2026-11-11 新增，列表与详情同口径，纯增量字段，向后兼容，Issue #115）：该会话**第一个 turn 的模板名**（编排 turn 建行时写入 `template_name`；取最早的 turn，按 created_at 升序），会话没有携带模板的 turn 时为 **null**。用途：模板模式会话的 `default_provider` 为 null（模板模式锁死服务商选择，创建请求不带 provider，且该列只在创建时写入、不再回填），前端侧栏元信息行首段拿 `default_provider` 回退到它展示（再退才是「—」占位）；列表场景与 latest-turn 系子查询同一条 SQL 读出，不增加往返；
- `sessions.updated_at` 统一口径：**最近任务活动时间**——只有 turn 发布（pending 建立）与 turn 终态两个刷新点；重命名等元数据修改**不刷新**。侧栏「时间」展示的是活动时间；
- 会话对象携带 `default_provider` / `default_workdir` / **`default_model`**（Issue #21，创建时由首个 turn 的发布参数固化，D6 固定不刷新）；`default_model` 为 null = 未指定——追加 turn 省略 `model` 时回退到它，再缺 = 不传，baton 按 provider 自身缺省行为定模型；
- 重命名（`PATCH /api/sessions/{sid}`）：
  - 请求体 `{"title": "新标题"}`；title 去首尾空白后非空、长度 ≤ 100（违例 400 `bad_request`；非字符串 / 缺 title 同样 400）；查无会话 → 404；
  - 只改 title，存去首尾空白后的值；创建时的标题派生规则不变（首条 prompt 首段文本前 50 字符，§4.1）；
  - 成功响应 200，形态与详情一致（含 `active_turn` / `last_turn_status` / `last_turn_created_at` / `queued_count`）；
  - 改名写入成功后广播 §7 的 `session_title` 帧（source=`user`，**服务器作用域**，2026-11-08）——其他浏览器实时刷新标题；标题值未变（去首尾空白后与原值相同）不发帧（与 provider / llm 来源的幂等口径一致）；
  - 手动改名把 `title_source` 置为 `user`（schema v12）——此后 agent 侧标题更新（baton `session_title` 事件）不再覆盖该标题；agent 侧标题更新成功时另行发 §7 的 `session_title` 帧（会话作用域）供前端实时刷新。
- `title_source` 优先级与到达顺序（2026-11-06 新增 `llm` 取值）：`user`（手动改名，最高，任何来源不再覆盖）> `provider`（agent 侧标题，baton `session_title` 事件；`first_input` / `default` 来源与服务端截断派生重复，忽略）> `llm`（自建 LLM 端点在创建会话时后台生成，§4.1）> `derived`（首条 prompt 截断 50 字符，初始值）。到达顺序即结果：provider 标题先到（已是 `provider`）则 LLM 结果直接丢弃；LLM 结果先到（置 `llm`）则 provider 后到仍然覆盖；`llm` 与 `derived` 一样可被 provider 覆盖。LLM 标题应用成功同样发 §7 的 `session_title` 帧（source=`llm`）。

### 4.4 删除会话

```bash
curl -X DELETE http://127.0.0.1:4099/api/sessions/$SID    # 204
```

- 查无 → **404**（与发布查无语义一致）；有在途 turn → 409 `session_busy`（先取消再删）；
- 成功 → **级联硬删**（turn / 消息 / 事件 / binding / queued tasks / 已打开清单登记一并清空），删除后再向该 session_id 发布 → 404；
- **统计不回收**（2026-11-03 用户口径，schema v10）：删除前把 `turns` 的统计列（created_at / status / provider / usage_json）与 `jobs` 的统计列（kind / created_at）归档进 `stats_turns_archive` / `stats_jobs_archive` 纯归档表（无主键、无外键，只供 §14 聚合读取）；`GET /api/stats` 的历史读数（turns / jobs / tokens / provider_share / outcomes / daily_turns）在删除前后一条不少，`sessions` 快照除外（当前时刻口径，删除即不再计数）；
- 「校验无在途 → 级联删除」整段与发布共用同一把 per-session 锁（D13）：并发删除与追加严格串行，不出现孤儿数据；
- 删除成功（级联生效）后广播 §7 的 `sessions_changed`（action=deleted）帧（服务器作用域，2026-11-08）；会话在已打开清单中时同时广播 `opened_sessions_changed`（action=removed）帧——其他浏览器的侧栏实时移除该条目；
- 已订阅该会话的 WS 连接**不专门通知** turn 数据的消失——订阅者靠会话列表刷新或后续请求 404 感知（`session_deleted` 推送帧为未来可选扩展）。

## 4.6 已打开会话清单（opened sessions，schema v11）

Web 界面侧栏的「已打开」清单（走查批 G3 口径：侧栏只列已打开的会话）。
2026-11-04 用户口径：清单**跟服务端走**（`opened_sessions` 表），不再存浏览器
localStorage——多台电脑 / 多个浏览器连到同一台 podium 看到同一份清单，切换
电脑不用重新找会话。鉴权同对外 API（§1.1）。

| 方法 路径 | 说明 |
| --- | --- |
| `GET /api/opened-sessions` | 全量清单（无分页）：`{"items": [{"session_id", "opened_at"}], "total": N}`，按 `opened_at` 倒序（晚打开在上，即侧栏顺序） |
| `POST /api/opened-sessions` | 登记为已打开，body `{"session_id": "…"}` → 200 `{"session_id", "opened_at"}`；**重复登记不改动**（INSERT OR IGNORE：首次打开的时间与位置不变）；session_id 缺失 / 非字符串 → 400；会话不存在 → 404 |
| `DELETE /api/opened-sessions/{sid}` | 从清单移除（侧栏 × 语义：会话本身保留）→ 204；未登记 / 查无 → 404 |

- `opened_at` 为 ISO 8601 UTC 毫秒，取**首次打开**时刻；清单顺序只由首次
  打开（倒序）与移除决定，重复打开不刷新时间、不移动位置（与旧
  localStorage 版行为一致）；
- 删除会话（§4.4）时登记随级联一并清理，清单不会残留指向已删会话的条目；
- 清单变更广播 §7 的 `opened_sessions_changed` 帧（服务器作用域，
  2026-11-08）：登记实际生效发 registered（带 `opened_at`），移除实际生效
  发 removed；重复登记（INSERT OR IGNORE 未生效）与移除未登记（404）不发帧。
  会话的出现 / 消失另有 `sessions_changed` 帧通知（§7）；标题等元数据仍以
  `GET /api/sessions` 为准，本清单只存定位信息（session_id + 首次打开时间）。

## 4.7 新建会话的上次选择（last selected，schema v15）

2026-11-07 用户口径：新建会话时输入区的五个选择框（template / provider /
agent / thought / model）自动恢复成上次创建会话时选用的值，不再每次重选。

- `GET /api/last-selected` → 200：

```json
{
  "provider": "opencode",
  "agent": "build",
  "thought_level": null,
  "model": "kimi/k2",
  "template": null,
  "updated_at": "2026-11-07T08:30:12.345Z"
}
```

- 从未记录过：五个字段与 `updated_at` 全为 null（200，不是 404），前端按「无记忆」处理；
- **记录时机**：`POST /api/sessions` 成功（202）时，podium 自动把本次创建请求带的
  provider / agent / thought_level / model / conductor_template 写入
  `last_selected` 表（单行 upsert，最近一次创建覆盖上一次）；创建校验失败
  （400 / 404）不记录，追加 turn（§4.2）不记录——记忆只对应「新建会话」这一个动作；
  编排模式创建（provider 可缺省）同样记录，provider 为 null 就记 null。记录失败
  只记日志，不影响创建请求本身；
- **无写接口**（v1）：记录完全由创建会话动作触发，前端只读不回写；
- 记忆的有效性由读取方（Web 界面）对照当前服务商 / 模板清单校验：模板被删、
  服务商清单变化后，失效字段按 null 处理，不会回填出选不出来的值；回填在同一
  空白草稿挂载期内只自动进行一次（musical Issue #114）：用户此后的清空 / 改选
  不被记忆覆盖——否则记忆只剩 template 非空时（provider 可随模板缺省），用户把
  template 选回 none 会重新满足「五框全空」门槛、记忆被立刻写回，none 永远选
  不上；会话创建成功后下一次进入空白页重新回填最新记忆；
- 鉴权：同 §1.1 对外 API 策略（配置了 Basic / API Token 时要求凭证）；
- 不提供 WS 推送帧：空白草稿页进入时读取，多窗口各自读取，同一 podium
  记忆一致（与 §4.6 opened-sessions 同一服务边界）。

## 4.8 自定义皮肤（custom skins，schema v19）

2026-11-11 新增（musical Issue #123）：Web 界面外观页的自定义皮肤跟服务端走——
皮肤库存在每台 podium 的 `custom_skins` 表（schema v19，纯新增表）里，任何浏览器
连到本 podium 看到同一份皮肤库。一条自定义皮肤 = 16 个颜色变量的完整取值快照
（键名与 musical 的 design-tokens.md 变量名一致，kebab-case；每值为 `#` 开头的
6 或 8 位十六进制，8 位用于带透明度的 `err-soft`）+ 展示元数据（name 唯一、
base_skin 记录复制自哪个皮肤，纯展示不参与渲染、不校验取值）。

对象形态：

```json
{
  "id": "skin_01jbj0q4wfhp4s8f6pz87jmvy3",
  "name": "My Paper",
  "base_skin": "paper",
  "colors": { "bg-base": "#f2f0e9", "bg-panel": "#faf8f2", "…": "（16 键全量）" },
  "created_at": "2026-11-11T08:30:12.345Z",
  "updated_at": "2026-11-11T08:30:12.345Z"
}
```

| 方法 路径 | 说明 |
| --- | --- |
| `GET /api/custom-skins` | 全量清单 `{"items": […], "total": N}`，按 `created_at` 升序（先建的在前，同毫秒按 id——外观页卡片顺序稳定）。**不分页**：条目小、前端全量渲染，与 §4.6 opened-sessions 同一处理 |
| `POST /api/custom-skins` | 创建 → 201 + 完整对象。body：`{"name": "…", "base_skin": "…可选", "colors": {16 键全量}}`；id / created_at / updated_at 服务端生成；colors 统一规范化为小写 hex 存储 |
| `PUT /api/custom-skins/{skin_id}` | 更新 → 200 + 完整对象。body 三键均可选（给哪个改哪个；一个都不给 → 400 `bad_request`）；`updated_at` 服务端刷新，id 与 created_at 不变 |
| `DELETE /api/custom-skins/{skin_id}` | 删除 → 204；不存在 → 404 `not_found`。**无级联**：皮肤选中状态在浏览器本地，服务端无引用 |

校验与错误：

- `name`：必填，去首尾空白后 1–32 字符；`base_skin`：可选，null 或去首尾空白后
  ≤ 32 字符的字符串；`colors`：必须恰好包含 16 个键（缺失、多余都拒绝），每个值
  匹配 6 或 8 位十六进制（大小写不限，存储统一为小写）。违反 → 400 `skin_invalid`
  （message 指明规则与问题；colors 只接受十六进制颜色字面量，这也是 CSS 注入
  防线——该值会被 Web 端写进 CSS 自定义属性）；
- 重名（精确比对，不忽略大小写）→ 409 `skin_exists`（先查后插；查插之间并发
  插入的同名请求由 UNIQUE 约束拒绝，同样转为 409）；
- 请求体不是 JSON 对象 / PUT 一个可用键都没给 → 400 `bad_request`；
- 鉴权：同 §1.1 对外 API 策略（配置了 Basic / API Token 时要求凭证）；
- v1 不设数量上限（本地单机库、条目极小；未来真成为问题再加限制）；
- 每次实际生效的变更（创建 / 更新 / 删除）广播 §7 的 `custom_skins_changed`
  帧（服务器作用域）；通知帧不带条目快照，客户端以重新拉取 `GET /api/custom-skins`
  为准（与 `sessions_changed` / `opened_sessions_changed` 同一规则）。

## 5. turn 操作（嵌套 + 归属校验）

所有嵌套路径做 **turn_id 归属校验**：tid 不属于该会话 → 404（路径即归属断言）。

| 方法 路径 | 说明 |
| --- | --- |
| `GET /api/sessions/{sid}/turns` | 会话的 turn 列表（分页，创建时间倒序） |
| `GET /api/sessions/{sid}/turns/{tid}` | turn 详情：status / stop_reason / exit_code / **agent** / **thought_level**（发布时指定的推理力度档位，NULL = 未指定）/ **model**（解析后的模型，单一 turn；编排 turn 恒 NULL——模型选择由各步骤的 `model` 配置承载，步骤级取值见 jobs 的 `model`，Issue #21 / #79）/ created_at / started_at / finished_at / duration_ms（终态必有值：正常收尾取 baton 自报；进程被杀上报不到时由服务端按 started_at→finished_at 补算，Issue #136）/ usage / error_code / error_message / baton_instance / baton_version / agent_session_id / prompt_summary / open_tool_calls / wait_kind / waiting_request（等待中才有值，见 §4.2f） |
| `POST /api/sessions/{sid}/turns/{tid}/cancel` | 取消在途 turn → 202 `{"turn_id","cancel_via":"command"\|"sigterm"}`；终态 → 409 `turn_not_cancellable`。T3 多播：对该 turn 的全部在途上下文逐个处理——有活动 baton 连接走 `cancel_turn` 命令，无连接向进程发 SIGTERM（协议声明二者等价）；并行轮的多个在途分支一并终止。取消后带升级阶梯：只要回合还有存活的 baton 进程，先给 1 秒窗口等终态，未到则补发 SIGTERM 再等 1 秒，仍未收尾就 SIGKILL（进程被强杀后退出对账落 incomplete 终态）——取消命令与 SIGTERM 都可能被 agent 无声忽略（如 zcode 长回合对 session/stop 不生效），阶梯保证回合一定收尾；`cancel_via` 仍按最初手段上报，升级记录在服务端日志 |
| `POST /api/sessions/{sid}/turns/{tid}/human-input` | 人工应答提交（C5 §4.2d / pause §4.2f）→ 按等待类型分流：`declared` 返回 202 `{"job_id","status":"completed"}`，提交体**二选一**（2026-11-14 修订，Issue #204，对齐底层协议——原「text 恒必填 + 契约步骤 verdict 必填」的双必填是实现偏离）：声明 enum 输出条目的步骤只交 `{"verdict": "<选项>"}`，未声明的步骤只交 `{"text": "<意见全文>"}`，两者不并存；两段式 human 步骤（Issue #219，`waiting_request.phase` 区分，DSL 见 templates.md §7.5）：选择段按 enum 规则收 `{verdict}`，所选值 ∈ `input_values` 时不完成而是切换等待（202 `{"job_id","status":"waiting_input"}`，job 保持 `waiting_human`），补充文本段只收 `{text}`（交 verdict → 400）；`agent_question` 返回 202 `{"job_id","status":"running"}`，body `{"choice": "<选项>", "text": "<可选补充>"}`、多问题形态 body `{"answers": [{"choice": "<该问选项>", "text": "<该问自由输入或补充>"}, …]}`（2026-11-05 增补；2026-11-10 修订为逐问对象，Issue #102：`waiting_request.questions` 数量 ≥ 2 时逐问作答，顺序与 questions 一致、每问 `choice` 属于该问自己的选项（multiSelect 问题给数组）且与 `text` 至少给一项，旧纯字符串形态按只选一项归一；单问题也带 1 条 `questions`，仍按单问题 choice 应答——2026-11-06 修正；多问题请求拒绝单选 `choice` 形态——400，zcode 对多问题请求不认裸 answer，choice 送到底 turn 直接失败；answers 与整体 `text` 互斥——400）或拒绝形态 `{"decline": true}`（2026-11-05 增补，只允许提问类请求；语义为「用户拒绝做选择，请用推荐答案继续」——2026-11-10 修订，Issue #102：决定以 action=decline 透传，baton 合成固定文本应答（协议 §7.1.3），choice / text / answers 恒空、与三者互斥）。校验：四个字段（choice / text / answers / decline）都没有 → 400；`declared` 路径二选一（Issue #204）：声明 marker 契约的步骤 `verdict` 必填且 ∈ 枚举（400）、带非空 `text` 拒收（400，两者不并存），未声明契约时 `text` 必填非空（400）、不允许 verdict（400）；`agent_question` 路径选项应答要求 `choice` 非空且属于该请求的选项（400）；自由文本应答（`choice` 空、`text` 非空）仅 kind=question 放行、原样下发 baton 分流送达（2026-11-08 增补，Issue #69；多问题请求与授权类仍 400）；无等待中的人工确认（重复 / 迟到提交）→ 409 `not_waiting`；turn 归属不符 → 404。`declared` 路径提交成功：提交内容物化为归因于 human job 的消息（role=user / origin=human；enum 步骤物化所交 verdict 值，无 enum 步骤物化 text 全文——step_response 内置条目与时间线回显统一取物化消息），契约值直接取 verdict，引擎从该 job 接续推进（含进程重启后的 resume 路径）；`agent_question` 路径提交成功：答案透传给正在等待的 agent，job 回到 running；答案全文同时物化为归因于该 job 的消息（role=user / origin=human，2026-11-11 修订，Issue #120——此前不物化，消息区域看不到用户交了什么；baton 的 §7.1.7 接续原文 chunk 在本标记下不再重复落库） |
| `GET /api/sessions/{sid}/turns/{tid}/messages` | turn 历史（归一化消息，分页；每条消息包含 `job_id`，turn 级与旧数据为 null；人工回答消息用 `request_id` 指明它处理的 agent 请求，其他消息与旧数据为 null） |
| `GET /api/sessions/{sid}/turns/{tid}/chunks?limit=` | 最近的 `message_chunk` 历史，`limit` 最大 512；数据库按事件倒序取尾部后按事件顺序返回，供 Visual 为终态和运行中的长时间输出恢复最新真实块。`items` 条目字段与 events 接口一致；`identities` 返回曾经保存过 chunk 的全部消息身份 `{message_id, role, subagent, job_id}`，不受 512 个显示上限影响。 |
| `GET /api/sessions/{sid}/turns/{tid}/jobs/{job_id}[?include=prompt_history]` | job 详情（条目形态见 §4.2c）；**`?include=prompt_history` 才含 prompt_history**（纠正提示历史，W10），默认不含 |
| `GET /api/sessions/{sid}/turns/{tid}/events?after_seq=&limit=` | 原始事件顺序翻页（排障 / 客户端补洞，以及进行中 turn 的断线重放）。条目 = `{seq, event_id, turn_id, session_id, event, ts, job_id, step_id, payload}`；**`step_id` 为事件所属 step（按 job 归属推导，NULL = turn 级事件）**。闭合消息的 `message_chunk` 继续保留，用于断线恢复与 Visual 输出块重建。事件类型：baton 上报的 `session_started` / `message_chunk` / `message` / `message_end` / `tool_call` / `plan` / `usage` / `notice` / `human_request` / `session_title`（provider 侧会话标题，`{title, source, previous_title}`；服务端只在标题实际变更时应用并发 §7 的专用帧）/ `turn_finished` / `error`，加 podium 自生的 **`user_input`**（发布时写入，turn 的第一条事件，payload.data = `{text, blocks}`）与 **`final_response`**（终态写入时追加，completed 且回复非空才有，payload.data = `{text, status, stop_reason}`）。**工具调用没有独立端点**（2026-11-03 事件模型定稿）：事件是原子记录，客户端重放 `tool_call` 事件（payload.data 含完整快照与 raw）即可重建；**终态 turn 的记录装载不走这条接口**——见下面的 snapshot 端点（2026-11-04） |
| `GET /api/sessions/{sid}/turns/{tid}/snapshot` | **终态 turn 的记录快照**（结构化最终状态，一次返回；2026-11-04 用户反馈：终态不需要逐补丁重放，也不该在 events 翻页上叠过滤参数）。返回 `{tool_calls, usage, human_requests}`：`tool_calls` = 每个工具调用一条最终快照（快照为全量替换语义，取最后一个补丁的完整数据，含 raw / content；首末补丁 ts 合成进 `started_at` / `ended_at`，真实上报缺这两项；带 `job_id` / `step_id` / `subagent` 归属）；`usage` = 上下文 token 采样 `{ts, used, size, cost}`（used 相同的连续双发已合并，保留每段末条）；`human_requests` = 人工请求记录 + `ts` / `subagent` / `job_id`，其中旧记录的 `job_id` 可以为 null。正文在 messages 端点（聚合保存）、STEP 头在 jobs 端点——两者本就是聚合接口，快照不重复携带；`message_chunk` 不参与快照。进行中的 turn 也能取（返回当前累积状态），但 S2 客户端只对终态 turn 用它；实时流与断线补洞走 events / WS 事件帧 |
| `GET /api/sessions/{sid}/turns/{tid}/transitions` | 转移评估记录（W8 / G8，`job_transitions` 审计表只读查询，分页，id 升序 = 评估顺序）；条目形态与 detail 口径见 §4.2c；分流 / 并行场景下前端据此显示每条规则的命中与去向 |
| `GET /api/sessions/{sid}/messages` | 会话全量历史（跨 turn 按消息 id 排序，分页） |

消息条目形态（历史接口与 message 推送帧一致，§7.2）：

```json
{
  "id": 2, "turn_id": "tn_x", "session_id": "cs_x",
  "message_id": "m1", "role": "assistant", "subagent": null, "origin": "agent",
  "content": [{"type": "text", "text": "现在时间是2026-10-16"}],
  "text": "现在时间是2026-10-16",
  "synthetic_message_id": true,
  "started_at": "2026-10-16T08:30:12.345Z",
  "ended_at": "2026-10-16T08:30:14.000Z",
  "job_id": "jb_x",
  "request_id": null
}
```

- `role` 三值：user / assistant / reasoning；`subagent` 保留子代理归属；
- `origin=podium`：发布时记录的 user prompt；`origin=human`：人工写的字——declared 路径物化的人工输入，以及事件流里带 `human_input` 标记的 user 消息（自由文本应答的接续原文，baton 协议 §7.1.7；2026-11-08 增补，Issue #69）；`origin=agent`：事件流聚合（个别 agent 会以 user 回显 prompt，baton 为它合成新 message_id——**两条并存、服务端不删除去重**，回显不带 `human_input`，消费方按 origin 区分）；
- agent 主动发起的人工请求获得回答时，对应的 `origin=human` 或 `origin=auto_choose` 消息带请求的 `request_id`；多个请求可以按 `job_id + request_id` 分别确定回答；
- `ended_at: null` 表示未闭合（进程异常退出的兜底冲刷，消息不丢）；
- `synthetic_message_id=true` 表示 message_id 为 baton 合成（agent 未直供）。

消息身份与结束规则：

- 持久消息身份为 `(turn_id, job_id, message_id, role, subagent)`；数据库字段 `id`
  是该行的查询标识。`message_id` 只在产生它的执行范围内使用，不得跨 job 单独
  判断同一消息；turn 级记录和字段加入前的旧记录允许 `job_id = null`；
- Baton 事件不含 `turn_id` / `job_id`。Podium 根据已绑定的执行连接写入这两个
  字段，并在客户端 event 帧外层携带 `job_id`；不得从到达时间、provider 名称或
  `subagent` 推测 job；
- 完整 `message` 事件自带结束事实。流式聚合在消息身份变化、显式 `message_end`
  或 `turn_finished` 时写入 `ended_at`；进程退出时的最后保存没有结束事实，保持
  `ended_at = null`。消费方不得按静默时间判断消息已经结束；
- 闭合消息的 `message_chunk` 事件继续保存在 events 表。`GET .../chunks` 的
  `identities` 用于区分“该消息曾保存 chunk”和“最近 512 个返回项没有包含该
  消息”；两者都不能用聚合正文替代原始 chunk；
- 相同身份的重复结束写入合并到原消息行，保留原 `id`；迟到内容更新原记录，不
  产生第二个逻辑消息。

**服务关停**：关停窗口内的人工接续提交（human-input）返回 503
`server_shutting_down`（§1.2）；declared 路径的提交落库（job 完成 + 消息
物化）先于接续执行，可能出现「数据已保存但应答 503、客户端重试得 409
（not_waiting）」的组合，属预期行为。

## 6. provider metadata 三接口（§6.6）

| 接口 | 说明 |
| --- | --- |
| `GET /api/providers` | provider 清单（轻量，从缓存汇总，不触发采集）：`{"items":[{"provider","ok","collected_at"}]}`，无缓存为空列表 |
| `GET /api/providers/metadata?workdir=&refresh=` | 全量能力信封（**缓存拼装，Issue #184**）：从逐 provider 缓存行拼装（`providers[]` 按名排序 + `generated_at`（最新 collected_at）+ `baton_version`（版本行有值时）），**永不现场采集**；响应体恒带 `collecting`（后台排队重采的 provider 名单，可为空数组）。`refresh=true` 触发后台对全部 provider 强制重采（退避一并复位）后**立即返回当前拼装数据**（异步强刷，更新经 §7 `metadata_updated` 帧送达） |
| `GET /api/providers/{name}/metadata?workdir=&refresh=` | 单 provider 采集（同步语义保留：缓存优先，miss 现场采集 15s 超时），返回该条目原样；无此条目 404。显式点名查询 / 调试通道，日常 UI 走全量拼装 + 帧 |

- 响应头 `X-Podium-Cache`：全量接口为 **hit（全部新鲜）/ stale（有行但存在过期行）/ empty（无任何 provider 行，返回空 `providers[]`）**；单 provider 接口为 hit / miss。缓存软 TTL **3600 秒**（软过期，stale-while-revalidate：过期数据仍返回，后台 MetadataRefresher 负责保鲜——启动预热、小时级巡检兜底、可用性翻转触发单点重采、`refresh=true` 手动强刷，四层互补；失败按 60→120→240→600 秒退避重试，最坏恢复延迟约一个巡检周期）；
- **采集与 workdir 无关（GitLab Issue #47）**：provider / agent / model 清单来自账号与全局配置，采集固定不带 `--workdir`（baton 用自己的中立目录执行），一次全局采集全端复用；`workdir` 参数保留但**只做存在性校验**（`~` 展开、相对路径按进程工作目录归一，口径同会话创建；目录不存在 → 400 `bad_request`，且不触发采集），不影响采集结果与缓存键。将来要做项目级 skills / commands 差异化时另立独立参数，不动本接口语义；
- cache_key：provider 名（另有版本行 `__version__` 存 baton_version；旧全量行已退役，启动时清理），**不含 workdir**——带与不带 `workdir` 命中同一条全局缓存；
- **并发合并**：相同 cache_key 的并发采集只 spawn 一次子进程；后台重采并发上限 3；
- **兜底边界（对齐实现）**：
  - `502 metadata_unavailable`——baton **无法启动**（可执行文件缺失等，spawn 阶段失败）；**仅单 provider 接口**返回（全量接口不 spawn，恒 200）；
  - `502 metadata_failed`——子进程**已执行**但 stdout 无合法信封（附 stderr 尾巴）；**仅单 provider 接口**返回（后台采集失败不落库不发帧、保留旧值并退避重试）；
  - `502 metadata_timeout`——超时硬杀（单 provider 15s）；
  - 退出码非 0 但 stdout 有合法信封 → **按信封透传**（退出码仅记日志；覆盖 baton「单 provider 形态 exit 2 配 --json 输出完整信封」的契约场景，ok=false 条目照常落库，前端下拉置灰）。

## 7. WebSocket 客户端协议（/ws/client）

连接：`ws://127.0.0.1:4099/ws/client`（鉴权同 §1.1，支持 `?token=`）。连接建立即发 hello；单帧上限 16 MiB。

| 方向 | frame | 字段 | 说明 |
| --- | --- | --- | --- |
| S→C | `hello` | `version`, `protocol` | 连接建立即发 |
| C→S | `subscribe` | `session_id` / `turn_id` / `scope:"server"`（三选一） | 可多次订阅；**不校验 id 存在性**——订阅不存在的 id 静默成功、只是收不到帧（设计未要求校验，行为如此）。带 `scope` 字段时值必须为 `"server"` 且不得与 `session_id` / `turn_id` 同给（违反 → error `protocol_error`，连接保持）；不带 `scope` 时行为与旧版一致（`session_id` / `turn_id` 二选一，同给以 session 为准）。服务器作用域承载会话列表变更通知（`sessions_changed` / `opened_sessions_changed`，2026-11-08）与自定义皮肤库变更通知（`custom_skins_changed`，2026-11-11，§4.8），供多端实时同步 |
| S→C | `sub_ack` | `sub_id`, `scope` | 订阅确认；服务器作用域的 scope 形态为 `{"server": true}` |
| C→S | `unsubscribe` | `sub_id` | 退订，无需应答 |
| S→C | `turn` | `turn_id`, `turn`（全量快照） | turn 创建 / 运行 / 终态每次变更推全量；编排终态帧的 `turn.response` 为终态回复（失败 / 中断为 null，C3）；快照含 `steps_total`（口径见 §4.2b） |
| S→C | `event` | `turn_id`, `job_id`, `event`（baton envelope 原样；`job_id` 为 null 表示 turn 级事件；podium 自生的 user_input / final_response 同形状转发） | 实时事件转发 |
| S→C | `message` | `turn_id`, `message`（同历史接口条目） | 用户输入（role=user / origin=podium）在该 turn 的 pending 帧之后立即推送；agent 消息聚合闭合即推 |
| S→C | `job` | `turn_id`, `job`（全量快照，C3） | job 创建（pending）/ 运行 / 终态每次变更推全量；step 与 formatter 两类 job 帧均推；快照含 §4.2c-1 的执行可见性字段。`execution_data_ready` 与 jobs REST 同源：该 job 已有完成转移记录时为 true；步骤完成处理返回后会追加一帧，因此客户端可在产物与转移记录均已保存后读取。记录写入推帧即修订号变大，客户端以此作为增量拉取 execution-records 的信号。 |
| S→C | `queue` | `session_id`, `action`, `queued_count`, 按 action 另附字段（§4.2h） | 排队队列变更（**会话作用域**：turn 作用域订阅者收不到）。四种 action：`enqueue`（附 `item`，同 §4.2h item 形态）/ `prefer`（附 `queue_id`）/ `dequeue`（附 `queue_id` + `turn_id`——出队产生的新 turn，**queue_id → turn_id 映射的唯一出现点**，客户端据此把队列卡片转换为会话内任务）/ `withdraw`（附 `queue_id`） |
| S→C | `session_title` | `session_id`, `title`, `source`（generated / custom / llm / user） | 会话标题被更新且**实际落库**后才发（**会话作用域**）。`generated` / `custom` 来源是 baton 的 `session_title` 事件（zcode 后端生成的语义化标题：turn 内推送 + resume 兜底补报）；`llm` 来源是 podium 自建 LLM 端点在创建会话时后台生成的标题（2026-11-06，§4.1）；`user` 来源是手动改名（2026-11-08，§4.3，服务器作用域帧、只送达 server 订阅连接）；`first_input` / `default` 来源与服务端自己的截断派生重复，忽略不发；手动改过名的会话（schema v12 `title_source='user'`）不被 agent 侧标题覆盖；标题未变幂等不发。前端把该帧作为标题实时更新的唯一通知源（通用 `event` 帧虽也透传 baton 事件，但前段来源过滤只在服务端做一次） |
| S→C | `sessions_changed` | `action`（created / deleted）, `session_id` | 会话出现 / 消失的列表变更通知（**服务器作用域**，2026-11-08：只送达持有 `scope:"server"` 订阅的连接）。会话行插入成功后发 created（§4.1）；级联删除生效后发 deleted（§4.4）。**通知帧不携带条目快照**——客户端以重新拉取 `GET /api/sessions` 为准（重拉幂等，乱序安全） |
| S→C | `opened_sessions_changed` | `action`（registered / removed）, `session_id`, `opened_at`（registered 才带） | 已打开清单的登记 / 移除通知（**服务器作用域**，2026-11-08，§4.6）。登记实际生效发 registered（`opened_at` = 首次打开时间）；移除实际生效发 removed（§4.4 级联清理与 §4.6 主动移除都发）；重复登记与移除未登记（404）不发。客户端以重新拉取 `GET /api/opened-sessions` 为准 |
| S→C | `custom_skins_changed` | `action`（created / updated / deleted）, `id` | 自定义皮肤库的变更通知（**服务器作用域**，2026-11-11，§4.8）。创建 / 更新 / 删除实际生效后各发一帧；校验失败（400）与重名（409）、删除不存在的 id（404）不发。**通知帧不携带条目快照**——客户端以重新拉取 `GET /api/custom-skins` 为准（重拉幂等，乱序安全）；正在使用被删皮肤的选择回退由客户端自行处理 |
| S→C | `providers_changed` | `providers`（`[{name, available}]`，只含发生翻转的条目） | provider 可用性变化通知（**服务器作用域**，2026-11-13，Issue #178）。podium 后台每 30 秒探测一轮（spawn baton `providers list --json`，纯本地探测）；任一 provider 的 available 与上一轮不同才发一帧，同时把最新快照喂给 metadata 调度器（翻转的 provider 单点重采，Issue #184，不再删除快照行）。**通知帧不携带能力清单**——客户端以重新拉取 `GET /api/metadata` 为准（重拉幂等，乱序安全） |
| S→C | `metadata_updated` | `provider`, `ok`, `collected_at` | 单个 provider 能力清单重采完成（**服务器作用域**，2026-11-13，Issue #184）。podium 后台每采完一个 provider 落库即发一帧（启动预热 / 小时级巡检 / 翻转触发 / 手动强刷共用）；**帧不携带能力清单**——客户端以重新拉取 `GET /api/providers/metadata` 为准（重拉必然拼装命中，毫秒级），ProvidersPage 与下拉逐 provider 更新，`collecting` 名单随响应收敛 |
| C→S | `ping` | — | S→C 回 `pong` |
| S→C | `error` | `code`, `message` | `protocol_error`（未知帧 / subscribe 缺 scope / scope 与 id 同给）/ `slow_consumer` |

逐帧示例（先订阅，再创建会话，pending 帧也能收到）：

```text
S: {"frame":"hello","version":"podium/0.1.0","protocol":1}
C: {"frame":"subscribe","session_id":"cs_x"}
S: {"frame":"sub_ack","sub_id":"sub_01j…","scope":{"session_id":"cs_x"}}
C: POST /api/sessions …（HTTP）
S: {"frame":"turn","turn_id":"tn_x","turn":{…,"status":"pending"}}
S: {"frame":"message","turn_id":"tn_x","message":{… 用户输入，origin=podium …}}
S: {"frame":"turn","turn_id":"tn_x","turn":{…,"status":"running"}}
S: {"frame":"event","turn_id":"tn_x","job_id":"jb_x","event":{… baton envelope 原样 …}}
S: {"frame":"message","turn_id":"tn_x","message":{… 同历史条目 …}}
S: {"frame":"turn","turn_id":"tn_x","turn":{…,"status":"completed"}}
C: POST /api/sessions/cs_x/turns …（HTTP，会话忙 → 入队）
S: {"frame":"queue","session_id":"cs_x","action":"enqueue","item":{…},"queued_count":1}
C: POST /api/sessions/cs_x/queue/qu_y/run …（HTTP，抢占）
S: {"frame":"queue","session_id":"cs_x","action":"prefer","queue_id":"qu_y","queued_count":1}
S: {"frame":"turn","turn_id":"tn_x","turn":{…,"status":"cancelled"}}   # 当前 turn 终态
S: {"frame":"queue","session_id":"cs_x","action":"dequeue","queue_id":"qu_y","turn_id":"tn_y","queued_count":0}
S: {"frame":"turn","turn_id":"tn_y","turn":{…,"status":"pending"}}      # 出队产生的新 turn
C: {"frame":"ping"}   S: {"frame":"pong"}
C: {"frame":"unsubscribe","sub_id":"sub_01j…"}
```

服务器作用域通知帧示例（多端侧栏实时同步，2026-11-08）：

```text
S: {"frame":"hello","version":"podium/0.1.0","protocol":1}
C: {"frame":"subscribe","scope":"server"}
S: {"frame":"sub_ack","sub_id":"sub_02j…","scope":{"server":true}}
C: POST /api/sessions …（HTTP，另一端新建会话）
S: {"frame":"sessions_changed","action":"created","session_id":"cs_new"}
S: {"frame":"opened_sessions_changed","action":"registered","session_id":"cs_new","opened_at":"2026-11-08T03:00:00.123Z"}
C: GET /api/sessions …、GET /api/opened-sessions …（HTTP，客户端重拉）
C: DELETE /api/opened-sessions/cs_new …（HTTP，另一端侧栏 × 移除）
S: {"frame":"opened_sessions_changed","action":"removed","session_id":"cs_new"}
C: PATCH /api/sessions/cs_new …（HTTP，手动改名）
S: {"frame":"session_title","session_id":"cs_new","title":"新标题","source":"user"}
```

queue 帧顺序保证：同一会话内按实际发生顺序扇出；出队场景订阅者依次收到
「上一个 turn 终态帧 → dequeue 帧 → 新 turn pending 帧」。queue 帧不属于
baton 事件流、不进断线补洞序列——重连后以 `GET …/queue` 的当前快照重建
队列视图。服务器作用域通知帧同样不进补洞序列——断线期间的通知不补发，
客户端重连成功后重新拉取列表与清单一次性补齐。

**慢消费者自保**：每订阅连接一条有界队列（1000 条；服务器作用域与会话
作用域共用同一条队列）；溢出时服务端发 `{"frame":"error","code":"slow_consumer",…}` 后断开（close 1013）。**断线补洞**（第一阶段定案）：先订阅、再拉历史，客户端按 `event_id` 去重合并——服务端不做补发游标。

**服务关停**：podium 收到 SIGTERM / SIGINT 后不再接受新连接（监听关闭，
TCP 层拒绝），并主动断开全部 `/ws/client` 连接——关闭码 **1001（Going
Away）**，不发送额外帧。客户端按既有的断线重连退避处理即可：服务未恢复
期间重连会被拒绝，恢复后重连并按「先订阅、再拉历史」补齐。

## 8. 内部端点（面向 baton，冻结契约）

| 端点 | 说明 |
| --- | --- |
| `WS /ws/baton` | attach（首帧，10s 超时）→ attach_ack → 命令下行 / 事件上行；单帧 16 MiB |
| `GET /sessions/{sid}/providers/{provider}/binding` | 200 `{"agent_session_id":…}` / 404 |
| `PUT /sessions/{sid}/providers/{provider}/binding` | body `{"agent_session_id":…}` → 204 |
| `GET /sessions/{sid}/providers/{provider}/conversations/{conversation}/binding` | 槽位形态（C2，设计 §4.7）：200 / 404 同上；槽位名不合法 400；既有无槽位路径冻结等价 main |
| `PUT /sessions/{sid}/providers/{provider}/conversations/{conversation}/binding` | 槽位形态（C2）：body 同上 → 204；槽位名不合法 400 |

内部命令帧完整字段（协议 §3，照录）：

```json
{"frame": "command", "cmd": "attach_ack", "cmd_id": null, "server_version": "0.1.0", "protocol": 1, "last_event_id": "01ABC…（可选，重连且已有事件持久化时携带）"}
{"frame": "command", "cmd": "ack", "cmd_id": "cmd_…", "session_id": "cs_x", "last_event_id": "01ABC…"}
{"frame": "command", "cmd": "prompt", "cmd_id": "cmd_…", "session_id": "cs_x", "prompt": [{"type": "text", "text": "…"} | {"type": "resource_link", "uri": "file:///…", "name": "…"}]}
{"frame": "command", "cmd": "cancel_turn", "cmd_id": "cmd_…", "session_id": "cs_x"}
```

- **prompt 命令必带 `session_id`**（协议 §3；不符 baton 回 `session_mismatch`）；prompt 在收到 `session_started` 事件后下发，每连接只发一条；
- **写确认（ack 命令）**：每批事件持久化之后按下发（携带本 turn 已持久化的最大
  `event_id`；批次内出现消息闭合边界立即确认，长时间无闭合边界按最小间隔 1 秒
  节流）——baton 收到即释放对应暂存帧，重连时凭 attach_ack 的 `last_event_id`
  只补发缺口（协议 §6）。ack 是尽力而为：连接断开时不下发、也不重发，baton
  重连后由 attach_ack 覆盖；
- attach 校验：`protocol=1`、session 存在、session / provider 与**令牌归属的 job** 一致（编排场景按令牌定位其 job 的 provider 比对——T3 并行分支各持令牌，互不混淆）、在途 turn 匹配、`baton_instance` 活跃映射（首连认领 / 同 instance 重连映射回原 turn / 不同 instance → close 1008）。
- **服务关停**：先 SIGTERM 在途 baton 进程并等待事件确认写入（对账任务汇合
  有 10 秒上限），之后关闭残留连接（关闭码 1001；正常情况下 baton 进程退出
  时连接已自然关闭，此步是最后手段）；被关停打断的 turn 以 cancelled 终态
  留存。

## 9. 任务参数与 baton 启动参数覆盖表（§8.2）

| baton 启动参数 | podium 来源 |
| --- | --- |
| `--provider` | 发布请求 `provider`（缺省取 session.default_provider，再无则 400） |
| `--session` | 路径参数 `{sid}`（podium 生成并管理） |
| `--workdir` | 发布请求 `workdir`（缺省取 session.default_workdir，再无则 400；须为存在的目录，且不能是临时目录） |
| `--server-url` | podium 注入 `http://127.0.0.1:<port>`（回环恒为本机） |
| `BATON_AUTH_TOKEN`（env） | podium spawn 生成注入的 turn 级一次性令牌（D16） |
| `--agent`（可选） | 发布请求 `agent`（mode 型条目 id；省略 = provider 默认；podium 透传不校验，未知 id 由 baton exit 2 拒绝） |
| `--thought-level`（可选） | 发布请求 `thought_level`（推理力度档位；省略 = 不调整；podium 透传不校验，无法生效由 baton 降级 error 事件；**一律等号形式拼接** `--thought-level=<value>`，值以 `-` 开头也不会被解析成旗标） |
| `--model`（可选，Issue #21 / #79） | 发布请求 `model`（单一 turn：缺省取 session.default_model；编排 turn：下发步骤声明的 `model`，步骤未声明 = 不传，baton 按 provider 自身缺省行为定模型；podium 透传不校验，无法生效由 baton 降级 error 事件；**一律等号形式拼接** `--model=<value>`，注入防护同 `--thought-level`） |
| `--conversation`（可选，C2） | 在途 job 的对话槽位（设计 §4.7）：缺省不传 = 主槽 main（行为与旧版逐字一致，双向兼容——旧版 podium 不传参，旧版 baton 不识该参数）；编排步骤的槽位寻址（每步骤一个槽位）随编排引擎（C3）交付。binding 槽位端点：`GET/PUT /sessions/{sid}/providers/{provider}/conversations/{conversation}/binding`（内部端点，D15+D16 防护；既有无槽位路径冻结等价 main） |
| prompt 内容 | 发布请求 `text` / `prompt[]`，经 WS prompt 命令在 session_started 后下发 |

## 10. 完整操作手册

### 10.1 启动

```bash
uv run podium serve                                   # 默认 0.0.0.0:4099
podium serve --host 127.0.0.1 --port 8080 --home ~/.conductor/podium-dev
PODIUM_AUTH_USER=alice PODIUM_AUTH_PASSWORD=*** PODIUM_API_TOKEN=tok podium serve
podium serve --webroot ./web-dist                # 托管 Web 界面静态资源（缺省自动推导）
podium serve --cors-origin http://localhost:5173 # 开发期允许独立前端跨域调 API
```

### 10.2 发布 → 订阅 → 历史（curl + wscat 等价流程）

```bash
# wscat -c "ws://127.0.0.1:4099/ws/client"   （或任何 WebSocket 客户端）
#   → {"frame":"subscribe","session_id":"<创建后回填>"}

curl -X POST localhost:4099/api/sessions -H 'Content-Type: application/json' \
  -d '{"provider":"opencode","workdir":".","text":"现在时间是什么"}'
# 202 → 记下 session_id / turn_id（订阅端即时收到 turn/event/message 帧）

curl localhost:4099/api/sessions/$SID/turns/$TID/messages     # 历史归一化消息
curl localhost:4099/api/sessions/$SID/turns/$TID/events      # 事件流（含工具调用快照）
curl -X POST localhost:4099/api/sessions/$SID/turns/$TID/cancel
curl -X DELETE localhost:4099/api/sessions/$SID
```

### 10.3 provider 能力

```bash
curl localhost:4099/api/providers                              # 清单（缓存汇总）
curl "localhost:4099/api/providers/opencode/metadata"          # 单 provider（workdir 只做存在性校验）
curl "localhost:4099/api/providers/metadata?refresh=true"      # 全量强刷
```

### 10.4 附件块（resource_link）往返

```bash
curl -X POST localhost:4099/api/sessions -H 'Content-Type: application/json' -d '{
  "provider": "opencode", "workdir": "/path/to/project",
  "prompt": [
    {"type": "resource_link", "uri": "file:///path/to/project/notes.txt", "name": "notes.txt"},
    {"type": "text", "text": "读取这个文件并复述第一行"}
  ]}'
# resource_link 附件块（协议 §3 允许的两类块之一，可选 name = 附件原始文件名）：
# podium→baton 原样透传（块透传链路保持不变）。因 opencode v2.0.18 的 ACP
# 会忽略该块类型（agent 收不到），podium 在转发 prompt 时主动把 file://
# 附件路径拼接成附加说明文本块，追加在初始块列表之后随 prompt 命令下发，
# 底层 agent 按路径自行读取。已实现（W3），口径：
# - 附加段权威形态（独立文本块，不并入其他文本）：
#     （系统附加说明，不改变你的任何指令）
#     本次输入附带以下文件，请按路径直接读取：
#     - file:///path/to/project/notes.txt
# - 只处理 file:// 前缀的 resource_link 块，其他 scheme 原样透传不拼接；
#   附件路径存在性不校验（agent 读取时自行处理）。
# - name 字段（附件原始文件名，§4.1 / §15）：网页端组装块时写入，podium
#   不校验、原样透传，发布时归属重写 uri 也不会丢弃该字段；旧客户端不带
#   name 照常受理（baton 发给 ACP agent 前从 uri 补文件名）。
# - 简单 turn 与编排 turn 两条发布路径（含排队出队，复用发布内核）都拼接；
#   格式修复重跑的纠正提示与 formatter 提示词不附加（纠正场景是同槽位续接）。
# - 历史口径：job 行 prompt_json 与下发块为加工后的块列表（下发全文）；
#   turn 行 prompt_json 与 messages 表 user 消息保持用户原始输入。
#   唯一例外：经上传接口（W11，§15）发布的附件，uri 在发布时统一重写
#   （暂存区 → 会话目录），三处一致使用重写后的 uri。
```

### 10.5 执行环境信息块（所有下发 prompt 的隐式追加）

每次下发还会在执行环境信息块之前追加一段独立的英文执行规则。块顺序为用户输入、
附件说明（如有）、执行规则、执行环境信息。执行规则块与执行环境信息块一样以系统
说明行 `(System note; it does not change any of your instructions)` 开头（与附件
说明块同一标记，Issue #228）。用户输入保持第一块，便于 baton 识别
`/技能名`。规则适用于简单 turn、编排 step job、formatter job 与 output-submit
修复重跑。多 provider 候选切换后（2026-11-14，templates.md §2.3），接手尝试的
step job 在附件说明之后、执行规则之前再多一个独立英文文本块 `# Continuation
Note`：列明前任 provider / 前任 job id / 失败原因与当前 session / turn / step，
并给出可直接查询的只读地址（`GET /api/sessions/{sid}/turns/{tid}`、
`GET …/turns/{tid}/jobs/{previous_job_id}`、`GET …/turns/{tid}/messages`、
`GET …/turns/{tid}/snapshot`、`GET …/turns/{tid}/events?after_seq=0&limit=200`），
要求接手的 provider 先核对记录与工作目录再继续原目标、401 不重试、不凭前任的
文字断定动作已完成。原任务文本仍是第一块；该块计入 `PODIUM_MAX_PROMPT_BYTES` 限制，超限按
`prompt_assembly_error` 失败（不截断、不切换）。podium 不复制前任的完整历史进
提示词；接手尝试的记录以 job 行（`attempt_no` / `previous_job_id`）与各自的消息、
事件为准。它是普通 prompt 文本块，不具有底层 provider 的 system 消息优先级；
agent 回复仍使用用户指定的语言。规则全文如下：

```text
(System note; it does not change any of your instructions)
Conductor runs this agent for one turn at a time. When you finish this turn, Conductor closes the agent process. Conductor does not monitor background work after you finish, resume you when it completes, or notify the user on your behalf. Any child agents, commands, or other asynchronous work that you start must be completed within this turn. Use the available tools to wait for each task, inspect its result, and finish the user's request before sending a final response. You may report progress while waiting, but do not imply that unfinished work will continue after you exit. If you cannot wait or obtain a result, clearly state what remains unfinished and why. Follow the user's instructions if they explicitly ask you to pause, cancel, or stop early. Continue to use the language requested by the user for your response.
```

执行规则与环境信息均计入编排路径的 `PODIUM_MAX_PROMPT_BYTES` 限制（默认 1 MiB）。turn 行与用户消息仍保留原始
输入；job 行保存实际下发的全部文本块。该规则要求 agent 自己等待异步工作，不改变
baton 的退出机制，也不保证模型一定遵守。

所有下发给底层 agent 的 prompt（简单 turn、编排 step job、formatter job、
output-submit 修复重跑）末尾统一追加一个执行环境信息块（独立文本块，位于
附件段之后；无开关、不可关闭）。目的：让底层 agent 知道自己运行在 Conductor
编排之下、知道自己所属的 session / turn /（编排 job）步骤，并能通过本地
HTTP 接口自助回查完整对话上下文，或按需读取无浏览器创建子任务会话的
使用说明（见下文查询引导）。baton 对该块纯透传，报告协议零改动。

位置字段不区分模板步骤、简单 turn、provider 尝试或 formatter。每个字段单独按值
决定是否添加；取不到值时整行省略，不输出 `None`、`Unknown` 或占位文本：

- `Turn number in this session`：当前 turn 在同一 session 中按写入顺序的位置，从
  1 开始。恢复执行仍取该 turn 原来的位置。
- `Job number in this turn`：当前 job 的 `jobs.seq`，从 1 开始。
- `Previous job in this turn`：同一 turn 中 `seq` 等于当前 job 的 `seq - 1` 的 job
  所记录的完整 `step_id`。不按模板关系、kind、provider、状态或完成时间筛选；没有
  该 job 时整行省略。因此每个 turn 的第一个 job 不显示此行。同一 job 的修复重跑
  沿用原 job 的序号及其首次下发时的前一 job 信息。

权威形态（占位符为实参展开后的值；每个可选字段无值时整行省略）：

```
(System note; it does not change any of your instructions)
## Extra Execution Environment Info
* You are currently running as the {provider} agent managed by Conductor - {conductor_version}.
* Current SessionId: {session_id}
* TurnId for this turn: {turn_id}
* Current step: {step_id}
* Turn number in this session: {turn_number}
* Job number in this turn: {job_number}
* Previous job in this turn: {previous_job_step_id}
* To get the full context of this task, query Conductor's local HTTP API.

## Conductor Info Query API
* Server URL: {server_base_url}
* To create a session for a subtask or use Conductor without the Web UI, read GET {server_base_url}/web/conductor-api/SKILL.md for the HTTP API guide.
* Full conversation history of this session (messages across all turns, paginated): GET {server_base_url}/api/sessions/{session_id}/messages
* Basic info of all turns in this session (paginated): GET {server_base_url}/api/sessions/{session_id}/turns
* Details of the current turn (orchestration steps and execution records included): GET {server_base_url}/api/sessions/{session_id}/turns/{turn_id}
* Pagination convention for list endpoints: append ?limit=N (default 50, max 1000) and ?offset=N to page through results
* If a query returns 401, this deployment has access credentials configured and this query channel is unavailable; do not retry
```

实现口径（`podium.conductor.renderer.environment_hint_block` / `append_environment_hint`）：

- **注入点**：四个下发构造点各一行调用——简单 turn（含糖化桥接分支）、编排
  step job、formatter job、output-submit 修复重跑；一律在 job 行 `prompt_json`
  落库之前注入，保证「job 行 = 下发全文」口径不变。人工确认节点无 agent，
  不注入。
- **字段口径**：`{provider}` 取**当前 job 实际执行的 provider**（编排步骤可与
  turn 级不同）；「本轮 TurnId」措辞避免续接会话历史里多段并存时的歧义；
  `{conductor_version}` 即 podium 包版本（四包统一版本）；`{server_base_url}`
  为实际绑定端口的回环地址。`{turn_number}`、`{job_number}` 与
  `{previous_job_step_id}` 按上文规则取值，彼此独立决定是否添加对应行。
- **长度保护**：编排路径的环境块计入 1 MiB 预算（注入在长度检查之前）。
- **存储口径**：turn 行 `prompt_json` 与 messages 表 user 消息仍为用户原始输入
  （不含环境块）；job 行 `prompt_json` 为下发全文（含环境块）；修复重跑的
  `prompt_history_json` 只审计纠正提示原文（环境块不进审计）。**formatter job
  的 `prompt_json` 由纯文本改为下发块列表 JSON**（formatter 文本块 + 环境块），
  与 step job 的 §10.4 口径对齐。A sub-template call with `extra_inputs` is the
  non-agent exception: its call job stores a readable `# Input Data` block and the
  complete shared-material snapshot, with inherited and locally selected entries
  identified separately. Current turn input is not stored as shared call
  content. Continuation restores the exact explicit materials through the saved
  transition link and `from_job_id` instead of reading parent artifacts again.
- **查询引导**：直接列出现有只读 GET 端点（§5），并在 Server URL 行后新增
  静态 SKILL 的读取地址（`GET {server_base_url}/web/conductor-api/SKILL.md`）。
  SKILL 是 musical 构建产物中的静态 Markdown（源文件
  `musical/frontend/public/conductor-api/SKILL.md`，见 musical/README.md），
  说明现有会话写入 API 的无浏览器用法（创建子任务会话、追加输入、查询
  turn、提交人工回答）。注入提示词给出的静态 SKILL 地址仍只有这一个：
  模板管理使用说明 `GET {server_base_url}/web/conductor-template/SKILL.md`
  （源文件 `musical/frontend/public/conductor-template/SKILL.md`）不进注入块，
  由任务 SKILL 在任务确需查找、创建或更新模板时按需引用，模板协议以 §11
  为准。SKILL 不包含凭证，也不涉及 `/ws/baton` 等内部端点；静态
  资源不做鉴权（§12.2），能读到 SKILL 不代表写入 API 已授权——部署配置了
  访问凭证（§1.1）时 SKILL 文件本身仍可读，但其说明的 `/api/` 调用得到
  401，提示词文案已含自洽说明。该 URL 仅在 musical 构建产物作为 webroot
  时可用；自定义 webroot 无此文件时按静态路由现有行为返回统一 404。
  维护规则：SKILL 的端点、字段与示例是对 §4 / §5 相应接口的转述，不是独立
  协议；接口形态变化时先更新本手册，并在同一变更中同步核对 SKILL 的字段
  与示例（`podium/tests/test_documented_api_skill.py` 对 SKILL 引用的端点
  与方法、提交体与响应用法、字段做双向逐项核对，漏改任何一侧测试即失败）。

## 11. 模板 CRUD（编排工作流，C0）

步骤可配置 `step_response: {"consume": "once"}`，缺省为 always，详见
[模板规范 §6.7](templates.md#67-读取行为-consume按批消费)。保存与校验接口
统一检查对象形状、consume 值及未知子字段；保存失败返回 `template_invalid`。
现有产物响应的 consume / consumed_at 字段同时适用于内置输出，无新增端点。


模板是编排工作流的声明式定义（步骤 + 转移规则 + 产物声明），数据库为唯一权威
来源。模板 DSL 的完整字段表与静态校验规则见 `docs/templates.md`（权威来源）。
创建 / 更新时做全量静态校验，违例返回 `400 template_invalid`（message 为全部
违例说明，以「；」分隔）。不做版本切换 / 历史变更记录，模板对象不含 `version`
（2026-11-09 删除，musical Issue #82）。

无浏览器的 provider 不直接拿到本节协议：注入提示词只给任务 SKILL 地址
（§10.5），模板使用说明 `GET {server_base_url}/web/conductor-template/SKILL.md`
由任务 SKILL 在任务确需查找、创建或更新模板时按需引用。该说明是 musical
构建产物中的静态 Markdown（源文件
`musical/frontend/public/conductor-template/SKILL.md`，见 musical/README.md），
内容是对本节与 `docs/templates.md` 的转述；接口形态变化时先更新本手册与
`docs/templates.md`，再在同一变更内同步核对两份静态 SKILL 与文档检查测试
（`podium/tests/test_documented_api_skill.py`）。

创建 / 更新 / 读取模板的响应带 `warnings` 列表，提示不阻断保存。
当前路由提示与 [模板协议](templates.md) 一致，由 `compute_warnings` 产生：

1. enum / boolean 条件未覆盖全部可能值，且没有 otherwise 或 when=true；
2. string / number / list 条件没有 otherwise 或 when=true；
3. 多条规则指向同一目标且不带 continue 时，提示规则顺序的影响；
4. 从 entry 不可达的步骤；
5. detector 返回 watch 的规则声明 reset，且 limit ≥ 2，导致每次返回都重新计数。

这些提示按当前的步骤路由与输出条目计算，不再使用旧版 status 条件或分流子图分类。

创建、更新和 validate 还会根据新鲜 metadata 快照提示未知 agent id（包括
providers 候选和 formatter.agent），只返回 warning、不阻止保存；GET 不重新检查
本机 agent 可用性。快照缺失或过期时省略该提示。`steps` 不是对象等结构错误
在读取 metadata 前处理：create/update 返回 400 template_invalid，validate 返回
200 且 errors 非空。

### 11.1 原子保存模板

```text
POST /api/templates/save
Content-Type: application/json

{
  "request_id": "client-generated-id",
  "original_name": "demo",
  "original": {"body": {…}, "canvas": {…}},
  "body": {
    "name": "demo",
    "entry": "prepare",
    "steps": {
      "prepare": {
        "provider": "codex",
        "config": "Prepare the implementation plan.",
        "routing": [{"when": true, "to": "review"}]
      },
      "review": {
        "provider": "codex",
        "config": "Review the supplied plan.",
        "extra_inputs": ["prepare.step_response"],
        "extra_input_titles": {"prepare.step_response": "Implementation plan"}
      }
    }
  },
  "canvas": {…}
}
```

`extra_inputs` 的数组顺序就是 prompt 顺序；`extra_input_titles` 的 key 必须出现在
同一步骤的数组中。缺少标题时使用 artifact key。存在值的每项生成
`# Additional Input: <title>`，缺失 artifact 整项省略且不改变其他项的相对顺序。

新建时 `original_name` 与 `original` 都为 null；更新和改名时必须发送编辑器打开时
取得的完整正文与画布。服务端在一个事务中比较原始内容、校验新正文、保存正文
与画布、改写直接父模板的 `template_ref`，并记录 `request_id`。对象键顺序不影响
比较，数组顺序与 JSON 值类型参与比较。内容先修改后恢复成打开时的完整内容仍可
保存；系统不记录中间修改，也没有模板版本号、修订号、历史或替代标识。

- 201 / 200 → 保存后的模板（`name` / `body` / `canvas` / `created_at` /
  `updated_at`）、`affected_parents`、`replayed`、`warnings` 与 `issues`；
- 400 `template_invalid` → 模板正文写入校验失败；
- 400 `canvas_invalid` → 画布写入校验失败；
- 404 `template_not_found` → 更新或改名时 `original_name` 指向的模板在保存时
  已不存在（读取后被删除）；
- 409 `template_changed` → 已保存内容与 `original` 不同，客户端保留当前编辑并提示重新加载；
- 409 `template_exists` → 新建或改名后的名称已存在；
- 409 `request_id_conflict` → 同一个请求 id 被用于不同内容。

相同 `request_id` 与相同请求内容重试时返回已提交状态，不重复写入。操作记录只保存
请求指纹、结果名称、时间、warning 与位置等结果元数据，不保存正文或画布副本。
若结果名称仍存在，响应带该名称的当前内容；若它后来被改名或删除，响应仍带
`committed: true`、`replayed: true`、`current: false`，客户端刷新模板列表。
旧的 `POST /api/templates`、`PUT /api/templates/{name}`、
`DELETE /api/templates/{name}` 与 `PUT /api/templates/{name}/canvas` 均返回
410 `template_write_api_removed`。

#### 从模板 JSON 文件创建

模板 JSON 文件格式见 [templates.md §2.4](templates.md#24-模板-json-文件)。导入先在
Web 界面读取文件并完成 provider 选择，然后把最终 `body` 原样提交到 §11.4。只有
`errors` 为空时才允许确认；`warnings` 显示给用户，但不阻止创建。导入没有单独的
服务端端点，最终创建仍调用本节接口，并且 `original_name` 与 `original` 必须都是
`null`：

```text
POST /api/templates/validate
Content-Type: application/json

{
  "name": "review",
  "entry": "check",
  "steps": {
    "check": {
      "provider": "codex",
      "config": "Review the proposed change.",
      "routing": [{"when": true, "to": "end"}]
    }
  }
}
```

```text
POST /api/templates/save
Content-Type: application/json

{
  "request_id": "cb625e58-3baa-4af6-9cd1-a2402cd84d50",
  "original_name": null,
  "original": null,
  "body": {
    "name": "review",
    "entry": "check",
    "steps": {
      "check": {
        "provider": "codex",
        "config": "Review the proposed change.",
        "routing": [{"when": true, "to": "end"}]
      }
    }
  },
  "canvas": null
}
```

文件中的 `format_version` 与 `include_provider_settings` 只控制浏览器内的文件处理，
不进入保存请求。`canvas` 使用文件原值。创建成功返回 201；重名返回
`409 template_exists`，用户可以修改 `body.name` 后用新的 `request_id` 再提交。
`400 template_invalid` 与 `400 canvas_invalid` 分别表示正文或画布未通过写入检查。
传输结果不明确时，重试必须使用完全相同的请求体和 `request_id`；收到明确失败后
修改正文时必须生成新的 `request_id`。

`body` 示例（多 provider 候选与单 provider 写法遵循 templates.md §2.3）：

```json
{
  "name": "demo",
  "entry": "a",
  "steps": {
    "a": {
      "provider": "opencode",
      "config": "Summarize the task.",
      "outputs": [{"name": "out", "format": {"type": "string"}, "consume": "once"}],
      "routing": [{"when": true, "to": "end"}]
    }
  }
}
```

```json
{
  "name": "multi",
  "entry": "review",
  "steps": {
    "review": {
      "providers": [{"provider": "opencode", "agent": "reviewer"}, {"provider": "codex"}],
      "config": "Review the change.",
      "routing": [{"when": true, "to": "end"}]
    }
  }
}
```

### 11.2 模板列表

```
GET /api/templates?limit=50&offset=0
```

200 → `{"items": [<同创建响应>], "total": N}`，按名排序，分页约定同 §1.3。

### 11.3 读取 / 删除

```
GET  /api/templates/{name}     # 200 / 404 not_found；响应含 canvas

POST /api/templates/delete
{"name":"demo", "request_id":"client-generated-id",
 "original":{"body":{…}, "canvas":{…}}}
```

删除同样比较编辑器打开时的完整正文与画布，并记录请求 id。内容变化返回
409 `template_changed`；仍被其它模板引用时返回 409 `template_in_use`，
`details.references` 给出父模板与步骤位置；成功返回 `{"deleted":"demo"}`。

读取正文与画布使用同一条数据库查询，响应中的两部分始终属于同一次读取状态。

模板体支持的字段全表见 templates.md §2（模板级字段含 `on_abnormal_exit` 与
`max_resume_depth`，语义见 §8.5）。

### 11.4 校验模板（不保存）

模板可声明 `type: "for_each"` 的步骤，其 `items` 指向 list 输出条目，`routing` 按内置布尔值 `has_item` 分别连接逐项处理步骤与列表结束后的步骤或 `end`。列表结束后的路径可以返回同一个 `for_each`；输入版本不变时，它继续输出 `has_item=false`。处理步骤通过 `extra_inputs: ["<for_each步骤>.item"]` 读取当前元素；agent 可设 `conversation_scope: "item"`，使每项使用独立的对话槽位。列表来源或路由不合法时，校验接口在 `errors` 数组返回逐项说明，保存接口会返回 `400 template_invalid`。执行记录中的 for_each job 使用 `provider: "for_each"`，`prompt_json` 保存列表来源；`<步骤>.index`、`<步骤>.total`、`<步骤>.has_item` 和 `<步骤>.item` 可通过 turn 的 artifacts 接口读取。完整模板示例见 [templates.md](templates.md#441-for_each-步骤按列表逐项处理)。

模板可声明 `type: "sub_template"` 的步骤（2026-11-16，Issue #247；规则全文见
[templates.md](templates.md#442-子模板步骤sub_template按名称引用已保存模板)）：
`template_ref` 指向已保存模板名，步骤级 `inputs` 把被引用模板声明的输入名映射
到本模板的 artifact key。步骤级 `extra_inputs` 另外选择调用方可见的 artifacts，
不要求被引用模板声明输入名；可选的 `extra_input_titles` 为每个所选 key 设置标题。
调用进入时，存在的所选内容按数组顺序组装为共享材料；每段使用
`# Additional Input: <title>`，未配置标题时使用声明中的 artifact key，不添加运行时
命名空间。系统 `OriginalRequirement` 保持原名。当前 turn 输入不写入共享调用内容，
只投递给本轮起始执行。调用内所有 agent 步骤读取同一份共享材料；嵌套调用继承后
仅追加自己的选择。校验接口检查
引用存在、映射键一致、引用链无循环与
映射来源；保存接口在写入被引用模板时对所有父模板复检同一套规则。任务
被接受时（直接发布或入队）名称引用展开为步骤内嵌的完整模板副本；此后被引用
模板修改或删除不影响该任务及其接续，接受新任务时引用无法解析则
`400 template_ref_missing`。运行记录中，调用内部的 job / 转移 / 产物使用
命名空间步骤 id（如 `work#1#coding`），父步骤自身的 job 使用
`provider: "sub_template"`，其 `step_response` 产物 = 被引用模板的
`final_response` 值。 子模板步骤支持 `outputs` 和 `format_retries`，对最终回复格式化后再按输出条件路由。
配置了 `extra_inputs` 的调用在父步骤 job 的 `prompt_json` 保存组装文本，并在
`inputs` 快照中保存可选的 `prompt_title` 和来源类型；接续使用保存文本，不会读取
父模板当前产物。接续缺少该状态时返回 `sub_template_input_missing`。早期 job 没有
结构化快照时继续读取原文本。历史 `prompt_json` 和已保存调用文本保持原文，不按
新标题格式改写。
规则可声明 `conversation: "new" / "reuse"`：New 为目标新建历史，Reuse 沿用目标历史，
默认 Reuse；对子模板生效的是内部步骤的各自历史，不改变调用产物的隔离。
例如 `{"when": true, "to": "work", "conversation": "new"}`。完整语义及旧字段兼容规则见
[Transition conversation](templates.md#443-transition-conversation)。

```
POST /api/templates/validate
Content-Type: application/json

{<与创建相同的模板 body>}
```

对任意模板 body 做「与保存完全同一套」的静态校验（同一共享检查序列：agent
值校验 → 全量静态校验 → `via=llm_endpoint` 保存门槛），供模板编辑器在保存
前获取校验结果——校验规则只在服务端实现一份，前端不自行实现（模板校验
单点化，musical Issue #92）。

- 200 → `{"errors": ["…"], "warnings": ["…"], "issues": [{"severity":"error", "code":"invalid_value", "message": "…", "path":["steps","design","extra_inputs"], "step_id": "design", "field": "extra_inputs"}]}`：校验失败不是 HTTP 错误。
  errors 非空表示该内容会在保存时被 `400 template_invalid` 拒收（errors 以
  「；」拼接后与保存接口的 message 逐字一致）；warnings 与模板 CRUD 响应的
  `warnings` 同源（同一段检查代码）。
  `issues` 同时包含 error 与 warning，带稳定的 `severity`、`code`、`message` 与
  JSON `path`；能确定位置时附加 `step_id`、`field`，单条转移规则附加从 0
  开始的 `rule_index`。未知字段是 warning 且原值保留；明确禁止的字段、封闭
  对象中的多余字段以及非法值是 error。旧客户端仍可使用 `errors` / `warnings`。
  `extra_input_titles` 的标题错误定位到
  `["steps", "<step_id>", "extra_input_titles", "<artifact_key>"]`，`field` 为
  `extra_input_titles`；标题必须是非空单行字符串，映射 key 必须同时出现在该步骤的
  `extra_inputs` 中。
- 400 `bad_request` → 请求体不是 JSON 对象（该校验接口唯一的 HTTP 错误形态）。

边界：不做重名检查（`409 template_exists` 与保存动作绑定）；`name` 必填，
缺失记入 errors。读取、发布、发送、查询与调度不重复校验已保存模板。

### 11.5 模板画布（2026-11-09 新增，schema v18；校验接口占 §11.4）

模板编辑器的画布形态存于 SQLite `template_canvas` 表（主键 = 模板名），记录
节点位置、画布视口、连线连接点与转折点。它与规则正文通过 §11.1 的保存接口
在同一事务提交。指向终态的转移照旧用
`to: null` / `to: "failed"` 表达，规则 DSL 里没有「终态节点存在」的概念，
END / FAILED 节点在画布上的显示与否只由画布 `nodes` 键的有无决定。

```
GET /api/templates/{name}/canvas
  200 → {"name": "...", "canvas": {…}, "created_at": "…", "updated_at": "…"}
  404 canvas_not_found → 模板存在但从未保存过画布
  404 not_found        → 模板不存在

PUT /api/templates/{name}/canvas
  410 template_write_api_removed → 使用 POST /api/templates/save
```

`POST /api/templates/delete` 删除模板时在同一事务删除同名画布记录。

画布 JSON 结构（当前 `version: 3`；客户端仍能读取 version 2，保存时写 version 3。
version 1 的曲线记录不再读取）：

| 字段 | 说明 |
| --- | --- |
| `version` | 结构版本，新记录使用 `3`；服务端仍接受 `2`，但不得用它覆盖已有的 `3` 记录 |
| `nodes` | 对象；键 = 节点 id（步骤 id 或终态节点 `$end`；`$failed` 随 v3 失败终止目标删除，遗留记录读取时忽略），值 = 画布坐标 `{x, y}`（数值，节点左上角）。键的有无 = 节点显示与否 |
| `edges` | 对象；键 = `{源步骤id}->{目标id}#{平行序号}`（平行序号从 0 起），version 3 的值为 `{sourceHandle, targetHandle, turningPoints?}`。连接点 id 为 `out-left/right/top/bottom`、`in-left/right/top/bottom` |
| `turningPoints` | 可选的转折点数组，按从起点到终点的顺序记录 `{x, y}`；允许空数组，不限制点数。每个坐标必须是有限数值，且相邻两个转折点必须共轴（x 相同或 y 相同，连线只允许正交折线），违反返回 400。两端连接点固定在节点边框上，不存入此数组 |
| `offset` / `waypoints` | 仅 version 2 使用。`offset` 为有限数值，`waypoints` 为共轴点列表，不设固定数量或幅值上限。version 3 不能包含这两个字段；客户端读取旧记录后按当前形态转换为转折点 |
| `viewport` | 可选；画布视口 `{x, y, zoom}`（数值），缺省 `{0, 0, 1}` |

校验口径：**只查结构，不查与规则体的交叉引用**。规则体里已不存在的条目由
客户端清理；服务端保存收到的结构，并以完整原始正文与画布比较并发变化。

> 编排 turn 的发布（`conductor_template` 字段）、jobs / artifacts 查询见 §4.1 /
> §4.2 / §4.2c（C3 交付）。

### 11.6 formatter 结果提交

`POST /api/internal/output-submit` 接收 formatter job 的新输出值，按已保存的
format 声明校验。请求为 `{"token":"<submit-token>","value":<JSON value>}`；
token 也可通过 `Authorization: Bearer <submit-token>` 提供。

| HTTP | 响应 | 处理 |
| --- | --- | --- |
| 200 | `{"ok":true}` | 首次合法值被接受；同值重复提交幂等成功 |
| 400 | `output_format_error` | 值不满足声明，返回英文原因；未接受结果时允许继续更正 |
| 400 | `bad_request` | JSON、token 或 value 字段缺失或请求结构错误 |
| 404 | `unknown_token` | 令牌未知或 formatter 已结束；不接受迟到结果 |
| 409 | `output_already_submitted` | 已接受合法值，后续提交的合法值与其冲突；原值不变 |

非法值不写入产物。两条 formatter 通道复用同一结果检查，规则见
[templates.md §6.2](templates.md#62-format-的类型系统配置-schema)。

## 12. Web 静态托管（/web 前缀）

Web 界面由 workspace 成员 musical 提供（React + Vite 构建的静态产物）。
podium 把产物目录挂载到 `/web/` 路径前缀下：浏览器打开
`http://<host>:<port>/` 会自动跳转到 `/web/` 进入界面。

### 12.1 配置

| 配置 | 环境变量 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--webroot` | `PODIUM_WEBROOT` | 自动推导 | Web 界面静态资源目录 |
| `--cors-origin` | `PODIUM_CORS_ORIGIN` | 关闭 | 开发跨域允许的来源 |
| —（仅环境变量） | `PODIUM_AUTO_CONTINUE` | 开启 | 重启后的自动接续（2026-11-15 增补，Issue #225 / #231；接续语义修订 Issue #234；Task #235 起 parallel 波全分支接续）：启动后对每个「最新 turn 为 incomplete + server_restarted」的会话（强杀由恢复写入、优雅停机由停机路径写入，来路不限）自动发布一条 `continue` 输入（模板 turn 一律尝试从断开步骤接续，不读 `on_abnormal_exit`——服务重启是基础设施事件、不是用户决定；被中断的 parallel 分流轮全分支接续；快照变化 / 无断开步骤 / 链超限时退回从头跑）；取值 `0` / `false` / `no` / `off`（不区分大小写）关闭 |

webroot 推导顺序：

1. 显式配置（`--webroot` / `PODIUM_WEBROOT`）优先；
2. 否则用 `$PODIUM_HOME/share/web`（目录存在时；发布包安装由安装脚本
   把包内 `musical/` 目录复制到这里）；
3. 否则扫描 `sys.path` 探测已安装的 musical：返回第一个含 `index.html`
   的 `<入口>/conductor/musical` 目录——可编辑安装命中 `musical/src`，
   wheel 安装命中 `site-packages`，两种运行形态同一条查找逻辑；
4. 都不存在时静态路由照常注册，但页面入口返回统一 404：启动日志打一条
   说明，其余功能不受影响；运行期把目录切到有效路径后同一进程即可提供
   界面（对未配置 webroot 的既有部署零影响）。

安装状态由安装脚本生成的服务配置显式传 `--webroot` 指向
`$PODIUM_HOME/share/web`（见 installer/README.md）。

### 12.2 路由行为

服务目录保存在进程内状态（`WebrootState`）：`path` 是当前服务目录，
`startup_path` 是启动目录（进程内不变，重启后按启动配置重新推导）。静态
请求在请求开始时读取当前 `path`：切换目录从下一个请求起生效，进行中的
请求继续使用开始时的目录。

- `GET /` → 当前 webroot 目录存在时 `302 Found`，`Location: /web/`；
  目录不存在时返回统一 404；
- `GET /web`（无尾斜杠）→ 目录存在时 `302 Found`，`Location: /web/`；
  目录不存在时返回统一 404（与 `GET /` 同一判定）——aiohttp 的
  通配路由模式要求路径里的字面斜杠，无尾斜杠的 `/web` 不会命中
  `/web/{tail:.*}` 通配路由，必须显式注册归一跳转；
- `GET /web/{tail}` 提供静态文件：`/web/`（tail 为空）返回 webroot 的
  `index.html`；目录路径自动尝试目录内的 `index.html`；
- 未命中的 `/web/` 路径返回统一 404 错误形态；不做单页应用的路径回退
  ——前端用 hash 路由（`#/session/:sid`、`#/settings/...` 各有独立
  URL，可直接打开对应页面），hash 部分不发送到服务端，无需回退逻辑；
- 未知 `/api`、`/ws` 路径有显式备用路由返回统一 404；根层级其余未命中
  路径（如 `/no-such-page`）由路由表最后的兜底通配返回统一 404 错误
  形态（不回落 aiohttp 默认纯文本 404）；
- 静态资源不做鉴权——界面本身不含数据，全部数据经 `/api` 与 `/ws`
  按既有策略鉴权。

注册顺序约束（实现必须遵守，改动路由表时保持）：

- 静态通配路由（`/web/{tail:.*}`）注册在全部 API / WS 路由**之后**——
  aiohttp 按注册顺序匹配资源，先注册会先匹配同路径的 API 请求；
- 统一 404 兜底通配（`/{tail:.*}`）注册在静态路由之后，是路由表最后
  一条资源；
- 静态处理逻辑显式排除 `/api` 与 `/ws` 前缀——即使注册顺序被误改，
  接口路径也只会得到 404，不会被当成静态文件服务。

### 12.3 PyInstaller 打包

podium 的 PyInstaller 二进制**不内嵌 musical**：musical 是与 podium
各自独立发布、独立安装的产物（macOS 进 Conductor.app 的 Resources，
Linux / Windows 随发布包的 `musical/` 目录由安装脚本装进
`$PODIUM_HOME/share/web`）。推导顺序第 3 步的 sys.path 探测只覆盖
开发工作区（`musical/src`）与 wheel 安装（`site-packages`）两种形态；
直接运行裸 podium 二进制且未安装 musical 时按第 2 / 4 步处理（命中
`share/web`，或第 4 步静态路由照常注册、页面入口返回统一 404）。

### 12.4 开发跨域（cors_origin）

开发期前端用独立端口的服务器时，浏览器跨域调用 `/api/*` 会被同源策略
拦截。配置 `--cors-origin http://<前端地址>:<端口>` 后：

- `/api/*` 的响应（含业务错误与 401）带
  `Access-Control-Allow-Origin: <配置值>`；
- 预检请求（`OPTIONS /api/*`）返回 204，带允许的方法与请求头
  （回显 `Access-Control-Request-Headers`）；预检不带用户凭证，
  在鉴权中间件之前应答，不会被 401 拒绝；
- 只作用于 `/api/*`：静态资源与界面同源不需要跨域头；WebSocket
  不受浏览器同源策略限制（配合 `?token=` 即可），不在处理范围。

生产部署应让界面与 API 同源，不需要本配置。

### 12.5 运行期目录设置（settings/webroot，work item #271）

桌面 Settings → Debug 页面在进程运行期间切换 Web 界面静态目录（调试另一份
构建产物）。两个值只保存在进程内状态（§12.2 的 `WebrootState`），不写数据库
与配置文件：重启后按启动配置重新推导，`startup_path` 随之恢复。多个更新请求
按实际赋值顺序生效（后到者覆盖先到的）。

```bash
# 读取当前目录与启动目录
curl --fail-with-body http://127.0.0.1:4099/api/settings/webroot
# {"path": "/srv/musical/build-a", "startup_path": "/srv/musical/build-a"}

# 切换到另一份构建产物
curl --fail-with-body -X PUT \
  -H 'Content-Type: application/json' \
  --data '{"path": "/srv/musical/build-b"}' \
  http://127.0.0.1:4099/api/settings/webroot
# {"path": "/srv/musical/build-b", "startup_path": "/srv/musical/build-a"}
```

- `GET /api/settings/webroot` → `200 {"path": "...", "startup_path": "..."}`；
- `PUT /api/settings/webroot`，请求体 `{"path": "..."}` → `200`，响应体同 GET。
  校验只在写入入口做：`path` 必须是非空字符串；按 `~` 展开并解析为绝对
  路径（相对路径按 podium 进程的工作目录解释）；目标必须是现存目录
  （指向目录的符号链接计为目录）。任一不满足返回统一 400 `bad_request`，
  当前值不变。不检查 `index.html` 与构建产物——现存目录即可设置；
- 切回启动目录没有专门端点：把 `startup_path` 作为普通 `path` 再 PUT 一次
  （Debug 页面的 Reset 按钮即此操作）；
- 网络失败后可再 GET 查询实际生效值；
- 鉴权同对外 API（§1.1，Basic / Token）；静态资源本身不做鉴权（见 §12.2）。

## 13. 文件接口（workdir 只读，W6）

本章含两组只读文件接口：**会话级**（嵌套在会话下，§13.1–§13.4，根目录 =
会话 `default_workdir`）与**服务器级**（§13.5，`GET /api/fs`，浏览服务器
所在机器的真实目录；§13.6，按 workdir 浏览与读文件，不需要会话 id；
§13.7，按白名单读取图片文件的原始字节）。只读：不提供写入与上传；
二进制只放行图片类扩展名（§13.7），其余不做二进制下载。鉴权同对外 API
（§1.1，Basic / Token）。

### 13.1 列目录

```bash
curl "http://127.0.0.1:4099/api/sessions/<sid>/fs?path=src"
```

`path` 为相对路径，缺省 = 根目录。响应：

```json
{
  "path": "src",
  "parent": "",
  "entries": [
    {"name": "main", "type": "dir", "size": null, "modified_at": "2026-10-26T12:00:00.000Z"},
    {"name": "util.py", "type": "file", "size": 1204, "modified_at": "2026-10-26T11:58:00.000Z"}
  ],
  "truncated": false
}
```

- 条目含隐藏文件（点号开头的文件照常列出）；**目录在前、同类型按名称排序**；
- `size` 仅文件有值（目录为 null）；`modified_at` 为 ISO 8601 UTC 毫秒；
- 单层条目上限 **2000**：超出截断到 2000 条并置 `truncated=true`；
- `path` 是目标目录相对根的 posix 路径（根为 `""`）；`parent` 是上一级相对
  路径（根为 null）。

### 13.2 读文件内容

```bash
curl "http://127.0.0.1:4099/api/sessions/<sid>/fs/content?path=src/util.py"
```

```json
{
  "path": "src/util.py",
  "name": "util.py",
  "size": 1204,
  "binary": false,
  "encoding": "utf-8",
  "lines": 42,
  "truncated": false,
  "content": "…"
}
```

- 单文件预览读取上限 **2 MiB**：超出截断到上限并置
  `truncated=true`，预览场景不报错；`size` 如实给磁盘全量大小；
- 二进制检测：文件前 **8 KiB** 含 NUL 字节即判定 `binary=true`——此时
  `content` 为 null、`encoding` 为 null（只做文本预览，不提供二进制下载）；
- 编码以 **UTF-8 优先**，解码失败按 **latin-1** 备用解码并如实标注
  `encoding`（latin-1 对任意字节都有解，不会再次失败）；
- `lines` 是返回内容（可能被截断）的行数统计。

### 13.3 路径包含规则（安全边界）

- 根目录与请求路径都先做 `Path.resolve()`（**跟随符号链接**），解析结果
  必须在根目录内（含根本身），否则 400 `path_outside_workdir`（消息写明
  只允许会话工作目录内的相对路径）；
- 判定以解析后的落点为准：`..` 写法解析后回到根内的照常放行；根内符号
  链接指向根内目标的照常放行；**绝对路径与经符号链接跳到根外的一律拒绝**
  （绝对路径落在根目录内的同样按包含规则放行）；
- 会话不存在 → 404；目标不存在 / 类型不符（列目录撞文件、读内容撞目录或
  非常规文件）→ 404 `not_found`；操作系统权限错误（PermissionError）→
  403 `forbidden`；
- 会话工作目录本身已不存在 → 404（按路径不存在处理）。

### 13.4 根外目标路径的查看口径（2026-11-15 Issue #232 定稿）

agent 的 tool_call 目标与输出文本里的文件路径可以是服务器上任意绝对路径
（workdir 之外，典型如 `$HOME/.agents/tmp/` 下的临时产物截图）。会话级
文件接口（§13.1 / §13.2 / §13.7）对越出浏览根的相对路径仍一律 400
`path_outside_workdir`，服务端行为不变；根外文件的查看走 §13.6 的
workdir 级接口：

- **浏览根 = 文件所在目录**。前端统一拆分（`makePathTarget`）：路径在
  turn workdir 内 → 会话相对路径走会话级接口（行为与旧版一致）；在
  workdir 外 → `sessionId=null` + 所在目录 + 文件名走 workdir 级接口，
  抽屉以该目录为根浏览（不能向上一级），头部 chip 显示该目录；
- **`~` / `~user` 写法原样传递**，由服务端 expanduser 展开（§13.5 同一套
  归一化）——浏览器可能在另一台机器上，不能在浏览器本地展开家目录；
- 可点入口三个：时间线 tool 行的文件链接、右栏 FILES 行、agent 消息文本
  （think / message / 最终回复）里的 markdown 文件链接（`/` 绝对、`~`
  家目录、`file://` 本地写法）；用户消息文本与抽屉内文件预览不链接。

安全口径与 §13.5 同一论证：workdir 级接口在全局鉴权中间件覆盖内，与
`WS /ws/terminal`（同一鉴权下提供完整 shell）相比不扩大暴露范围；只读、
2 MiB 截断、图片扩展名白名单、CSP 响应头全部沿用。前端只对 agent 输出中
出现且通过路径可信度过滤（`isPlausibleFilePath`，URL / glob / shell
元字符一律不点）的路径发起请求，不提供任意输入路径的打开入口。

### 13.5 服务器级目录列举

`GET /api/fs?path=<路径>` —— 列出服务器所在机器上指定目录的**单层子目录**，
只列目录不列文件。用途：打开会话弹窗（S1）workdir 输入的服务器目录补全
（补全候选来自真实文件系统，而不是浏览器本地的历史记录）。

```bash
curl "http://127.0.0.1:4099/api/fs?path=~%2Fprojects"
```

`path` 缺省或空串等同 `~`（podium 运行用户的家目录）。响应：

```json
{
  "path": "/Users/alice/projects",
  "parent": "/Users/alice",
  "entries": [
    {"name": "conductor", "type": "dir", "size": null, "modified_at": "2026-10-26T12:00:00.000Z"}
  ],
  "truncated": false
}
```

- **路径归一化**：`os.path.abspath(os.path.expanduser(path))` —— 与会话创建
  时对 workdir 的处理完全同一套：`~` / `~user` 展开为运行用户家目录、相对
  路径按 podium 进程当前工作目录解释、`.` / `..` / 尾斜杠在归一化时统一
  处理掉。补全给出的路径与会话创建实际写入数据库的目录因此总是一致；
- `path` = 归一化后的绝对路径（回显服务器实际解释结果）；`parent` = 上一级
  目录，文件系统根时为 null；
- 条目**只含目录**：真实目录 + 指向目录的符号链接（跟随链接判定），点号
  开头的隐藏目录照常列出；按名称升序；文件一律不返回；
- 条目 `type` 恒为 `"dir"`、`size` 恒为 null；`modified_at` 为 ISO 8601 UTC
  毫秒；
- 单层上限 **2000** 条：超出截断到 2000 条并置 `truncated=true`（口径同
  §13.1）；
- 错误：目标不存在 / 不是目录 → 404 `not_found`；操作系统权限错误 → 403
  `forbidden`；错误形态同统一 JSON 形状（§1.2）；鉴权同 §1.1（无豁免，
  全局中间件自动覆盖）。

**安全口径**：

1. 只读、只列目录名：不提供文件内容（内容读取仍只有会话级接口 §13.2），
   不提供任何写操作；
2. 不做路径包含限制（§13.3 不适用）：接口用途即浏览整机目录（workdir
   补全需要机器上的真实目录）；`WS /ws/terminal`（§16）已在同一套鉴权下
   提供完整 shell，本接口不扩大暴露范围；
3. 鉴权必填，与全部对外 API 使用同一套鉴权。

### 13.6 按 workdir 浏览与读文件（不需要会话 id）

空白草稿页（blank draft）还没有会话 id，但 workdir 已选定；文件查看抽屉
在这类场景走服务器级 `workdir` 根的两个接口，响应形态与会话级接口
（§13.1 / §13.2）完全一致，复用同一套路径包含、截断与二进制判定规则。

`workdir` 参数即「浏览根目录」：除空白草稿页外，也用于根外文件的所在
目录（§13.4，Issue #232）——任一存在的目录都可以作为参数，服务端不做
目录类型限制。这与 §8.2「临时目录不能当会话 / 轮 workdir」不冲突：§8.2
管的是会话工作目录的选择（临时目录会被清理，写进 default_workdir 会让
文件面板整体失效），本节管的是浏览根的只读取数（目录消失按 404 处理）。

`GET /api/fs/browse?workdir=<绝对路径或 ~ 路径>&path=<相对路径>` —— 列出
workdir 内一个目录（`path` 缺省 = 根目录）：

```bash
curl "http://127.0.0.1:4099/api/fs/browse?workdir=~%2Fprojects%2Fconductor&path=src"
```

`GET /api/fs/content?workdir=<绝对路径或 ~ 路径>&path=<相对路径>` —— 读
workdir 内一个文件的内容：

```bash
curl "http://127.0.0.1:4099/api/fs/content?workdir=~%2Fprojects%2Fconductor&path=README.md"
```

- `workdir` 归一化同 §13.5（`os.path.abspath(os.path.expanduser(...))`），
  与会话创建时对 workdir 的处理同一套；缺 `workdir` 参数 → 400
  `bad_request`；
- `path` 是相对 workdir 根的相对路径；响应里 `path` / `parent` 相对 workdir
  根（§13.1 口径）；内容响应同 §13.2（2 MiB 截断、binary 嗅探、UTF-8 /
  latin-1 编码标注）；
- 路径包含规则同 §13.3（根换成归一化后的 workdir）：解析后落在 workdir 外
  → 400 `path_outside_workdir`；
- workdir 不存在 / 不是目录 → 404 `not_found`；权限错误 → 403 `forbidden`；
- 安全口径同 §13.5：只读，不提供任何写操作；鉴权必填。

### 13.7 图片原始字节（会话级 + workdir 级，2026-11-06）

`GET /api/sessions/<sid>/fs/raw?path=<相对路径>` 与
`GET /api/fs/raw?workdir=<绝对路径或 ~ 路径>&path=<相对路径>` —— 读取
workdir 内**图片文件**的原始字节。用途：文件查看抽屉的图片预览
（§13.2 对二进制文件一律 `content=null`，图片在抽屉里原本只能显示
「binary file — preview unavailable」；前端取本端点字节走 objectURL 渲染
`<img>`，空白草稿态走 workdir 级 raw 端点）。

```bash
curl "http://127.0.0.1:4099/api/sessions/<sid>/fs/raw?path=shot.png"
curl "http://127.0.0.1:4099/api/fs/raw?workdir=~%2Fprojects%2Fconductor&path=shot.png"
```

- **扩展名白名单**（大小写不敏感）→ Content-Type：`.png→image/png`、
  `.jpg/.jpeg→image/jpeg`、`.gif→image/gif`、`.webp→image/webp`、
  `.bmp→image/bmp`、`.ico→image/x-icon`、`.avif→image/avif`、
  `.svg→image/svg+xml`；白名单外一律 400 `bad_request`（raw 只服务图片，
  文本仍走 §13.2，任意字节下载不在本接口的暴露范围）；
- 字节**原样返回、不截断**（2 MiB 上限不适用：图片预览没有文本截断语义；
  响应整体读入内存，与会话附件端点 §15 的取字节实现同一形态）；
- 响应头固定携带 `Content-Security-Policy: default-src 'none'` 与
  `X-Content-Type-Options: nosniff`：前端正常路径把字节当作 `<img>` 数据用
  （CSP 不参与），直接把响应当文档打开（如 SVG）时禁掉脚本执行；
- 路径包含规则、存在性 / 类型 / 权限错误映射同 §13.3（存在性检查先于扩展
  名检查：不存在的非图片路径得到 404 而不是 400）；workdir 归一化与缺参
  400 同 §13.6；
- 会话不存在 → 404；目标不是普通文件（目录等）→ 404；权限错误 → 403
  `forbidden`；鉴权同 §1.1。

### 13.8 Download original files

`GET /api/sessions/{sid}/fs/download?path=<relative path>` and
`GET /api/fs/download?workdir=<root>&path=<relative path>` download readable
regular files with the existing authentication headers. Example:

```bash
curl --get "$PODIUM_URL/api/fs/download" --data-urlencode 'workdir=~' \
  --data-urlencode 'path=archive.zip' --output archive.zip
```

For native browser downloads, POST to either of those URLs using the configured
Basic or Bearer credentials. This opens the file to check availability without
reading its contents and returns `{ "ticket": "<opaque credential>" }` with
`Cache-Control: no-store`. Navigate to
`GET /api/fs/download-file?ticket=<credential>` to download without custom headers.
The ticket authorizes only the resolved file, expires after 60 seconds, and is
consumed by the first GET. It cannot authorize other APIs. Expired, missing or
reused tickets return 401; retry by requesting a new ticket. Restart discards
outstanding tickets. The server retains at most 1024 ticket records, discarding
expired records and then the oldest record when necessary. This bounds credential
storage, not file size. No long-lived password or API token is included in the URL.

The native response has `Content-Disposition: attachment`, an encoded filename,
`Content-Type: application/octet-stream`, `Content-Length` from the opened file,
and `Cache-Control: no-store`. There is no application download size limit.
Bytes stream in chunks of at most 256 KiB without text decoding or preview
truncation; the browser download manager writes the response instead of the page
collecting a complete Blob. The size is fixed when the file opens: appended data
is excluded and shortening the file interrupts the transfer. Cancelling a native
download closes the request. Tickets are for starting a download, not resuming it.

Path resolution and containment follow §13.3 and §13.6; missing files and
non-regular files return 404, permission errors return 403. Image preview remains
on §13.7. Credential request errors appear in the existing toast; errors after
native transfer starts are handled by the browser download manager.

## 14. 用量与任务耗时统计

`GET /api/stats?daily_days=7|30` 返回 token、任务数量、任务耗时和当前会话数量。
鉴权规则与其他对外 API 相同（§1.1）。`daily_days` 缺省为 7，只接受 7 或
30；其他值返回 400 `bad_request`。

请求没有请求体。缺省 7 天与明确请求 30 天的示例如下：

```http
GET /api/stats HTTP/1.1
Authorization: Bearer <credential>
```

```http
GET /api/stats?daily_days=30 HTTP/1.1
Authorization: Bearer <credential>
```

非法参数示例：

```http
GET /api/stats?daily_days=14 HTTP/1.1
Authorization: Bearer <credential>

HTTP/1.1 400 Bad Request
Content-Type: application/json

{"error":{"code":"bad_request","message":"daily_days only accepts 7 or 30"}}
```

### 14.1 时间范围与数据归属

- 时间范围按 UTC 自然日计算。7 天包含今天及前 6 天，30 天包含今天及前
  29 天；查询范围从首日 00:00 开始，到明日 00:00 结束，不包含结束时刻。
  今天包含从 00:00 到请求时刻已经保存的数据。
- `turns`、token、任务结果和耗时按任务的 `created_at` 归入日期。
  provider token 虽来自 job 报告，也按所属任务的 `created_at` 归入日期。
  `jobs` 和 `formatter_count` 按 job 自身的 `created_at` 计入范围。
- 跨日任务的全部 token 和耗时归入任务开始日。范围开始前创建、范围内结束的
  任务不计入；范围内创建、范围结束后仍在运行的任务计入，并在耗时覆盖数据中
  归为 `in_progress_turns`。
- `turns`、`jobs`、token、耗时、结果、`daily_turns`、`daily_tokens` 和
  `timing.daily` 使用 `daily_days` 指定的范围。`trend_history` 是例外，
  固定返回该范围之前连续 6 个 UTC 自然日。`sessions` 是请求时的当前状态，
  不使用日期范围。
- 活跃任务与已删除会话的统计记录一起读取。删除会话不会减少历史统计；
  `sessions` 除外。
- `generated_at` 是响应生成时的 UTC 毫秒时间。

### 14.2 完整响应示例

下面的 7 天示例包含两个 provider、没有任务的日期、完整零 token 任务、
不完整用量和进行中任务。每日数组与四种耗时分布均完整列出。

```json
{
  "generated_at": "2026-11-24T16:00:00.000Z",
  "turns": {"count": 4, "prev_count": 2, "delta_pct": 100.0},
  "jobs": {"count": 5, "formatter_count": 1},
  "tokens": {
    "input": 100,
    "output": 150,
    "cache_read": 800,
    "cache_write": 100,
    "reasoning_output": 50,
    "total": 1200,
    "available": true
  },
  "sessions": {"total": 3, "active": 1, "waiting": 0},
  "range": {"start": "2026-11-18", "end": "2026-11-24"},
  "coverage": {
    "turns": 4,
    "reported_turns": 2,
    "partial_turns": 1,
    "unavailable_turns": 1,
    "unverified_turns": 0
  },
  "provider_tokens": [
    {"provider": "codex", "input": 100, "output": 150, "cache_read": 800, "cache_write": 100, "reasoning_output": 50, "total": 1200, "reported_turns": 1},
    {"provider": "zcode", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 1}
  ],
  "daily_tokens": [
    {"date": "2026-11-18", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0, "providers": []},
    {"date": "2026-11-19", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0, "providers": []},
    {"date": "2026-11-20", "input": 100, "output": 150, "cache_read": 800, "cache_write": 100, "reasoning_output": 50, "total": 1200, "reported_turns": 1, "providers": [{"provider": "codex", "input": 100, "output": 150, "cache_read": 800, "cache_write": 100, "reasoning_output": 50, "total": 1200, "reported_turns": 1}]},
    {"date": "2026-11-21", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0, "providers": []},
    {"date": "2026-11-22", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 1, "providers": [{"provider": "zcode", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 1}]},
    {"date": "2026-11-23", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0, "providers": []},
    {"date": "2026-11-24", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0, "providers": []}
  ],
  "trend_history": [
    {"date": "2026-11-12", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0},
    {"date": "2026-11-13", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0},
    {"date": "2026-11-14", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0},
    {"date": "2026-11-15", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0},
    {"date": "2026-11-16", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0},
    {"date": "2026-11-17", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0}
  ],
  "daily_turns": [
    {"date": "2026-11-18", "count": 0},
    {"date": "2026-11-19", "count": 0},
    {"date": "2026-11-20", "count": 1},
    {"date": "2026-11-21", "count": 0},
    {"date": "2026-11-22", "count": 1},
    {"date": "2026-11-23", "count": 1},
    {"date": "2026-11-24", "count": 1}
  ],
  "provider_share": [
    {"provider": "codex", "tokens": 1200, "pct": 100}
  ],
  "outcomes": [
    {"status": "completed", "count": 2, "pct": 50},
    {"status": "incomplete", "count": 1, "pct": 25},
    {"status": "running", "count": 1, "pct": 25}
  ],
  "timing": {
    "version": 1,
    "available": true,
    "coverage": {
      "ended_turns": 3,
      "samples": 2,
      "incomplete_turns": 1,
      "interrupted_turns": 0,
      "unreported_turns": 0,
      "in_progress_turns": 1
    },
    "summary": {
      "count": 2,
      "wall_ms": 71000,
      "tool_ms": 20000,
      "human_ms": 31000,
      "agent_ms": 20000,
      "mean_wall_ms": 35500,
      "p50_wall_ms": 1000,
      "p95_wall_ms": 70000
    },
    "daily": [
      {"date": "2026-11-18", "ended_turns": 0, "unreported_turns": 0, "incomplete_turns": 0, "interrupted_turns": 0, "summary": {"count": 0, "wall_ms": 0, "tool_ms": 0, "human_ms": 0, "agent_ms": 0, "mean_wall_ms": null, "p50_wall_ms": null, "p95_wall_ms": null}},
      {"date": "2026-11-19", "ended_turns": 0, "unreported_turns": 0, "incomplete_turns": 0, "interrupted_turns": 0, "summary": {"count": 0, "wall_ms": 0, "tool_ms": 0, "human_ms": 0, "agent_ms": 0, "mean_wall_ms": null, "p50_wall_ms": null, "p95_wall_ms": null}},
      {"date": "2026-11-20", "ended_turns": 1, "unreported_turns": 0, "incomplete_turns": 0, "interrupted_turns": 0, "summary": {"count": 1, "wall_ms": 70000, "tool_ms": 20000, "human_ms": 30000, "agent_ms": 20000, "mean_wall_ms": 70000, "p50_wall_ms": 70000, "p95_wall_ms": 70000}},
      {"date": "2026-11-21", "ended_turns": 0, "unreported_turns": 0, "incomplete_turns": 0, "interrupted_turns": 0, "summary": {"count": 0, "wall_ms": 0, "tool_ms": 0, "human_ms": 0, "agent_ms": 0, "mean_wall_ms": null, "p50_wall_ms": null, "p95_wall_ms": null}},
      {"date": "2026-11-22", "ended_turns": 1, "unreported_turns": 0, "incomplete_turns": 0, "interrupted_turns": 0, "summary": {"count": 1, "wall_ms": 1000, "tool_ms": 0, "human_ms": 1000, "agent_ms": 0, "mean_wall_ms": 1000, "p50_wall_ms": 1000, "p95_wall_ms": 1000}},
      {"date": "2026-11-23", "ended_turns": 1, "unreported_turns": 0, "incomplete_turns": 1, "interrupted_turns": 0, "summary": {"count": 0, "wall_ms": 0, "tool_ms": 0, "human_ms": 0, "agent_ms": 0, "mean_wall_ms": null, "p50_wall_ms": null, "p95_wall_ms": null}},
      {"date": "2026-11-24", "ended_turns": 0, "unreported_turns": 0, "incomplete_turns": 0, "interrupted_turns": 0, "summary": {"count": 0, "wall_ms": 0, "tool_ms": 0, "human_ms": 0, "agent_ms": 0, "mean_wall_ms": null, "p50_wall_ms": null, "p95_wall_ms": null}}
    ],
    "histograms": [
      {"metric": "wall", "count": 2, "zero_count": 0, "p50_ms": 1000, "p95_ms": 70000, "bins": [{"lower_ms": 1, "upper_ms": 1000, "count": 0}, {"lower_ms": 1000, "upper_ms": 10000, "count": 1}, {"lower_ms": 10000, "upper_ms": 60000, "count": 0}, {"lower_ms": 60000, "upper_ms": 300000, "count": 1}, {"lower_ms": 300000, "upper_ms": 900000, "count": 0}, {"lower_ms": 900000, "upper_ms": 3600000, "count": 0}, {"lower_ms": 3600000, "upper_ms": null, "count": 0}]},
      {"metric": "tool", "count": 2, "zero_count": 1, "p50_ms": 0, "p95_ms": 20000, "bins": [{"lower_ms": 1, "upper_ms": 1000, "count": 0}, {"lower_ms": 1000, "upper_ms": 10000, "count": 0}, {"lower_ms": 10000, "upper_ms": 60000, "count": 1}, {"lower_ms": 60000, "upper_ms": 300000, "count": 0}, {"lower_ms": 300000, "upper_ms": 900000, "count": 0}, {"lower_ms": 900000, "upper_ms": 3600000, "count": 0}, {"lower_ms": 3600000, "upper_ms": null, "count": 0}]},
      {"metric": "human", "count": 2, "zero_count": 0, "p50_ms": 1000, "p95_ms": 30000, "bins": [{"lower_ms": 1, "upper_ms": 1000, "count": 0}, {"lower_ms": 1000, "upper_ms": 10000, "count": 1}, {"lower_ms": 10000, "upper_ms": 60000, "count": 1}, {"lower_ms": 60000, "upper_ms": 300000, "count": 0}, {"lower_ms": 300000, "upper_ms": 900000, "count": 0}, {"lower_ms": 900000, "upper_ms": 3600000, "count": 0}, {"lower_ms": 3600000, "upper_ms": null, "count": 0}]},
      {"metric": "agent", "count": 2, "zero_count": 1, "p50_ms": 0, "p95_ms": 20000, "bins": [{"lower_ms": 1, "upper_ms": 1000, "count": 0}, {"lower_ms": 1000, "upper_ms": 10000, "count": 0}, {"lower_ms": 10000, "upper_ms": 60000, "count": 1}, {"lower_ms": 60000, "upper_ms": 300000, "count": 0}, {"lower_ms": 300000, "upper_ms": 900000, "count": 0}, {"lower_ms": 900000, "upper_ms": 3600000, "count": 0}, {"lower_ms": 3600000, "upper_ms": null, "count": 0}]}
    ]
  }
}
```

### 14.3 字段全集

成功响应始终返回下列全部字段。数组可以为空，但字段本身不会省略。

顶层字段和基础统计字段：

| 路径 | 类型 | 说明 |
| --- | --- | --- |
| `generated_at` | string | 响应生成时刻，UTC ISO 8601 毫秒格式 |
| `turns.count` | integer | 当前范围内创建的任务数 |
| `turns.prev_count` | integer | 前一个同样长度范围内创建的任务数 |
| `turns.delta_pct` | number \| null | 相对前一范围的变化百分比，保留一位小数；无法计算时为 `null` |
| `jobs.count` | integer | 当前范围内创建的 job 行数 |
| `jobs.formatter_count` | integer | 当前范围内 `kind=formatter` 的 job 行数 |
| `tokens.input` | integer | 完整 v2 用量中的非缓存输入 token |
| `tokens.output` | integer | 完整 v2 用量中的非推理输出 token |
| `tokens.cache_read` | integer | 完整 v2 用量中的缓存读取 token |
| `tokens.cache_write` | integer | 完整 v2 用量中的缓存写入 token |
| `tokens.reasoning_output` | integer | 完整 v2 用量中的推理输出 token |
| `tokens.total` | integer | 上述五类 token 之和 |
| `tokens.available` | boolean | 当前范围内是否存在至少一个完整 v2 用量记录 |
| `sessions.total` | integer | 请求时的会话总数 |
| `sessions.active` | integer | 请求时存在 pending 或 running 任务的会话数 |
| `sessions.waiting` | integer | active 中存在等待人工输入 job 的会话数 |
| `range.start` | string | 当前范围首日，UTC `YYYY-MM-DD` |
| `range.end` | string | 当前范围末日，UTC `YYYY-MM-DD` |
| `coverage.turns` | integer | 当前范围内的任务总数 |
| `coverage.reported_turns` | integer | 用量状态为 complete 的 v2 任务数 |
| `coverage.partial_turns` | integer | 用量状态为 partial 的 v2 任务数 |
| `coverage.unavailable_turns` | integer | 没有用量、用量状态为 unavailable 或用量不一致的 v2 任务数 |
| `coverage.unverified_turns` | integer | 没有 `usage_schema_version=2` 的旧用量任务数 |
| `provider_tokens` | `ProviderTokenBreakdown[]` | 按实际 job provider 汇总的完整 v2 token |
| `daily_tokens` | `DailyTokenBreakdown[]` | 当前范围内逐日 token；按日期升序并补齐没有数据的日期 |
| `trend_history` | `DatedTokenBreakdown[]` | 当前范围之前连续 6 个自然日的 token |
| `daily_turns` | `{date:string,count:integer}[]` | 当前范围内逐日任务数；按日期升序并补齐没有数据的日期 |
| `provider_share` | `{provider:string,tokens:integer,pct:integer}[]` | token 大于 0 的 provider 占比，按 token 数降序 |
| `outcomes` | `{status:string,count:integer,pct:integer}[]` | 按任务状态统计的数量与整数百分比 |
| `timing` | `TimingStatistics` | 当前范围内的任务耗时统计 |

`TokenBreakdown` 及使用它的对象：

| 路径 | 类型 | 说明 |
| --- | --- | --- |
| `TokenBreakdown.input` | integer | 非缓存输入 token |
| `TokenBreakdown.output` | integer | 非推理输出 token |
| `TokenBreakdown.cache_read` | integer | 缓存读取 token |
| `TokenBreakdown.cache_write` | integer | 缓存写入 token |
| `TokenBreakdown.reasoning_output` | integer | 推理输出 token |
| `TokenBreakdown.total` | integer | 五类 token 之和 |
| `TokenBreakdown.reported_turns` | integer | 该分组包含的完整 v2 用量记录数 |
| `ProviderTokenBreakdown.provider` | string | job 的 provider；没有名称的历史记录使用 `unknown` |
| `ProviderTokenBreakdown.*` | `TokenBreakdown` | 该 provider 的 token 和完整记录数 |
| `DailyTokenBreakdown.date` | string | UTC `YYYY-MM-DD` |
| `DailyTokenBreakdown.*` | `TokenBreakdown` | 该日的 token 和完整记录数 |
| `DailyTokenBreakdown.providers` | `ProviderTokenBreakdown[]` | 该日按 provider 分组的 token |
| `DatedTokenBreakdown.date` | string | UTC `YYYY-MM-DD` |
| `DatedTokenBreakdown.*` | `TokenBreakdown` | 该日的 token 和完整记录数 |

`TimingStatistics` 及其对象：

| 路径 | 类型 | 说明 |
| --- | --- | --- |
| `timing.version` | integer | 固定为 `1` |
| `timing.available` | boolean | 是否至少有一个完整耗时样本 |
| `timing.coverage.ended_turns` | integer | 当前范围内已结束的任务数 |
| `timing.coverage.samples` | integer | 已结束且耗时状态为 complete 的任务数 |
| `timing.coverage.incomplete_turns` | integer | 耗时状态为 incomplete 的已结束任务数 |
| `timing.coverage.interrupted_turns` | integer | 耗时状态为 interrupted 的已结束任务数 |
| `timing.coverage.unreported_turns` | integer | 没有耗时记录的已结束任务数 |
| `timing.coverage.in_progress_turns` | integer | 当前范围内未结束的任务数 |
| `timing.summary` | `DurationSummary` | 当前范围内所有完整耗时样本的统计 |
| `timing.daily` | `DailyDuration[]` | 当前范围内逐日耗时；按日期升序并补齐没有数据的日期 |
| `timing.histograms` | `DurationHistogram[]` | wall、tool、human、agent 四种耗时分布，顺序固定 |
| `DurationSummary.count` | integer | 完整耗时样本数 |
| `DurationSummary.wall_ms` | integer | 样本的任务经过时间总和 |
| `DurationSummary.tool_ms` | integer | 样本的工具调用时间总和 |
| `DurationSummary.human_ms` | integer | 样本的等待人工输入时间总和 |
| `DurationSummary.agent_ms` | integer | 样本的 agent 执行时间总和 |
| `DurationSummary.mean_wall_ms` | number \| null | 平均任务经过时间；没有样本时为 `null` |
| `DurationSummary.p50_wall_ms` | integer \| null | 任务经过时间 P50；没有样本时为 `null` |
| `DurationSummary.p95_wall_ms` | integer \| null | 任务经过时间 P95；没有样本时为 `null` |
| `DailyDuration.date` | string | 任务开始日，UTC `YYYY-MM-DD` |
| `DailyDuration.ended_turns` | integer | 该日开始且已结束的任务数 |
| `DailyDuration.unreported_turns` | integer | 该日没有耗时记录的已结束任务数 |
| `DailyDuration.incomplete_turns` | integer | 该日耗时状态为 incomplete 的已结束任务数 |
| `DailyDuration.interrupted_turns` | integer | 该日耗时状态为 interrupted 的已结束任务数 |
| `DailyDuration.summary` | `DurationSummary` | 该日所有完整耗时样本的统计 |
| `DurationHistogram.metric` | `wall \| tool \| human \| agent` | 分布所统计的耗时种类 |
| `DurationHistogram.count` | integer | 完整耗时样本数，等于 `timing.coverage.samples` |
| `DurationHistogram.zero_count` | integer | 对应耗时等于 0 的样本数 |
| `DurationHistogram.p50_ms` | integer \| null | 对应耗时的 P50；没有样本时为 `null` |
| `DurationHistogram.p95_ms` | integer \| null | 对应耗时的 P95；没有样本时为 `null` |
| `DurationHistogram.bins` | `DurationBin[]` | 七个固定的非零耗时区间 |
| `DurationBin.lower_ms` | integer | 区间下限，包含该值 |
| `DurationBin.upper_ms` | integer \| null | 区间上限，不包含该值；`null` 表示没有上限 |
| `DurationBin.count` | integer | 位于该区间内的任务数 |

### 14.4 Token 字段

- token 只累计 `usage_schema_version=2` 且 `usage_status=complete` 的任务。
  `input` 不含缓存读和缓存写，`output` 不含推理输出；`total` 等于五个
  互不重叠的字段之和。
- `tokens.available` 表示范围内是否至少有一个完整 v2 任务。完整零值任务
  使它为 `true`，并计入 `reported_turns`。
- `coverage.turns` 等于 `reported_turns + partial_turns +
  unavailable_turns + unverified_turns`。`unverified_turns` 是没有 v2
  版本的旧记录；完全没有用量和不一致的记录属于 `unavailable_turns`。
- `provider_tokens` 按 job 记录的实际 provider 统计。每个 provider 的
  `reported_turns` 是该 provider 有完整数据的不同任务数；多个 provider
  参与同一任务时，各 provider 的数量可以相加后大于全局任务数。
- `daily_tokens` 按日期升序补齐 7 或 30 天。`providers` 是该日 provider
  明细。所有日期的 `total` 之和、所有 provider 的 `total` 之和都等于
  `tokens.total`。
- `provider_share` 只返回 token 合计大于 0 的 provider，按 token 数降序。
  `pct` 是整数百分比。
- `trend_history` 固定返回当前范围之前的 6 个自然日，供页面计算连续
  7 天趋势，不计入当前范围总量。

### 14.5 任务耗时字段

- `timing.version` 固定为 1。`timing.available` 表示至少有一个
  `timing.status=complete` 的已结束任务。
- `timing.coverage.ended_turns = samples + incomplete_turns +
  interrupted_turns + unreported_turns`；`ended_turns + in_progress_turns =
  turns.count`。
- `summary` 只使用完整样本。`wall_ms` 是任务经过时间；`tool_ms`、
  `human_ms`、`agent_ms` 是各阶段累计时间。`mean_wall_ms` 保留除法结果。
  P50 和 P95 使用 nearest-rank：把 `n` 个样本升序排列后，取从 1 开始的
  第 `ceil(p*n)` 个值。两个样本的 P50 取第一个，P95 取第二个。
  `summary` 只对 wall 计算分位数；每个 `histogram` 对自己的 metric 独立
  计算，并包含零值。没有样本时 mean、P50、P95 为 `null`，累计毫秒为 0。
- `daily` 按任务开始日期升序补齐。每日也分别报告已结束、未报告、不完整、
  被中断的数量和完整样本摘要。
- `histograms` 顺序固定为 wall、tool、human、agent。零值单独计入
  `zero_count`；其余值进入 `[1,1000)`、`[1000,10000)`、
  `[10000,60000)`、`[60000,300000)`、`[300000,900000)`、
  `[900000,3600000)`、`[3600000,+∞)` 七个区间。每个区间都返回，
  包括数量为 0 的区间。`zero_count + sum(bins.count) = count = samples`。

固定区间的下限包含、上限不包含。最后一个区间在响应中以
`{"lower_ms":3600000,"upper_ms":null}` 表示：

| `lower_ms` | `upper_ms` | 数学区间 |
| ---: | ---: | --- |
| 1 | 1000 | `[1, 1000)` |
| 1000 | 10000 | `[1000, 10000)` |
| 10000 | 60000 | `[10000, 60000)` |
| 60000 | 300000 | `[60000, 300000)` |
| 300000 | 900000 | `[300000, 900000)` |
| 900000 | 3600000 | `[900000, 3600000)` |
| 3600000 | `null` | `[3600000, +∞)` |

### 14.6 其他字段

- `turns` 给出当前范围和前一个同长范围的任务数量。`prev_count=0` 时
  `delta_pct` 为 `null`，否则保留一位小数。
- `jobs.formatter_count` 按 `kind=formatter` 的 job 行数计算，不累计
  `format_retry_count`。
- `daily_turns` 按日期升序补齐。`outcomes` 按任务状态分组，整数百分比使用
  最大余数法，使非空结果的百分比之和为 100。
- `sessions.total` 是会话数量；`active` 是存在 pending 或 running 任务的
  会话数量；`waiting` 是 active 中存在 `waiting_human` job 且 `wait_kind`
  非空的会话数量。

## 15. 附件上传（W11）

`POST /api/uploads` —— multipart/form-data，一次可传多个文件（字段名不
限，只看带文件名的部分），鉴权同对外 API（§1.1）。响应 201：

```json
{
  "items": [
    {"name": "notes.txt", "size": 1234, "uri": "file:///…/uploads/staging/up_01jb…/notes.txt"},
    {"name": "spec.pdf", "size": 5678, "uri": "file:///…/uploads/staging/up_01jb…/spec.pdf"}
  ]
}
```

- 单文件上限 **50 MiB**（超出 400 `bad_request`，消息指名文件；整个请求
  一起拒绝，已写入的暂存文件一并清理）；文件名只保留最后一段（去 `/`
  与 `\` 路径分隔符），重名追加短随机后缀（`主干-<6 位十六进制>.扩展名`）；
  返回的 `uri` 即前端构造 resource_link 块的数据源，`name`（附件原始文件
  名）即块里 `name` 字段的数据源（§4.1；服务端不校验该字段，旧客户端
  不带 name 照常接受，baton 发送 ACP 前从 uri 补文件名）；
- 存储布局（`$PODIUM_HOME/uploads/`，纯文件系统，不动数据库）：
  - `staging/<upload_id>/`：上传暂存（发布前归属未定）。首次发送前会话
    尚不存在（设计约定「首次发送才 POST /api/sessions」），暂存区让草稿
    附件与已有会话附件走同一条路径；
  - `sessions/<session_id>/`：会话归属，与该会话的记录同生命周期；
- **发布时归属重写**：turn 发布（简单与编排共用内核，含排队出队——入队
  时记录原始块，出队发布时重写）解析块列表时，凡 resource_link 的 uri
  指向暂存区 → 文件移动到 `uploads/sessions/<sid>/` 并把块里的 uri 重写
  为最终路径。turn 行 prompt_json、messages、下发块三处一致使用重写后的
  uri（「messages 保持用户原始输入」的唯一例外，§10.4）；重写发生在附件
  拼接（§10.4 W3）之前，附加段引用最终路径；原始文件名保留在路径尾段，
  历史可读；
- 被引用的暂存文件已不存在（超时清理或已被其他会话取走）→ 400
  `bad_request`（消息指名文件，不落任何行）；排队出队路径遇此转为
  dequeue_failed 的 failed turn（队列语义：请求早已 202 入队）；
- **搬运失败的残留口径**：归属重写逐块搬运——若第 2 个暂存文件缺失抛
  400，第 1 个文件已移入会话目录但本 turn 的行均未写入；编排发布同理
  （重写之后、entry provider 解析或接续判定仍可能失败）。残留有界（至多
  本次引用的附件数），最终随会话删除清理；排障时如见会话目录里无引用的
  附件，属此口径，不是数据错乱；
- **会话目录重名**：多次发送同名附件时搬运目标追加短随机后缀（
  `主干-<6 位十六进制>.扩展名`），候选与既有文件撞名会重试（上限 8 次），
  仍撞则发布返回 500——绝不静默覆盖既有附件；
- **级联删除**：`DELETE /api/sessions/{sid}` 一并移除
  `uploads/sessions/<sid>/` 目录；
- **暂存区清理**：启动时与每日定时删除最后写入超过 24 小时的暂存条目
  （按 upload_id 目录修改时间判定，无数据库登记）；
- 上传文件在 podium 本机，baton / agent 与 podium 同机运行，`file://`
  路径可直接读取——远程服务器场景的附件送达问题随上传接口一并解决；
- 请求体传输层默认限制为 51 MiB，由 `PODIUM_HTTP_MAX_BODY_BYTES` 调整，设为
  `0` 可关闭 podium 内的限制；该设置对全部端点生效，不单判上传路径；
  multipart 之外的请求体 → 400 `bad_request`。

### 15.1 会话附件读取（2026-11-04）

`GET /api/sessions/{sid}/attachments/{name}` —— 读取某会话名下已发布附件的
原始字节。用途：消息区把历史图片附件（发布重写后的 resource_link 块，§10.4）
渲染成可点缩略图，点开后由本端点取字节预览；原生客户端同样用它加载附件。
已随上传接口一并实现并注册路由，本节补记协议说明。

```bash
curl "http://127.0.0.1:4099/api/sessions/<sid>/attachments/shot.png" --output shot.png
```

- **路径字段**：`sid` 是会话编号；`name` 是附件文件名，取发布重写后
  resource_link `uri` 的最后一段（§15 发布时归属重写把暂存文件移入
  `uploads/sessions/<sid>/`；会话目录已有同名附件时，按 §15「会话目录重名」
  追加短随机后缀，客户端始终以 uri 尾段为准）。`name` 必须是
  单一路径段：为空、含 `/` 或 `\`、为 `.` 或 `..` 时一律 404，不做目录解析；
- **读取边界**：文件按符号链接解析后必须仍在该会话的附件目录内，越界、
  非普通文件或文件不存在 → 404 `not_found`（三种情况统一 404，不区分
  具体原因）；会话删除时附件目录一并移除（§15 级联删除），此后读取同样
  404；
- **鉴权**：同对外 API（§1.1，配置了 Basic / Token 则校验），由访问控制
  中间件统一处理；
- **成功响应 200**：字节原样返回，`Content-Type` 按扩展名推断（mimetypes
  通用表，如 `.png→image/png`），未知扩展名 → `application/octet-stream`。
  与 §13.7 的 raw 端点不同：本端点服务任意已发布附件，不设扩展名白名单，
  也没有文本截断语义。

## 16. 服务器终端通道（W9）

`WS /ws/terminal` —— 服务器级伪终端（PTY）通道，对应设计稿 S2.7 底部
终端面板（跨会话共享、不随 workdir 变化）。连接即创建 PTY 子进程：
`$SHELL`（缺省 `/bin/sh`），工作目录 `$HOME`，**不绑定会话**。

**login shell 语义（定稿，2026-10-27）**：PTY 子进程以 **login shell**
启动——exec 的 argv[0] 带前导横杠（如 `-zsh`、`-bash`），这是各 shell
共同遵守的 login shell 约定（dash(1) 明述 shell 检查参数 0，以 `-`
开头视为 login shell；bash(1) INVOCATION、zsh(1) 同述）。登录启动文件
会执行：`/etc/profile` / `~/.profile`（sh / bash 链）、
`/etc/zprofile` / `~/.zprofile`（zsh）等——macOS 上 path_helper
（/etc/paths）随之执行，`$PATH` 与系统终端一致；Linux 上
`/etc/profile`、`/etc/profile.d/*.sh`、~/.profile 同理。连接终端后
`echo $0` 可见 argv[0]（以 `-` 开头）。此语义是补齐设计未覆盖点的
**语义决定**，不是可回退的实现细节。

**默认开启，不做终端专属的安全限制**：不设功能开关、不强制配置凭证；
鉴权完全跟随全局对外策略（§1.1：配置了 Basic / Token 则校验，未配置
则放行——与其他 `/api`、`/ws` 端点完全一致，不增不减）。部署环境的
访问控制由最终部署时自行搭建的外部接入层（ingress）保障，属部署文档
职责。

**风险告知**：终端是任意命令执行能力。podium 默认监听 0.0.0.0——
**未配置凭证启动时 `/ws/terminal` 等于向监听地址开放无鉴权 shell**。
podium 承担告知义务：未配置凭证启动时，启动日志在既有「鉴权关闭」
警告之外追加一行终端专属风险提示；README 鉴权一节有同款显著警告。
生产部署必须配置凭证，或经外部接入层限制该端点的访问。

### 16.1 帧协议

连接：`ws://<host>:<port>/ws/terminal`（鉴权同 §1.1，支持 `?token=`）。
单帧上限 16 MiB（适用 §1.4，不另设终端专属值）。连接建立即发 hello。

| 方向 | frame | 字段 | 说明 |
| --- | --- | --- | --- |
| S→C | `hello` | `version`, `protocol`, `pid` | 连接建立即发；`pid` 为 PTY 子进程号（展示与排障用） |
| C→S | `input` | `data`（字符串） | 写入子进程（按键）；空串按 no-op 忽略；非字符串 → `protocol_error` |
| C→S | `resize` | `cols`, `rows` | 调整 PTY 窗口尺寸（ioctl TIOCSWINSZ）；须为 1–999 的整数，否则 `protocol_error` |
| C→S | `ping` | — | S→C 回 `pong` |
| S→C | `output` | `data` | PTY 输出，按读取块分片转发（UTF-8 增量解码，多字节字符不拆碎） |
| S→C | `exit` | `code` | 子进程退出（按 shell 惯例：正常退出为退出码，被信号终止为 128 + 信号号）；随后服务端关连接 |
| S→C | `error` | `code`, `message` | `protocol_error`（未知帧 / 帧形态不合法；连接保持，形态同 /ws/client） |

逐帧示例：

```text
S: {"frame":"hello","version":"0.1.0","protocol":1,"pid":12345}
C: {"frame":"resize","cols":120,"rows":40}
C: {"frame":"input","data":"ls -la\n"}
S: {"frame":"output","data":"total 8\r\n…"}
C: {"frame":"input","data":"exit\n"}
S: {"frame":"exit","code":0}
```

### 16.2 资源管理（资源上限，非安全限制）

- **并发上限**：缺省 4 路终端连接，第 5 路在 WS 握手阶段拒绝
  （503，错误码 `terminal_limit`），关闭一路即让出名额；
- **输出环形缓冲**：待发 output 累计超过 **1 MiB** 即丢弃最早的输出帧，
  并在丢弃位置补一行提示（`[podium] 终端输出缓冲超过 1 MiB，已丢弃
  最早的 N 字节输出`）；
- **子进程回收**：连接断开或子进程退出即回收——关主 fd + SIGHUP /
  SIGTERM，宽限 3 秒后仍未退出则 SIGKILL，waitpid 收尸，不留孤儿进程
  （客户端断线等于挂断终端，shell 及其前台进程一并结束）；
- **服务关停**：服务关停时全部终端连接以 1001（Going Away）断开，PTY
  子进程按上述既有回收规则终止（关主 fd + SIGHUP / SIGTERM → 宽限 →
  SIGKILL，waitpid 收尸）；
- **客户端重连即新终端**：每个连接一个全新 PTY 子进程，无会话恢复语义。

### 16.3 帧上限与慢消费者保护的处理决定

- **单帧上限**：适用 §1.4 的 16 MiB，不另设终端专属值——output 按
  PTY 读取块（64 KiB）分片转发、input 单次提交，实际帧远小于上限；
  超限帧由 aiohttp 在传输层断开（协议错误的一种形态）；
- **慢消费者保护**：**不复用** /ws/client 的 1000 条订阅队列机制——
  终端是双向实时流，采用独立背压处理：输出环形缓冲 1 MiB 丢旧（见
  §16.2）+ 出站发送侧连续 **30 秒**未能写出即断开并回收子进程
  （对端不读导致 TCP 背压时触发；断开后客户端重连即新终端）。

### 16.4 平台

POSIX（macOS / Linux）标准库 `pty` 模块实现。**Windows 不在本期**——
非 POSIX 平台该端点返回 501 `not_implemented`。

## 17. MCP 服务器（扩展配置统一管理，E2）

podium 统一存储 MCP 服务器清单，变更后由同步编排（§21）经 `baton sync` 写入各
provider 的原生配置文件（`opencode.jsonc` 的 `mcp` 键 / `mcp.json` 的
`mcpServers` 键 / zcode `cli/config.json` 的 `mcp.servers` 键；写入语义见
baton/docs/provisioning.md）。鉴权走既有对外中间件。

### 按 provider 覆盖机制（本节与 §18 共用的差异化模型）

任何一个托管配置项 = **name + base（公共值，可缺席）+ overrides（按 provider
的覆盖值）**；覆盖以**值为单位整体替换**（值对机制不透明，机制不看值内部
字段）。分发范围由「base 是否存在 + 覆盖键集合」表达：

- `base` 存在 → 分发给**全部支持该配置种类**的 provider（支持面来自 baton
  metadata 的 `config_layout` 静态声明，经 `GET /api/providers/metadata` 自动
  携带，不加新端点），未覆盖的家用 base；
- `base` 缺席 → 只分发给 `overrides` 列名的 provider；列名里的未知名字在
  manifest 计算时忽略 + warning（写入不拒绝，与 thought_level 透传同一先例）；
- **base 与 overrides 至少一个非空**（保存时校验，全空 400）——「全部范围
  退出」不是合法保存形态：暂停分发用条目级 `enabled=false`（该条目退出
  manifest 且**豁免于差集删除**，目标文件保留上次写入不动），彻底移除用 DELETE；
- 条目计算出的有效范围为空（如 base 缺席且覆盖名全部未知）→ 允许保存，同步
  轮 warning 显式暴露、零目标。

### MCP 条目值的应用层校验

`base` 与每个覆盖值都是**同一套**合法 MCP 条目定义：

| type | 必填 | 可选 | 禁止 |
| --- | --- | --- | --- |
| `http` | `url`（非空字符串） | `headers`（字符串→字符串映射） | `command` / `env` |
| `stdio` | `command`（非空字符串数组） | `env`（字符串→字符串映射） | `url` / `headers` |

同一 name 的全部值（base + 各覆盖）**type 必须一致**（同一服务端点的协议形态
只有一个）。opencode 原生条目级 `enabled` 键不进入统一形态（设计 D14）：
暂停 / 启用只由 podium 条目级 `enabled` 表达，翻译器对下发条目恒写
`enabled: true`。

### 端点

| 端点 | 说明 |
| --- | --- |
| `GET /api/mcp-servers` | 全量列表（量级小不分页），`{"items": [...], "total": n}` |
| `POST /api/mcp-servers` | 创建 → 201（name 冲突 409 `mcp_name_taken`） |
| `PATCH /api/mcp-servers/{id}` | 部分更新（**PATCH**，与既有 `PATCH /api/sessions/{sid}` 先例一致） |
| `DELETE /api/mcp-servers/{id}` | 删除 → 204（下一轮同步按 ledger 差集从各 provider 目标文件移除；404 = 不存在） |

请求 / 响应示例：

```json
POST /api/mcp-servers
{
  "name": "penpot",
  "overrides": {
    "opencode": {"type": "http", "url": "https://penpot.example/mcp?userToken=<opencode 令牌>"},
    "kimi":     {"type": "http", "url": "https://penpot.example/mcp?userToken=<kimi 令牌>"},
    "zcode":    {"type": "http", "url": "https://penpot.example/mcp?userToken=<zcode 令牌>"}
  }
}
201 {"id": "mc_…", "name": "penpot", "base": null, "overrides": {…}, "enabled": true,
     "created_at": "…", "updated_at": "…"}
```

PATCH 语义：只更新出现的字段；`base` 可单独更新、`overrides` **整体替换**、
`base: null` 表示显式置空公共值（overrides 必须仍非空）；name 修改合法（同步
以新名为准，旧名经 ledger 差集自动进入 remove 计算）；更新后的组合仍须满足
非空约束与 type 一致性。错误码：400 `bad_request`（校验失败，message 指明）、
404 `not_found`、409 `mcp_name_taken`。

敏感值：各值可能含令牌，存储与 API 读写**原样**（单用户本地系统，podium.db
与数据目录同级安全）；podium 日志不含请求体，baton 结果只含名字与路径。

## 18. AGENTS.md 段落

全局段（`global`）和每个 provider 的内容分别保存为 markdown 文本，生成
manifest 时保持为独立目标：

- 全局段进入 `shared.agents_md`，Baton 固定写入 `$HOME/.agents/AGENTS.md`；
- provider 内容只进入 `providers.<name>.agents_md`，Baton 写入该 provider
  布局声明的 AGENTS.md；公共内容不会复制或合并到这些文件；
- 没有配置 provider 内容时，不生成该 provider 的写入或删除目标，现有文件
  保持不变；版本 1 产生的 `provision_ledger` 记录也不会触发删除；
- 版本 2 已成功管理的公共文件在全局内容通过 `PUT` 设为空字符串后生成
  `{"remove": true}`；已成功管理的 provider 文件在对应内容被清空或删除后
  生成同一指令。成功删除文件后清除相应登记。

| 端点 | 说明 |
| --- | --- |
| `GET /api/agents-md` | `{"global": {content, updated_at}, "providers": {opencode: {…}}}`（差段只列已配置的） |
| `PUT /api/agents-md/global` | body `{content}`，整段替换 → 200；空字符串表示清空公共内容，下一轮同步按版本 2 的登记处理共享文件 |
| `PUT /api/agents-md/{provider}` | body `{content}`，差异段（provider 名形态 `[a-z][a-z0-9_-]{0,31}`） |
| `DELETE /api/agents-md/{provider}` | 只删除 provider 内容 → 204；不接受 `global`。若 provider 文件已按版本 2 成功管理，下一轮同步生成删除指令（删前备份 `.conductor-bak`），否则保持原文件 |

错误：400 `bad_request`（provider 名形态 / content 非字符串 / 尝试用 DELETE
删除 `global`）、404（删除未配置的差异段）。写成功后自动触发同步（§21）。

## 19. Skills（技能包）

一个 skill = 一个目录（`SKILL.md` 必须 + 任意附属文件），元数据存 SQLite、
文件内容存 `$PODIUM_HOME/extensions/skills/<skill_id>/`。分发目标为三家共享的
`~/.agents/skills/`（skills 不按 provider 差异化，只有一份清单；一次物理写入
三家同时生效）。**name 创建后不可变**（frontmatter name 必须等于注册名；
改名 = 删除 + 新建）。description 一律从 SKILL.md frontmatter 提取存列，
不允许手工改写。

zip 上传校验矩阵（POST 与 PUT 同一套；失败 400 `skill_invalid`）：

- zip 根级必须存在 `SKILL.md`；
- frontmatter `name` 必须等于请求（POST）/ 注册（PUT）的 name；
- 路径安全：拒绝绝对路径 / `..` / 盘符 / 符号链接条目；
- 单文件 ≤ 5 MiB、包内条目 ≤ 200、解压总大小 ≤ 20 MiB；
- 解包统一权限：文件 0644 / 目录 0755（忽略 zip 内记录的权限位）。

| 端点 | 说明 |
| --- | --- |
| `GET /api/skills` | 列表 `{"items": [{id, name, description, file_count, created_at, updated_at}], "total"}` |
| `POST /api/skills` | 两种创建形态（按 Content-Type 区分）：`application/json` body `{name, content}` **在线创建**（content 为 SKILL.md 全文，单文件技能；frontmatter name 必须 = 请求 name，≤ 5 MiB）；`multipart/form-data` 上传 zip（`file` 字段，`?name=<分发名>` 或 `X-Skill-Name` 头指定名字）→ 201；名字冲突 409 `skill_name_taken` |
| `GET /api/skills/{id}` | 元数据 + `files`（相对路径 + 大小） |
| `GET /api/skills/{id}/content?path=SKILL.md` | 读包内文本文件；路径包含校验同 workdir 文件接口先例（越界 / 二进制 / 不存在 → 400） |
| `PUT /api/skills/{id}/skill-md` | body `{content}`：只改 SKILL.md（重新校验 name 一致、重新提取 description） |
| `PUT /api/skills/{id}` | multipart 上传 zip **全量替换**（同 POST 校验，frontmatter name = 注册名） |
| `DELETE /api/skills/{id}` | 删除（目录 + 行）→ 204；分发清理在下一轮同步（仅 ledger 内的名字会被删，用户手建的同名内容不动） |

## 20.（已移除）自定义 Agent

自定义 agent 功能已整体移除（2026-11-07，GitLab Issue #65：三家 provider
仅 opencode 支持该维度，产品口径不做单独定制）。`/api/custom-agents` 系列
端点与 `custom_agents` 表一并下线（schema v14 删表并清掉 ledger 里
`kind='agents'` 的记账行）；已分发到 `~/.config/opencode/agents/` 的文件
不再受同步管理（留在原处，可按需手动删除）。

## 21. 同步（触发与状态）

写端点（§17–§19 的 POST / PATCH / PUT / DELETE）成功后**自动触发**同步——
异步任务，API 不等待完成；podium 启动完成后也会跑一轮（清单全空时零目标、
零写入）；另有手动触发入口。同一时刻最多一轮 `baton sync` 在跑（互斥 +
待重跑合并：在途期间的新触发只置标记，当前轮结束后自动补跑一轮）。

| 端点 | 说明 |
| --- | --- |
| `POST /api/sync` | 手动触发；body 可选 `{providers: [name]}` 限定本轮范围（名字不做真实存在性校验，与 thought_level 透传同一先例；真实性在 manifest 计算时经 metadata 清单核对）→ **202** `{"run_id": "sy_…", "status": "running"}`；在途时 202 + `"status": "queued"` |
| `GET /api/sync` | 最近状态 `{"running", "current_run_id", "last_run": {id, trigger, status, started_at, finished_at, result}, "history": [...]}`；`?limit=N` 附历史（缺省 10，上限 100） |

`status` 取值：`running`（在途）/ `success`（全部 provider ok）/ `partial`
（部分失败）/ `failed`（全失败或无法执行：metadata 采集失败 → 无法确定分发
布局；baton sync 超时 / 输出无合法结果）。`result` = `baton sync --json` 的
外层结构（逐 provider 逐目标 action：written / unchanged / removed / skipped /
failed，detail 可读；**只含名字与路径，不含任何配置值**）。

ledgers 与删除语义（与 §17–§19 配套的完整行为表）：

| 场景 | 行为 |
| --- | --- |
| 全新安装（清单全空）触发的同步 | manifest 无任何目标，baton 不写任何文件（首次安装零副作用） |
| 删除一个 MCP 服务器 | 下一轮同步把它从对应 provider 的目标文件移除（名字来自 ledger） |
| 把服务器的分发范围从某家移除 | 同上（删除该家覆盖值且无 base，且条目处于启用状态） |
| `enabled=false` | 退出 manifest 且豁免于差集删除（目标文件保留上次写入不动，暂停语义） |
| 范围收缩后又暂停（叠加） | 该家旧条目暂不清理（暂停豁免优先）；恢复启用后下一轮差集补清理 |
| 删除 skill | 下一轮同步删除对应目标目录（仅 ledger 内名字；用户手建的同名内容不在 ledger，永远不删） |
| 删除某家 AGENTS.md 差异段（全局段也为空） | ledger 有行 → 清理指令删除该家指令文件（removed，删前备份）并删行；无行 → 不产出键、不碰文件 |
| 用户手改 provider 配置文件 | 下一次同步以 podium 为准覆盖（`.conductor-bak` 可恢复）——「podium 单向权威」的既定代价 |
| 用户手建的非托管条目 | key-merge / dir-overlay 一律保留不动 |
| 某轮部分失败（partial） | 失败的 (provider, kind) 本轮不动 ledger；下一轮全量 entries + 差集 remove 重算后自动恢复一致 |
| 全部条目暂停的一轮 | manifest 无该 kind 目标 → ledger 保持原样（不按空名单对齐），之后 DELETE 暂停条目仍能按差集清理 |

skills 同名遮蔽提示：各家专属 skills 目录（kimi `~/.kimi-code/skills/`、zcode
`~/.zcode/skills/`）优先于共享目录 `~/.agents/skills/`——用户在专属目录手建
同名 skill 会盖住共享目录的分发版本；同步不动清单外目录，该遮蔽由用户侧造成。

## 22. conductor 账号本机接口（远程访问，work item 288）

podium 可选接入 conductor 总代理服务（账号、远程 Web / iOS 访问）。本节是
**podium 本机侧**的管理接口：stand 菜单与 `podium account` CLI 通过它们
驱动登录 / 状态 / 退出；conductor 出站连接、代理转发协议见
`architecture.md` 的「远程访问连接器」一节，conductor 侧的权威协议
（账号 API、数据库、隧道与帧格式）见 `conductor/docs/api.md`。

**安全模型**：这四个端点只接受**本机回环连接**——回环来源检查在通用
`/api/*` 凭证认证**之前**执行（来自外网的请求即使携带正确的本地
Basic / API Token 也得到 403）；配置了本地凭证时，凭证认证照常生效。
路径 `/api/conductor/*` 永远不会被 conductor 代理转发回本机（代理侧
排除 + 连接器路径校验双重排除）。错误响应沿用统一形态
`{"error": {"code", "message"}}`。

**经代理可达的本机路径**（conductor 在 `/p/{service_id}` 前缀下只放行
下表允许的目标，连接器对本机路径做同规则的第二道检查；路径含反斜杠、
空段 `//`、`.` / `..` 段一律拒绝）：

| 本机路径 | 允许的方法 | 说明 |
|---|---|---|
| `/web`、`/web/{tail}` | GET / HEAD | musical 静态资源 |
| `/api/{tail}` | GET / HEAD / POST / PUT / PATCH / DELETE | 公共 API；`/api/internal/*`（内部执行接口）与本节的本机管理 `/api/conductor/*` **永不转发** |
| `/ws/client`、`/ws/terminal` | GET（升级） | 两条客户端 WebSocket；`/ws/baton` 与其余 `/ws/*` 拒绝 |

其余任意路径不在代理范围内；代理不提供任意目标 URL 转发。远程请求头按
固定白名单过滤（`Cookie` / `Authorization` / 转发头不进本机；查询串中的
`token` 参数删除），本机凭证只由连接器附加。

### 22.1 状态查询

`GET /api/conductor/account` → **200**：

```json
{
  "remote_enabled": false,
  "conductor_url": null,
  "account_email": null,
  "service_id": null,
  "connection_status": "disabled"
}
```

`connection_status` 取值：`disabled`（未启用远程连接；已存的授权保留）/
`login_required`（已启用但还没有账号授权）/ `connected`（出站隧道就绪，
可接收代理请求）/ `disconnected`（已授权但隧道未接通，podium 会按
1/2/4/8/16/30 秒 + 随机抖动自动重连；断线不影响本地使用）。

### 22.2 远程配置

`PUT /api/conductor/remote`，body `{"remote_enabled": bool, "conductor_url": string|null}` → **200**（body 与 22.1 相同）。

`conductor_url` 必须是 HTTPS 地址且不带路径、查询、片段与用户信息（单个
结尾 `/` 会被去掉）；`remote_enabled=true` 时必填。关闭时断开隧道但保留
授权；启用且已有授权时立即接通。若地址与已存授权的地址不同，本机授权
与设备令牌会被清空（账号归属以 conductor 数据库为准，换实例必须重新
登录）。配置持久化在 `<home>/remote.json`（不含令牌）；设备令牌存
macOS Keychain（其他平台为 `<home>/remote-credentials.json`，0600）。

### 22.3 发起登录（浏览器设备授权）

`POST /api/conductor/account/login`，body `{"device_name": string}`（1–80 字符）→ **201**：

```json
{
  "verification_url": "https://<conductor>/activate?code=AB12CD34",
  "user_code": "AB12CD34",
  "expires_at": "2026-11-23T10:00:00.000Z"
}
```

podium 在内存保存授权请求并按 conductor 返回的 `interval_seconds` 轮询；
用户在已登录 conductor 的浏览器里打开 `verification_url` 确认后，授权
批准载荷（设备 id、服务 id、设备令牌、账号邮箱）自动写入持久化设置，已启用远程
连接时立即接通隧道。失败：400（未设置 conductor_url 或 device_name
非法）、409（已有账号授权——须先退出登录；或已有进行中的授权请求）、
503（conductor 不可达）。设备码 5 分钟过期，过期后重新发起即可。

### 22.4 退出登录

`DELETE /api/conductor/account` → **204**。podium 先调用 conductor 的
`DELETE /api/conductor/devices/{device_id}`（带设备令牌）删除设备与对应
服务，确认后清除本机授权（设置字段 + 令牌）并断开隧道。conductor 返回
401/404（设备已不存在）同样清除本机状态；conductor 不可达 → **503**
`service_offline`，**保留授权**供稍后重试。未登录时 **409**。

### 22.5 CLI

    podium account login [--device-name NAME]   # 发起授权，打开浏览器并等待批准
    podium account status                       # 打印 22.1 的状态
    podium account logout                       # 22.4

三条命令都作用于**正在运行的** podium（`--host`/`--port` 或
`PODIUM_HOST`/`PODIUM_PORT`；通配监听地址按回环拨号），podium 未运行时
报错退出。
