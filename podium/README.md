# podium

下文输出中的版本号仅为示例；实际版本以 `podium --version`、`baton --version` 和 `/api/health` 返回值为准。

podium（**讲台**）是 conductor 的**本地服务端**——指挥家站立的位置，与指挥棒 [baton](../baton/README.md) 对应：对下按冻结协议托管 baton 子进程（每个 turn 一个进程），对上向 web ui / 移动端 / 编排层提供 HTTP + WebSocket 接口。

一句话职责：**接收任务发布 → spawn baton → 收流式事件 → 实时分发 + 归一化落库 → 提供历史查询与 provider 能力查询**。

podium 同时是扩展配置的**唯一权威存储**：MCP 服务器（支持「公共值 + 按
provider 覆盖」的通用差异化机制）、AGENTS.md（全局段 + 各 provider 差异段）、
skills 技能包（zip 上传或在线创建）统一存 podium，编辑后自动经
`baton sync` 写入各 provider 的原生配置文件（见 `docs/api.md` §17–§19；
敏感值如 MCP 令牌原样存本地库、日志与同步结果只记名字与路径）。

## 定位

- podium 是仓库 uv workspace 的成员，数据存本地 SQLite（`$HOME/.conductor/podium/podium.db`，WAL 模式），零运维；
- 对外的接口用**协议术语**：HTTP API 管理会话（session）与任务（turn），WebSocket 提供实时订阅；
- 对内按 turn spawn `baton` 子进程，baton 的启动参数（provider / session / workdir）由 podium 生成与注入，prompt 内容经内部通道下发。
- 编排模板可用内置 `for_each` 步骤按 list 产物逐项串行处理；当前项、结束条件、异常接续和按项对话的配置见 [模板协议](docs/templates.md#441-for_each-步骤按列表逐项处理)。

## 安装

podium 是仓库 workspace 成员，开发环境下随仓库一起安装：

```bash
# 在仓库根目录执行
uv sync

# 确认可用
uv run podium --help
```

Podium 显式依赖工作区 baton 包的纯协议模块，依赖声明在 podium/pyproject.toml，
工作区来源统一由根 pyproject.toml 配置；不依赖开发环境碰巧装有 baton。
正式发布使用 PyInstaller onedir 目录包（podium.spec），协议模块随 Podium
产物一起打包。执行 agent 时仍需要独立的 baton 可执行程序。

## 快速开始

### 启动服务端

```bash
uv run podium serve
```

控制台输出人类可读的启动信息：

```
podium v0.1.0 started
  Listen: http://0.0.0.0:4099
  Storage: /Users/you/.conductor/podium/podium.db
  Log: /Users/you/.conductor/podium/logs/podium.log
  Auth: No auth (no credentials configured; all requests are allowed)
  baton: 1.0.0
```

常用参数（环境变量与参数同义，参数优先）：

| 参数 | 环境变量 | 默认 | 说明 |
| --- | --- | --- | --- |
| `--host` | `PODIUM_HOST` | `0.0.0.0` | 监听地址 |
| `--port` | `PODIUM_PORT` | `4099` | 监听端口 |
| `--home` | `PODIUM_HOME` | `$HOME/.conductor/podium` | 数据根目录（数据库与日志都在这下面） |
| `--auth-user` / `--auth-password` | `PODIUM_AUTH_USER` / `PODIUM_AUTH_PASSWORD` | 无 | Basic 鉴权账号密码 |
| `--api-token` | `PODIUM_API_TOKEN` | 无 | API Token（Bearer 鉴权） |
| `--baton-exec` | `PODIUM_BATON_EXEC` | 先找 podium 同目录的 `baton`，再 PATH 查找 | baton 可执行文件路径（显式参数 > 环境变量 > 同目录 > PATH） |
| `--webroot` | `PODIUM_WEBROOT` | 自动推导 | Web 界面静态资源目录（缺省 `$PODIUM_HOME/share/web`，再扫描 sys.path 探测 musical 的 `conductor/musical` 产物目录；都不存在时页面入口返回 404，静态路由照常注册、运行期可切换到有效目录） |
| `--cors-origin` | `PODIUM_CORS_ORIGIN` | 关闭 | 开发跨域允许的来源（如 `http://localhost:5173`，只作用于 `/api/*`） |
| —（仅环境变量） | `PODIUM_AUTO_CONTINUE` | 开启 | 重启后的自动接续：启动恢复后对每个被重启中断的会话自动发布一条 `continue` 输入；`0` / `false` / `no` / `off` 关闭 |
| —（仅环境变量） | `PODIUM_MAX_PROMPT_BYTES` | `1048576` | 编排提示词的 UTF-8 字节限制；正整数生效，`0` 关闭此限制 |
| —（仅环境变量） | `PODIUM_MAX_ARTIFACT_BYTES` | `2097152` | 单个产物（append 按累计值）的 UTF-8 字节限制；正整数生效，`0` 关闭此限制 |
| —（仅环境变量） | `PODIUM_HTTP_MAX_BODY_BYTES` | `53477376` | HTTP 请求正文的传输限制；正整数生效，`0` 关闭应用内限制 |
| —（仅环境变量） | `PODIUM_WEBSOCKET_MAX_MESSAGE_BYTES` | `16777216` | WebSocket 单条消息的传输限制；正整数生效，`0` 关闭应用内限制 |
| —（仅环境变量） | `PODIUM_LLM_REQUEST_TIMEOUT_SECONDS` | `60` | 自建 LLM HTTP 请求等待时间，可用正数小数；`0` 关闭独立等待限制 |
| —（仅环境变量） | `PODIUM_JOB_STARTUP_TIMEOUT_SECONDS` | `180` | job 启动等待时间，可用正数小数；`0` 关闭独立等待限制 |
| —（仅环境变量） | `PODIUM_SUBMIT_GRACE_SECONDS` | `10` | 提交后的进程退出等待时间，可用正数小数；`0` 关闭独立等待限制 |

上述字节数与等待时间是部署默认值，不是模板业务上限。环境变量必须是有限的非负数；字节项必须是整数。外部代理、模型服务和操作系统仍可能有自己的限制。

> musical 与 podium 是两个独立发布、独立安装的产物：podium 的 PyInstaller
> 二进制不内嵌 musical（`podium.spec` 无内嵌逻辑）。裸二进制直接
> `podium serve` 时，Web 界面来自 `$PODIUM_HOME/share/web`（发布包安装
> 由安装脚本把包内 `musical/` 复制到这里）或 musical 的 wheel / 开发
> 工作区安装；两者都没有时服务照常运行，只是页面入口返回 404。

终端通道（`/ws/terminal`）没有专属开关，默认开启——鉴权跟随上表凭证
配置，未配置凭证时详见下方「鉴权」一节的显著警告。

### 会话标题 LLM 生成（llm.json）

配置文件 `$PODIUM_HOME/llm.json`（默认 `$HOME/.conductor/podium/llm.json`）
存在且字段齐全时，每个新建会话（仅第一次创建，追加 turn 不触发）由这个
自建 LLM 端点在后台生成简短标题，覆盖「首条消息截断 50 字符」的默认标题；
有生成能力的 provider 推送自己的标题时以 provider 为准（先到则 LLM 结果
丢弃、后到仍覆盖），用户手动改名始终最高优先。文件内容：

```json
{
  "base_url": "https://llm.example.com/v1",
  "api_key": "sk-...",
  "model": "test-model"
}
```

- `base_url` 写基址（自动补 `/chat/completions`）或完整端点地址均可，
  请求为 OpenAI 兼容 `/chat/completions` 形态；
- `api_key` 可为空或省略（免鉴权网关不发 Authorization 头）；
- 文件缺失 / 损坏 / `base_url` 与 `model` 没配齐 = 关闭标题生成，保持
  截断标题，会话本身不受影响；删除文件即关闭；
- podium **每次创建会话时重新读取**这个文件：mac 上在 stand 设置窗口的
  「Session Title LLM」区块填写，保存即对下一个新会话生效，不需要重启
  podium；Linux / 手工部署直接编辑本文件，效果相同。

### Web 界面静态托管（W4 / W12）

Web 界面由 workspace 成员 musical 提供（React + Vite 构建，产物安装为
`conductor/musical` 包内目录）。配置了 webroot 后，podium 把产物挂载到
`/web/` 路径前缀下，启动信息会给出界面地址，浏览器打开
`http://<host>:<port>/` 会自动跳转到 `/web/` 进入界面：

```bash
podium serve        # 缺省 $PODIUM_HOME/share/web → musical 探测，都不存在时页面入口返回 404，不影响其他功能
podium serve --webroot /path/to/web-dist
```

运行期间可临时切换界面目录（调试另一份构建产物），不重启即生效，重启后
恢复启动配置（work item #271；详见 api.md §12.5）：

```bash
curl http://127.0.0.1:4099/api/settings/webroot                    # 当前目录与启动目录
curl -X PUT -H 'Content-Type: application/json' \
  -d '{"path": "/path/to/another-build"}' \
  http://127.0.0.1:4099/api/settings/webroot                       # 切到另一份产物
```

### conductor 账号与远程访问（可选，work item 288）

podium 可选择接入 conductor 总代理服务：同一账号在 conductor 网站 / iOS
登录后，经 conductor 远程访问这台 podium。默认完全关闭，本地使用不需要
任何账号。登录走浏览器设备授权，断开后自动按 1/2/4/8/16/30 秒重连，
断线不影响本地功能。接口细节见 api.md §22，连接器架构见
architecture.md §11：

```bash
podium account login                 # 发起浏览器授权并等待批准
podium account status                # 账号与远程连接状态
podium account logout                # 从 conductor 删除本机
```

`path` 必须是现存目录（`~` 可展开，相对路径按 podium 进程工作目录解释）；
不满足返回 400 且当前值不变。桌面 Web UI 在 Settings → Debug 提供同样的
查看、输入、保存与恢复操作。

开发期前端用独立端口的服务器时，加 `--cors-origin http://localhost:5173` 允许
浏览器跨域调用 `/api/*`（预检请求自动应答；WebSocket 不受同源策略限制，
配合 `?token=` 即可）。详见 api.md §12。

健康检查（不鉴权）：

```bash
curl http://127.0.0.1:4099/api/health
# {"status":"ok","version":"0.1.0","protocol":1,"baton_version":"1.0.0"}
```

### 会话与任务（随 S2 阶段交付）

创建会话必须携带首个 turn（provider / workdir / prompt 必填），响应同时返回 session_id 与 turn_id：

```bash
curl -X POST http://127.0.0.1:4099/api/sessions \
  -H 'Content-Type: application/json' \
  -d '{"provider": "opencode", "workdir": "/path/to/project", "text": "把 README 里的安装步骤整理成表格", "thought_level": "low"}'
# 202 {"session_id": "cs_...", "turn_id": "tn_...", "status": "pending"}
```

`thought_level` 是可选的推理力度档位（如 low / high / max，取值见
`GET /api/providers/metadata` 的 `thought_levels`）；省略 = 不调整；podium
只校验非空字符串、值内容透传不校验——无法生效时 baton 上报
`thought_level_apply_failed` error 事件后降级继续，turn 不会因此中断。

向同一会话追加 turn（provider / workdir 省略时回退会话缺省值）。**会话忙
（任务运行中）时不再返回 409，而是自动进入排队队列**：

```bash
curl -X POST http://127.0.0.1:4099/api/sessions/cs_xxx/turns \
  -H 'Content-Type: application/json' \
  -d '{"text": "再补充一个安装常见问题的章节"}'
# 会话空闲：202 {"turn_id": "tn_...", "status": "pending"}
# 会话忙：  202 {"status": "queued", "queue_id": "qu_..."}（排队任务，
#           当前任务完成后自动按 FIFO 顺序接续执行）
```

排队任务在出队前不是 turn、不产生消息。对排队任务的三种操作：

```bash
# 查看队列（FIFO 顺序，队首在前；prompt 为用户原始输入，可回填输入框）
curl http://127.0.0.1:4099/api/sessions/cs_xxx/queue
# {"items": [{"queue_id": "qu_...", "prompt": [...], "preferred": false, ...}], "total": 1}

# 立刻执行（会话忙时为抢占：取消当前任务，选中项优先开始）
curl -X POST http://127.0.0.1:4099/api/sessions/cs_xxx/queue/qu_xxx/run
# 空闲：202 {"queue_id": "qu_...", "turn_id": "tn_...", "status": "pending"}
# 忙：  202 {"queue_id": "qu_...", "status": "preempting", "preempting_turn_id": "tn_..."}

# 撤销（204；修改任务 = 撤销 → 回填输入框 → 编辑 → 重新发布）
curl -X DELETE http://127.0.0.1:4099/api/sessions/cs_xxx/queue/qu_xxx
# 204
```

WS 订阅者会收到 `queue` 帧（action：enqueue / prefer / dequeue / withdraw；
dequeue 帧带排队任务 → 新 turn 的映射）。详见 api.md §4.2h 与 §7。

删除会话（有在途 turn 时返回 409，先取消再删；删除会级联清掉 turn / 消息 /
事件 / 排队任务）：

```bash
curl -X DELETE http://127.0.0.1:4099/api/sessions/cs_xxx
# 204
```

### 已打开会话清单（schema v11）

Web 界面侧栏的「已打开」清单跟服务端走（`opened_sessions` 表）：任何浏览器 /
电脑连到同一台 podium 看到同一份清单，切换电脑不用重新找会话。登记取首次
打开的时间与位置（重复登记不改动）；删除会话时登记随级联一并清理。
清单的登记 / 移除（含级联清理）会以 `opened_sessions_changed` 帧推送给订阅
了服务器作用域的客户端（api.md §4.6 / §7），多端侧栏实时同步。

```bash
curl http://127.0.0.1:4099/api/opened-sessions
# {"items": [{"session_id": "cs_xxx", "opened_at": "…"}], "total": 1}（晚打开在上）

# 登记为已打开（会话不存在 404；重复登记保持原 opened_at）
curl -X POST http://127.0.0.1:4099/api/opened-sessions \
  -H 'Content-Type: application/json' -d '{"session_id": "cs_xxx"}'

# 从清单移除（会话本身保留；未登记 404）
curl -X DELETE http://127.0.0.1:4099/api/opened-sessions/cs_xxx
```

详见 api.md §4.6。

### 自定义皮肤（schema v19）

Web 界面外观页的自定义皮肤跟服务端走（`custom_skins` 表）：任何浏览器 /
电脑连到同一台 podium 看到同一份皮肤库。一条皮肤 = 名字 + 复制来源（可选）+
16 个颜色变量的完整取值（键名与 musical 的 design-tokens.md 变量名一致）。
创建 / 更新 / 删除实际生效后以 `custom_skins_changed` 帧推送给订阅了服务器
作用域的客户端（api.md §4.8 / §7），多端实时同步。

```bash
# 全量清单（先建的在前）
curl http://127.0.0.1:4099/api/custom-skins

# 创建（重名 409 skin_exists；颜色非法 400 skin_invalid）
curl -X POST http://127.0.0.1:4099/api/custom-skins \
  -H 'Content-Type: application/json' \
  -d '{"name": "My Paper", "base_skin": "paper", "colors": {"bg-base": "#f2f0e9", "…": "16 键全量"}}'

# 更新子集（给哪个改哪个；不存在 404）
curl -X PUT http://127.0.0.1:4099/api/custom-skins/skin_xxx \
  -H 'Content-Type: application/json' -d '{"name": "Renamed"}'

# 删除（无级联；不存在 404）
curl -X DELETE http://127.0.0.1:4099/api/custom-skins/skin_xxx
```

详见 api.md §4.8。

### 实时订阅（随 S4 阶段交付）

用 wscat 订阅一个会话的实时事件流：

```bash
wscat -c "ws://127.0.0.1:4099/ws/client"
< {"frame": "hello", "version": "0.1.0", "protocol": 1}
> {"frame": "subscribe", "session_id": "cs_xxx"}
< {"frame": "sub_ack", "sub_id": "sub_...", "scope": {"session_id": "cs_xxx"}}
< {"frame": "event", "turn_id": "tn_...", "event": { ... baton 事件原样 ... }}
< {"frame": "message", "turn_id": "tn_...", "message": { ... 聚合后的完整消息 ... }}
< {"frame": "turn", "turn": { ... turn 状态快照 ... }}
< {"frame": "queue", "session_id": "cs_xxx", "action": "enqueue", "item": { ... 排队任务 ... }, "queued_count": 1}
```

订阅服务器作用域（服务器级通知，多端侧栏实时同步）：

```bash
wscat -c "ws://127.0.0.1:4099/ws/client"
< {"frame": "hello", "version": "0.1.0", "protocol": 1}
> {"frame": "subscribe", "scope": "server"}
< {"frame": "sub_ack", "sub_id": "sub_...", "scope": {"server": true}}
< {"frame": "sessions_changed", "action": "created", "session_id": "cs_new"}
< {"frame": "opened_sessions_changed", "action": "registered", "session_id": "cs_new", "opened_at": "…"}
< {"frame": "session_title", "session_id": "cs_new", "title": "新标题", "source": "user"}
```

### 服务器终端（W9）

`WS /ws/terminal` 提供服务器级伪终端（默认开启，鉴权跟随全局策略——
**未配置凭证的风险见「鉴权」一节显著警告**）。连接即开一个 login shell
（`$SHELL`，cwd `$HOME`，登录启动文件 /etc/profile、~/.zprofile 等会
执行，`$PATH` 与系统终端一致，api.md §16 有定稿说明），断开即回收：

```bash
wscat -c "ws://127.0.0.1:4099/ws/terminal"
< {"frame": "hello", "version": "0.1.0", "protocol": 1, "pid": 12345}
> {"frame": "resize", "cols": 120, "rows": 40}
> {"frame": "input", "data": "ls -la\n"}
< {"frame": "output", "data": "total 8\r\n..."}
> {"frame": "input", "data": "exit\n"}
< {"frame": "exit", "code": 0}
```

并发上限缺省 4（超出握手 503），输出环形缓冲 1 MiB 超限丢旧并提示，
发送停滞 30 秒即断开回收。帧协议与资源口径详见 api.md §16。

### 历史查询（随 S3 阶段交付）
历史接口直接返回**归一化后的完整文本**（服务端把流式分片拼接好，不做 SSE 拼接）：

```bash
curl http://127.0.0.1:4099/api/sessions/cs_xxx/turns/tn_xxx/messages
```

### 文件查看（workdir 只读，W6）

浏览会话工作目录、预览文本文件（端点嵌套在会话下，根目录 = 会话
`default_workdir`）：

```bash
# 列目录（path 缺省 = 根；含隐藏文件，目录在前）
curl "http://127.0.0.1:4099/api/sessions/cs_xxx/fs?path=src"
# {"path": "src", "parent": "", "entries": [{"name": "util.py", "type": "file", ...}], "truncated": false}

# 读文件内容（2 MiB 截断并标注；二进制只回元信息不回内容）
curl "http://127.0.0.1:4099/api/sessions/cs_xxx/fs/content?path=src/util.py"
# {"path": "src/util.py", "name": "util.py", "size": 1204, "binary": false, "encoding": "utf-8", "lines": 42, "truncated": false, "content": "…"}
```

只允许工作目录内的相对路径（含符号链接解析后的落点）：越界 400
`path_outside_workdir`，不存在 404，权限错误 403。详见 api.md §13。

### 用量统计（W7）

Storage 页七组指标的聚合数据（只读；`daily_days` 决定跟随页面
7d / 30d 切换的四个指标组 `daily_turns` / `tokens` / `provider_share` /
`outcomes` 的窗口，缺省 7、只接受 7 / 30）：

```bash
curl "http://127.0.0.1:4099/api/stats"
# {"turns_7d": {"count": 6, "prev_count": 2, "delta_pct": 200.0},
#  "jobs_7d": {"count": 5, "formatter_count": 2},
#  "tokens": {"input": 3500, "output": 1500, "total": 5000, "available": true},
#  "sessions": {"total": 3, "active": 2, "waiting": 1},
#  "daily_turns": [{"date": "2026-10-20", "count": 1}, ...],
#  "provider_share": [{"provider": "opencode", "tokens": 3500, "pct": 70}],
#  "outcomes": [{"status": "completed", "count": 5, "pct": 56}, ...]}

curl "http://127.0.0.1:4099/api/stats?daily_days=30"   # 把四个跟随切换的指标组拉满 30 天
```

窗口与口径（formatter_count 按 job 行计数、available=false 语义、waiting
口径等）见 api.md §14。

### 附件上传（W11）

multipart 一次可传多个文件（单文件上限 50 MiB），返回的 `uri` 直接放进
prompt 的 resource_link 块：

```bash
curl -F "file=@/path/to/notes.txt" -F "file=@/path/to/payment-spec.pdf" \
  http://127.0.0.1:4099/api/uploads
# 201 → {"items": [{"name": "notes.txt", "size": 1234,
#                   "uri": "file:///…/uploads/staging/up_…/notes.txt"}, …]}

# 发布时引用返回的 uri：发布即归属——文件从暂存区移入
# uploads/sessions/<session_id>/，turn 行 / messages / 下发块三处一致重写；
# W3 附加段引用重写后的最终路径
curl -X POST http://127.0.0.1:4099/api/sessions/cs_xxx/turns \
  -H 'Content-Type: application/json' \
  -d '{"provider": "opencode", "workdir": "/path/to/workdir",
       "prompt": [{"type": "resource_link", "uri": "file://…/uploads/staging/up_…/notes.txt"},
                  {"type": "text", "text": "读取附件并总结"}]}'
```

删除会话时该会话的上传目录一并清理；暂存区启动时与每日定时清理最后写入
超过 24 小时的条目。详见 api.md §15。

## 鉴权

- 两种凭证可单独或同时启用，任一通过即放行：Basic（`--auth-user` / `--auth-password`）与 API Token（`--api-token`，`Authorization: Bearer <token>`）；
- WebSocket 浏览器端带不了自定义头时，支持 `?token=<api_token>` 查询参数（该参数不会落进访问日志）；
- **都未配置时服务照常启动，但日志会有一条警告**（鉴权关闭，所有请求放行），生产环境务必至少配置一种凭证；
- `/api/health` 永不鉴权。

> ⚠️ **终端通道警告（`/ws/terminal`）**：服务器终端默认开启、跟随上述
> 全局鉴权策略——**不另设终端专属限制**。终端是任意命令执行能力：
> 未配置凭证启动时，`/ws/terminal` 等于向监听地址（默认 0.0.0.0）
> 开放无鉴权 shell。此时启动日志除「鉴权关闭」警告外还会追加一行终端
> 专属风险提示。**生产部署必须配置凭证，或经外部接入层（ingress）限制
> 该端点的访问**（部署安全由外部接入层保障，podium 不做终端专属限制）。
> 详见 api.md §16。

## 文档

- [baton 上报协议 v1](../baton/docs/report-protocol-v1.md)——podium 与 baton 之间的冻结契约；
- 架构与 API 全文（`docs/architecture.md` / `docs/api.md`）随收尾阶段交付，当前阶段以本 README 为准。
