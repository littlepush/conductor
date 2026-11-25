# Conductor 原生 iPhone / iPad 客户端（c_major_ios）

Conductor 的原生 iOS 客户端：连 podium 的 REST 与 WebSocket，在 iPhone 和 iPad
上提供会话、实时消息、输入、人工请求、队列、文件、附件、图片、应用内网页与
终端的日常操作。一个 Universal Xcode 工程（单应用 target，同时支持 iPhone
与 iPad），iPhone 逐页导航，iPad 三栏布局加完整设置。

客户端的功能实现来自 GitLab work item #290 和 #288；按最新 Campus 定稿进行的
界面与交互重做属于 work item #296，568 项视觉验收仍在进行。唯一设计文档是
`$HOME/.agents/plans/conductor-native-ios-design.md`，设计调整只改该文件与
对应 GitLab 任务；唯一视觉依据是当前分支登记的 Campus 定稿，见下文
「页面对应关系」。提交 `38a6ed84` 只用于确认 Campus PNG 未被替换。

## 实现与验收状态

下列阶段 1–7 记录现有功能的实现历史。2026-11-25 已按 Campus 索引建立 568 项
逐项清单；402 × 874、1194 × 834 与 600 pt 三张首要整页图、7 张 iPad
设置页及 iPhone Open session 均通过。其余 557 项缺少相同状态的产品截图和
比较结果，保持待比较。

- **为什么重写**：旧实现未达定稿标准（操作卡死不可用、界面与定稿错乱），
  且真机整体验收从未执行。本 README 此前声称的阶段进度与 279 项模拟器测试
  数描述的是重写前的代码，不是本次重写的验收结果。
- **已完成：文档来源更新**——Campus 索引登记 568 张 PNG 的路径、尺寸与
  画板 ID；本文件、`designs/mobile/README.md`、`designs/web/README.md` 和
  `designs/mobile/screens/campus/README.md` 统一使用该索引。
- **已完成：阶段 1（连接与共享基础）**——连接记录带 `kind`（第一版只建
  `direct`，预留 `conductor`）；直连三步「测试并保存」覆盖无认证 / API
  Token / Basic；`baseURL` 按 kind 规范化，REST 与 WebSocket 拼接保留中转
  路径前缀（`/p/{service_id}` 形态）；错误按超时、不可达、证书、401 与
  服务端错误解释；测试进行中可取消，离开表单自动取消，取消保留表单且
  不保存任何记录。模拟器测试覆盖以上行为；真机验收仍未执行。
- **已完成：阶段 2（列表、历史和实时消息）**——会话首页订阅服务器范围：
  `sessions_changed` 重读当前搜索下的会话清单，`opened_sessions_changed`
  重读已打开清单，服务器范围的 `session_title` 原地改名（不重拉清单），
  订阅确认（进入与每次重连）后两份清单都重读；进入执行台先订阅、等
  `sub_ack` 后分页读取 turn / 消息 / job（不设固定条数上限，长会话分页
  读完），终态 turn 取 snapshot 对齐，运行中 turn 从 0 回放事件；订阅期间
  的帧暂存，历史完成后按 `event_id`、`seq` 与记录编号合并；断线重连后按
  `after_seq` 游标补读并重建队列；每页到达即合并，长会话渐进显示，不在
  主线程做一次性大全量归并；时间线按 (子代理, job) 分组、底部跟随与
  「新消息」提示、按行记忆阅读位置。模拟器测试覆盖通知触发的清单重取、
  分页读取（超过原 2000 条的消息、多页 turn 与 job）、重复帧合并、断线
  重订阅补读；真机验收仍未执行。
- **已完成：阶段 3（输入和人工请求）**——输入区复用同一套选项组件
  （TEMPLATE 带 None 选项；选定模板锁其余四项、模板模式不发
  provider/model；无模板时后三项依赖 provider），新会话页在五个选择器
  全空时做一次 `GET /api/last-selected` 回填（失效值按当前清单剔除），
  不覆盖用户后续修改；附件走 `POST /api/uploads`，上传中锁发送，可重试
  可取消，`resource_link` 块按上传响应组装；输入框 `/` 技能候选只来自
  provider metadata 中 `ok=true` 条目的 `skills`（选定 provider 只看它的，
  未选取并集），按名称与说明大小写不敏感过滤，选中后把光标所在的
  `/词` 原地替换为 `/技能名 `（带尾随空格），发送与排队都按普通文本
  保存；编辑器基于 UITextView 暴露光标与输入法组合态——拼音组合期间不
  弹候选，草稿随光标位置一起持久化，切会话与重启后恢复。发送 / 排队 /
  停止 / 应答在请求期间锁重复点击；请求超时不算最终失败——先重读
  turn 清单与队列判定是否已被受理（新 turn 或内容匹配的队列项即受理，
  应答超时后等待已清除即受理，停止超时后 turn 已终态即完成），未受理
  则保留草稿并说明结果未知，绝不自动重发（新建会话的超时无法对账，
  同样只提示先查首页清单）。人工应答支持单选、多选与自由文本，
  `multiSelect=true` 问题按协议提交数组形态，多问题按 questions 顺序
  组装 `answers` 数组一次提交，question 类可拒绝（decline），声明类
  verdict 从横幅按钮直接提交、两段式 text 阶段由输入区接管；提交失败
  保留全部已选与已输入内容。模拟器测试覆盖候选插入的 `/技能名 ` 原文
  （含 CJK 与 emoji 的 UTF-16 光标）、模板模式与组合态抑制、重复点击
  锁、超时受理查询（turn / 队列匹配 / 等待清除）、失败保留草稿、草稿
  与光标跨会话跨重启恢复、answers 数组与 choice/text 互斥形态；真机
  验收仍未执行。
- **已完成：阶段 4（队列、文件和终端）**——队列使用堆叠卡片面板，当前 Campus
  页面见下文「Campus 页面与功能入口」。收起态是输入区上方的「Queue · 条数 · 首条
  预览」条，上滑或点按展开为覆盖时间线的滚动卡片列表（展开最高到顶部），
  抓手拖动逐级收起；每张卡显示序号、Next / Waiting 徽标、原文与附件名，
  操作为立即运行、编辑回填（撤销入队并把原文回填输入区，面板条显示
  Editing 徽标，发送成功后清除）与移除（渐隐提示）；运行有明确结果——
  派发中显示 Starting 行、成功显示 Queued instruction started、失败显示
  Could not run qN 并在面板条上提供 Retry 重试同一项；iPad 在当前页展开
  Queued messages。turn 的产物清单页与单个产物预览页显示名字、turn/job
  来源、内容按 markdown 或原文渲染、Update mode / Consume 事实卡，运行中的
  job 显示 Pending，读取 404 显示未写入态；时间线 job 分组内显示
  「名字 v版本」产物芯片；turn 持续运行期间逐步完成的 job 与运行中 job
  的执行记录推进（`execution_revision` 增大，含同名产物再次写入）都会
  触发产物重读（读取键 = turn 状态 + 已结束 job 数 + job 修订号之和，
  并发的重读按代次取代、被取消的旧读取不会阻塞新键）；podium 对部分
  步骤输出先发 job 帧后处理并写入产物，后续处理可能超过任何固定延时，
  读取键也不再变化——活动 turn 在每次读取后保持一条按间隔重读的复查
  链（turn 转为终态即停，终态转换时再执行一次带键读取），漏掉的
  产物及时补上，芯片和入口及时出现，产物只有预览、无下载无分享。文件
  树、文件 /
  附件预览、图片缩放（UIScrollView 双击与捏合）与原始文件系统分享沿用
  阶段 3 已实现的页面并保持行为。终端支持 ANSI 渲染：
  SGR 前景 / 背景 / 粗体 / 斜体 / 下划线 / 反显（含 256 色与 truecolor）
  映射为属性文本，其余转义序列与控制字符剥离，`\r` 重写当前行（进度条
  不再堆积；回车状态跨帧保存，每帧结束即持久化保存并显示——流在 `\r` 后暂停或
  断开时已收文本立即可见，`CRLF` 拆帧到达也只算一次换行），退出码以
  黄色行内 `[process exited with code N]` 呈现并保留全部输出；断线时已显示
  的输出同样保留，失败原因和「Open new terminal」一起叠加在输出区上方，
  重新打开建立全新 PTY。模拟器测试覆盖 ANSI 解析（SGR、扩展
  色制、跨 chunk 状态、转义剥离）、`\r` 重写、退出行内提示、运行 /
  编辑回填 / 移除的状态机、队列标签定位与产物端点解码；真机验收仍未执行。
- **已完成：阶段 5（应用内网页）**——消息里的 `http` / `https` 链接在应用内
  `WKWebView` 打开：网页实例只在内存登记（设计文档第 6.1 节的 `webPages`），
  每页一个复用的视图实例，收起后再点开恢复同一实例的滚动位置与登录状态，
  不重新加载 URL；网站数据用 WebKit 的持久 `WKWebsiteDataStore.default()`，
  podium 凭证不注入网页。多网页有可见的切换 / 关闭列表，新链接只追加页面、
  不悄悄覆盖已有页。收起态是贴边浮动按钮：可在安全区域内拖动、吸附到最近的
  左右边缘，旋转与分屏尺寸变化后重新限制位置；同一窗口层容器同时服务
  iPhone、iPad 与 iPad 窄窗口形态。加载失败、离线与证书错误显示重试与关闭，
  不绕过证书校验。模拟器测试覆盖页面追加 / 恢复 / 关闭、错误重试地址与
  浮动按钮位置约束；真机验收仍未执行。
- **已完成：阶段 6（旧版视觉与 iPad 设置功能）**——两个原有基础外观的
  存储值继续保持兼容，现在的显示名称为 Campus 与 Campus Night；调色板经环境注入
  两端共享视图。iPad 设置功能包括外观卡与自定义
  皮肤编辑（16 个色值）、服务器列表与就地连接表单（三步测试清单、删除
  确认）、服务商表、扩展（同步 / AGENTS.md / MCP / Skills）、Storage（本机
  占用按下文「本机持久化」的数据计算，与服务端统计分开标签）、统计（7 / 30 天
  窗口）、关于（应用版本 + `GET /api/health` 的服务器与 baton 版本）。模板
  编辑器对应 Campus 索引的 `ipad-settings/05-ipad-settings/`：步骤列表、
  模板表单、BASIC / I/O /
  TRANSITION / ADVANCED 页签、行内校验横幅与编辑器内删除确认；保存与删除
  的冲突处理见下文「接口与字段来源」。模拟器测试覆盖外观默认值与调色板
  解析、模板编辑草稿归并与 409 冲突分支、Storage 本机占用与清理；真机
  验收仍未执行。
- **已完成：阶段 7（远程接入，work item 288）**——连接列表新增 Conductor
  分区，当前 Campus 页面见下文「Campus 页面与功能入口」。登录页用邮箱和密码换取账号令牌
  （`POST /api/conductor/app-tokens`），令牌只存设备钥匙串（固定键
  `conductor-account`）；账号记录（邮箱、conductor 地址、令牌到期日）存
  本机 JSON，不含机密；卡底链接打开 conductor 网站注册页。账号页显示
  邮箱、令牌到期日与服务数入口；服务列表按 conductor 返回展示在线状态、
  服务名与最近连接时间，行尾 Add 把服务以 `app_base_url` 存为
  `kind=conductor` 连接记录并选中（Added 不可重复添加），行删除只移除
  本机记录。退出登录先删除本机全部远程服务记录（失败即中止，账号仍在、
  可整体重试），再调 `DELETE /api/conductor/app-tokens/current` 撤销
  令牌；撤销成功（或 conductor 回答 401）后清除本机账号与令牌，conductor
  不可达时报错并保留账号。podium 设备自己的登录态不受 iOS 退出影响。
  远程服务的 REST、WebSocket 与附件上传按 `app_base_url` 前缀拼接路径
  （`/p/{service_id}/api/…`、`/p/{service_id}/ws/…`），认证用账号令牌
  （`Authorization: Bearer`），连接记录本身不复制机密——重新登录换新
  令牌后所有远程记录立即生效；令牌只发给与登录账号同一 conductor 地址
  （origin 一致）的记录。切换账号时先换取新令牌（本机尚无任何写入），
  随后把旧账号的远程记录一次性原子删除（失败即整体中止、旧账号仍在），
  最后才提交新账号；提交失败会把已删记录与原选中服务整体回滚并恢复
  钥匙串旧令牌。401 把账号置为会话过期：服务列表顶部显示过期横幅、行
  内容置灰、底部按钮变为 Sign in again。登录地址必须 HTTPS（含回环，
  登录会发送账号密码）；手工表单仍只建直连记录，conductor 服务地址只经
  服务列表写入。首屏连接表单新增「Sign in to Conductor」入口。模拟器
  测试覆盖账号存储、地址规则、前缀拼接与登录切换流程；真机验收仍未执行。
- **进行中：Campus 界面与交互验收（work item #296）**——三张首要整页图、
  7 张 iPad 设置页及 iPhone Open session 已通过；Campus 索引当前为 11 项
  通过、557 项待比较、0 项已知未解决应用差异。Storage 的三个 Clear 和
  Back to session 已按 Campus 浅色无描边填充修正，危险操作按钮已改为
  浅红填充；三行中心间距已改为 94 pt，Clear 尺寸已改为 112 × 34 pt，
  并已重新截图比较。
  逐项要求、已修正差异和产品截图路径见设计文档第 5、6 节。

## 页面对应关系

唯一视觉依据是当前分支的 `designs/mobile/screens/campus/README.md` 及其 PNG。
提交 `38a6ed84` 是 PNG 的导入记录，只用于确认文件未被替换。每个验收对象必须
用索引中的分组、PNG 相对路径、尺寸和 Penpot 画板 ID 一起确定；不能再使用
旧 Glass 导出目录。

本轮三种窗口尺寸对应以下 Campus 定稿：

| 窗口 | Campus 定稿 |
| --- | --- |
| iPhone 402 × 874 | `iphone/03-iphone/connection-test-passed.png` |
| iPad 1194 × 834 | `ipad-workspace/04-ipad/first-connection.png` |
| iPad 600 × 834 | `ipad-workspace/04-ipad/split-view-compact-ipad.png` |

其余页面、过程状态和组件示例都按同一索引选择对应 PNG 与画板 ID。
索引将 568 张图分为 102 张组件示例、47 张过程帧和 419 张可独立导航的
页面。组件示例应在实际页面中验收；过程帧按各自操作分支验收；可独立导航
的页面必须从应用正常入口进入并返回。

### Campus 页面与功能入口

下表用 Campus 分组、PNG 路径、逻辑尺寸和画板 ID 记录现有功能的主要入口。
同一功能的其他状态继续按 Campus 索引中的相同目录查找。

| 功能 | Campus 分组与 PNG | 逻辑尺寸 | 画板 ID |
| --- | --- | ---: | --- |
| Conductor 登录 | `iphone/03-iphone/conductor-sign-in-campus.png` | 402 × 874 | `370e516b-7936-80c2-8008-fc7ac21537d4` |
| Conductor 账号 | `iphone/03-iphone/conductor-account-campus-night.png` | 402 × 874 | `370e516b-7936-80c2-8008-fc7ad0ac55c5` |
| Conductor 服务列表 | `iphone/03-iphone/conductor-services-campus-night.png` | 402 × 874 | `370e516b-7936-80c2-8008-fc7adfbbd337` |
| Conductor 服务空列表 | `iphone/03-iphone/conductor-services-empty-campus-night.png` | 402 × 874 | `370e516b-7936-80c2-8008-fc7aea195c2e` |
| Conductor 令牌过期 | `iphone/03-iphone/conductor-services-token-expired-campus-night.png` | 402 × 874 | `370e516b-7936-80c2-8008-fc7af455e008` |
| iPhone 单题应答 | `iphone/03-iphone/human-request-answer.png` | 402 × 874 | `397c5dbe-26a8-4a0f-a977-b53c70cebad2` |
| iPhone 多题应答 | `iphone/03-iphone/iphone-batch-request-2-of-3-two-checks-selected.png` | 402 × 874 | `161de6fd-ed24-4024-a8b6-a4f9664b7ad8` |
| iPhone 队列 | `iphone/03-iphone/queue-deck-tall.png` | 402 × 874 | `a808ce03-44eb-80d2-8008-fc75e4645cdc` |
| iPad 队列 | `ipad-input-terminal/04-ipad/queue-expanded.png` | 1194 × 834 | `37defdc6-a0ac-4783-acce-ab8bc9e33f91` |
| iPhone 会话文件 | `iphone/03-iphone/file-viewer-session-files.png` | 402 × 874 | `f45e81cc-1024-472f-af5d-ef4f4a8f3fc4` |
| iPhone 产物 | `iphone/03-iphone/turn-artifacts.png` | 402 × 874 | `8afcaedd-8aeb-408b-a461-da4fbecfaae7` |
| iPad 产物 | `ipad-workspace/04-ipad/turn-artifacts.png` | 1194 × 834 | `8c096ebb-7385-4701-abb1-ab102379f031` |
| iPhone 终端 | `iphone/03-iphone/server-terminal-ansi-output.png` | 402 × 874 | `c90788ef-5e36-4da5-a399-d96a3f657529` |
| iPad 终端 | `ipad-input-terminal/04-ipad/server-terminal-ansi-output.png` | 1194 × 834 | `df543dc3-a678-42b6-a2be-e9c79e68631e` |
| iPad 模板列表 | `ipad-settings/05-ipad-settings/templates.png` | 1194 × 834 | `e536b6d6-d094-4a2c-aef1-c6cd420df74a` |
| iPad 模板编辑 | `ipad-settings/05-ipad-settings/dev-pipeline.png` | 1194 × 834 | `a4e05326-ec60-4478-aec6-20180c66613b` |

硬性口径（与设计文档第 4 节一致）：

- Campus、Campus Night 两套基础外观；实现中原有 `silver`、`graphite`
  存储值只作为兼容标识。按钮、Logo、图标和状态色按对应 Campus 画板实现。
- iPhone 无系统设置页，直连信息编辑从首页进入（认证失效后可就地恢复）；
  从文件树打开普通代码时显示源码和行号，从工具记录打开带 diff 的修改时
  显示真实 unified diff 并允许切换 source；产物只预览、不画下载；人工请求支持
  单选、多选或文字输入，多个问题按顺序展示并在最后一题一次提交。
- iPad 设置使用独立分类栏与正文；键盘出现时只缩小中央消息区；左右栏独立
  收起与展开；终端是全局入口，放左下角；小于 740 pt 或水平尺寸类别为
  compact 时切换为单栏。
- iPhone 队列展开形态以
  `iphone/03-iphone/queue-deck-open.png`、
  `iphone/03-iphone/queue-deck-collapsing.png` 和
  `iphone/03-iphone/queue-deck-tall.png` 为准；iPad 队列按 `ipad-input-terminal`
  分组中的画板在当前页展开。
- 消息里的 `http` / `https` 链接在应用内 `WKWebView` 打开，收起后是可拖动
  的贴边浮动按钮；恢复时回到同一网页实例、滚动位置与登录状态。
- 主要触控区域至少 44×44 pt；按安全区域布局，支持动态字体、横竖屏、
  iPad 分屏与 VoiceOver；滚动容器不出现原生滚动条。

## 连接入口与直连流程

当前首次连接页同时提供两个入口：手动添加 podium 直连，或者使用
**Sign in to Conductor** 登录账号并从服务列表添加远程服务。账号、服务列表、
空列表和令牌过期页的 Campus 路径与画板 ID 见上文「Campus 页面与功能入口」。

手动直连需填写服务器地址与认证方式（无认证 / API Token / Basic，按方式
出现 Token 或用户名和密码）。「测试并保存」按顺序三步，全部成功才保存连接
并进入会话首页：

1. `GET /api/health` 确认可达并核对响应中的 `protocol` 字段；
2. 用选定凭证请求 `GET /api/opened-sessions`，401 明确提示凭证错误；
3. 用相同认证头建立 `WS /ws/client` 并订阅服务器范围，收到 `sub_ack` 后
   关闭测试连接。

测试进行中可以取消，离开表单也会自动取消在途请求；取消不算失败，
表单保持原样且不保存任何记录。每一步有 5 秒时间上限。

连接记录支持增、改、删与选择当前连接；凭证只写 iOS 钥匙串，不进普通文件、
日志与导出。连接超时、401、403、404、503、证书错误与断网分别显示原因和
对应动作（重试、编辑连接、返回）；失败保留表单与原连接，不保存半成品。
直连地址只接受 `http(s)://host[:port]`，不带路径。

**#288 远程接入（work item 288 已接入）**：连接记录的 `kind` 支持
`conductor`；远程 API/WS 统一使用账号 Bearer 令牌与 conductor 服务列表
返回的 `app_base_url`，URL 拼接保留 `/p/{service_id}` 前缀。入口位于连接列表的
Conductor 分区与首屏表单的 **Sign in to Conductor**；手工连接表单仍只创建直连记录，
conductor 服务记录只经服务列表写入。

## 模块划分

共用业务代码在 `Sources/Shared/`，两端页面容器分别在 `Sources/Phone/` 与
`Sources/Pad/`（同一应用 target 内，无独立库）：

| 模块 | 职责 |
| --- | --- |
| `ConnectionManager` | 连接记录与凭证的写入顺序编排；凭证只进钥匙串，不留半成品连接 |
| `ConductorAccountStore` | conductor 账号登录、账号记录持久化（令牌在钥匙串）、服务列表拉取、退出登录与换账号的记录清理（`Sources/Shared/Conductor/`） |
| `PodiumClient` | 统一 HTTP 客户端：地址前缀、认证、超时与错误解释 |
| `SessionRepository` | podium 各端点的分页读取与请求 / 响应字段组装 |
| `SessionChannel` | WebSocket 通道：连接、订阅确认、帧派发与断线补读 |
| `WebPageStore` / `WebOverlayView` | 应用内网页容器：页面登记与实例复用、多页切换 / 关闭、收起浮动按钮的位置约束 |
| `SettingsRepository` / `TemplateEditorModel` | iPad 设置数据读取与模板编辑草稿；保存 / 删除的 `request_id` 重试与 409 冲突分支 |
| `SkinPalette` / `AppearanceModel` | Campus / Campus Night 调色板解析与两端外观注入（文件在 `Sources/Pad/`，两端共用） |
| `LocalStorageMeter` | 本机草稿、附件与连接数据的占用统计（iPad Storage 页） |
| 页面模型与视图 | 页面只持有操作与展示状态；每个可发请求的动作显示进行中 / 成功 / 失败 / 取消，失败保留已显示内容与草稿 |

消息数据流规则：会话首页订阅服务器范围，收到 `sessions_changed`、
`opened_sessions_changed` 与 `session_title` 后重新读取对应清单；进入执行台
先订阅当前会话并等待 `sub_ack`，再分页读取 turn、消息、job、队列与终态
snapshot（不设固定条数上限）；订阅期间的帧暂存，历史完成后按 `event_id`、
`seq` 与记录编号合并；断线后重新订阅并按 `after_seq` 补读。

## 本机持久化

不建客户端数据库。三个 JSON 文件与附件目录都在应用私有
`Application Support/CMajor/` 下，各自只有一个写入口，原子写入；写入失败时
保持原内存状态并显示错误：

| 文件 / 位置 | 内容 |
| --- | --- |
| `connections.json` | 连接记录：`id`（UUID）、`kind`（`direct`；`conductor` 记录由服务列表写入）、`name`、`baseURL`（conductor 记录带 `/p/{service_id}` 前缀）、`authKind`、`username`、`remoteServiceID`（conductor 服务编号）、`activeConnectionID` |
| iOS 钥匙串 | Token、Basic 密码（按连接编号索引）；conductor 账号令牌（固定键 `conductor-account`） |
| `conductor-account.json` | conductor 账号记录：邮箱、conductor 地址、令牌到期日；不含机密 |
| `drafts.json` + `attachments/` | 每会话草稿：文本、选项、附件引用、光标；新会话用固定 `new` 键；发送成功只清除已发内容，保留发送期间新输入的内容 |
| `pad-preferences.json` | Campus / Campus Night 外观（按连接编号保存，兼容原有存储值）与 iPad 左右栏收展状态（本机设置） |
| 内存（`webPages`） | 应用内网页实例、收起状态与浮动按钮位置；Cookie 由 WebKit 持久保存，重启后不承诺恢复网页实例 |

## 接口与字段来源

`podium/docs/api.md` 是 podium 字段与错误码的唯一权威，conductor 侧接口
以 [`conductor/docs/api.md`](../../conductor/docs/api.md) 为权威；本客户端
不新增请求、数据库字段或服务端接口。REST 与 WebSocket 用同一认证头
（`none` 无头；`token` 为 `Authorization: Bearer <token>`；`basic` 为
`Authorization: Basic base64(UTF-8(username:password))`），WS 不使用
`?token=`；conductor 远程服务记录用账号令牌 Bearer。

| 功能 | 端点（详见 api.md 对应章节） |
| --- | --- |
| 连接测试 | `GET /api/health`（§3）、`GET /api/opened-sessions`（§4.6）、`WS /ws/client`（§7） |
| 会话与列表 | `GET /api/sessions`、`POST /api/sessions`、opened-sessions 增删查（§4）、`GET /api/last-selected`（§4.7） |
| conductor 账号与服务 | `POST /api/conductor/app-tokens`、`DELETE /api/conductor/app-tokens/current`、`GET /api/conductor/services`、`GET /api/conductor/me`（[conductor/docs/api.md](../../conductor/docs/api.md) §3） |
| 发布 | `POST /api/sessions/{sid}/turns`（§4.2） |
| 时间线 | `.../turns`、`.../messages`、`.../turns/{tid}/jobs`、`.../turns/{tid}/events?after_seq`、`.../turns/{tid}/snapshot`（§4–§7） |
| 人工与队列 | `POST .../human-input`、`POST .../cancel`、`GET .../queue`、`POST .../queue/{qid}/run`、`DELETE .../queue/{qid}`（§4.2、§5） |
| 产物（只预览） | `GET /api/sessions/{sid}/turns/{tid}/artifacts`、`GET .../artifacts/{name}`（§4.2c） |
| 文件与附件 | 会话级与服务器级 `fs` 端点（§13）、`POST /api/uploads`（§15）、`GET /api/sessions/{sid}/attachments/{name}`（§15.1） |
| 终端 | `WS /ws/terminal`（§16），仅在用户打开终端时连接 |
| 输入框候选 | `GET /api/providers/metadata`（§6） |
| 设置（仅 iPad） | 模板 §11、自定义皮肤 §4.8、统计 §14、MCP / AGENTS.md / Skills §17–§19、同步 §21 |

**模板**：字段与静态规则直接采用
[`podium/docs/templates.md`](../../podium/docs/templates.md)，本客户端不复制
一份模板 DSL；保存与删除的接口与冲突语义以 api.md §11 为准。客户端行为：

- 打开模板时保存同一次读取返回的 `body` 与 `canvas` 作为原始内容；保存请求
  用 `request_id`、`original_name`、`original` 快照与新的 `body`、`canvas`；
  删除请求用 `name`、`request_id` 与 `original` 快照。
- 同一请求超时后只用相同 `request_id` 与相同请求体重试；用户修改编辑内容后
  生成新的请求编号。
- 保存或删除遇到 409 `template_changed`：保留全部本地编辑，说明远端已变化，
  提供重新读取动作；重新读取前不覆盖用户输入，也不自动重试写入。
- 删除遇到 409 `template_in_use`：显示 `details.references` 中的引用位置并
  保留模板；新建或改名遇到 409 `template_exists`：保留表单供改名；
  `request_id_conflict`：显示失败并等待用户重新发起操作。
- 保存或删除成功后，以服务端返回内容更新页面。

**输入框 `/` 技能候选**：候选只来自 `GET /api/providers/metadata` 中
`ok=true` 的 provider 的 `skills`；已选 provider 时只显示其技能，未选时显示
全部可用 provider 的技能；按名称与说明筛选，选中后把光标所在的 `/过滤词`
替换为草稿原文 `/技能名 `，发送和排队都按普通文本保存；模板模式不弹候选。
`GET /api/skills` 是设置页管理的已登记技能来源，不作为输入框候选。

## 构建与验证

```bash
open c_major/c_major_ios/c_major_ios.xcodeproj

# 命令行测试（本机有多个模拟器 runtime 时 destination 必须带 OS 版本）
cd c_major/c_major_ios
xcodebuild -project c_major_ios.xcodeproj -scheme c_major_ios \
  -destination 'platform=iOS Simulator,name=iPhone 17 Pro,OS=26.5' test
xcodebuild -project c_major_ios.xcodeproj -scheme c_major_ios \
  -destination 'platform=iOS Simulator,name=iPad Pro 13-inch (M5),OS=26.5' test
```

- `DEVELOPMENT_TEAM` 留空；真机安装时在 Xcode 里选择自己的开发团队签名后
  Run。应用 target 为 `c_major_ios`，测试 target 托管在应用进程内运行
  （钥匙串测试依赖宿主应用）。
- 后端联调用本仓库的 podium：`uv run podium serve`。
- 本次 Campus 重做的范围与验收顺序按设计文档第 5 节执行；第 6 节记录
  视觉来源、验收分类、已比较项目和差异。测试通过不能代替整页视觉比较。
- 视觉验收：唯一依据为当前分支
  `designs/mobile/screens/campus/README.md` 记录的 Campus PNG、分组路径和
  Penpot 画板 ID。提交 `38a6ed84` 只用于确认 PNG 未被替换。实际从应用入口
  打开页面，逐页确认显示与交互；原生工程不做 Web 的像素阈值对比。
- 2026-11-25 模拟器复查：iPhone 17 Pro（402 × 874 pt）与 iPad Pro 11-inch
  4th generation（1194 × 834 pt）各运行 603 项测试，均无失败。截图按相同
  页面状态比较：402 pt 使用 Connection / Test passed，1194 pt 使用 First
  connection 的三项测试通过状态，600 pt 使用 Split View / compact iPad
  的待回答请求状态。402 pt 包含三项测试结果和底部按钮；1194 pt 保留品牌栏、
  表单卡、三项测试结果和底部按钮；600 pt 显示单栏会话、待回答请求、输入区与
  Terminal 入口。另用 600 pt 首次连接页确认 iPadOS 27 窗口按钮不遮挡
  连接页标题。402 pt 与 1194 pt 的结构和控件状态通过再次检查；600 pt 的主题
  已修正；双层页头、等待摘要、正文分组和窗口安全区域通过最终检查。原尺寸
  截图与测试日志保存在 `$HOME/.agents/tmp/native-ios-step11.cOP7zf/` 与
  `$HOME/.agents/tmp/native-ios-step12-visual.51iSYo/`；本轮相关 21 项测试通过。
- 2026-11-25 真机输入复查：在 iPad Pro 11-inch 4th generation（iPadOS
  27.2.1）打开设置验证触摸，拖动会话列表确认滚动，并启用键盘捕获后在会话
  搜索框输入筛选文字。测试文字已清除，键盘捕获已关闭。此项只覆盖触摸、拖动
  与键盘输入，不代表下列网络、辅助功能及设备形态已完成验收。
- 真机验收（整体验收必做，当前未执行，完成后在本节登记结果）：三种认证的
  REST 与 WebSocket（含 Basic 的 WS）、局域网 `http://` 直连与 HTTPS 证书
  错误处理、动态字体放大、VoiceOver、横竖屏与 iPad 分屏。
