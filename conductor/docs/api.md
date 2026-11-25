# conductor service API 与代理协议（权威源）

| 项目 | 内容 |
|---|---|
| 文档状态 | 定稿（conductor service 侧 API、数据库与代理协议的唯一权威源，依据设计文档 §4–§7） |
| 设计文档 | `$HOME/.agents/plans/conductor-service-design.md`（仓库外的唯一方案依据） |
| 服务运行与配置 | [conductor/README.md](../README.md) |
| podium 本机管理接口 | [podium/docs/api.md §22](../../podium/docs/api.md)（跑在 podium 上，不在本服务上） |
| podium 连接器架构 | [podium/docs/architecture.md §11](../../podium/docs/architecture.md) |

本文件描述 conductor service 对外的一切行为：网站页面与代理路由、账号 API、
外部登录、设备授权流程、SQLite 数据形态、请求次数限制、`/connect/v1` 出站
隧道与帧协议。
podium 侧的登录命令、持久化设置与重连行为由 podium 的文档拥有，本文件只在
协议交界处引用它们。

## 1. 通用约定

### 1.1 地址与来源

- 服务进程只绑定一个地址（`--host` / `--port`，默认 `127.0.0.1:8420`）；
  对外的站点来源由 `--public-url` 单独声明，它决定验证链接、服务列表里的
  `web_url` / `app_base_url` 和 Origin 校验。`public-url` 只允许
  scheme/host(/port) 形态——路径、查询、片段一律拒绝；非回环主机必须
  HTTPS（回环的 localhost / 127.x / ::1 允许明文 HTTP 供本地开发）。
- 所有限制外网的入口都要求 HTTPS/WSS；conductor 不向 podium 方向发起任何
  入站连接，podium 只通过 `/connect/v1` 一条出站 WebSocket 接入。
- 客户端 IP 一律取 conductor 的直接传输对端，不读任何转发头。

### 1.2 请求与响应形态

- **本节的 JSON 请求体规则只约束 conductor 自己的 JSON API**（§3 账号 API
  与 §4 设备授权）。网站页面返回 HTML（§2.1）；`/p/{service_id}` 代理路径
  与 `/connect/v1` 转发的是 podium 的静态资源、任意 HTTP 请求 / 响应体与
  WebSocket 消息（§2.2、§7），数据形态由上游内容决定，不受 JSON 规则约束。
- 账号 API 在**有**请求体或响应体时，两者都是 JSON。定义了请求字段的接
  口**不接受未列出的字段**（收到即 400）。除接口明确标为可选的字段外，列出
  的字段必须存在且类型正确（字符串字段收到非字符串也是 400）。请求字段标注
  「无」的**写入接口**
  （`POST /logout` 与两个 `DELETE`）不定义任何请求字段：不带请求体或带
  空 JSON 对象 `{}` 均可受理，附带的请求体一旦出现任何字段（或不是 JSON
  对象）即返回 400。**读取接口（GET）不读取请求体**——附带的请求体被
  忽略，请求照常受理（读取路径不做校验）。成功响应标注 204 的没有响应
  体。
- 时间统一为 `YYYY-MM-DDTHH:MM:SS.sssZ`（固定三位毫秒 + `Z`，不写
  `+00:00`）；资源主键为 UUID 文本。
- 错误响应统一形态 `{"error": {"code": ..., "message": ...}}`，全部英文文案：

  | 状态 | code | 常见来源 |
  |---|---|---|
  | 400 | `bad_request` | 请求体形态、非法参数、畸形代理路径 |
  | 401 | `unauthorized` | 缺凭证、Cookie/令牌过期或已撤销 |
  | 403 | `forbidden` | Origin 不符、内部端点经代理访问 |
  | 404 | `not_found` | 资源不存在；**其他账号的资源与本账号不存在不可区分** |
  | 409 | `conflict` | 邮箱已注册、设备码已使用、已有授权 |
  | 429 | `too_many_requests` | 请求次数超限；带 `Retry-After`（剩余秒数，至少 1） |
  | 502 | `upstream_error` / `protocol_error` | 身份提供方暂时不可用、本机转发失败、帧协议违约（代理路径） |
  | 503 | `service_offline` / `busy` | 服务离线、并发已满 |
  | 504 | `upstream_timeout` | 转发阶段超时 |

- 日志与错误文案不包含任何凭证；带 user_code 的路径在日志中把该段替换为
  `{redacted}`。
- 校验只发生在写入入口（注册、登录、设备码创建、远程配置）；读取路径只做
  「引用存在性」判断（不存在即 404），不重复校验。

### 1.3 认证方式

| 凭证 | 形态 | 有效期 | 适用 |
|---|---|---|---|
| 网站会话 | 宿主 Cookie `conductor_session`，HttpOnly / Secure / SameSite=Lax / Path=/ | 密码或外部登录签发后 7 天，固定过期、访问不延长 | 网站页面、账号 API、代理路径 |
| iOS 账号令牌 | `Authorization: Bearer <token>` | 签发后 30 天，固定过期 | 账号 API（`/me`、`/services`）、代理路径 |
| podium 设备令牌 | `Authorization: Bearer <token>` | 撤销或删除设备前一直有效 | `/connect/v1`、`DELETE /api/conductor/devices/{device_id}`（设备自删） |

- Cookie 与 Bearer 同时可用时 Cookie 优先；无 Cookie 的 Bearer 请求不受
  Origin 约束。
- 凭证只保存 SHA-256 摘要，原文只在签发响应里出现一次；过期行在写入事务中
  顺手清理，读取按 `expires_at` 判定（这属于认证，不是资源校验）。
- 密码用标准库 `hashlib.scrypt`（随机 16 字节盐，n=32768, r=8, p=1,
  dklen=32）存储盐与摘要；未知邮箱的登录也执行一次等价 scrypt 计算，响应
  内容与耗时都不泄漏账号是否存在。

### 1.4 浏览器 Origin 规则

携带 Cookie 的**修改数据请求**（POST / PUT / DELETE / PATCH，覆盖账号 API
与代理路径）必须带 `Origin` 头且等于站点来源（比较时归一化默认端口）；缺失
或不符返回 403。浏览器发起的 WebSocket 握手（带会话 Cookie）同样校验
Origin。iOS 与 podium 的 Bearer 请求不带 Cookie，不受此规则影响。

## 2. 页面与代理路由

### 2.1 网站页面（无服务端会话逻辑，页面自己在浏览器里调账号 API）

| 路径 | 页面 | 说明 |
|---|---|---|
| `/` | 产品首页 | 介绍 + 登录/注册入口 |
| `/login`、`/register` | 账号页 | 登录页按配置列出外部登录方式；两页支持 `?next=` 回跳原页面 |
| `/services` | 服务列表 | 页面自行调 `GET /api/conductor/me`，401 时跳 `/login?next=` |
| `/activate?code=<user_code>` | 设备授权确认 | 未登录先登录；批准必须走 POST，不用 GET 完成授权 |
| `/site/{asset}` | 页面资源 | css / js / 字体；仅限站点目录内文件，越界与不存在均 404 |

页面响应带 `Cache-Control: no-cache`，修复立即可见。

### 2.2 服务代理路由（认证 + 归属校验后转发）

`service_id` 是 conductor 生成的 UUID；未知服务与其他账号的服务一律 404，
任何入口都不能探测别人的服务编号。

| 路径 | 方法 | 行为 |
|---|---|---|
| `/p/{service_id}` | GET | 重定向到 `/p/{service_id}/web/` |
| `/p/{service_id}/web` | GET | 同上（相对资源路径要求必须落在带尾斜杠的目录上） |
| `/p/{service_id}/web/{tail}` | GET / HEAD | musical 静态资源，转发为本机 `/web/{tail}` |
| `/p/{service_id}/api/{tail}` | GET / HEAD / POST / PUT / PATCH / DELETE | podium 公共 API，转发为本机 `/api/{tail}`；`internal/` 与 `conductor/` 开头的尾部直接 403 |
| `/p/{service_id}/ws/client`、`/p/{service_id}/ws/terminal` | GET（升级） | 两条客户端 WebSocket，转发为本机同名路径 |
| `/p/{service_id}/{其他}` | 任意 | `ws` / `ws/*` 明确 403；其余 404 |

- 认证：网站会话 Cookie 或 iOS Bearer；未认证 401，服务离线 503
  `service_offline`，并发满 503 `busy`。API 路径收到不在允许列表内的方法时
  回答 405（仍用统一错误形态，code 取 `bad_request`）。
- **畸形路径在路由前拒绝（400）**：原始路径含编码斜杠（`%2F`）、反斜杠
  （字面或 `%5C`）、空路径段（`//`）、`.` / `..` 段（含百分号编码变体）
  之一即拒绝；连接器对本机路径做同规则的第二道检查。

## 3. 账号 API

前缀 `/api/conductor`。除注明外请求体必须是 JSON 对象且只含列出字段。

| 方法与地址 | 请求字段 | 成功响应 | 失败 |
|---|---|---|---|
| `POST /register` | `email:string, password:string` | 201 `{"user":{"id","email"}}` + 会话 Cookie | 400（邮箱格式 / 密码长度）、409 邮箱已注册、429 |
| `POST /login` | `email:string, password:string` | 200 同上 + 会话 Cookie | 401（密码错或邮箱不存在，同一文案）、429 |
| `POST /logout` | 无 | 204，会话行立即删除，Cookie 过期 | 401 |
| `GET /me` | 无 | 200 `{"user":{"id","email"}}` | 401 |
| `GET /services` | 无 | 200 `{"items":[...]}` | 401 |
| `POST /app-tokens` | `email:string, password:string` | 201 `{"token","expires_at","user":{"id","email"}}` | 401、429 |
| `DELETE /app-tokens/current` | Bearer | 204，当前令牌立即失效 | 401 |
| `DELETE /devices/{device_id}` | Cookie（账号属主）或该设备自己的 Bearer | 204，删除设备与服务并立即断开其连接 | 401、404 |

补充口径：

- **写入时校验**：邮箱去首尾空白并转小写后须为合法地址形态（一个 `@`、
  带点的域名，最长 254 字符）；密码长度 12–128 字符；`device_name` 与
  服务显示名 1–80 字符。
- `GET /services` 的条目按 `name, id` 排序，只含当前账号的服务：

  ```json
  {
    "items": [
      {
        "id": "<service_id UUID>",
        "device_id": "<device_id UUID>",
        "name": "Study MacBook",
        "online": true,
        "last_seen_at": "2026-11-23T10:00:00.000Z",
        "web_url": "<public-url>/p/<service_id>/web/",
        "app_base_url": "<public-url>/p/<service_id>"
      }
    ]
  }
  ```

  `online` 来自活跃连接注册表，不存布尔列；`last_seen_at` 为最近一次
  隧道接通时间，从未连接过为 `null`。
- 退出登录使对应会话立即失效；账号删除设备（网站操作）或设备自行退出
  （podium 侧，见 podium/docs/api.md §22.4）都会在同一事务里删除设备行，
  外键级联删除服务行，并立即关闭活跃连接——列表不保留无法再连的旧服务。
  再次登录会建立新设备与新服务编号，旧服务不转给新账号。
- 账号与服务归属以 conductor 数据库为准，podium 自报的编号不参与判定。

### 3.1 外部登录 API

路径前缀为 `/api/conductor/auth`，提供方 ID 只允许 `google`、`github`、
`oidc`。三个提供方分别配置；默认全部关闭。所有响应均带
`Cache-Control: no-store`，回调重定向还带 `Referrer-Policy: no-referrer`。

| 方法与地址 | 输入 | 成功响应 | 失败 |
|---|---|---|---|
| `GET /providers` | 无；无需认证 | 200 `{"providers":[{"id":"...","display_name":"..."},...]}`；按 Google、GitHub、OIDC 排序，只列出已启用项 | 无已启用项时仍为 200，数组为空 |
| `POST /{provider}/start` | 同源浏览器请求；JSON 对象只可含可选的 `next:string` | 200 `{"authorization_url":"..."}` + 10 分钟浏览器绑定 Cookie | 400 输入错误、403 Origin 缺失或不符、404 提供方未知或未启用、429、502 身份提供方暂时不可用 |
| `GET /{provider}/callback` | 查询串中一个 `state`，并且一个 `code` 或一个 `error`；可含一个 `iss` | 成功时签发网站会话，并以 303 返回已保存的站内地址 | 提供方未知或未启用时 404；已识别请求的其它失败以 303 返回登录页；无法识别请求时返回 `/login?error=expired` |

提供方清单与 OIDC 发起请求示例：

```json
{"providers":[{"id":"oidc","display_name":"Team SSO"}]}
```

```http
POST /api/conductor/auth/oidc/start
Origin: https://conductor.example
Content-Type: application/json

{"next":"/services"}
```

`next` 只接受 `/services` 或
`/activate?code=<8 位有效 user_code 字符>`。未提供时使用 `/services`；其它
字符串、附加查询参数和外站地址也会改用 `/services`。`next` 不是字符串或请求
中出现未定义字段时返回 400。登录页不得把回调查询串中的地址直接用于跳转。

每次 start 为 state、PKCE verifier 和浏览器绑定值分别生成 32 字节随机数，使用
base64url 无填充编码后都是 43 个字符；OIDC 还生成同样格式的独立 nonce。临时
Cookie 名为 `__Host-conductor_login_<state>`，值为浏览器绑定文本；属性为
Path=/、Secure、HttpOnly、SameSite=Lax、无 Domain、Max-Age=600。state 与
Cookie 在数据库中只存 SHA-256 摘要。Cookie 名含 state，因此同一浏览器的多个
标签可分别完成登录。请求消费后用相同属性删除 Cookie。

回调同时核对路径中的提供方 ID、state、浏览器绑定摘要、有效期，以及发起时保存
的 issuer 和 client_id。匹配记录在单一事务中读取并删除，然后才向身份提供方
换取令牌。过期、绑定不符或重复回调都不能签发会话；外部请求中途失败后必须重新
发起登录。

授权请求都使用授权码模式与 S256 PKCE。Google 与自定义 OIDC 的 scope 为
`openid email`，并使用 nonce；GitHub 的 scope 为 `user:email`。三种方式使用
各自的精确回调地址：

| 提供方 | 回调地址 |
|---|---|
| Google | `<public-url>/api/conductor/auth/google/callback` |
| GitHub | `<public-url>/api/conductor/auth/github/callback` |
| 自定义 OIDC | `<public-url>/api/conductor/auth/oidc/callback` |

Google 与自定义 OIDC 通过 discovery 取得授权、令牌和 JWKS 地址。ID Token 只
接受 RS256，并使用 discovery 返回的 JWKS 验证签名；`kid` 未知时重新读取一次
JWKS。验证要求非空 `sub`、匹配的 `iss`、`aud` 包含 client_id，以及 nonce 与
本次请求相同。`aud` 有多个值时必须提供 `azp`，只要提供了 `azp`，其值就必须等于
client_id。`exp` 与 `iat` 必须是有限数值，`nbf` 存在时也必须是有限数值；检查
过期时间、未来签发时间和生效时间时允许 60 秒时钟偏差。

自定义 OIDC 的 discovery 地址为
`<issuer 去掉末尾斜线>/.well-known/openid-configuration`。首次创建账号时，先
使用 ID Token 中 `email_verified` 为布尔值 `true` 的有效邮箱；没有这样的邮箱
时，仅在 discovery 提供 HTTPS userinfo_endpoint 且令牌响应含 access token 的
情况下请求 userinfo。userinfo 的 `sub` 必须与 ID Token 完全一致，其中的邮箱也
必须有效且 `email_verified` 为布尔值 `true`，否则不能创建账号。GitHub 使用数字
用户 ID 作为 subject；首次创建账号时从邮箱接口选择 primary 且 verified 的邮箱。
外部 access token、ID token 和授权码都不写入数据库，也不返回给浏览器。

首次成功登录按已验证的 `(issuer, subject)` 查找本地账号。已有对应关系时保留
原本的本地邮箱。没有对应关系时，提供方必须给出通过现有邮箱格式检查的已验证
邮箱；服务端在一个事务中创建 `users` 与 `external_identities`。如果该邮箱已经
属于另一个本地账号，服务端不自动连接两个账号，而是返回 `account_exists`，用户
需改用该邮箱已有的登录方式。外部登录只签发网站会话，不签发 iOS 账号令牌。

已识别请求的失败会以 303 返回 `/login?error=<code>&next=<saved-path>`。登录页
只按下表显示固定英文文案，未知错误码不显示 URL 提供的文本：

| error | 登录页文案 |
|---|---|
| `cancelled` | `Sign-in was cancelled.` |
| `expired` | `Sign-in expired. Try again.` |
| `email_required` | `A verified email address is required.` |
| `account_exists` | `Use your existing sign-in method for this email.` |
| `provider_error` | `Sign-in failed. Try again.` |

身份提供方返回 `access_denied` 时使用 `cancelled`；其它提供方错误使用
`provider_error`。无法确认请求的回调不接受查询串中的 `next`，不签发会话，
统一返回 `/login?error=expired`。关闭提供方后，该提供方尚未完成的回调也返回
404，不换取令牌。

## 4. podium 设备授权

流程：podium 申请授权码对 → 用户在已登录的浏览器打开验证链接确认 →
podium 轮询拿到一次性批准载荷。`device_code` 是 32 字节随机值的 URL 安全
编码（只存摘要）；`user_code` 是独立的 8 位易读随机字符（字母表去掉
`I/L/O/0/1` 防误抄）。授权码 5 分钟过期；`interval_seconds` 固定 3 秒。

| 方法与地址 | 请求字段 | 成功响应 | 失败 |
|---|---|---|---|
| `POST /device-codes` | `device_name:string`（1–80 字符） | 201 `{"device_code","user_code","verification_url","expires_at","interval_seconds":3}`；`verification_url` = `<public-url>/activate?code=<user_code>` | 400、429 |
| `GET /device-codes/{user_code}` | Cookie（确认页专用只读查询） | 200 `{"device_name","expires_at"}` | 401、404（无此码或已过期）、429 |
| `POST /device-codes/approve` | Cookie；`user_code:string` | 204，状态 pending → approved | 400（未知/过期）、401、409（已使用）、429 |
| `POST /device-codes/poll` | `device_code:string` | 200 `{"status":"pending"}`；批准后一次性返回 200 `{"status":"approved","account_email","device_id","service_id","device_token"}` | 400、404（过期/未知）、429 |

- `poll` 只凭 `device_code` 读取或消费授权，不要求认证。首次读到
  `approved` 时在同一事务内创建 `devices` 与 `services` 行并消费授权码；
  `device_token` 原文只出现在这一次响应里。podium 保存令牌失败（网络丢失
  等）时无法重取，用户重新发起授权。
- 设备名展示与授权范围说明在确认页完成（`GET /device-codes/{user_code}`），
  用户点击确认才批准；菜单打开的 URL 只含 `user_code`，不含 `device_code`。

## 5. 请求次数限制

固定时间窗口：请求到达即计数（成功也计数），窗口对齐整点周期，超限后的
下一次请求返回 429 与 `Retry-After`（窗口剩余秒数）。计数主体为
`SHA-256(scope + ':' + 规范化主体)`；未登录邮箱按规范化地址计数，不泄漏
账号是否存在。过期行在同一次计数事务里删除。

| scope | 主体 | 限制 |
|---|---|---|
| `register_ip` | IP | 每 1 小时 5 次 |
| `login_email` | 规范化邮箱 | 每 15 分钟 10 次（网站登录与 iOS 换令牌合计） |
| `login_ip` | IP | 每 15 分钟 60 次（网站密码登录、iOS 换令牌与外部登录发起合计） |
| `device_create_ip` | IP | 每 10 分钟 5 次 |
| `device_info_ip` | IP | 每 10 分钟 20 次 |
| `device_poll_code` | 设备码 | 每 3 秒 1 次 |
| `device_poll_ip` | IP | 每 10 分钟 120 次 |
| `device_approve_user` | 账号 id | 每 10 分钟 10 次 |

## 6. 数据库

单独的 SQLite 文件（`<home>/conductor-service.db`，WAL，
`synchronous=NORMAL`，外键开启，busy_timeout 5 秒）。普通读写与多语句事务
各用一条连接，避免普通写落进别人的事务窗口。UTC 时间统一
`YYYY-MM-DDTHH:MM:SS.sssZ`；主键为 UUID 文本；令牌只存 SHA-256 摘要。

下表与建表语句逐一对应（`_SCHEMA_SQL`，见
`conductor/src/conductor_service/db.py`；类型、`NOT NULL`、`UNIQUE`、
`CHECK` 与外键行为均以此为准）：

| 表 | 字段（完整定义） | 用途 |
|---|---|---|
| `meta` | `key TEXT PRIMARY KEY`；`value TEXT NOT NULL` | 元信息（记录 `schema_version`） |
| `users` | `id TEXT PRIMARY KEY`；`email TEXT NOT NULL UNIQUE`；`password_salt BLOB NOT NULL`；`password_hash BLOB NOT NULL`；`created_at TEXT NOT NULL` | 账号 |
| `web_sessions` | `id_hash BLOB PRIMARY KEY`；`user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE`；`created_at TEXT NOT NULL`；`expires_at TEXT NOT NULL` | 网站会话（签发后 7 天固定过期） |
| `app_tokens` | `token_hash BLOB PRIMARY KEY`；`user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE`；`created_at TEXT NOT NULL`；`expires_at TEXT NOT NULL` | iOS 令牌（签发后 30 天固定过期） |
| `device_codes` | `code_hash BLOB PRIMARY KEY`；`user_code_hash BLOB NOT NULL UNIQUE`；`device_name TEXT NOT NULL`；`status TEXT NOT NULL CHECK(status IN ('pending','approved','consumed'))`；`user_id TEXT REFERENCES users(id)`（可空，用户批准时写入）；`created_at TEXT NOT NULL`；`expires_at TEXT NOT NULL` | 设备授权（5 分钟过期；批准消费后删除该行） |
| `devices` | `id TEXT PRIMARY KEY`；`user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE`；`token_hash BLOB NOT NULL UNIQUE`；`name TEXT NOT NULL`；`created_at TEXT NOT NULL` | podium 身份与显示名 |
| `services` | `id TEXT PRIMARY KEY`；`device_id TEXT NOT NULL UNIQUE REFERENCES devices(id) ON DELETE CASCADE`；`user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE`；`name TEXT NOT NULL`；`created_at TEXT NOT NULL`；`last_seen_at TEXT`（可空，从未连接为 NULL） | 一台 podium 一个服务；在线状态只由活跃连接决定 |
| `rate_limits` | `scope TEXT NOT NULL`；`subject_hash BLOB NOT NULL`；`window_started_at TEXT NOT NULL`；`attempts INTEGER NOT NULL`；`PRIMARY KEY(scope, subject_hash)` | §5 的固定窗口计数 |
| `external_identities` | `issuer TEXT NOT NULL COLLATE BINARY`；`subject TEXT NOT NULL COLLATE BINARY`；`user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE`；`created_at TEXT NOT NULL`；`PRIMARY KEY(issuer, subject)` | 外部身份与本地账号的固定对应关系 |
| `external_login_requests` | `state_hash BLOB NOT NULL PRIMARY KEY CHECK(length(state_hash) = 32)`；`browser_hash BLOB NOT NULL CHECK(length(browser_hash) = 32)`；`provider TEXT NOT NULL CHECK(provider IN ('google','github','oidc'))`；`issuer TEXT NOT NULL`；`client_id TEXT NOT NULL`；`verifier TEXT NOT NULL CHECK(length(verifier) = 43)`；`nonce TEXT CHECK(nonce IS NULL OR length(nonce) = 43)`；`next_path TEXT NOT NULL`；`expires_at TEXT NOT NULL` | 有效期 10 分钟的一次性外部登录请求；GitHub 的 nonce 为 NULL |

索引（建表语句中的同名索引）：`idx_services_user ON services(user_id,
name, id)`、`idx_devices_user ON devices(user_id)`、
`idx_web_sessions_user ON web_sessions(user_id)`、`idx_app_tokens_user ON
app_tokens(user_id)`、`idx_external_identities_user ON
external_identities(user_id)`、`idx_external_login_requests_expires ON
external_login_requests(expires_at)`。

`schema_version` 以键值对记录在 `meta` 表，单调递增；升级规则（迁移在单
事务内执行、升级前先备份文件、拒绝打开更高版本的数据库）见
[conductor/README.md](../README.md)「Unattended upgrade behavior」。

当前 `schema_version` 为 2。版本 2 新增外部身份与一次性登录请求。外部登录首次
创建账号时将 32 字节随机数编码成不可见的随机密码，并按现有 scrypt 规则保存
摘要；随机密码原文不显示也不保存。

事务边界：设备码批准消费、设备 + 服务创建、外部登录请求消费、外部账号首次
创建、请求计数（含过期行清理）都在单事务内执行；schema 创建 / 迁移也在单事务
内执行（升级前先备份文件）。创建新的外部登录请求时删除已过期请求。

## 7. 出站隧道 `/connect/v1`（`WS`，设备令牌 Bearer）

### 7.1 连接生命周期

1. 握手认证：设备令牌找到 `devices` 行，再由设备找到唯一 `services` 行；
   无令牌 / 令牌撤销 / 设备无服务均 401。
2. 握手序列：podium 先发 `hello`（报告本机 WebSocket 单消息上限，
   `websocket_max_message_bytes`：正整数字节数或 `null` 表示不限），conductor
   校验通过后回 `ready`（携带 `service_id` 与 `protocol_version: 1`）；
   `ready` 之后才开始接受代理请求。hello 等待最多 60 秒；帧违约以关闭码
   1002 拒绝。
3. 同一服务的新连接替换旧连接（旧连接立即关闭，进行中的转发随会话中止）。
4. 存活判定：双方每 20 秒发 WebSocket ping；连续 60 秒无任何有效活动即判
   离线并清理（服务列表的 `online` 随之变化）。接通时更新
   `services.last_seen_at`。
5. 断线重连由 podium 负责（1/2/4/8/16/30 秒 + 随机抖动；握手收到 401 时
   podium 清除本机授权回到未登录态）——细节见
   [podium/docs/architecture.md §11](../../podium/docs/architecture.md)。
6. 服务不可用（离线）时 conductor 对新请求直接回 503，不排队、不重放可能
   修改状态的请求。

### 7.2 帧格式与限制

每条 WebSocket 消息都是二进制帧：

```text
4 字节大端无符号整数 = UTF-8 JSON 头长度 | JSON 头 | 原始数据区
```

- JSON 头最长 16 KiB，公共字段：`v`（恒为 1）、`id`（请求帧为连接内唯一
  UUID；`hello` / `ready` 恒为 `"connection"`）、`type`。
- HTTP 的 `request_data` / `response_data` 数据区每帧最多 1 MiB，请求体与
  响应体分块传输；请求体总量不设限（最终由 podium 的
  `PODIUM_HTTP_MAX_BODY_BYTES` 约束，默认 51 MiB，50 MiB 上传可过）。
- HTTP 每请求每方向的**待写数据**最多 8 MiB：客户端停止消费、缓冲到达上限
  时 conductor 放弃该请求流（切断该客户端响应并向 podium 发
  `cancel(reason='client_disconnected')`），隧道读取不暂停、其余请求继续
  交错转发；持续读取的下载不受响应体总量限制。
- 单连接最多 128 个进行中的请求，超过时新请求回 503 `busy`。
- `ws_data` 不受 1 MiB 限制：一条数据区携带一条完整的客户端 WebSocket
  消息，上限即 `hello` 公布的字节数（`null` = 与本机一样不限）。conductor
  侧 `/connect/v1` 的接收上限因此不沿用 HTTP 限制；每个请求 id、每个方向
  一次只读一条完整消息，待下游写完再读下一条，以约束排队内存。超过公布的
  正整数上限时关闭对应客户端 WebSocket（关闭码 1009），不截断、不改类型。

帧类型（`headers` 的值是字符串或字符串数组——数组表示同名重复头，顺序保留）：

| `type` | 方向 | 额外头字段 | 数据区 | 含义 |
|---|---|---|---|---|
| `hello` | P→C | `websocket_max_message_bytes:int|null` | 空 | podium 报告本机 WS 单消息上限 |
| `ready` | C→P | `service_id:string, protocol_version:1` | 空 | conductor 确认可接收代理请求 |
| `request_start` | C→P | `method, path, query, headers` | 空 | HTTP 请求开始；path 已去掉 `/p/{id}` 前缀 |
| `request_data` | C→P | 无 | 请求体字节（≤1 MiB） | 请求体块 |
| `request_end` | C→P | 无 | 空 | 请求体结束 |
| `response_start` | P→C | `status:int, headers` | 空 | 本机响应状态与头 |
| `response_data` | P→C | 无 | 响应体字节（≤1 MiB） | 响应体块 |
| `response_end` | P→C | 无 | 空 | 响应结束 |
| `ws_open` | C→P | `path, query, headers` | 空 | 客户端 WS 已通过认证；headers 仅含 `Sec-WebSocket-Protocol`（未提供为空对象） |
| `ws_ready` | P→C | `status:101, subprotocol:string|null` | 空 | 本机握手完成；只返回 podium 选定的协议 |
| `ws_data` | 双向 | `opcode:'text'|'binary', direction:'to_podium'|'to_client'` | 一条完整 WS 消息 | 每帧恰对应一条客户端消息 |
| `cancel` | C→P | `reason:'client_disconnected'|'upstream_timeout'` | 空 | 请求取消 / 客户端断开 |
| `ws_close` | 双向 | `code:int, reason:string` | 空 | WebSocket 关闭（close code 保持） |
| `error` | P→C | `code, message` | 空 | 单请求转发失败 |

### 7.3 头与查询串规则

**HTTP 请求头仅转发白名单**（头名不区分大小写，多值保序）：
`Accept`、`Accept-Language`、`Content-Type`、`Content-Encoding`、`Range`、
`If-None-Match`、`If-Modified-Since`、`If-Range`、`If-Match`、
`If-Unmodified-Since`、`Cache-Control`、`Pragma`。
其余全部丢弃——包括 `Host`、`Cookie`、`Authorization`、`Connection`、
`Transfer-Encoding`、`Forwarded`、`X-Forwarded-*`。连接器构成本机请求时
固定设置 `Host`、附加 podium 自己的本地 Basic / API Token（未配置则不带）
并强制 `Accept-Encoding: identity`；本机目标地址由连接器配置决定，不信任
远端发来的任何地址信息。查询串中名为 `token` 的参数（含百分号编码写法）
删除，其余参数保持原顺序。

**HTTP 响应头仅转发白名单**：`Content-Type`、`Content-Encoding`、
`Content-Language`、`Content-Disposition`、`Cache-Control`、`ETag`、
`Last-Modified`、`Expires`、`Accept-Ranges`、`Content-Range`、
`X-Podium-Cache`、`Retry-After`、`Location`。
其余全部丢弃——包括 `Set-Cookie`、连接级头、`Upgrade`、`WWW-Authenticate`、
`Access-Control-*` 等。上游 `Content-Length` 始终删除：conductor 按实际
流式输出决定传输方式；`HEAD`、204、304 不发送响应体。连接器不解压本机
响应体，`Content-Encoding` 与原始字节一起原样转发。

**`Location` 改写两步**：

1. 连接器：本机响应中指向本机地址的绝对 URL 先转成 `/` 开头的本机相对
   路径；指向其他主机的绝对 URL 原样上送。
2. conductor：相对引用按原请求路径解析，加 `/p/{service_id}` 前缀，且目标
   必须是 §2.2 允许的路径；其他主机的绝对 URL 拒绝并回 502
   `upstream_error`。

### 7.4 超时与错误映射

- **阶段空闲超时**（每收到一块有效数据即重新计时，不给整个请求设总时长）：
  `request_start` 后连续 120 秒无请求体块或 `request_end` → 发
  `cancel(reason='upstream_timeout')` 并回 504；`request_end` 后 120 秒无
  `response_start` → 504；`response_start` 后连续 120 秒无响应体块或
  `response_end` → 切断客户端响应并发 `cancel`（响应头已发出，无法再改
  状态码）。`ws_open` 后 20 秒无 `ws_ready` → 客户端握手回 504；握手成功后
  不设消息空闲超时，只按 §7.1 的存活规则判定。
- **`error` 帧的 code 与状态映射**（仅在响应头未发出时映射；已发出则只
  终止该响应流）：`busy` → 503、`upstream_timeout` → 504、`upstream_error`
  → 502、`protocol_error` → 502、`service_offline` → 503；未知 code 按
  `upstream_error` 处理。
- **客户端主动断开**：conductor 发 `cancel(reason='client_disconnected')`，
  不再写 HTTP 响应。
- 帧协议违约（格式 / 顺序 / 超限）视为致命：关闭整条隧道会话，服务回到
  离线，podium 进入重连。
- 日志不记录请求体、响应体或任何凭证。

### 7.5 本机路径白名单（连接器侧第二道检查）

- HTTP：`/web` 与 `/web/{tail}`（仅 GET/HEAD）、`/api/{tail}` 公共方法；
  `/api/internal/*` 与本机管理 `/api/conductor/*` 永不转发；其余路径
  （含 `/ws/baton`、绑定路径）拒绝。
- WebSocket：仅 `/ws/client` 与 `/ws/terminal`。
- 路径含反斜杠、空段（`//`）、`.` / `..` 段一律拒绝；conductor 侧另有
  §2.2 的原始路径同名检查，两侧共同执行设计文档 §4 的路径规则。
- `Sec-WebSocket-Extensions` 不转发，两端不协商 WebSocket 压缩。

## 8. 安全规则清单

- 远程身份（网站会话 / iOS 令牌）在 conductor 校验；本机 podium 的
  Basic / API Token 与远程身份无关，只由连接器在本机请求上附加。
- 其他账号的服务与不存在的服务同样回答 404；删除设备同样 404——不泄漏
  资源存在性。
- 内部端点（`/api/internal/*`、本机管理 `/api/conductor/*`、`/ws/baton`、
  其余 `/ws/*`、任意其他路径）经代理访问一律拒绝；代理不提供任意目标
  URL 转发。
- 客户端头两侧白名单过滤（§7.3），远程 Cookie / Authorization / 转发头
  永远到不了 podium；本机凭证（本地 Basic / API Token、查询串 token）永远
  回不到客户端。
- 令牌与会话只存摘要；密码 scrypt 加盐；原文只在签发响应出现一次；日志
  脱敏（user_code 路径段替换）且不记录体与凭证。
- Origin 规则覆盖所有带 Cookie 的修改请求与浏览器 WS 握手（§1.4）。
- 删除会话 / 令牌 / 设备立即生效：会话与 iOS 令牌行删除、设备删除级联
  服务并立即断开隧道。
