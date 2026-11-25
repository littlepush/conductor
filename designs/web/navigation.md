# 页面导航地图

这个文件整理设计稿 S0（导航地图与控件清单）的内容：产品有哪些页面，每个页面上的控件点了去哪、触发什么动作。核心要求是：任何可点元素都有明确去向，没有悬空的交互。

## 页面清单

| 页面 | 说明 |
| --- | --- |
| S1 打开会话弹窗 | 新建空白 / 打开历史 双页签 |
| S2 任务执行台 | 主界面（S2.1 / S2.2 / S2.3 / S2.4 是 running / completed / failed / 空白 draft 四个状态变体，S2.5 – S2.8 是折叠、文件查看、终端面板状态） |
| S2.11 Visual 执行视图 | 会话头的 MESSAGE / VISUAL 切换进入；普通状态共用输入区，人工等待时 OPEN MESSAGE 返回 Message 处理；当前版本只实现桌面布局 |
| S3 设置中心 | 外观（= Appearance） |
| S3.1 服务器管理 | |
| S3.2 模板列表 | |
| S3.3 编排画布 | 模板编辑器 |
| S3.4 Providers | 模型服务商 |
| S3.5 Storage | 存储 |
| S3.6 About | 关于 |
| S3.8 Extensions | 扩展配置：MCP / AGENTS.md / skills 统一管理 + 同步（S3.8.1 是抽屉态） |
| S3.9 Debug | 调试：Web 界面静态目录临时切换（work item #271；仅桌面 Settings，移动端无入口） |
| S4 conductor 网站首页 | conductor 服务的介绍页：登录 / 注册入口（work item 288；conductor 服务端提供，不走 podium） |
| S4.1 登录 | conductor 账号登录 |
| S4.2 注册 | conductor 账号注册 |
| S4.3 服务列表 | 登录后的个人服务列表（在线状态、打开 Web、删除服务） |
| S4.4 设备授权确认 | stand / podium CLI 发起登录时的 `/activate?code=...` 确认页 |

S2 消息区由这些组件拼装：Msg User、Thinking Row、ToolCall Row、Artifact Row、Queue Row、Human Banner。

## S2 顶栏

S2 与 S3 顶栏同一规格（高 50、bg-panel + 下边线）：Logo 组（`C / Logo Mark 17` + CONDUCTOR 14/700/字距 2.5 + `/ podium` 版本号 mono 10）垂直居中，右侧徽章与图标按钮同一垂直居中线。S2 右侧动作见下表，S3 系列顶栏只保留 Logo + 面包屑 + × 关闭（回 S2），不重复在线状态、皮肤。

| 控件 | 去向 · 结果 |
| --- | --- |
| CONDUCTOR logo | Logo 三件套：`C / Logo Conductor`（400 主稿，展示用）、`C / Logo Mark 17`（顶栏用）、`C / Logo Mark 40`（空态用）。注意：组件实例不支持缩放渲染，必须按目标尺寸出原生组件；图标颜色取 `accent`，随皮肤变化 |
| 在线徽章（如 1 ONLINE, 1 OFFLINE） | 按状态分组计数（2026-11-07 重设计）：每段「<数量> <STATE>」，固定顺序 ONLINE → RECONNECTING → OFFLINE，零计数不显示，无圆点、无总数分母，各段取状态语义色（ok / warn / err）；offline = 探活失败（唯一的「服务端断线」判定），reconnecting = 探活正常但数据通道断开重连中（探活 15 秒可见时轮询 + WS 连接状态广播）。浮层逐服务器显示状态与延迟，点击进 S3.1；accent-soft 底、圆角 3 |
| 调色板图标 | 动作：皮肤下拉（terminal / phantom / paper），存浏览器本地，只在 S2 顶栏出现 |
| >_ 终端图标 | 状态：开关全局底部终端面板（服务器级，跨会话共享，不随 workdir 变化；已实现——WS /ws/terminal，帧协议见 podium api.md §16）。面板高度可调：顶缘 6px 把手上下拖拽（悬停显示提示色），默认 294（定稿值），松手记忆到浏览器本地存储，收敛范围 [150, 视口高-160]——2026-11-04 用户反馈定稿：默认高度太矮。断连 / 退出后终端区底部出通栏状态条（形态见 components.md「C / Terminal 状态条」）：session ended（中性）/ terminal link lost（err 圆点，联动探活显示 server online / offline）/ connection failed / Basic 型不可用（new session 禁用）；终端不自动重连（重连即新终端，api.md §16.2） |
| ⚙ settings | 页面：S2 进 S3 |

## S2 侧栏

| 控件 | 去向 · 结果 |
| --- | --- |
| search | 状态：过滤会话列表 |
| 服务器分组头 ▾ / ▸ | 状态：展开、收起该服务器的会话；选中会话才切换消息区（没有整页刷新） |
| NEW SESSION | 弹窗：S1 打开会话弹窗（纯浏览器侧） |
| « | 状态：侧栏收起为窄栏；鼠标停在窄栏上 1.5 秒后，完整侧栏以浮层原尺寸滑出（覆盖消息区不挤压布局，移开即收回，浮层内点击后收回——2026-11-04 用户反馈定稿：收起后切会话不必先手动展开；右栏窄轨同款交互） |
| session 条目 | 页面：打开、加载历史会话进 S2（GET …/messages + 订阅）。列表排序 = 按最后输入时间倒排：排序键 = 该会话最新一条 turn 的发布时刻（podium `last_turn_created_at`，最后一次给该会话输入的时间；turn 自己结束不刷新它，所以 turn 结束不改变位置）——只有新输入把会话排到最上；从未输入过的会话按打开时间排在有输入条目之后，新打开的会话（打开时间最新）插入列表顶部；点击切换已打开的会话不改变顺序（2026-11-06 用户反馈定稿：最后输入时间倒排，推翻 2026-11-04「打开时间倒排」的口径；2026-11-03「切换不改变顺序」保留） |
| session 条目 ×（悬浮出现） | 动作：关闭该会话的内容实例（纯浏览器侧，服务端会话保留；删除走 ⋯ 菜单）；关的是当前会话时，切到最近使用的其他打开实例，没有则回空白草稿页 |

## S2 会话头

| 控件 | 去向 · 结果 |
| --- | --- |
| workdir chip | 动作：复制路径（复制成功出全局轻提示，见「其他」表） |
| server tag | 状态：当前会话所属服务器的只读标识（没有切换含义；切换在侧栏分组树或 S3.1） |
| template chip | 页面：S3.3 载入该模板 |
| 右侧状态文 | 状态：session_id 短格式（前缀 + 8 位，如 `cs_01J9X4KM`）+ 在途 turn 实时状态（WAITING HUMAN / RUNNING 走时 / COMPLETED · 耗时 / FAILED）；不展示 turn_id（⋯ 菜单有 Copy session_id，URL hash 也带 session_id） |
| ⋯ | 弹层：Rename / Copy session_id / Export Transcript（纯前端实现：由已加载消息本地生成 markdown，服务端没有这个接口）/ Delete |
| MESSAGE / VISUAL | 状态：切换当前会话的呈现方式；保持当前 turn、草稿、附件和队列，不重启任务；Visual 内不提供会话切换，需要先返回 Message，再使用左侧栏切换会话，随后手动进入 Visual |

## S2.11 Visual 执行视图

当前版本只实现桌面交互。S2.11.2、S2.11.5、S2.11.6 的窄屏入口与抽屉已登记为后续参考，
不属于本轮实现和验收范围。

| 控件或对象 | 去向 · 结果 |
| --- | --- |
| provider 晶球 | 状态：显示真实 provider 与 job 状态；点击或键盘选择后设为当前对象，不直接打开 Message |
| Message / Reasoning / Tool 晶球 | 状态：选中所属记录；详情动作打开该对象的事件、job、产生者、时间与正文 |
| 稳定输出块 | 弹层：打开该 chunk 的事件与正文详情；关闭后焦点回到原输出块 |
| Focus | 状态：把当前 provider 执行区域放到默认取景，保持左右信息区和底部输入区可见 |
| Overview | 状态：显示当前 turn 的全部执行区域，不改变选择对象 |
| Fit | 状态：按当前可见对象重新取景；不改变 Follow live 设置 |
| Follow live | 状态：开启后跟随当前活动 provider；用户手动移动相机或定位历史对象后关闭 |
| Messages 卡片 | 状态：选中对应记录；`Open` 打开完整正文，`Locate` 才移动相机到对应对象 |
| User input | 弹层：打开当前 turn 已提交的原始输入、非文本块和附件；这是只读历史，不编辑新草稿 |
| New messages | 状态：返回最新记录并恢复自动跟随；后补旧记录不增加未读数 |
| Turn info 执行记录 | 状态：选中对应 provider job，并临时显示被历史规则隐藏的旧对象；详情仍使用现有执行记录入口 |
| Composer SEND | 动作：使用当前会话草稿创建普通 turn；成功后的清理规则与 Message 相同 |
| Composer STOP | 动作：停止当前 turn；只在执行中且普通草稿为空时占用发送按钮位置 |
| Composer QUEUE | 动作：把当前草稿加入现有队列，不向正在运行的 job 追加内容 |
| Open Message | 页面状态：人工等待时切回同一会话的 Message，并把焦点送到现有人工输入控件；Visual 不显示人工应答表单 |

## S2 消息区与右侧面板

| 控件 | 去向 · 结果 |
| --- | --- |
| 回到底部浮动按钮 | 状态：距底部 ≥40px 时浮现于消息视口右下角（32 圆底 `bg-elevated` + `radius-pill` + arrow-down 图标，右 16 / 下 16），回到底部自动隐藏；显隐为 150ms 淡入淡出（同滚动条淡入淡出口径），首次呈现不播淡入；动作：点击平滑滚到底部并恢复贴底跟随（后续新输出继续自动滚动） |
| JOBS 列表条目 | 状态：含流水线进度 STEP n/m、LOOP；点击定位到对应 job 分段头（在该会话自己的消息区里查找并居中滚动，不碰其他已隐藏会话的界面） |
| THINKING ▸ / ▾ | 状态：展开、收起推理块 |
| ToolCall › / ▾ | 状态：展开、收起工具调用详情 |
| artifact 行 ⬇ | 弹层：文件查看右抽屉（GET …/artifacts/{name}，步骤间数据缓存，不是附件），演示见 S2.6 |
| 人工请求横幅（三形态，Issue #204） | agent 提问：选项 / DECLINE / 补充说明 / 自由回答 / 多问题逐问作答，动作 POST …/human-input（{choice, text?} 等，形态见 components.md「C / Human Banner」）；declared · verdict（enum 步骤）：点选选项**即提交** POST …/human-input {verdict}（无文本输入）；declared · input（默认步骤）：横幅只读（标题 + inputs 快照 + 提示行），提交入口在下方主输入区（见「S2 输入区」SUBMIT / INTERRUPT 行） |
| 右侧面板 TURN / FILES 页签 | 状态：切换右侧内容。TURN 页签 = 手风琴 turn 列表（见下两行）；FILES 页签 = **整个会话**的 files 变更汇总（tool_call targets 聚合，不按 turn 归属），演示见 S2.2 |
| 右侧面板 » | 状态：面板收起为 48 宽窄轨，与左栏窄轨对称：顶部居中 « 图标展开，紧跟行头下方两组图标 + 计数（turn 数 / file 数，间距 14），演示见 S2.5。折叠状态全局记忆并持久化（浏览器本地存储，跨会话切换 / 新建会话 / 刷新都保持；只有手动点击收展按钮才改变——2026-11-04 用户反馈定稿：按会话实例记忆时收起会被各种导航情况自动弹回展开，废除）。鼠标停在窄轨上 1.5 秒后完整面板以浮层原尺寸滑出（覆盖消息区不挤压布局，移开即收回；与左栏窄栏同款交互） |
| turn 折叠行 ▸ / ▾（多 turn 时） | 动作：点击 = 选中该 turn（右栏随之切换其详情）+ 折叠/展开；默认选中最新 turn；选中态 accent-soft 底色 + accent 左边线高亮（演示见 S2.5 的 TURN #2）。不随左侧滚动联动——滚不到触发位置的 turn 也能点选查看 |
| 右栏 turn 列表（TURN 页签，手风琴） | 状态：**无计数标题**，列表**最新在上（倒序，#n 最新排第一）**；会话全部 turn 一行一个；收起行：底 `bg-elevated`、圆角 3、序号 `#n` 用 `text-secondary` 加粗、prompt 截断用 `text-primary`、右侧状态符号 + 耗时；动作：点击 turn 行 = 选中该 turn（左侧行头高亮）+ 展开该 turn（**同时只展开一个**，手风琴形态；目标处于折叠态时先自动展开再定位，折叠滚过去只剩一行行头）+ 左侧时间线定位到对应 turn 组**顶部**（与选中高亮配合形成唯一锚点，组顶留 8px 呼吸位）；默认展开最新 turn；展开块 accent-soft 底 + accent 左边线，块内行头 / info / JOBS / ARTIFACTS 同一左缘对齐 |
| TURN 页签展开块 | 展开 turn 的行头之下 = 该 turn 的 info（状态芯片置顶，页签即区块标题，内容区不再重复 TURN 标题；字段 / tokens 用量）→ JOBS · n（**该展开 turn** 的 job 列表，点击定位到时间线对应 job 分段头）→ ARTIFACTS · n（该 turn 的产物行）；全部区块描述展开的这个 turn，不展示全局信息 |
| job / artifact 行 | 弹层：详情预览 |

## S2 输入区

| 控件 | 去向 · 结果 |
| --- | --- |
| TEMPLATE / PROVIDER / AGENT / THOUGHT / MODELS / AUTO CHOOSE | TEMPLATE = none 时显示原有五个选择框；选中模板时只显示 TEMPLATE 和 AUTO CHOOSE。后者默认 OFF，开启仅影响本次 turn。发送成功后重置为 OFF。未配置 default_value 的 human 步骤仅显示提示，不阻止发送。原有选择值保存在草稿中，但编排请求不发送这些值。规则（走查批 G6 定稿）：发送成功后清空文本与附件，原有五个选择框保持选中，AUTO CHOOSE 重置为 OFF；打开已有会话且本地草稿为空时，按最近一条 turn 的参数（provider / agent / thought / template / model）回填。例外（Issue #48）：空白草稿首发成功（会话建立并跳转）时草稿整份清掉（含 WORKDIR），否则侧栏残留 "(blank draft)" 条目。空白草稿页签（无会话）五框全空时，读取服务端上次选择记忆（GET /api/last-selected，api.md §4.7，schema v15），对照当前服务商 / 模板清单校验（失效值按 null 丢弃）后回填（2026-11-07 用户反馈：新建会话后五框被清空，要求服务端记住上次选择）；回填门槛与 G6 同口径（五框全空才回填，不覆盖手选），测试数据注入时不触发；**同一空白草稿挂载期内只自动回填一次**（读后即置位，含全空记忆；用户此后清空 / 改选不被覆盖，Issue #114——否则记忆只剩 template 非空时选 none 会被立刻写回）；会话创建成功跳转后再次进入空白页按最新记忆重新回填 |
| 📎 附件 | 系统：文件选择 + 剪贴板直接粘贴文件（截图后 ⌘V，2026-11-03 用户反馈），进入输入区附件栏 chip，发送为 resource_link（上传走 POST /api/uploads，以返回的 uri 构造 resource_link 块；已实现，见 podium api.md §15）。消息区呈现（2026-11-04 用户反馈定稿：图片附件要能点开预览）：图片附件（扩展名识别）在用户消息行渲染为可点击缩略图（字节走 GET …/attachments/{name}），点击打开文件查看抽屉以图片预览；非图片附件维持 📎 chip 不可点 |
| `/` 技能弹层 | 状态：**光标处于任意分词开头**（文本起点或空白之后）键入 `/` 触发候选弹层（v2 修订：v1 只允许文本开头，2026-11-07 用户定稿放开），弹层绝对定位向上弹出、最多 10 行滚动、不挤压布局，候选来自 /api/providers/metadata 的 `providers[].skills`；PROVIDER 已选按该 provider 的 source 分组，未选列全部 ok provider 并集（组头 `provider · source`，选中即联动设置 PROVIDER）；过滤对象为**光标所在分词**（"/" 之后的字符），按名称 / 描述过滤（ASCII 大小写不敏感），↑↓ 循环移动高亮，Enter / Tab 选中，Esc 放弃并只删当前未确认的 `/分词`（其余文本保留），空格放弃但保留文本（兼容 `/etc/hosts` 这类路径输入），输入法组合期不拦截按键；光标离开分词弹层自动收起；编排模式不触发。分词扫描 / 过滤 / 分组单一来源 `features/console/skillToken.ts` |
| 行内技能节点 | 状态：输入框为 contenteditable 富文本载体（`ComposerInput`），**任意位置**命中的 `/分词` 渲染为行内节点——sparkles 图标 + accent 文字 + pill 底色，`contenteditable=false`（退格整体删除），多个技能分词可共存于一条消息；v1 的「附件行技能 chip」已删除（2026-11-07 用户定稿行内形态）。**draft.text 仍是唯一事实来源**：节点序列化回 `/技能名 ` 原文，发送原文直达 podium（不拼接），队列任务「编辑」原文回填后节点重现；手打完整分词 + 空格亦就地转节点；执行语义在 baton（块内所有命中分词逐个成员校验 + 按 provider 翻译，zcode → `$技能名`），时间线 user_input 显示用户原文 |
| 🎙 语音 | 状态：录音，转写后回填输入框 |
| SEND / QUEUE / STOP / SUBMIT | 动作：空闲发送、进行中排队、STOP 取消当前 turn；SUBMIT = 接管形态的人工应答提交（Issue #204 第五态，见下行） |
| 接管形态（declared · input 等待，Issue #204） | 状态 + 动作：模板默认人工步骤等待期间，主输入区切换为人工步骤应答——五下拉禁用（值保留）、附件行与 📎 / 🎤 隐藏（排队消息草稿冻结，等待结束后原样恢复）、共享输入盒承载应答文本（本地状态，不进草稿）、焦点自动送入；SUBMIT 提交 POST …/human-input {text}（空文本禁用），INTERRUPT 取消整轮（同 STOP 的 cancel 端点）。接管随 job 状态帧出现与撤除；verdict 形态不接管 |
| queued 行 ▶ ✎ ✕ | 动作：立即执行（POST …/queue/{queue_id}/run）/ 编辑 / 取消（DELETE …/queue/{queue_id}）；队列数据来自 GET …/queue，已实现，见 podium api.md §4.2h |

## S1 打开会话弹窗

| 控件 | 去向 · 结果 |
| --- | --- |
| BROWSE | 状态：同一补全浮层的全量列表形态（不做系统目录选择器） |
| SERVER 选择器 | 弹层：workdir 归属的服务器，选项来自浏览器本地服务器清单（S3.1）；最近使用行同时设定 server + workdir |
| workdir 输入 | 状态：边输入边出补全浮层（绝对定位，浮在弹窗内容之上，不挤压布局），来源是**服务器目录候选**（`GET /api/fs` 按输入前缀取父目录列子目录，只列目录）+ 本地最近记录置顶组，见 S1.2；**点选任一候选 = 选中该路径并收起浮层**（收起后不因候选重算复弹，直到输入变化或重新 BROWSE）。仅 NEW BLANK 页签有此输入 |
| CREATE ↵（输入行内按钮） | 动作：进 S2.4 空白草稿（首次发送才 POST /api/sessions）。按钮在 workdir 输入行内右侧——补全浮层在输入下方绝对定位，行内按钮永远盖不住；空白页签不再有底部主操作按钮 |
| 打开历史页的 server chips | 状态：单服务器聚焦过滤（多服务器不平铺展开），offline 不可选，见 S1.1 |
| 历史页搜索框 | 动作：**服务端全局搜索**（`GET /api/sessions?q=`，对全表 title / session_id 子串过滤，ASCII 大小写不敏感；防抖 250ms），不做已列出条目的本地过滤；历史页签**没有 workdir 输入**（打开历史会话用会话自身缺省值） |
| 历史会话行 | 状态：默认列出最近 **5** 条（`?limit=5`，更多旧会话靠搜索触达），脚注注明总数；行尾 **✕ = 服务端物理删除**（`DELETE /api/sessions/{sid}` 级联硬删，podium api.md §4.4；有在途 turn 服务端 409，轻提示报错；删除后侧栏与列表一并刷新） |
| OPEN SELECTED ⏎ | 历史会话进 S2（无显式选择时开列表第一条） |

## S3 设置

| 控件 | 去向 · 结果 |
| --- | --- |
| 左侧导航各项 | 页面：左侧导航常驻 S3 系列全部页面，点击切换右侧内容（active = accent，行为一致无箭头）。APPEARANCE = S3，SERVERS = S3.1，TEMPLATES = S3.2，PROVIDERS = S3.4，STORAGE = S3.5，STATISTICS = S3.7，EXTENSIONS = S3.8，DEBUG = S3.9（ABOUT 之前，terminal 图标），ABOUT = S3.6 |
| 皮肤卡 | 动作：内置皮肤 ×3 + CUSTOM 虚线卡（规划中）；密度 STANDARD / COMPACT 数值就地标注；全部存浏览器本地；构成规范见 S0.4 |

## S3.1 服务器

| 控件 | 去向 · 结果 |
| --- | --- |
| CONNECT | 动作：切换当前服务器 |
| ALL ACTIVE TURNS 行右侧 filter chip | 状态：按服务器过滤在途 turn；收起 = chip 按钮（漏斗图标 + `filter by server` + 下箭头，底 `bg-inset` 圆角 3），左侧 `cross-server aggregate` 为 9.5px 灰色说明文；展开 = 下拉单选（all servers 选中高亮 / 各服务器，offline 置灰），两态见 S3.1 / S3.1.2 |
| ✎ / 🗑 | 弹层：编辑载入右栏表单 / 删除确认 |
| + ADD SERVER | 面板：展开右侧新增面板浮层（absolute + 遮罩，不挤压列表；空表单；auth 默认 NONE + token 禁用），× 关闭，见 S3.1.1 |
| server 卡 ⚡ / ✎ / 🗑 | 弹层：⚡ test 探活；✎ 同一面板预填为 EDIT 态（S3.1.2，只编辑不删除，SAVE 满宽表单提交）；🗑 删除确认弹窗（删除唯一入口，见 components.md「C / Confirm Modal」）。面板 = 右侧滑出浮层（absolute + 遮罩，贴页面右缘全高） |
| TEST CONNECTION | 动作：GET /api/health 探活（永不鉴权），结果显示在按钮下方（S3.1.1 面板内） |
| SAVE SERVER | 动作：写浏览器本地存储，触发首次 /api/health 探活，成功即出现在 S1 服务器 chips 与 S2 侧栏分组 |
| 在途 turn 行 | 页面：S2 对应会话 |

## S3.2 模板

| 控件 | 去向 · 结果 |
| --- | --- |
| ✎ / 🗑 | 页面：✎ 进 S3.3 载入；🗑 删除确认弹窗 DELETE；没有 Run（缺 workdir 前提） |
| NEW TEMPLATE | 页面：S3.3 空白画布 |

## S3.3 编排画布

`Type` 下拉增加 `for each`。选中后 Step Info 只显示 Basic 页签，在 Items 字段选择本模板已声明的 list 输出。拖出第一条线默认配置 `has_item=true`，第二条默认 `has_item=false`；后者可连接 END 或列表结束后执行的步骤。处理链的最后一步以普通连线返回 For each；列表结束后的路径也可在需要再次判断列表时返回同一个 For each。Agent 的 I/O 页签可选择 `for_each.item`，Advanced 页签的 Conversation 可选 Reuse 或 Per item。Loop detector 与 For each 在 Transition 面板只显示条件模式。

| 控件 | 去向 · 结果 |
| --- | --- |
| ← back | 页面：S3.2 模板列表 |
| SAVE | 动作：POST /api/templates/save，正文、画布与改名在同一事务提交；若打开后的已保存内容发生变化，弹出 Template changed，Keep editing 保留当前编辑，Reload template 重新读取 |
| + ADD STEP | 新增步骤后在 Type 选择类型，包括 Sub-template；END 为终点节点 |
| 顶栏模板名 | 回到 Template level 面板，编辑 Entry、Final reply、Limits 和 On abnormal exit |
| 步骤节点 | 状态：选中，右侧栏显示 STEP INSPECTOR（BASIC / I/O / ADVANCED 三个页签，human 步骤隐藏 ADVANCED）；页头显示步骤名；删除按钮固定在面板底部 footer 通栏，任意页签可见。字段全集见 S3.3.1（agent）/ S3.3.2（human 差异）；列表、enum 编辑器五态见 S3.3.3 |
| 步骤节点 · Additional inputs | agent、human、Sub-template 的 I/O 页签显示有序输入列表；Add input 把产物追加到末尾并聚焦 Prompt title。拖动或 Move up / Move down 调整 prompt 顺序，Remove 同时删除该项标题。标题预览显示 `# Additional Input: <title>`；空标题使用 artifact key 并显示缺省说明。保存错误定位到对应标题框。类型在 agent / human / Sub-template 间切换时保留顺序和标题；切到 For each / Loop detector 时清除两者 |
| 步骤节点 · Follow-up prompts | human 步骤（有唯一 enum 输出条目时）在 Basic 页签逐项显示 value chip 与提示输入框；非空提示写入 `input_prompts[value]`，选中该值时同一等待切到对应提示的文本段。规格与定稿见 components.md 和 S3.3.12 |
| 步骤节点 · Providers 候选（2026-11-14） | Basic 页签的候选区：旧单候选格式 = 四个平铺字段 + Add provider 按钮；列表写法 = 候选卡片（grip 拖拽调优先级 / 首行 default 标记 / 行删除 / 每行独立 Provider / Agent / Thought / Model，换 provider 清空该行其余三项）；画布节点执行者行显示第一家与候选总数 ×N。规格见 components.md「Providers 候选区」 |
| 转移规则连线（画布） | 状态：点击选中 → 右栏切到 Transition 面板，显示该步骤的有序分支列表；每个分支框右上角菜单中的 Delete branch 只删除所在分支，面板底部没有删除按钮；拖线建规则后自动选中并弹面板（2026-11-09 Issue #95）；Delete 键删选中连线 = 删规则；拖动线段手柄时仅沿垂直方向移动，连接点固定在节点上，所需转折点自动增加或合并；拖动节点或连接点时实时显示最终路线；双击按当前连接点对恢复默认路线。该步骤的出边规则一览 = 画布上从该节点引出的连线（连线自带条件标签），不设清单页签（2026-11-10 Issue #110） |
| 底部状态栏 | 显示步骤与分支数量、服务端校验结果；Locate / Next 定位结构化错误，最终保存结果以写入接口为准 |

## S3.5 Storage

| 控件 | 去向 · 结果 |
| --- | --- |
| 本地存储清理项 | 清理对应的浏览器本地数据 |

## S3.7 Statistics

服务器选择限定统计来源；7d / 30d 统一切换全部窗口指标。四张摘要卡显示 token 总量、任务数、任务耗时中位数和 P95。第一行显示 token 每日堆叠趋势与 agent、tool、human 总耗时组成；第二行显示每日平均任务耗时趋势与固定区间的耗时分布。Provider usage 每个 provider 使用一条五类 token 堆叠条，可展开精确数值；Activity 使用小型每日任务柱图，并列出结果、job 和当前会话数。旧 provider 环形占比图和每个 provider 五行 token 条形图不再使用。页面只使用设置内容区滚动，图表内部不增加滚动容器。定稿图为 `S3.7-settings-statistics.png`，状态图为 `S3.7.1-statistics-states.png`。

| 控件 | 去向 · 结果 |
| --- | --- |
| 服务器 chips | 状态：切换统计服务器，并使用所选服务器重新请求全部摘要、图表和 Activity；离线服务器显示现有 Offline notice 与 Retry |
| 7d / 30d | 状态：使用 `GET /api/stats?daily_days=7\|30`（见 podium api.md §14）切换完整窗口；摘要卡、两行主图、Provider usage 与 Activity 同时更新 |
| Refresh / Updating / Retry | 动作：Refresh 立即重新请求；请求期间按钮显示 Updating；页面可见且服务器在线时每 30 秒更新，回到页面时再次请求；已有数据更新失败时保留上次结果并显示 Retry |
| Token trend · provider | 状态：All providers 或单个 provider；只筛选 token 趋势，不改变任务耗时样本；切换 provider 后恢复 Daily |
| Token trend · Daily / Last 7 days | 状态：仅 30d + All providers 提供；Daily 显示每日值，Last 7 days 显示每个日期结尾的最近 7 天合计 |
| Token trend 柱 | 状态：悬停、焦点或触屏点选显示 UTC 日期、五类 token 和总数；选中日期同时高亮 Task time trend 与 Activity 的同一天 |
| Time breakdown 组成条与三行明细 | 状态：悬停、焦点或触屏点选 Agent execution / Tool calls / Wait for human；未选中的组成降低透明度，Task time trend 同一组成同步高亮；再次点选或 Esc 清除 |
| Task time trend 柱与 P95 虚线 | 状态：柱显示每日平均 agent / tool / human 耗时，虚线显示每日 P95；日期与 Token trend、Activity 同步，耗时组成与 Time breakdown 同步 |
| Duration distribution · Total / Tool / Human / Agent | 状态：切换固定时间区间直方图；No time 单独显示 0 值样本，标题行显示当前类型的 P50 / P95；悬停、焦点或触屏点选显示任务数与样本百分比 |
| Provider usage 行 | 状态：每个 provider 一条五类 token 堆叠条；点击或键盘展开精确分项；默认前 5 行，Show all / Show first 5 展开或收起其余 provider |
| Activity 每日柱 | 状态：悬停、焦点或触屏点选显示任务数，并同步高亮两张趋势图的同一天；旁边列出结果数量、job、formatter job 和当前会话数 |
| Data table | 状态：每张图表使用自身的 Data table 展开精确值；展开后图形保留在表格上方，数据表显示在其下方，不创建第二个页面或新请求 |
| 图表键盘操作 | 状态：Tab 进入图表；左右方向键移动日期、组成或时间区间；Esc 清除当前高亮；焦点提示与指针提示显示相同精确值 |
| 空数据与覆盖不足 | 状态：分别显示 No reported data、No timing samples、No tasks、No time recorded 或 No verified usage；真实 0 保持为 0，不显示成缺失值 |

## S3.8 扩展配置

页面 = S3.8 基准态（路由 `#/settings/extensions`）；抽屉态见 S3.8.1（MCP 编辑抽屉）。页面自上而下四个区：同步状态条 → AGENTS.md → MCP SERVERS → SKILLS。数据写入后 podium 自动触发同步（异步），页面轮询 GET /api/sync 展示结果（10s 间隔，页面不可见时停）。界面内系统元素一律英文（2026-11-07 按 Issue #65 返工）。

| 控件 | 去向 · 结果 |
| --- | --- |
| 同步状态条 · SYNC NOW | 动作：POST /api/sync 手动触发；运行中按钮禁用，状态徽章转 RUNNING |
| 同步状态条 · 状态徽章 | 状态：success（ok 色）/ partial（warn 色）/ failed（err 色）/ RUNNING（accent 色）；徽章右侧显示最近同步时间 |
| 同步状态条 · 结果 chips（opencode / kimi / zcode） | 状态：逐 provider 逐目标最近一轮动作（written / unchanged / removed / skipped / failed）；failed 行可展开看 detail；warning 行 warn 色醒目展示（如「provider 名未识别已忽略」） |
| AGENTS.md · provider 页签（global / opencode / kimi / zcode） | 状态：切换编辑目标；页签标注目标文件路径（读 metadata `config_layout`，global 无原生文件标注 podium storage）；编辑区高约 366 并可拖高 |
| AGENTS.md · SAVE | 动作：global 页签 = PUT /api/agents-md/global，provider 页签 = PUT /api/agents-md/{provider}；保存成功后自动触发同步 |
| MCP SERVERS · 列表行 | 弹层：行点击开编辑抽屉（S3.8.1，PATCH /api/mcp-servers/{id}）；TYPE 徽章 = stdio / http；SCOPE chips = 有效范围（有 base → ALL，否则覆盖键清单）；行内 ENABLED 开关 = 条目级暂停（enabled=false 不进 manifest 且豁免差集删除，目标文件保留上次写入不动） |
| MCP SERVERS · + ADD SERVER | 弹层：新建抽屉（同 S3.8.1 表单结构，POST /api/mcp-servers） |
| MCP 抽屉 · 值页签组（base / opencode / kimi / zcode） | 状态：页签即值，给出的值完整生效（不与其他页签合并）；无 base 页签时仅列出的覆盖页签生效；删除某覆盖页签 = 该家退出分发范围（提示将触发该家 remove 清理）；只剩最后一个值页签时删除按钮禁用 |
| MCP 抽屉 · type 段选 | 状态：STDIO → command 多行（字符串数组）+ env 键值对；HTTP → url + headers 键值对；同一服务器全部页签的 type 必须一致 |
| MCP 抽屉 · SAVE | 动作：POST / PATCH /api/mcp-servers；base 与 overrides 至少留一（全部删空保存按钮禁用并提示「暂停分发请用启用开关，彻底移除请删除条目」）；保存成功后自动触发同步 |
| SKILLS · NEW SKILL / UPLOAD SKILL | 动作：NEW SKILL = 在线创建抽屉（name + SKILL.md 全文，POST /api/skills JSON 形态）；UPLOAD SKILL = 选择 / 拖拽 zip → 前端预校验（根级 SKILL.md）→ POST /api/skills（multipart）；列表行 = name + description + 文件数 + 更新时间；行点击开详情（文件清单 + SKILL.md 在线编辑 + 全量替换上传 + 删除） |

## S3.9 Debug

页面 = `#/settings/debug`（work item #271）：进程运行期间临时切换 Web 界面静态目录，
调试另一份构建产物；请求始终发到提供页面的那台 podium，重启后恢复启动目录。仅桌面
Settings 左侧导航有 DEBUG 入口（ABOUT 之前），移动端无入口；找不到本机服务器条目
（或来源对不上）时页面显示错误行，不发请求。

| 控件 | 去向 · 结果 |
| --- | --- |
| Current directory | 状态：当前静态目录（GET /api/settings/webroot 的 `path`），只读 |
| Directory 输入框 | 状态：目标目录输入；边输入边出目录候选浮层（复用 S1 的目录补全规则与 `GET /api/fs`，只列目录），点选候选只填入输入框——不自动保存、不动最近工作目录；保存失败时输入保留并显示接口错误 |
| 目录候选行 | 动作：填入输入框并收起浮层（输入再变化才重新弹出，同 S1 补全口径） |
| SAVE | 动作：PUT /api/settings/webroot `{path}`；成功用响应更新当前目录并出全局轻提示 `Web root updated. Reload the page to use it.`（切换后由调试者刷新页面）；失败保留输入并显示接口错误（`code · message`）；提交期间 SAVE / RESET 双双禁用 |
| RESET | 动作：把 Startup directory（`startup_path`）作为普通 path 一次 PUT 提交（同 SAVE 的成功 / 失败 / 禁用规则） |
| Startup directory | 状态：启动目录（`startup_path`），只读；重启 podium 后恢复它 |
| 页面说明文 | 状态：`Temporary setting. Restarting podium restores the startup directory.` |

四状态（SAVED / CANDIDATES / SUBMITTING / SAVE FAILED）见 S3.9.1 定稿图。

## S4 conductor 网站

S4 系列是 conductor 服务自己的网站（非 musical 控制台）。首页和登录页使用 paper 与
82 高顶栏；其他 S4 页面继续使用 terminal 与原有 50 高顶栏。所有页面都不提供换肤。
画板登记见 [README.md](README.md)「Conductor 网站（S4 系列）」。

### S4 首页（/）

| 控件 | 去向 · 结果 |
| --- | --- |
| Logo / Product | 定位：`#product`，回到页首产品说明 |
| Templates | 定位：`#templates`，显示模板编辑图与 Plan、Review、Build、Approve、Deliver |
| Task flow | 定位：`#task-flow`，显示任务执行图与三项说明 |
| Download / Get Conductor | 定位：`#download`，显示六个平台目录 |
| Sign in | 页面：`/login` |
| Download for macOS | 下载：v0.9.1 macOS arm64 DMG；与下载目录的 macOS 链接相同 |
| Explore templates | 定位：`#templates` |
| macOS / Linux 下载项 | 下载：macOS arm64 DMG 或 Linux x86_64 tar.gz；可用键盘访问并有清晰焦点 |
| Windows / iOS / iPadOS / Android 项 | 状态：只显示平台与设备说明；没有链接、箭头或键盘焦点 |
| 模板图 / 任务执行图 / 能力横条 | 状态：展示内容，不触发导航 |

### S4.1 登录（/login）

| 控件 | 去向 · 结果 |
| --- | --- |
| 页面加载 | 动作：GET `/api/conductor/auth/providers`；按 Google、GitHub、自定义 OIDC 顺序显示已启用项 |
| Continue with Google / GitHub / {display name} | 动作：POST `/api/conductor/auth/{provider}/start`，请求带经过检查的 `next`；成功后当前标签打开返回的授权地址 |
| 提供方按钮请求中 | 状态：整组按钮禁用并设置 `aria-busy=true`；普通失败恢复按钮并显示错误；429 显示剩余秒数，计时结束后恢复 |
| 提供方清单加载失败 | 状态：显示 “Sign-in options could not be loaded.” 与 Retry；密码表单仍可用 |
| Retry | 动作：重新 GET `/api/conductor/auth/providers`；请求期间禁用 |
| Google 回调 | 路径：GET `/api/conductor/auth/google/callback`；成功后进入已保存的站内返回地址 |
| GitHub 回调 | 路径：GET `/api/conductor/auth/github/callback`；成功后进入已保存的站内返回地址 |
| 自定义 OIDC 回调 | 路径：GET `/api/conductor/auth/oidc/callback`；成功后进入已保存的站内返回地址 |
| 回调取消或失败 | 页面：303 回 `/login?error=…&next=…`；固定英文提示由 `aria-live` 播报，用户可改用密码或再次选择提供方 |
| Email / Password 输入框 | 状态：Email 已填 / Password 圆点遮罩；错误时 `err` 描边 + 字段下方 `code · message`（401 密码错误、429 显示 `Retry-After` 剩余秒数） |
| Sign in 按钮 | 动作：POST `/api/conductor/login`；成功设置会话 Cookie 并进入 `next`；429 期间按钮禁用 |
| Create account（右上与卡底链接） | 页面：S4.2 注册 |
| 卡下说明文 | 状态：会话固定 7 天过期，过期后重新登录签发新会话 |

登录与注册只接受 `/services` 或 `/activate?code=<8 位有效 user_code>` 作为 `next`。无值、
站外地址、其他本站地址或附加参数都改为 `/services`。登录与注册互链保留这个经过检查的值；
从设备确认入口登录成功后回到原设备确认页，仍须由用户点击批准。

### S4.2 注册（/register）

| 控件 | 去向 · 结果 |
| --- | --- |
| Email / Password 输入框 | 状态：Password 提示 12–128 字符；409 邮箱已存在、400 长度不合法按字段错误显示 |
| Create account 按钮 | 动作：POST `/api/conductor/register`；成功后设置会话 Cookie 并进入经过检查的 `next`（`/services` 或原设备确认页） |
| Sign in（右上与卡底链接） | 页面：S4.1 登录 |
| 卡下说明文 | 状态：一个邮箱一个账号，保存在这台 conductor 实例上 |

### S4.3 服务列表（/services）

| 控件 | 去向 · 结果 |
| --- | --- |
| 邮箱（右上） | 状态：当前会话账号，只读（`GET /api/conductor/me`） |
| Sign out | 动作：POST /api/conductor/logout；清 Cookie 回 S4 首页 |
| SERVICES + 计数 | 状态：标题行按 S3 骨架（15/700/字距 2 + accent 计数）；数据 = `GET /api/conductor/services` |
| 服务行 · Open Web | 页面：`/p/{service_id}/web/`（musical 代理入口）；offline 服务按钮禁用（`bg-inset` + `text-dim`） |
| 服务行 · 删除图标 | 弹窗：删除确认（S4.3.2）；确认后 `DELETE /api/conductor/devices/{device_id}`，成功后移除该行 |
| 服务行状态点 | 状态：Online = `ok`/accent 圆点，Offline = `text-dim` 圆点；`last_seen_at` 为空显示 `—` |
| 空状态（S4.3.1） | 状态：无服务时整页空状态；会话过期（401）先跳 S4.1，登录成功后回本页 |

### S4.3.2 删除确认

确认弹窗复用「C / Confirm Modal」三段结构：标题 DELETE SERVICE、一句后果说明
（服务名 + 远程访问被移除、本机 podium 继续运行）、Cancel（ghost）与 Delete service
（danger）。Esc 与点遮罩 = 取消。

### S4.4 设备授权确认（/activate?code=...）

stand 菜单 `Sign in…` 或 podium CLI `podium account login` 打开的确认页；URL 由
podium 侧生成，只带 `user_code`（`device_code` 不出本机）。页面规格见
[design-spec.md](design-spec.md)「S4 conductor 网站」的设备授权确认条目。

| 控件 | 去向 · 结果 |
| --- | --- |
| 未登录访问 | 状态：先跳 `/login`，登录成功后回到本页 |
| Device 行 | 状态：只读设备名，取数 = `GET /api/conductor/device-codes/{user_code}`（设计方案 §6 已定案的确认页专用只读查询） |
| Access 说明 | 状态：批准后授予的访问范围（web 控制台、API、WebSocket 经 conductor 转发），纯文字 |
| Authorize device | 动作：`POST /api/conductor/device-codes/approve`（Cookie + `user_code`）；成功后卡内显示确认文，按钮消失，podium 侧轮询拿到结果继续连接 |
| Cancel | 动作：关闭页面，不做任何请求；podium 侧轮询超时后自行取消 |
| 卡内错误行 | 状态：409 已使用 / 404 已过期 / 400 参数不合法显示 `code · message`（`err` 色），只保留 Cancel；打开页面本身不触发批准 |

## 其他

| 位置 | 控件 | 去向 · 结果 |
| --- | --- | --- |
| S2 消息区 | turn 折叠行 ▸ / ▾ | 状态：折叠 = TURN #n + status + jobs 数 + duration + prompt_summary 单行卡；展开显示该 turn 完整事件流，演示见 S2.5。动作：点击 = 选中该 turn（右栏随之切换）+ 折叠/展开，默认选中最新 turn，选中态高亮。默认值口径（走查批 G21 定稿）：全部 turn 默认展开（新 turn 到达不自动折叠），用户输入行打开即可见；折叠只由手动点击触发 |
| 全局 | 复制操作（Copy session_id、workdir chip 等） | 动作：右下角浮层轻提示 `copied`（✓ accent + 文字 12px；底色 `bg-elevated` + 描边 `border-strong`，圆角 radius-ctl；淡入 150ms 上移 4px，停留 1600ms，淡出 150ms；颜色全取变量随三皮肤联动），出现位置示意见 S2.2 |
| S2 消息区 | 文件路径链接（tool_call / FILES 行 / agent 正文 markdown 链接） | 弹层：文件查看顶层右抽屉（全高、720 宽、Explorer + 内容区、语法高亮、md = PREVIEW/SOURCE、code = SOURCE/DIFF、只读；workdir 文件浏览已实现：列目录 GET …/fs?path=…、读内容 GET …/fs/content?path=…，见 podium api.md §13），演示见 S2.6 / S2.8。2026-11-15 Issue #232：根外路径（如 `$HOME/.agents/tmp/` 下的临时产物）同样可点——以文件所在目录为浏览根打开（取数走 api.md §13.6 workdir 级端点，chip 显示该目录）；agent 正文（think / message / 最终回复）里指向服务器文件的 markdown 链接（`/` 绝对、`~` 家目录、`file://` 本地写法）同样进抽屉，用户消息与抽屉内预览不链接 |
| S3.4 | providers 表 | 页面：字段 = GET /api/providers（ok / collected_at）+ metadata 信封（agent.name + version、models / agents / skills / commands / thought 计数、error.code）；没有 AUTH 列；REFRESH 带 refresh=true |

## 修订记录

| 日期 | 条目 | 口径来源 |
| --- | --- | --- |
| 2026-11-26 | 更新 S4 首页与 S4.1 登录规范：首页改为 paper 产品页，登记 Product、Templates、Task flow、Download、两个安装包链接及六个平台目录；登录页登记 Google、GitHub、自定义 OIDC 的清单、发起、回调、错误、Retry 和 `next` 返回规则。注册、服务列表与设备授权确认继续使用原有规格 | work item 302 第二版首页与外部登录设计 |
| 2026-11-23 | 审查返工（第四轮）：**画板与定稿图完成对齐**。penpot-backend 连接池被泄漏连接占满（57/60 active，数据库侧全部空闲）导致服务整段不可用，经授权重启后恢复；bot 账号（archerclaw）经 PushLab 统一登录进入 Conductor — iPhone 文件并接通 MCP 插件。四处画板改动落库：① 06 · Conductor site 新建「S4.4 / Device authorization」画板（9120,0，1440×900，内容与定稿图一致；旧登记 ID `370e516b-…fc7b52e80569` 实为 S4.1 内 nav link 形状，画板表已改为新 ID `d0445282-5e97-80a7-8008-fd2e6a5a696a`）；② ST1 画板重建为五态（1940×400，五组菜单与 `connection_status` 对应关系不变）；③ N2 画板 Sign out 说明文改为 revokes 口径；④ S4 系六张画板顶栏 logo 换为简化矢量 chip，S4.3.1 空状态 logo 同步替换。导出图无需变化（与既有定稿图一致），三份 README 的「待同步」注记已翻转为已同步 | work item 288 任务 A 代码审查结论（第四轮）+ penpot-backend 诊断与用户授权记录 |
| 2026-11-23 | 审查返工（第三轮）：S4.4 定稿图按干净源重出并通过走查（logo 与字标不再重叠、Access 授权范围两行说明可见、Authorize device 主按钮与 Cancel 均可读）。**画板同步仍被 Penpot 服务端故障阻塞**：自建实例 `get-profile` 接口对所有会话一律 30 秒超时后返回 500，OIDC 登录入口同样 500，登录页与插件页均无法加载，MCP 配对无法建立；需运维侧恢复 Penpot 服务后按已登记的画板清单与导出图 1:1 重建（S4.4、stand 五态、N2 说明文、网站 logo） | work item 288 任务 A 代码审查结论（第三轮）+ penpot.impush.cc 实例健康检查 |
| 2026-11-23 | 审查返工（第二轮）：补 stand 五态口径（新增「远程开启 · 未登录」，账号行 `Conductor: Sign-in required`，对应本机接口 `login_required`）；iOS 账号页 Sign out 说明改为「撤销当前令牌并移除本机远程服务记录」（§6 口径）；新增「S4.4 设备授权确认」页面清单行、控件去向表与规格条目（设备名取数已定案：确认页专用只读查询 `GET /api/conductor/device-codes/{user_code}`，已写入设计方案 §6，见设计文档修订）。**画板改稿与导出图重出待 Penpot 配对恢复**：S4.4 画板未建、stand 画板仍为三态、N2 说明文未改、网站 logo 尺寸未修，均已在上表与各 README 登记「待补」 | work item 288 任务 A 代码审查结论（两轮） |
| 2026-11-23 | 新增「S4 conductor 网站」四页（首页 / 登录 / 注册 / 服务列表）与空状态、删除确认两张状态图；页面清单、控件去向表与 Penpot 画板登记（Conductor — iPhone 文件，06 · Conductor site 页）同步；规格条目见 design-spec「S4 conductor 网站」，组件复用见 components.md「Conductor 网站组件」；定稿图导出为 SVG + Chromium 1x 栅格化 | conductor 总代理服务设计（work item 288 第 A 步） |
| 2026-11-20 | 「S3.9 Debug」（work item #271）：Settings 左侧导航在 ABOUT 前新增 DEBUG（terminal 图标，路由 `#/settings/debug`），页面只含 WEB ROOT 一项——当前目录、目录输入（复用 S1 目录补全，点选候选只填不存）、SAVE / RESET（提交期间双双禁用）、只读启动目录与临时设置说明文；请求只发提供页面的本机 podium，移动端无入口。四状态（SAVED / CANDIDATES / SUBMITTING / SAVE FAILED）定稿 S3.9.1。Penpot 新增 S3.9 / S3.9.1 画板并导出；受导航影响的 S3 系 11 张定稿图重绘 DEBUG 项后重导出（S3.6 同步移除超出范围的 Web UI 目录表单、恢复原布局） | work item #271 设计定稿 |
| 2026-11-18 | 「模板逐选项提示与保存冲突」：human 步骤改为逐 enum 值编辑 `input_prompts`；SAVE 原子提交正文、画布和改名；已保存内容变化时显示 Template changed，并提供 Keep editing / Reload template。Penpot 画板 S3.3.12 已导出到 `screens/S3.3.12-human-follow-up-prompts.png` | 模板修复设计，GitLab Task #259 |
| 2026-11-15 | 「S2 消息区文件路径链接放开根外 + 正文 markdown 文件链接」（GitLab Issue #232，musical + podium api.md §13.4/§13.6 文档口径）：① tool 行 / FILES 行的根外目标从置灰不可点改为可点——以文件所在目录为浏览根打开文件查看抽屉（取数走 api.md §13.6 workdir 级端点，chip 显示该目录，抽屉不能向上一级），行上显示绝对路径；`~` 写法目录部分原样传递、服务端展开。② agent 正文（think / message / 最终回复）里指向服务器文件的 markdown 链接（`/` 绝对、`~` 家目录、`file://` 本地写法）渲染为文件链接进同一抽屉（workdir 内 = 会话相对路径，判定统一走 makePathTarget）；URL / glob / shell 元字符路径按 isPlausibleFilePath 过滤不点；用户消息与抽屉内预览不链接。正文文件链接形态：正文链接同色（--info）+ 常显浅下划线（toolFileLink 口径）、hover 提亮下划线。**Penpot 画板（S2 系消息区根外行可点态 + 正文文件链接形态）待补画重导出**（本轮 MCP 未连接），此前以 components.md「C / ToolCall Row」2026-11-15 增补为准，登记见 musical/README 偏差表；既有 fixture 不含根外链接与正文文件链接，`npm run visual` 基线零漂移 | 用户 2026-11-15 需求（agent 临时产物都在 `$HOME/.agents/tmp/`，回复里的截图链接在 musical 打不开；GitLab Issue #232 设计定稿，范围 = 任意绝对路径） |
| 2026-11-15 | 「human 步骤两段式补充输入」（GitLab Issue #219，podium + musical）：① **模板编辑器**——human 步骤（有 enum 输出条目时）Basic 页签 Default value 之后新增 Follow-up input 勾选区（enum 取值 chips，勾选值 = 选中后继续等补充文本的 `input_values`）+ Follow-up prompt 输入框（`input_config`，两段等待的横幅标题）；画布 human 节点执行者行对声明了 input_values 的步骤显示 `type: human · choice+input`（单段维持 `type: human`）；类型切换清掉这两个字段（序列化只对 human 写键，空勾选 / 空文案不写）。② **运行台**——两段式等待的第二段横幅复用 declared·input 只读形态（主输入区接管不变，形态判定仍只看 options 有无），头部 meta 行追加 `phase=input` 标记（单段等待无 phase 字段）；inputs 块尾部多一块所选值（name = enum 条目名）。③ podium 协议 / 接口：`input_values` / `input_config` 字段与提交分流见 templates.md §7.5、api.md §4.2d / §5（202 waiting_input）。**Penpot 的 S3.3.2 画板待加高补画 Follow-up input 区后重导出**（本轮 MCP 未连接，走查用户确认改板优先级后补），此前以 components.md「Follow-up input 区」规格为准，登记见 musical/README 偏差表 | 用户 2026-11-14 需求（FeatureDevelop 的「选择 → 条件转文本输入」两步组合每次都要编辑两个步骤，希望固化为一个内置步骤；GitLab Issue #219 设计定稿） |
| 2026-11-14 | 「S2 人工步骤应答三形态」（GitLab Issue #204，提交体二选一协议）：人工请求横幅按等待类型分三形态——agent 提问维持既有表单；declared · verdict（enum 步骤）选项点选即提交 {verdict}（无文本输入）；declared · input（默认步骤）横幅改只读信息条，提交入口移到主输入区。主输入区新增接管形态（C / Composer · Human Takeover 800 × 158）：等待期间五下拉禁用（值保留）、附件行与 📎 / 🎤 隐藏（草稿冻结）、共享输入盒承载应答文本、按钮槽变 [INTERRUPT][SUBMIT]（发送按钮第五态 SUBMIT，实心 accent；INTERRUPT 取消整轮）。Penpot 新增三画板并导出定稿图（C-Human_Banner-Declared_Verdict / -Declared_Input / C-Composer-Human_Takeover），visual 新增三目标（定标见 visual/calibration/issue204-takeover/）；podium human-input declared 路径提交体同步改二选一（api.md / templates.md 修订） | 用户 2026-11-14 需求（人工步骤大概率输入大段内容，希望复用 message 输入框）+ 协议语义澄清（enum 与纯文本二选一，不存在两者并存） |
| 2026-11-11 | 「S3 页面布局统一 + 注释文字清理 + 字体混排落地」（GitLab Issue #124）：定义 S3 页面骨架与标题行规范（标题 + 计数左、primary 按钮右、同行垂直居中、行高 28；标题 body 15/700/字距 2/text-primary；计数 accent；页面级新增/刷新动作进标题行，危险动作与表单提交不进）——TemplatesPage 移除按钮独占行、标题与列头拆行、标题 12.5→15、计数 text-dim→accent；ProvidersPage REFRESH 进标题行并删 baton/generated/scope/cache/TTL 元信息行；Appearance/Providers/Storage/Statistics 删除标题下机制注释；页面标题、标题行计数与区块级区头字体族 mono→body（Issue #83 字体混排原则推广到 S3，数据值/表格列头/按钮/徽章保持 mono）；design-spec.md 新增「S3 页面骨架与标题行」小节并更新「文字」表；Penpot 定稿图 S3 / S3.1 / S3.1.1 / S3.1.2 / S3.2 / S3.4 / S3.5 / S3.7 / S3.8 九板改稿重导出，S3.8.2 画板删除（Issue #65 作废）；About 画板 logo 修复（内容溢出容器被裁剪的半途缩放遗留，改用组件库定稿 `C / Logo Conductor` 注册组件后在 Hero 内放 0.26 等比实例），S3.6 定稿图随修复重导出 | 用户 2026-11-11 三轮反馈（Servers/Templates 布局不一致；整个 Settings 统一设计语言并删无意义注释；非代码/数据部分不用 mono，Issue #124） |
| 2026-11-11 | 「S2 输入区」空白草稿回填补一次性规则（GitLab Issue #114）：上次选择记忆只剩 template 非空时（provider 可随编排模板缺省），用户把 TEMPLATE 选回 none 会回到五框全空、回填门槛重新满足、记忆被立刻写回——none 永远选不上。规则补齐：同一空白草稿挂载期内只自动回填一次（读后即置位，含全空记忆），用户此后的清空 / 改选不被记忆覆盖；会话创建成功跳转后再次进入空白页是新的挂载，仍按最新记忆回填（2026-11-07 功能不变）。桌面端 Composer 与移动端 MobileComposer 同批同规则；无视觉形态变化，Penpot 定稿图不涉及 | 用户 2026-11-11 反馈（用模板建过会话后新会话选不回 none，Issue #114）；记忆只对应「新建会话」的语义（api.md §4.7）本次不动 |
| 2026-11-10 | 「S3.3 ROUTES 页签整体删除」（用户第 3 次反馈，GitLab Issue #110）：连线交互按元素模型重构完成（Issue #109 后续，连接点抓取 / 意图点 / 选中后手柄）后，画布连线可直接选中并打开转移规则面板完成全部编辑，Step 检查面板的 ROUTES 只读清单页签没有独有功能，整体删除——页签恢复为 BASIC / I/O / ADVANCED 三项（human 只有 BASIC / I/O）；该步骤出边规则一览 = 画布上从节点引出的连线（连线自带条件标签）；S3.3 控件去向表删除 ROUTES 页签行；旧页签状态（tab=routes）自动回退 BASIC；S3.3.1 解剖页改三列（删 ROUTES 列）、S3.3.2 解剖页删除 ROUTES 列，S3.3 / S3.3.1 / S3.3.2 基准 PNG 待 Penpot 重出（同 README 既有约定） | 用户 2026-11-10 反馈（连线已可直接编辑，页签不需要；此前 2026-11-09 后曾两次口头提出未登记） |
| 2026-11-12 | 「S3.3 编排画布」协议 v4 改版（GitLab #151 定稿，podium 侧已合入）：① **Transition 面板改为「步骤规则表」**——每步一张有序规则表，规则条件区为 routingCondition 行列表（行内 = 条目选择器（只列本步骤声明的非 object 条目；detector 只列 loop）+ 按类型定死的操作符 + 取值控件，「+ 加条件」追加行 = AND 合取）；无条件规则（when: true）不渲染任何运算符/取值控件且只能独占一张表（修复 #149 的 Always 分支悬挂 = match 下拉）；else 段 = otherwise 规则（唯一、居末）；② **I/O 页签**：Outputs 区首行为内置条目只读行（agent 步骤「执行输出」/ human 步骤「提交文本」，不可删改），Format 下拉删除 origin 选项、human 步骤只允许 enum，删除 via 相关控件；③ **Inputs / Final response 产物选择器**纳入内置条目（显示「<步骤> · 执行输出/提交文本」）；④ **模板设置抽屉删除 Deliverables 区**（协议废除，artifacts 池直接可消费）；⑤ 词汇规则：模板编排页面不出现 response 字样。定稿图待 Penpot 按新口径重出，重出前以本行描述 + podium templates.md v4 为准 | 协议 v4 设计定稿（GitLab Issue #151，服务端 MR !336） |
| 2026-11-09 | 「S3.3 ROUTES 页签收敛为只读清单」：Step 检查面板 ROUTES 页签删除行内规则编辑浮层与 ADD RULE 按钮（同一张规则表单曾以「点 ✎ 弹浮层」与「点连线弹转移规则面板」两种形态并存，Issue #95 定稿单规则编辑唯一入口是转移规则面板，浮层属于未清理的旧入口）；页签改为只读清单——按 first match wins 顺序概览该步骤出边规则，行点击 = 选中画布上该规则的连线（右栏切到转移规则面板），空清单显示占位说明，创建规则统一走画布拖线；S3.3 控件去向表同步（删除 + ADD RULE 行，新增转移规则连线与 ROUTES 页签两行）。移动端不在本次范围（规则行回调传空实现占位，移动端规则编辑后续单独立项） | 用户 2026-11-09 反馈（旧编辑入口与转移规则面板重复，GitLab Issue #97） |
| 2026-11-09 | 「危险确认改弹窗 + Model 下拉统一口径」（用户反馈，GitLab Issue #87 / #88）：① 危险操作二次确认从行内小确认框改为确认弹窗——新组件 ConfirmModal（复用 Modal 三段结构：标题 + 一句后果说明 + 底部右对齐 Cancel + 危险按钮，Esc 与点遮罩 = 取消，确认按钮不抢焦点），S3.1 服务器卡 🗑 / S3.2 模板行 🗑 / S3.3 步骤检查器 Delete step 三处与 /#/_dev/controls 控件库同步换用，InlineConfirm 行内确认控件删除（design-spec「图标按钮」与 components.md「C / Confirm Modal」同步改写）；② 步骤检查器 Target 区 Model 下拉改走共享 buildModelOptions，与输入框 MODELS 同口径（友好模型名 + 账户重名按模型分组 + 套餐注记，Issue #88）；③ 下拉面板补最大宽度上限（calc(100vw - 48px)），超长条目文字省略号截断 + 悬停 title 提示，不再把面板撑出视口 | 用户 2026-11-09 反馈（确认条观感差要求改弹窗；模型下拉与输入框不一致） |
| 2026-11-08 | 「S2 消息区与右侧面板」两处导航修订（2026-11-07 用户反馈）：① 新增「回到底部浮动按钮」——消息视口右下角 32 圆底浮动按钮，距底 ≥40px 浮现、回底隐藏，150ms 淡入淡出，点击平滑回底并恢复贴底跟随（上翻后没有快捷回底手段）；② 右栏 turn 列表点击定位修订——原落点规则（已在可视区不滚 / 上下方落点不一致）导致"点击后位置对不上"，定稿为「折叠目标先自动展开 + 定位到 turn 组顶部（留 8px 呼吸位）」，定位查询从全页面查找改为只在该会话自己的消息区里查找（多实例并存时不会误命中已隐藏会话）；JOBS 行定位口径不变（居中）。组件规格见 components.md「C / Scroll To Bottom Button」 | 用户 2026-11-07 反馈（消息区不便回底、turn 列表定位锚点对不上）；设计方案《Musical 消息区回到底部按钮与 Turn 定位修复设计方案》（GitLab Wiki） |
| 2026-11-07 | 「S2 输入区」五选择框补空白草稿回填规则：空白页签（无会话）五框全空时读取服务端上次选择记忆（GET /api/last-selected，api.md §4.7，schema v15），对照当前服务商 / 模板清单校验后回填（失效值按 null 丢弃）；回填门槛与 G6 同口径（五框全空才回填，不覆盖手选），测试数据注入时不触发；桌面端 Composer 与移动端 MobileComposer 同规则。无新增控件交互态，Penpot 定稿图不涉及 | 用户 2026-11-07 反馈（新建会话后 template / provider 等选择被清空，要求服务端记住上次选择）；设计见 Wiki「新建会话记住上次选择设计（last selected）」 |
| 2026-11-07 | 「断线呈现」重设计：① 顶栏与移动端在线徽章改为**按状态分组计数**（如 `1 ONLINE, 1 OFFLINE`），废除「后缀取最差状态 + 总数分母」（多服务器混合状态下数字与状态词互相矛盾），无圆点、零计数状态不显示、各段状态语义色；② S2.7 终端断连状态条定稿（底部通栏、归因结构化、探活联动显示 server online / offline、Basic 按钮禁用），链路失效文案中性化——终端断线 ≠ 服务端断线；③ 移除会话消息区断线文字提示（11-06「断开要有明确提示」针对的是终端，消息区纯文字提示属误解实现且未定稿）。定稿图 S2.7 断连态与顶栏徽章三态待 Penpot 回流，暂以 components.md「C / Terminal 状态条」条目规格为准 | 用户 2026-11-07 反馈（Issue #68：徽章歧义、终端文案误导、消息区提示不应存在） |
| 2026-11-07 | 「S3.3 编排画布」改版：① 画布三类节点连接点统一为四边中心小圆点（步骤节点取消角点，与 END / FAILED 同款样式）；② 步骤检查面板改 4 页签——Basic 只放必填项（Name / Type / Instruction / Target / Wait），I/O = Inputs / Output contract / Artifact，新增 Advanced（Join / Mode / Format retries / On human request），Routes 不变，human 步骤隐藏 Advanced；字段行改为「标签在上、控件在下」堆叠版式（检查面板 / 规则浮层 / 模板设置抽屉统一）；Delete step 固定在面板底部 footer 通栏；③ Inputs / Deliverables 改用产物多选器，只能从其他步骤声明的产物 key 中选择；④ 规则编辑浮层的 status / marker 条件值改用下拉 / chips 选择；⑤ 文案白话化（Fmt retry → Format retries，删除 type= 注释与内部文档引用）。定稿图 S3.3 / S3.3.1 / S3.3.2 / S3.3.3 待 Penpot 按新口径重出，重出前实现与验收以 GitLab Wiki《Template 页面重设计方案（2026-11-07）》为准 | 用户 2026-11-07 反馈（8 条改版意见 + 2 条拍板确认） |
| 2026-11-09 | 「S3.3 编排画布」批量修订（用户 2026-11-08/09 反馈，GitLab Issue #74–#85）：① 检查面板 Target 区新增 **Model** 下拉（步骤级模型，Issue #79：值透传 baton --model=，空 = provider 缺省；切 Provider 时清空）；② 右栏三态——未选中步骤默认展示 **Template level** 面板，选中步骤切 Step Inspector，点画布空白 / 顶栏模板名回到模板级设置，END 节点仍直达 Final response 段（Issue #81，右侧滑出抽屉由面板取代）；③ **ADD STEP 合并为单一入口**（Issue #78：类型在检查面板 Type 里随时可改，新建不再区分 Agent / Human 两项，点击直接落 agent 步骤）；④ 顶栏**版本号显示删除**（Issue #82：不做版本切换 / 历史，API 与存储层同步移除）；⑤ 检查面板四页签收窄内边距（Issue #76）+ Instruction 输入框自动长高与浮动滚动拇指（Issue #80）+ 步骤改名不再丢节点位置（Issue #77）+ SAVE 不再清除选中（Issue #84）+ 垂直双向转移连线分离与拖线连接点记忆（Issue #85）；⑥ **设置类表单字体混排改稿**（Issue #83，design-spec「设置类表单行」同步重写）：标签 / 区块标题 / 说明注记从 mono 小字（9.5/10/8.5）改为 body 11 / body 9.5 并上调字号——mono 只留给代码与数据值，右侧面板与左侧消息区气质统一 | 用户 2026-11-08/09 反馈（12 项问题排查记录见 GitLab Issue #74–#85） |
| 2026-11-07 | 「S3.8 扩展配置」返工：① CUSTOM AGENTS 区整体移除（三个 provider 里只有 opencode 有 agents 分发目录，产品口径不做单家定制），S3.8.2 抽屉作废；② 界面系统元素一律英文，删掉页内全部机制说明文字；③ AGENTS.md 编辑区高度从 122 提到 366 并恢复可拖高；④ SKILLS 区新增 NEW SKILL 在线创建（name + SKILL.md 全文），不再只有 zip 上传；⑤ 修复区头按钮被卡片裁切。定稿图 S3.8 / S3.8.1 待 Penpot 回流重出，S3.8.2 图删除 | 用户 2026-11-07 反馈（Issue #65：布局挤压、中英混搭、编辑区太小、skill 创建方式单一、自定义 agent 无意义） |
| 2026-11-06 | 「S2 侧栏」session 条目列表排序定稿：打开时间倒排改为**按最后输入时间倒排**——排序键 = 该会话最新一条 turn 的发布时刻（podium 会话对象新增 `last_turn_created_at`，turn 结束不刷新），只有新输入把会话排到最上，turn 自己结束与点击切换都不改变位置；从未输入过的会话按打开时间排在其后，新打开的会话仍插入列表顶部。Session Item 组件外观与状态不变、无新增控件交互态，Penpot 定稿图不涉及（沿用「真实排序改版不回流定稿」处理，见侧栏实现注释） | 用户 2026-11-06 反馈（恢复执行的历史会话被埋在列表深处，监控不便；两方案对比后选定自动排序、不做拖拽） |
| 2026-11-06 | 新增「S3.8 扩展配置」：页面清单加 S3.8 一行、S3 导航表补 STATISTICS / EXTENSIONS 两个入口、新增 S3.8 五区控件去向表（同步状态条 / AGENTS.md 编辑 / MCP 服务器 / Skills / 自定义 Agent）；同步新增定稿图 S3.8 / S3.8.1 / S3.8.2 三张 | 扩展配置统一管理设计定稿 v3.3（E3.1 设计稿步骤），实现走 podium api.md §17–§21 |
| 2026-11-04 | 「S2 输入区」五下拉排序定稿：TEMPLATE 移到第一位作总开关，TEMPLATE = none 才可选 provider / agent / thought / model，选具体模板时四框全部 disabled（值 dim、保留不清空）；Penpot S2 全部 9 帧同步重排，模板选中态帧其余下拉值文字改 dim | 用户 2026-11-04 反馈（原排序 provider 打头，模板门控关系表达不出来） |
| 2026-11-03 | 「S1 打开会话弹窗」入口批改（用户反馈）：① NEW BLANK 主操作 CREATE 从底部移入 workdir 输入行内（补全浮层盖不住），点选浮层候选 = 选中并收起浮层（修复点选后浮层立即复弹、按钮被盖只能回车的入口问题）；② OPEN HISTORY：去掉 workdir 输入框；列表默认最近 5 条；搜索改为服务端全局搜索（podium `GET /api/sessions` 新增 `?q=`）；行尾 ✕ = 服务端物理删除（`DELETE /api/sessions/{sid}`，接口 podium 已有，§4.4） | 用户 2026-11-03 入口问题反馈（两个严重入口问题） |
| 2026-11-02 | 「S1 打开会话弹窗」workdir 输入行：补全来源改为服务器目录候选（`GET /api/fs` 按输入前缀取父目录列子目录，只列目录）+ 本地最近记录置顶组；BROWSE 行：从「系统：目录选择器」改为「同一补全浮层的全量列表形态」（批 G 漏改随本次一并修正） | workdir 服务器目录补全方案（2026-11-01 定稿，批 G8 后续） |
| 2026-10-31 | 「S2 输入区」provider / agent / thought / template 下拉行补规则：发送后五选择框不清空、重开按最近一条 turn 回填（G6）；「其他」表 turn 折叠行默认值口径改为「全部 turn 默认展开、手动可折叠」（G21） | 走查批 G 变更报告（用户 2026-10-31 确认 G6 / G21 规则）；实现见批次 G P2 |
| 2026-10-29 | 「S2 侧栏」session 条目 × 行：关闭去向改为「关当前会话时切到最近使用的其他打开实例，没有则回空白草稿页」；「S2 消息区与右侧面板」右侧面板 » 行：折叠状态补充「按会话实例记忆（新实例初值取该服务器的历史偏好）」 | 会话页多实例正式方案 §2.3 用户确认决策（D1 / D3）+ 方案 §9.2 文档清单；实现见方案 §7 阶段 1（实例注册表与生命周期） |
| 2026-11-14 | agent 步骤 Providers 候选区（多 provider 顺序切换）：Basic 页签旧单候选格式四个平铺字段 + Add provider 入口（未改动继续按旧格式保存），加第二行起切 providers 列表写法（候选卡片：grip 拖拽 / 首行 default / 行删除 / 每行独立四项，换 provider 清空该行其余三项）；画布节点与移动端节点执行者行显示第一家与候选总数 ×N；时间线 job 芯片对切换后的尝试追加 a{n} 标记。S3.3 / S3.3.1 / C-Step_Node 画板更新与定稿图重导出待 Penpot 改板后补（本轮 MCP 未连接），规格暂以 components.md「Providers 候选区」为准，登记见 musical/README 偏差表 | providers 候选列表功能（feat/agent-step-provider-list） |


## StepResponse Consume（Issue #183）

agent / human 的 Step Inspector → I/O → Outputs，在 StepResponse builtin 行下
新增 Consume 字段；StepResponse 与 Consume 共用一个外框，和自定义输出条目一致。
detector 保持只有 Basic，在 Limit 后新增 StepResponse consume。
均使用现有 Field 和 Segmented，取值 always / once，默认 always；只配置内置
原文的读取行为，名称、格式、删除不开放。颜色、字体、间距及尺寸沿用现有
设计变量与表单控件，不新增取值。移动端复用同一 StepInspector。

### Template validation navigation (Issue #227)

Clicking a validation message or Locate selects the affected step and brings it into view. Input/output errors open I/O; routing errors open the relevant Transition panel. Final-response errors open template settings. Next cycles through errors and locates the next one. Errors without a known location remain readable in the footer. Editing the draft clears stale error highlights until a matching validation report arrives.


### Sub-template editing (Issue #248)

Settings → Templates → Add step → Type → Sub-template. Basic selects a saved template by name, with a search field and all pages of candidates. Edit template opens the referenced template. A modified draft offers Save and open, Discard and open, and Cancel; a failed save keeps the draft and displays the server message.

Template level does not offer a named inputs editor. Existing saved declarations remain available to legacy sub-template mappings. In a sub-template step, I/O starts with Additional inputs, where the caller selects parent artifacts as shared child materials, arranges their prompt order and edits each Prompt title. The editor offers `Original requirement · Turn input` (`OriginalRequirement`) and shows `Select Original requirement to read the task's initial request.` A legacy template with a declared source using that key shows the declared source instead. Current turn input is not a selectable value and reaches only the turn's starting execution. Legacy Input mapping follows Additional inputs when the referenced template has saved declarations. A child with no declared names still shows Additional inputs. StepResponse consumption and custom outputs follow the mapping. Advanced contains Join, Mode and Format retries. Transition supports Always or Conditional using the parent step’s formatted outputs; internal child artifacts remain private. Missing references and unavailable requests keep the existing selections, titles and mappings visible. Desktop and mobile use the same field order. Structured step input or title errors locate I/O.


### Transition history and sub-template outputs (Issue #249)

The Transition panel places a Conversation segmented control after To. Reuse / New selects the history used by its targets. END hides the control and clears its value. Sub-template rules support Conditional mode using their declared outputs. The I/O tab uses the existing output editor (format, update and consume); Advanced includes Format retries. Mobile transition buttons open the same Transition panel in the existing bottom sheet. Editing a sub-template uses the same I/O and Advanced forms on desktop and mobile.
