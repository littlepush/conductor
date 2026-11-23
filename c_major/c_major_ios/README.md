# Conductor 原生 iPhone / iPad 客户端（c_major_ios）

Conductor 的原生 iOS 客户端：连 podium 的 REST 与 WebSocket，在 iPhone 和 iPad
上提供会话、消息、人工请求、文件、图片与终端的日常操作。设计唯一来源是
`$HOME/.agents/plans/conductor-native-ios-design.md`（GitLab work item 279），
设计调整只改该文件与对应 Issue，不另建设计文档。

## 当前进度

- **阶段 0（文档演进）已完成**：本文件、根 README、项目 AGENTS.md、mobile /
  web README 的对应表，以及 `podium/docs/api.md` §15.1 的附件读取端点说明。
- **阶段 1（连接与认证）已完成**：`c_major_ios.xcodeproj` Universal 工程
  （一个应用 target，同时支持 iPhone 与 iPad）、连接表单、连接管理（增、改、
  删、选当前服务器；后续专门入口本期不做，见「首次连接与连接管理」）、
  本机连接记录存储、iOS 钥匙串凭证存储、统一请求模块
  （REST 与 WebSocket 使用同一个认证头）。真机验收（尤其 Basic 认证的
  WebSocket 订阅）尚未执行；真机安装条件已具备，见「手动走查步骤」末尾清单。
- **阶段 2（消息流与输入）已完成**：会话首页（已打开会话 + 全量搜索 +
  下拉刷新 + 状态角标）、消息执行台（订阅先于拉历史、按 `event_id` 去重
  合并、断线重连按 `after_seq` 补读、子代理分组、流式输出、人工请求横幅
  与应答页）、输入区（五个选择器 + AUTO CHOOSE、每会话草稿持久化、附件
  上传含进度与取消、SEND / QUEUE / STOP / SUBMIT / INTERRUPT 五态、
  队列的立即执行 / 编辑回填 / 撤销）、新建会话（工作目录服务端补全 +
  上次选择一次性回填 + 首发创建会话）。
- **阶段 3（iPhone 导航、文件与终端）已完成**：Web 抽屉入口全部改为推入
  页面——执行台右上角「文件」推入 FILES 汇总页（`tool_call` targets 聚合、
  同路径跨 turn 合并、workdir 相对路径展示、根外路径标注并按 §13.4 以
  所在目录为浏览根打开）；文件内容页先显示，底部 SOURCE / DIFF / PREVIEW
  按文件类型出现（markdown 默认 PREVIEW；DIFF 仅从编辑类工具行进入且携带
  统一 diff 时启用），「浏览文件」按钮推入独立文件树页（选中文件后回到
  内容页替换所选文件，浏览不能越过浏览根）；工具行的文件目标、消息里的
  markdown 文件链接（`/` 绝对、`~` 家目录、`file://` 写法）与用户消息的
  附件片都可点开内容页；图片走 §13.7 原始字节端点，`UIScrollView` 双指
  缩放、单指平移、双击在适配与放大间切换；下载走 §13.8 下载端点（带认证头，
  不用浏览器下载票据），显示进度、可取消，完成后调系统分享界面，分享结束
  即删除应用私有目录里的临时文件；终端页全屏显示服务器名与 PTY 进程号，
  `WS /ws/terminal` 帧协议（hello / input / output / resize / exit /
  error），离开页面即关闭连接（服务端结束该 shell），断线或退出后须手动
  打开新终端。iPhone 导航容器为 SwiftUI `NavigationStack`（底层即
  `UINavigationController`，推入动画与侧滑返回一致）。
- **阶段 4（iPad Web 等价页面）已完成**：三栏布局按 Web S2——顶栏
  （logo + 当前服务器 + 终端开关 + 外观菜单 + 设置）、左栏会话列表
  264 pt / 收起 52 pt、中央消息与输入列最大 800 pt、右栏 TURN/FILES
  296 pt / 收起 48 pt；左右栏各自有收起 / 展开按钮，切换动画 180 ms
  （系统「减少动态效果」开启时不播位移动画），收展状态保存在本机、切换
  会话不变；中央内容列宽度始终按两栏都展开时的可用宽度计算，收起某栏只
  增加空白、阅读位置不动。窄窗口（分屏侧栏、过窄的窗口）自动改用 iPhone
  的页面导航，窗口恢复后回到原会话。文件查看沿用 S2.6 右侧 720 pt 全高
  覆盖抽屉（文件树与内容同屏、背景遮罩、关闭后三栏与阅读位置不变）；
  终端是底部 280 pt 页级面板；设置是 S3 全屏覆盖层（左导航 224 pt）：
  Appearance（八套内置 terminal/phantom/paper/ember/orchid/glacier/dusk/
  slate + 服务器端自定义皮肤的增改删与 `custom_skins_changed` 通知重拉，
  所选皮肤被服务器删除时回退 terminal）、Servers、Templates（列表 +
  编辑器）、Providers（含后台重采刷新）、Storage（本机草稿 / 外观 /
  连接记录清理，不动服务器数据）、Statistics（7/30 天窗口）、Extensions
  （同步、AGENTS.md、MCP、Skills）、About。模板编辑器沿用 Web「画布 +
  检查区」的操作关系：左栏列出模板层与步骤，右栏按选中对象显示检查区
  （模板级字段 / 步骤 BASIC、I/O、TRANSITION、ADVANCED 原始 JSON），
  校验与保存调用 podium 既有接口（validate + save + delete 均带
  request_id 与「打开时」快照），校验或保存失败时编辑内容原样保留；
  步骤连线画布（节点坐标）不在原生客户端编辑，画布数据随保存原样带回。
  单元测试共 279 项，新增覆盖：外观与收展状态存储、八套外观色值与十六
  键解析、三栏布局策略（中央列宽度与栏状态无关、窄窗口阈值、抽屉宽度）、
  设置端点请求形态（皮肤 CRUD、模板 validate/save/delete、统计、MCP、
  AGENTS.md、Skills、同步）、模板编辑模型（校验 / 保存失败保留输入、
  template_changed 标记、步骤与路由编辑、删除模板快照）、外观模型
  （`custom_skins_changed` 帧重拉、被删皮肤回退 terminal）。
- **阶段 5（文档核对与整体验收）文档与模拟器部分已完成，整体验收尚未
  完成**：本 README 更新为实现后的真实入口与手动走查步骤；逐项核对根
  README、项目 AGENTS.md、`designs/mobile/README.md` 与
  `designs/web/README.md` 的页面对应表，修正与实现不符的条目（新建会话
  不在表单内选服务器、M2.13 会话操作菜单未实现、模板编辑器不画连线
  画布）；iOS 单元测试在 iPhone 17 Pro 与 iPad Pro 13-inch (M5) 模拟器
  全部通过。**真机手动验收尚未执行**：iPad 等真机已具备安装条件（选择
  开发团队签名后即可安装），但尚未安装走查、没有可核对的验收结果；按
  「手动走查步骤」末尾清单执行后才算整体验收完成。
- **阶段 6（Conductor 账号与远程服务，work item 288 任务 F）已完成**：
  连接列表新增 Conductor 分区，推入账号流程（画板 N1–N3）：登录页用邮箱
  和密码换取账号令牌（`POST /api/conductor/app-tokens`），令牌只存设备
  钥匙串（固定键 `conductor-account`），账号记录（邮箱、conductor 地址、
  令牌到期日）存本机 JSON，不含机密；卡底链接打开 conductor 网站注册页。
  账号页显示邮箱、令牌到期日与服务数入口；服务列表按 conductor 返回展示
  在线状态点、服务名与最近连接时间，行尾 Add 把服务以 `app_base_url`
  存为连接记录并选中（Added 不可重复添加），行删除只移除本机记录。
  退出登录先删除本机保存的全部远程服务记录（失败即中止，账号仍在、
  流程可整体重试），再调 `DELETE /api/conductor/app-tokens/current`
  撤销令牌；撤销成功（或 conductor 回答 401）后清除本机账号与令牌，
  conductor 不可达时报错并保留账号可重试。podium 设备自己的
  登录态不受 iOS 退出影响。远程服务的 REST、WebSocket 与附件上传按
  baseURL 前缀拼接路径（`/p/{service_id}/api/…`、`/p/{service_id}/ws/…`，
  由 `PodiumURLJoin` 一处实现，上传走 `/p/{service_id}/api/uploads`），
  认证用账号令牌（`Authorization: Bearer`），连接记录本身不复制机密
  ——重新登录换新令牌后所有远程记录立即生效；令牌只发给登录账号
  同一 conductor 地址下的记录；切换账号（或同一账号换服务器）时，
  `ConnectionManager.conductorSignIn` 先向服务器换取新令牌（本机尚无
  任何写入），随后把旧账号的远程记录一次性原子删除（一次文件写入，
  失败即全部保留并整体中止，旧账号仍在、可重试），最后才提交新账号；
  提交失败会把已删除的记录连同原先选中的服务一起从快照整体回滚，并
  恢复钥匙串里的旧令牌——任何一条失败路径上，旧账号都保持可用，新令牌
  只在旧记录清理完成后生效，不会发给旧地址的遗留记录；若回滚写入本身
  也失败，错误信息会同时写明提交与回滚两项失败，旧账号仍保持登录，
  其服务可在服务列表重新添加或由下一次登录重试清理；401
  会把账号置为会话过期，服务列表顶部显示过期横幅、行内容置灰、底部
  按钮变为 Sign in again，回到登录页重新签发。登录地址必须 HTTPS，
  不区分是否回环（设计 §3 无例外：所有远程入口走 HTTPS/WSS，登录会
  发送账号密码），手工表单地址仍只接受 origin-only 地址，conductor 服务
  地址只经服务列表写入并按 `/p/{service_id}` 形状校验
  （`BaseURLNormalizer.normalizeServiceBase`）。
  首屏连接表单新增「Sign in to Conductor」入口（首次启动、还没有本地
  服务器时也能先登录 conductor）。与定稿图（N1/N1.1）的一处差异：登录页
  多了 Server 地址字段——conductor 的部署地址应用内无法预知，需要用户
  填一次，重新登录时预填上次地址。单元测试共 335 项，新增覆盖：账号
  存储（登录持久化与钥匙串令牌、密码错误、地址非 HTTPS 一律不发请求
  （含回环）、换取与提交两步（换取不落盘、提交才生效；提交失败恢复
  旧令牌）、服务列表解码、401 过期置灰、网络失败保留状态、退出登录的
  三种结局、换账号删记录的判定）、地址规则（服务基址接受并规范化
  `/p/{uuid}`、端口、大小写、拒绝错误形状；远程 origin 必须 HTTPS）、
  请求路径前缀拼接（REST、WebSocket、附件上传、查询串）、远程服务记录
  （存储规范化与拒绝、添加即选中、令牌从账号存储解析且只发给同服务器
  记录、本机记录不受影响、退出删除全部远程记录；批量删除的一次性与
  回滚恢复）、登录切换流程（成功切换、删除失败中止、提交失败回滚）。

### 真实入口与构建

- **应用入口**：`Sources/Shared/AppEntry.swift` 的 `CMajorApp`。启动时按设备
  选择页面容器：iPhone 进 `PhoneRootView`（单栈推入），iPad 进 `PadRootView`
  （S2 三栏 shell，窄窗口自动切 iPhone 结构）；两端共用同一个 `AppServices`
  （连接记录、钥匙串、草稿与上传会话）。
- **首屏分支**：本机没有连接记录时是连接表单（`ConnectionFormView`），三步
  测试全部通过才保存并进入会话首页（`SessionHomeView`）。表单底部另有
  「Sign in to Conductor」入口，先登录 conductor 账号再从服务列表添加
  远程服务。本期只要求首次启动填写服务器地址和认证方式；连接管理的后续
  专门入口本期不做。
- **Xcode 打开工程**：

  ```bash
  open c_major/c_major_ios/c_major_ios.xcodeproj
  ```

  Scheme 只有 `c_major_ios`；target 为应用 `c_major_ios` 与测试
  `c_major_ios_tests`（测试托管在应用进程内运行，钥匙串测试依赖宿主应用）。
  模拟器跑 iPhone 选 iPhone 系列机型，跑 iPad 选 iPad 系列机型（三栏布局与
  窄窗口切换必须在 iPad 模拟器上看）。
- **命令行测试**（本机装有多个模拟器 runtime 时 destination 必须带 OS 版本，
  否则 `OS:latest` 解析到没有同名设备的 runtime 会报找不到设备）：

  ```bash
  cd c_major/c_major_ios
  xcodebuild -project c_major_ios.xcodeproj -scheme c_major_ios \
    -destination 'platform=iOS Simulator,name=iPhone 17 Pro,OS=26.5' test
  xcodebuild -project c_major_ios.xcodeproj -scheme c_major_ios \
    -destination 'platform=iOS Simulator,name=iPad Pro 13-inch (M5),OS=26.5' test
  ```

- `DEVELOPMENT_TEAM` 留空；真机安装时在 Xcode 里选择自己的开发团队签名后
  Run。真机要补验的项目见「手动走查步骤」末尾。

## 工程形态

**一个 Universal iOS 工程。** 根目录为 `c_major/`，应用目录为
`c_major/c_major_ios/`；只有一个 Xcode project、一个 iOS 应用 target，同时
支持 iPhone 和 iPad。消息解析、认证、请求、草稿和输入状态由同一套代码负责；
iPhone 与 iPad 各有自己的页面容器和输入区视图。两端共用的业务代码放在应用
target 内，**没有独立库**（暂无 `c_major_ios_lib`；未来出现其他原生端时再按
实际可复用代码决定）。两端也不拆成 `c_major_iphone` 和 `c_major_ipad` 两个
工程：协议、任务状态、数据模型和发布动作完全相同，拆开只会重复实现并增加
差异。

目录结构（五个阶段全部落地后的形态）：

```text
c_major/c_major_ios/
├── c_major_ios.xcodeproj
├── Support/                  # Info.plist（NSAllowsLocalNetworking 允许用户填写的局域网 http 地址）
├── Sources/
│   ├── Shared/               # 两端共用：AppEntry、连接模型与地址规范化、存储（记录 + 钥匙串 + 草稿）、
│   │                         #   请求模块、会话通道与时间线归约、输入状态、文件（目标拆分 / FILES 汇总 /
│   │                         #   内容加载 / 下载）、终端模型、页面（首页 / 执行台 / 人工请求 / 队列 /
│   │                         #   FILES / 文件内容 / 文件树 / 终端）、Conductor 账号（登录 / 账号页 / 服务列表）
│   ├── Phone/                # iPhone 页面容器与输入区视图
│   └── Pad/                  # iPad 页面容器与输入区视图（阶段 4 换成 Web 三栏布局）
├── Tests/                    # 单元测试（独立 test target，托管在应用进程内，不形成第二个应用或库）
└── README.md                 # 本文件
```

SwiftUI 内容可由 `UIHostingController` 承载，但导航动作由页面容器统一管理。

## 模块边界

共用业务模块放在 `Sources/Shared/`，两端不各自实现业务规则；页面容器分别放在
`Sources/Phone/` 和 `Sources/Pad/`（同一应用 target 内）。全部模块均已实现：

| 模块 | 职责 |
| --- | --- |
| `ConnectionStore` | 本机连接记录与当前服务器选择的唯一写入口；保存时统一做地址规范化、显示名回退和用户名字段清理 |
| `CredentialStore` | 钥匙串读写（`AfterFirstUnlockThisDeviceOnly`）；不参与展示和导出 |
| `ConnectionManager` | 编排记录与凭证的写入顺序：先凭证后记录、失败回滚，删除先删凭证；保证不留半成品连接 |
| `PodiumClient` | 统一 REST 请求、认证头与错误解释；所有页面共用 |
| `PodiumWebSocket` | WebSocket 帧（hello / sub_ack / pong / error）、服务器范围订阅与超时；传输层可替换 |
| `ConnectionTester` | 「测试并保存」三步流程：health → opened-sessions（带认证）→ `WS /ws/client` 订阅确认，每步 5 秒 |
| `ConnectionFormViewModel` | 连接表单流程：输入检查、逐步测试、编辑时空白凭证表示保留已存凭证 |
| `SessionRepository` | podium 各端点的类型化封装（会话、消息、任务、事件、队列、发布、人工应答、上传选择器数据）；服务端数据只在这里组装 |
| `SessionChannel` | 一个作用域（会话 / 服务器）的 WebSocket 通道：连接、订阅确认、帧派发、固定退避重连 |
| `EventDeduper` + `TimelineReducer` | 按 `event_id` 去重与 `after_seq` 游标；turn / job / 消息 / 工具调用 / 人工请求按键合并，流式分词按事件编号去重，终态收尾与快照全量替换 |
| `SessionConsoleModel` | 执行台编排：订阅 → 拉历史 → 合并缓冲帧；断线重连补读；STOP / 人工应答 / 队列动作（请求期间锁按钮） |
| `SessionListModel` | 会话首页数据：已打开会话 + 全量搜索（服务端 `q`）+ 服务器作用域通知触发重拉 |
| `DraftStore` | 每会话草稿与附件本地文件；发送成功才清理（已有会话保留选择器，空白草稿整份删除） |
| `ComposerModel` | 输入区状态：五选择器、附件上传（进度 / 取消 / 重试）、SUBMIT 接管、发布与队列回填 |
| `NewSessionModel` | 空白草稿：上次选择一次性回填（对照当前清单过滤失效值）、工作目录服务端补全、首发创建会话 |
| `AttachmentUploader` | `POST /api/uploads` 逐文件上传，进度与取消；50 MiB 本地预检 |
| `FileTargets` | 文件路径口径的唯一实现：展示过滤（URL / glob / shell 元字符挡下，中文与含空格文件名不误伤）、markdown 链接解析（`/`、`~`、`file://`，百分号编码先解码）、浏览根拆分（§13.4：workdir 内走会话级端点，外以所在目录为根） |
| `FileSummary` | FILES 汇总：`tool_call` targets 聚合（write / edit / delete / move 四类动作），同路径跨 turn 合并，增删行数从内容尽力推导；统一 diff 的展示解析（`@@` 头、`+`/`-` 着色，仅展示不做语义合并） |
| `FileContentModel` | 文件内容页加载：文本走 content 端点、图片走 raw 字节端点（§13.7 白名单）、附件走上传目录端点（§15.1）；失败保留页面与重试 |
| `FileDownloadModel` | §13.8 下载：带认证头的请求流式落盘（应用私有临时目录），进度与取消，分享结束后删除 |
| `TerminalModel` + `TerminalFrame` | `WS /ws/terminal`（§16）：一连接一新 PTY，无恢复语义；离开页面即关闭；输出尾部保留上限防失控 |
| `PhoneRootView` / `PadRootView` | 两端页面容器：iPhone 单栈推入；iPad 按窗口宽度在 S2 三栏 shell 与 iPhone 导航结构之间切换，回到宽窗口恢复原会话 |
| `PadShellView` + `PadShellMetrics` | iPad 三栏布局（264/52、296/48、内容列最大 800、180 ms 收展动画、减少动态效果时即时切换）与布局策略；收展状态存 `PadPreferencesStore` |
| `PadConsoleHolder` | shell 持有的执行台模型对（时间线 + 输入区），左右栏读同一模型，切换会话先停旧对 |
| `PadSessionSidebar` / `PadInspectorPanel` | 左栏会话列表（已打开 + 搜索 + 新建）与右栏 TURN / FILES 手风琴（TURN 新在前、展开显示步骤 job，FILES 行打开文件抽屉） |
| `PadFileDrawer` | 720 pt 右侧全高覆盖抽屉：文件树与内容同屏、背景遮罩；打开 / 关闭不改变三栏与阅读位置 |
| `PadPreferencesStore` | 本机外观选择（每服务器八套内置 + custom + 皮肤 id）与左右栏收展布尔值的唯一写入口 |
| `AppearanceModel` | 自定义皮肤清单与增改删；订阅服务器范围 `custom_skins_changed` 帧后重拉，被删的所选皮肤回退 terminal |
| `SettingsRepository` | iPad 设置读写（皮肤、模板 validate/save/delete、统计、MCP、AGENTS.md、Skills、同步）；模板保存调用服务端既有校验 |
| `TemplateEditorModel` + 编辑器视图 | 模板编辑：打开时快照 + request_id 的保存与删除、服务端校验结果展示，校验 / 保存失败保留全部输入；画布坐标原样带回不改写 |
| `ExtensionsModel` | 同步状态与手动触发、AGENTS.md 各段读写、MCP 增改删与启停、Skills 列表 / 新建 / SKILL.md 编辑 / 删除 |

## 首次连接与连接管理

首次启动且本机没有服务器记录时只显示连接表单；不猜本机地址，也不自动创建
LOCAL 服务器。字段：服务器名称（可空，保存时以地址主机名显示）、服务器地址
（必填，完整 `https://host[:port]` 或 `http://host[:port]`，可带 IPv6 方括号，
不接受路径、查询串、片段或 URL 内用户名密码）、认证方式（无认证 / API Token
/ Basic），以及按方式出现的 Token 或用户名和密码。

「测试并保存」按顺序三步，全部成功才保存并进入会话首页：

1. `GET /api/health` 判定地址可达并核对响应中的 `protocol` 协议字段（健康
   检查不鉴权，仅凭它不算认证成功）；
2. 用选定凭证请求 `GET /api/opened-sessions`，401 明确提示凭证错误；
3. 用相同认证头建立 `WS /ws/client` 并订阅服务器范围，收到 `sub_ack` 后关闭
   测试连接。

网络超时、证书错误、协议不符、401 和 WebSocket 失败分别显示简短原因，输入
原样保留；每步超时 5 秒。本期只要求首次启动填写服务器地址和认证方式；
连接管理的后续专门入口本期不做，代码里已有的管理入口（增、改、删、切换
服务器）不在本期范围。删除只删本机连接资料与对应钥匙串项，不调服务器删除
接口，不删会话。凭证存 iOS 钥匙串（`AfterFirstUnlockThisDeviceOnly`），不写
日志、地址参数或导出记录。

## 页面映射

### iPhone：原生导航

Web 与移动版里从边缘覆盖内容的抽屉入口一律改为导航推入新页面（实现容器
为 SwiftUI `NavigationStack`，底层就是 `UINavigationController`，推入动画
与侧滑返回与原生一致；SwiftUI 内容由它承载，导航动作由这一个栈管理）；
页面结构与数据口径对应移动版画板（见 `designs/mobile/README.md`
「原生 iPhone 客户端的画板对应」）：

| 页面 | 对应资料 | 要点 |
| --- | --- | --- |
| 会话首页 | mobile M2.14、M2.14.1 | 服务器分组、已打开会话、全局历史搜索（服务端 `q` 参数）、下拉刷新 |
| 新建会话 | M1、M1.2、M2.4 | 推入新建页：会话使用首次连接时填写的服务器（表单内不选服务器），工作目录用服务端补全 sheet 选择；首次发送才创建会话 |
| 消息执行台 | M2.1–M2.6、M2.1.1 | 按 turn 展示消息；子代理按 `job_id` 与 `subagent` 分组；草稿、排队、STOP |
| 人工请求 | M2、M2.2.1 | 待处理请求在输入区上方，点击进系统 sheet 应答 |
| 任务与文件 | M2.8、M2.8.1、M2.9–M2.11 | 文件内容页优先：从工具行文件目标片、消息里的 markdown 文件链接、用户消息附件片或 FILES 行直接推入内容页；文件树是独立推入页（执行台 → FILES 页 → 内容页 → 「浏览文件」按钮 → 树页），选中文件后回到内容页替换所选文件，不与内容并排；M2.8 的 TURN 页签不设独立页面，任务记录内联在执行台时间线 |
| 终端 | M2.12 | 全屏终端，标出服务器与 PTY 进程号；离开即按服务端语义结束该 shell，退出或断线后手动打开新终端 |

M2.13 的会话操作菜单（改名、复制编号 / 工作目录、导出、删除）未进入原生版：
会话的改名与删除接口（`SessionRepository.renameSession` / `deleteSession`）已
封装但没有界面入口，已打开清单只有首页侧滑的「Close」移出动作。

iPhone 不设 Settings 入口或页面（模板、服务商、统计、存储、关于等设置只在
iPad Settings 提供）；不实现 Web 的 Visual 执行视图。外观跟随系统浅色 / 深色
与动态字体，不做独立皮肤编辑。

### iPad：沿用 Web 页面结构

iPad 不重新规划页面，按 Web 定稿（`designs/web/README.md`
「原生 iPad 客户端的画板对应」）实现：

- 主界面按 S2：顶栏、左栏 264 pt、中央消息与输入列最大 800 pt、右栏
  TURN/FILES 296 pt；收起后左栏 52 pt、右栏 48 pt，动画 180 ms；点击切换
  收展（触屏没有稳定的悬停，不做 Web 的悬停展开）；收展状态保存在本机，
  切换会话不变；系统「减少动态效果」开启时不播位移动画。
- 文件查看沿用 S2.6 的右侧 720 pt 全高覆盖抽屉，文件树与内容同屏；打开或
  关闭后三栏与阅读位置不变。其他 Web 抽屉也按对应桌面页面呈现，只有 iPhone
  把抽屉入口改为推入新页面。
- 设置按 S3 左导航与内容区：Appearance（CUSTOM 自定义皮肤）、Servers、
  Templates（S3.3 画布与检查区）、Providers、Storage、Statistics、Extensions、
  About。Web 的 Debug 只用于切换 Web 静态目录，原生客户端没有对应资源，
  不进入。内置外观八套：terminal、phantom、paper、ember、orchid、glacier、
  dusk、slate（首次 terminal，颜色变量见 `designs/web/design-tokens.md`）；
  自定义皮肤走 podium 的 custom-skins 接口，所选皮肤只保存在本机。外观作用
  于整个 iPad 界面：三栏、终端面板、文件抽屉与 Settings 的底色和顶栏用皮肤
  色绘制，并按皮肤底色亮度强制配套的浅色 / 深色方案，系统控件的颜色随之
  适配（Paper 浅色，其余深色）。
- 窄窗口三栏放不下时改用 iPhone 的页面导航，切换时把当前会话交给 iPhone
  结构（不再退回会话首页），窄窗口里的会话选择（列表行点击与新建会话都
  计入）也同步回三栏；文件抽屉按会话各留各的打开目标（换会话不会把上一
  个会话的文件带到新会话上），终端面板与执行台的实时状态由页面容器持有，
  窗口来回切换不丢失；消息阅读位置按会话记录，锚点是视口顶部最近的
  内容行（轮次头 / 消息 / 工具行 / 人工请求 / 结果行），行标识按 api.md §5
  的消息身份带上 job_id（同一 message_id 可被同轮不同 job 复用），流式
  输出行与它完成后的消息行共用同一个行标识，阅读中消息生成完毕后锚点
  仍然有效；时间线重建后的首次布局即回到原阅读行——长轮次的中段位置
  也按行保真，不依赖内容变化事件；切换服务器时无论当前是哪种页面结构，
  都清掉上一服务器的会话选择与抽屉目标；窗口恢复后回到最后所在的会话
  和详情；不压缩消息列文字。
- 不实现 Visual 执行视图（S2.11 不进入原生客户端）。

键盘快捷键不进入本期范围，本期不做快捷键相关的验收项。

## 消息数据流与输入区

进入消息页：先订阅当前会话并等待 `sub_ack`，再拉 turn、messages、jobs、
queue 与终态 snapshot；订阅期间到达的帧先暂存，历史完成后按 `event_id`、
消息 `id`、turn / job id 合并，只呈现一份。运行中事件按 `seq` 递增处理，工具
调用每次更新替换同一条记录；断线重连先重新订阅，再用 `after_seq` 补读缺口。
用户向上翻阅时新消息不打断阅读位置，显示「新消息」入口。网络错误不清空已
显示消息与未发草稿。

输入区状态与提交规则（两端一致，页面容器各自实现）：

| 当前状态 | 可见操作 | 提交与草稿规则 |
| --- | --- | --- |
| 空闲、无文本且无附件 | SEND 禁用 | 不发请求 |
| 空闲、有文本或已上传的附件 | SEND | 点击一次后锁定该次请求；成功才清理，失败保留完整草稿和附件 |
| turn 运行中、无待发内容 | STOP | 取消当前 turn；等待结果，重复点击无效 |
| turn 运行中、有待发内容 | QUEUE + 独立 STOP | QUEUE 得到 `queue_id` 后清理本次内容；STOP 只取消当前 turn |
| 人工文本步骤等待中 | SUBMIT + INTERRUPT | 普通草稿冻结并隐藏附件；应答写入 `{text}`，成功后恢复原草稿 |
| 枚举或 agent 问题等待中 | 人工请求入口 | iPhone 推入原生应答页；`request_id` 不一致时不当作待处理 |

附件从系统 Files、Photos 或粘贴板选择，经 `POST /api/uploads` 上传，发送时
引用返回的 `uri` 与 `name` 组装 `resource_link`；上传或发送失败均保留未发
内容。选择器顺序 TEMPLATE、PROVIDER、AGENT、THOUGHT、MODEL；选中模板后
其余四个选择器仍显示但置灰禁用，已选值留在草稿、不随本次请求发送，并出现
AUTO CHOOSE 开关。`/` 技能候选只在单一任务模式、光标位于分词
开头时出现。

## 本机字段（不写入 podium）

会话、任务、消息、模板与已打开会话清单保存在 podium；客户端只保存以下连接
资料、凭证、草稿和界面选择。无需新数据库表或新服务端 API。

| 字段 | 类型及规则 | 存放 |
| --- | --- | --- |
| `id` | 客户端生成 UUID；一个连接一值 | 本机应用数据 |
| `name` | 非空显示名；未填时取地址主机名 | 本机应用数据 |
| `baseURL` | 规范化 `http` / `https` 基址，无尾 `/`；不含账号、路径、查询和片段 | 本机应用数据 |
| `authKind` | 枚举 `none`、`token`、`basic` | 本机应用数据 |
| `username` | Basic 时必填；其他类型不保存 | 本机应用数据 |
| `credential` | Token 或 Basic 密码；以 `id` 为索引，删除 / 改认证方式时删除旧值 | iOS 钥匙串，`AfterFirstUnlockThisDeviceOnly` |
| `createdAt` | UTC ISO 8601 时间，创建时写入 | 本机应用数据 |
| `activeServerID` | 可空 UUID，必须指向现存连接 | 本机应用数据 |
| `appearanceChoice[serverID]` | iPad 外观枚举（八套 + `custom`），首次 `terminal` | 本机应用数据 |
| `selectedSkinID[serverID]` | iPad 自定义皮肤 id，可空；被服务器删除时置空并改回 `terminal` | 本机应用数据 |
| `leftBarCollapsed` / `rightBarCollapsed` | iPad 左右栏各自的收展布尔值，切换会话保持 | 本机应用数据 |
| `draft[serverID, sessionID]` | 文本、已选模板 / 模型与未发送附件本地引用；新会话用固定 `new` 键；发送成功后清除 | 本机应用数据 |

## 接口对应

全部使用 podium 现有接口；`podium/docs/api.md` 是字段与错误码的唯一权威，
本客户端不新增请求、数据库字段或服务端接口。认证：`none` 无头；`token` 为
`Authorization: Bearer <token>`；`basic` 为
`Authorization: Basic base64(UTF-8(username:password))`。REST 与 WebSocket
用同一认证头，WS 不使用 `?token=`（原生 `URLSessionWebSocketTask` 经带请求头
的 `URLRequest` 建连）。

| 功能 | 端点（详见 api.md 对应章节） |
| --- | --- |
| 首次探测 | `GET /api/health`（§3）、`GET /api/opened-sessions`（§4.6） |
| 列表与登记 | `GET /api/sessions`（§4.3）、`POST /api/opened-sessions`、`DELETE /api/opened-sessions/{sid}`（§4.6） |
| 新建和继续 | `GET /api/last-selected`（§4.7）、`POST /api/sessions`（§4.1）、`POST /api/sessions/{sid}/turns`（§4.2） |
| 时间线 | `WS /ws/client`（§7）、`.../messages`、`.../turns`、`.../jobs`、`.../snapshot`、`.../events?after_seq=` |
| 人工请求和任务 | `POST .../turns/{tid}/human-input`、`POST .../turns/{tid}/cancel`（§4.2d–h、§5）、`GET .../queue`、`POST .../queue/{queue_id}/run`、`DELETE .../queue/{queue_id}`（§4.2h） |
| 文件和附件 | 会话级 `.../fs`、`.../fs/content`、`.../fs/raw`、`.../fs/download`（§13）；工作目录外 `GET /api/fs/*?workdir=&path=`（§13.6）；历史图片附件 `GET /api/sessions/{sid}/attachments/{name}`（§15.1）；上传 `POST /api/uploads`（§15） |
| 设置（仅 iPad） | 模板 §11、provider metadata §6、统计 §14、自定义皮肤 §4.8、Extensions §17–§19、同步 §21 |
| 终端 | `WS /ws/terminal`（§16），仅在用户打开终端时连接 |

## 手动走查步骤

单元测试之外，按下面的顺序人工走查（模拟器覆盖大部分条目，真机补验项在
末尾）。走查前先准备 podium：`uv run podium serve`（默认监听 127.0.0.1:4099；
带鉴权时按三种认证分别准备实例）。界面文字以应用实际显示的英文为准。

### 首次连接与连接管理（iPhone 模拟器即可覆盖）

1. 全新启动（删除应用或抹掉模拟器数据）：只显示连接表单，不预填地址，
   不自动创建 LOCAL 服务器。
2. 填名称（可空）、地址（如 `http://127.0.0.1:4099`）、认证方式「无认证」，
   点「Test and Save」：health → opened-sessions → WebSocket 订阅三步逐项
   进行，全部通过后保存并进入会话首页。
3. 换 API Token 与 Basic 各走一遍（每次先删除应用回到首次连接表单，不依赖
   连接管理入口）；三种失败各试一次（Token 填错 → 401
   提示、地址填错 → 连接失败、podium 停掉 → 超时）：失败显示对应原因，
   输入原样保留，不产生半成品连接记录。
4. （本期范围外）连接管理的编辑（空白凭证表示保留原
   凭证）与删除：删除当前唯一连接后回到首次连接表单。
5. （本期范围外）连接管理入口：iPhone 在首页底部服务器区的「Servers」
   按钮；iPad 在左栏服务器标题旁的「Manage servers」按钮与
   Settings > Servers。

### iPhone 会话全流程（iPhone 模拟器）

1. 首页：已打开会话分区与全部会话、顶部全量搜索（服务端 `q`）、下拉刷新、
   等待人工 / 运行中 / 失败状态角标、已打开行侧滑「Close」移出。
2. 新建会话（首页右上「New session」）：工作目录服务端补全 sheet、上次
   选择一次性回填（清空后不被再次覆盖）、模板选中后其余四个选择器置灰
   禁用（值保留、不随本次请求发送）并出现 AUTO CHOOSE 开关；首次发送才
   创建会话并自动进入执行台。
3. 执行台：发送一条会流式输出的指令，观察流式输出、子代理分组展开收起、
   STOP 取消；turn 运行中再输入走 QUEUE，队列行可立即执行 / 编辑回填 /
   撤销；上翻阅读时新消息不打断位置，出现「新消息」入口。
4. 人工请求：触发 human 步骤（枚举、自由文本、多问题多选各一次），待处理
   请求横幅在输入区上方，点开系统 sheet 应答；提交中按钮锁定，`request_id`
   不一致的旧请求不当成待处理。
5. 文件：执行台右上角文件夹按钮进 FILES 汇总页；从工具行文件目标片、
   消息里的 markdown 文件链接、用户消息附件片或 FILES 行推入内容页；
   SOURCE / DIFF / PREVIEW 按文件类型出现（markdown 默认 PREVIEW，DIFF
   仅编辑类工具行且带统一 diff 时出现）；「浏览文件」进文件树，选中文件
   回到内容页替换所选文件，浏览不能越过浏览根。含空格与中文文件名各试
   一个；工作目录外路径以所在目录为浏览根打开。
6. 图片与下载：历史图片附件走原始字节端点显示，双指缩放、单指平移、
   双击在适配与放大间切换，加载失败保留重试；下载显示进度、可取消，
   完成后调系统分享，分享结束临时文件清理。
7. 终端：右上角终端按钮进全屏终端（显示服务器名与 PTY 进程号），执行
   一两条命令；离开页面连接即关闭，服务端结束该 shell；重进须重新打开。
8. 输入法组合期间不误发：拼音组合中的文字不触发发送或技能选择。

### iPad 三栏与设置（iPad Pro 13-inch (M5) 模拟器）

1. 三栏布局：顶栏（logo + 当前服务器 + 终端开关 + 外观菜单 + 设置）、
   左栏 264 pt（收起 52 pt）、中央列最大 800 pt、右栏 TURN/FILES 296 pt
   （收起 48 pt）；左右栏各自点击收展，180 ms 动画，收展状态切换会话
   不变；系统「减少动态效果」开启时无位移动画；中央列宽度始终按两栏
   展开计算，收起某栏只增加空白、阅读位置不动。
2. 窄窗口：分屏拖窄后自动切 iPhone 页面导航并带走当前会话；窄窗口里的
   会话选择同步回三栏；窗口拉宽后回到原会话与详情，阅读位置按行保真；
   切换服务器时清掉上一服务器的会话选择与抽屉目标。
3. 文件抽屉：右栏 FILES 行打开 720 pt 全高覆盖抽屉（文件树与内容同屏、
   背景遮罩），打开 / 关闭不改变三栏与阅读位置；文件抽屉按会话各留各的
   打开目标。终端为底部 280 pt 页级面板。
4. 设置（顶栏齿轮进入全屏覆盖层，左导航 224 pt）：Appearance 切八套内置
   外观（terminal、phantom、paper、ember、orchid、glacier、dusk、slate）
   与自定义皮肤增改删——另开一个 Web 客户端改皮肤，iPad 端按
   `custom_skins_changed` 通知重拉，删除所选皮肤后回退 terminal；Servers、
   Templates（编辑器校验 / 保存失败时输入原样保留，画布坐标原样带回）、
   Providers（后台重采刷新）、Storage（本机清理，不动服务器数据）、
   Statistics（7/30 天窗口）、Extensions（同步 / AGENTS.md / MCP /
   Skills）、About；Web 的 Debug 不出现。外观作用于整个 iPad 界面
   （Paper 浅色，其余深色）。

### 草稿与断线恢复（两端通用）

1. 输入文本与附件后切换会话再切回，草稿与选择器保留；应用进后台再回
   前台，草稿保留；只有明确发送才发请求。
2. 停掉 podium：已显示消息与草稿不清空；重启 podium 后自动重连，先重新
   订阅再按 `after_seq` 补读，不重复展示、不重复提交。
3. 附件上传中取消其中一项，其余附件与文本保留；上传失败可重试且不重复
   插入附件。

### 真机补验清单（安装条件已具备，尚未执行）

- 三种认证（无认证 / API Token / Basic）的 REST 与 WebSocket 都经真机
  验证，尤其 Basic 认证的 WebSocket 订阅（模拟器已覆盖逻辑路径）。
- 局域网地址（`http://<局域网 IP>:端口`）经 Info.plist 的
  `NSAllowsLocalNetworking` 直连；HTTPS 证书错误按提示处理，不绕过。
- 动态字体放大、VoiceOver 读出状态与按钮含义、横竖屏旋转与 iPad 分屏
  在真机 / 真机尺寸下再过一遍。

## 验证

- 单元测试在 `Tests/`（279 项，iPhone 17 Pro 与 iPad Pro 13-inch (M5)
  模拟器均全部通过），覆盖连接与认证、消息合并与去重、草稿与输入状态、
  文件与下载路径处理、三栏布局与外观、设置端点请求形态与模板编辑模型。
- 手动验收按上一节「手动走查步骤」执行，对照设计文档 §3.6：常用路径不
  超过两次导航；主要触控目标至少 44×44 pt；适配动态字体、VoiceOver、
  横竖屏与 iPad 分屏；三种认证的 REST 与 WebSocket（含 Basic 的 WS）须在
  真机验证，这一步尚未执行。
- 本客户端是原生工程，不做 Web 的像素对比；视觉基线是画板对应关系与
  `designs/web/design-tokens.md` 的颜色变量，不是像素阈值。
