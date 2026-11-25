# 组件清单

这个文件列出设计稿里的 21 张组件定稿图。组件定稿图在 `components/` 目录下，文件名与本清单对应。

## 消息区组件（S2 任务执行台）

### C / Session Item（会话条目）— 236 × 54

侧栏里的一个会话条目。构成：状态圆点 + 标题行（标题 + 悬浮出现关闭 ×）+ 元信息行（服务商、分隔符、工作目录、时间）。状态圆点按颜色与形状区分：绿色 = 有活动（完成）、灰色 = 无活动、红色 = 失败；等待人工 = `warn` 色空心圆环 + 呼吸动画（2026-11-07 增补：与执行中同为橙色实心点时分不出来，用户会漏掉等交互的会话；圆环外径 10、边框 2、透明底，透明度 1 与 0.35 往返、周期 1.8 秒，系统减少动态效果时动画停、圆环保留）。用在 S2 侧栏会话列表。

（2026-11-11 元信息行首段增补（Issue #115）：模板模式会话没有会话级服务商（创建请求不带 provider 且 `default_provider` 只在创建时写入），首段回退显示该会话第一个 turn 的模板名（`first_template_name`，podium 列表接口新增字段）；两者都取不到时维持「—」占位。样式不变，不做图标或颜色区分，模板名与服务商名同字形同色。移动端首页会话列表与打开会话面板的历史行同口径。）

### C / Step Node（步骤节点）— 190 × 79

编排画布上的一个步骤节点。构成：类型图标 + 步骤名 + 入口标记（entry tag）、目标（target）、徽章行（两个徽章）。用在 S3.3 编排画布。

（2026-11-14 多 provider 候选增补：agent 节点在 providers 列表写法下，目标行显示第一家 provider（与 agent）后追加 ` ×N`（N = 候选总数，如 `Agent · kimi · plan ×3`）；单候选列表与旧格式不加标记。移动端画布节点执行者行同口径。目标行文字仍为 mono 小字，不新增徽章或颜色。画板 C-Step_Node 的定稿图待改板补画该形态后重导出。）

（2026-11-14 节点执行者行文案统一（随多 provider 候选改动的行为对齐登记）：桌面画布 human 节点的目标行从 `Human · manual input` 改为 `type: human`，与移动端既有文案一致（桌面 / 移动共用同一取值函数 stepTargetLine，前端组件测试锁定）；移动端画布的 loop_count_detector / for_each 节点此前错误地沿用 `type: human` 兜底，改为与桌面一致的 `Loop detector · <watch>` / `For each · <items>`。两个文案变化均不新增颜色或徽章。）

四种步骤保留相同的 190 × 79 外框和连接点位置。Agent 使用 `bg-panel`，目标行显示 Agent 与 provider；Human 在卡片上部使用 `bg-elevated`，目标行显示 Human；`loop_count_detector` 与 `for_each` 使用 `bg-inset` 主体和 `border-strong` 左边框，并分别显示 Loop detector / For each 和对应图标。选中态仍由 `accent` 描边表达。类型由文字、图标和填充区域共同区分；节点颜色不表达执行状态。小地图采用对应的整块、上下分区、左侧填充和列表横线形状。For each 的徽章显示 `has_item`，目标行显示所选列表。For each 的 Penpot 变体导出为 `components/C-Step_Node-For_Each.png`；其原画板沿用 190 × 75 的旧组件尺寸，运行界面按本段 190 × 79 规格实现。

（2026-11-09 画布连线改版（折线五段模型，取代本条前一段「画布交互增补」中的连线形态描述，视觉语言不变）：连线只有折线一种形态（圆角削角，不出现曲线）。逻辑结构五段：短1 → 折1 → 长(主干) → 折2 → 短2，d₁ + d₂ = 两连接点在法线轴上的位置差；绘制时共线段合并，同轴直线退化为一条直线。默认形态 = 点到点最佳路线（最多 5 段约束下弯数最少）：同轴直线、错开 Z 形（主干中位对称）、垂直组合 L 形、同侧组合 Z 形（两短桩沿公共法线伸出，主干默认走两锚点中间位置，两锚点同高时共线合并为直线 / Π 形；允许穿过节点，不避让不纠偏，用户自行调整；2026-11-11 Issue #131 起主干不再从外侧绕行——旧口径会越过目标线端所在竖线再折回，产出贴边 + 钩形折返）；双向 / 平行边默认重叠为直线，分离交给用户拖拽。连接点悬浮在节点边框外（hover / 选中节点时浮现）：出口连接点（out-*）是拖线入口，入口连接点（in-*）隐藏只做落点吸附（React Flow 按 connectionRadius 就近匹配）——拉线与选线分离在两个操作区域（Issue #100）；连线端点重连手柄只在连线选中后显示。连线 hover / 选中时出现拖拽手柄（蓝色小圆条，横段横条、竖段竖条），折1 / 长 / 折2 三个可拖段等价：拖任意一根 = 平移主干偏移 t（相对默认最佳路线位置），双击恢复当前连接点对下的默认形态（清段级折点、主干偏移归零，连接点对保留——2026-11-12 Issue #141 回退 Issue #131 的重选行为：连接点是用户数据，双击只清形态；原钩形根因是同向组合外侧绕行几何，主干中间位修复后保留连接点的规范形已是干净形态）；拖拽过程只在连线组件本地状态里算路径，松手一次性写回画布记录（不逐帧写受控数组——Issue #98 拖拽闪烁的治理口径，节点拖拽同理）。标签固定渲染在主干中点（最长绘制段中央），任何形态下都在线上。画布记录为 version 2，offset 字段语义 = 主干偏移；v1 记录（曲率弧线语义）读取时整体按无连线记录处理。连线可点选（选中描边加粗提亮），选中后右栏切到转移规则面板（三态第三态：模板设置 · Step 检查 · 转移规则），面板内直接编辑该规则（When / To / Max loops / Continue / Message，复用规则编辑表单），拖线建规则后自动选中弹面板；ROUTES 只读清单页签已整体删除（2026-11-10 Issue #110：连线可直接选中编辑后清单页签没有独有功能；Issue #97 阶段曾保留只读清单），该步骤出边规则一览 = 画布上从节点引出的连线，单条规则的编辑 / 删除唯一入口是转移规则面板；ADD STEP 为三项目录（STEP / ✓ END / ✕ FAILED），终态节点（END / FAILED 胶囊）为显式存在——由 ADD STEP 添加、可选中、可删除（有转移指向时二次确认），不再随规则自动出现或消失。设计依据：Wiki《模板画布连线形态与交互设计：折线五段模型（2026-11-09）》。）

（2026-11-09 连接点配色修订（Issue #101，用户反馈选中高亮框上的连接点认不出）：步骤节点与终态节点的四边中心连接点改为 accent 同色系——accent-soft 填充 + accent 描边，与节点选中高亮描边同一色系；不悬浮节点时仍隐藏，悬浮节点或节点选中时显示；鼠标压上连接点时直径 7 → 9 并叠加与选中框口径一致的 accent 柔光。）

（2026-11-11 画布连接点与连线形态修订（Issue #127 / #130 / #131，画布走查收尾）：① 边框连接点四边常显——悬浮 / 选中节点时四条边的中心连接点全部浮现，不再只显示有线端附着的边（用户会把没点的边当成没有连接点）；有线端附着的边改用 accent 实色填充区分（可按下抓取线端），没有线端的边保持 accent-soft 填充、按下无操作。② 节点拖动后自定义折点的端角自动对齐未移动端锚点（端角及与其同轴的相邻折点投影回锚点所在边中线），连线不出斜线；换连接点时旧折点清除、回到新连接点组合下的默认形态（旧口径「换边保留段级形态」在换边后无法保持正交，实测出斜线）。③ 终态节点盒宽收缩到药丸自然宽度（END 82 × 36、FAILED 108 × 36，取代等宽 190 外壳——等宽外壳把左右连接点推到药丸边缘外半个药丸宽处悬空），药丸 width:100% 撑满盒子，连接点 / 连线锚点 / 小地图块严格贴药丸边缘；已存画布记录不迁移，升级后终态药丸整体左移约半个盒宽差，拖一次即可归位。）

（2026-11-12 画布连线交互修订（Issue #139 / #141 / #142）：① 连线可拖段过滤微段——近对齐节点（亚像素错位的存量数据常见）在折1 / 折2 / 主干衔接处留下的不可见微段不再渲染拖拽手柄、不可抓取（MIN_DRAG_SEGMENT_LENGTH = 8px），消除「竖线上挂横杠手柄、拖拽方向提示错误」的形态；对向 / 同向路由对两锚点偏差小于 1px（NEAR_ALIGN_EPSILON）的收敛到公共中线，路线不再有微折角。② 节点重叠（目标锚点在源锚点行进反侧）时对向组合改走 L 形正交穿过（拐点 = 源锚点所在竖线与目标锚点所在横线的交点），不再产生方向反折的短线。③ 双击连线复位保留连接点对（见上条），不再按方位重选。④ 落点预览：换边拖拽中按就近边判定（与松手释放同一套规则）实时高亮将黏贴的边框连接点（放大 + accent 实色 + 外圈柔光）；拉新线时 React Flow 按进入 connectionRadius 的目标 handle 同步高亮对应侧边框连接点。）

（2026-11-12 连接点视觉状态机定稿（Issue #145，附四张示意图；取代 2026-11-11 修订 ① 的「四边常显」方案）：两类点定名——「连接意图点」= 节点四边中点外层悬浮点（拉新线入口），「连接点」= 压在边框中点上的点（表达 / 抓取已有连线端）。四态：① hover 节点——只显示四个意图点（半透明实心、无描边），边框点不出现；② 悬停意图点——该点放大为圆钮（实心 accent + 白色箭头图标 + crosshair 光标，箭头方向随所在边旋转），其余保持半透明；③ 选中连线——只亮这根线两端的连接点（起点实心 / 终点空心，样式区分），其余不显示；④ 拖动节点——被拖节点四边连接点全显（有线边的点实色加亮）、连线端点圆保持显示、意图点全部隐藏。#142 的落点预览高亮（pending 放大）叠加在连接点上，与状态机不冲突。）

（2026-11-12 拉新线释放落空兜底（Issue #144）：连线释放未吸附到任何连接点、但指针落在某个节点身体上时，按指针相对该节点矩形的就近边推导目标连接点补建规则（与换边拖拽的就近边判定同口径）——拖到节点上释放即可连线，不再静默丢线；落在空白画布上仍是取消，与主流节点编辑器一致。）

（2026-11-12 拖线显隐修订（Issue #147，用户口径）：拉新线拖拽进行中，只有 from 节点的意图点保持半透明展示（指针离开节点也不消失），目标及其余节点的意图点隐藏——拖线时目标节点只显示边框连接点（含落点预览），不再暗示「在目标上再拉新线」。同批：onConnectEnd 兜底的节点判定矩形外扩 24px（覆盖悬浮意图点的 18px 偏移），瞄准意图点释放不再静默丢线。）

（2026-11-13 折点路线端腿交互修订（Issue #177）：waypoint 路线的端腿（锚点 → 首末折点的两端绘制段）与折点对段同为可交互段——选中后渲染同款拖拽手柄（同微段过滤规则），按下端腿 = 在按下位置插入折点转段级拖拽（与 canonical 的「按下展开段级」同口径；端腿贴着锚点法线，语义是折弯不是平移），折点全部共线的退化路线按线体同样插点展开。手柄与标签同段避让：标签仍固定渲染在最长段中点，该段的手柄改挂段 30% 处，不再叠在标签文字上。同批 L 形主干拖拽修正（Issue #159）：两段正交 L 的拐点没有平移自由度，offset ≠ 0 时展开为三段正交 Z（拐点位移由中间段吸收），拖拽投影轴取合并主干腿的法向——连线不出斜线。）

（2026-11-13 连线路线按点编辑（Issue #180，取代上文关于五段上限、统一偏移和换连接点后重算路线的旧规则）：连接点固定在节点边框中点，转折点可以移动，线段只连接相邻两点；不限制转折点数量。每根可见线段的手柄沿该段的垂直方向移动。被拖线段的一端若是连接点，就在该端增加两个转折点，使原线段移动后仍保持原方向；两端均为连接点的直线拖动后产生四个转折点、五段线。拖动过程中按屏幕距离吸附到邻近线段或连接点所在的同向坐标，进入距离为 8px，离开距离为 12px。中间线段缩为零且相邻两段可以合并时，预览显示合并后的一段线：保留正在拖动的手柄及其拖动位置，隐藏另外两段的手柄；松手后才删除中间两个转折点，并重新确定手柄位置。拖动节点或已有连接点时，从移动的连接点起逐段调整转折点，整个过程保持水平或竖直，预览和松手后的路线完全一致。双击连线仍按当前连接点对恢复默认路线。画布保存为 version 3，记录转折点数组；旧版 version 2 记录可以读取。）

### C / Terminal Node（终态节点）— 82 × 36 / 108 × 36

编排画布上的 END（✓，accent 绿描边胶囊）/ FAILED（✕，err 红描边胶囊）节点，全部为入口连接点（只进不出）。盒宽 = 药丸自然宽度（2026-11-11 Issue #130，此前为等宽 190 外壳），药丸撑满盒子、连接点贴药丸边缘。显式存在：由 ADD STEP 菜单添加到画布、Delete 删除（仍有转移指向时弹确认——规则保留、运行不变、画布不再显示其连线）；点击 END 直达模板设置面板的 Final response 段。用在 S3.3 编排画布。

### C / Field Row（表单项行）— 264 × 46

设置类表单的一条字段行，堆叠布局：上方字段标签行（左标签 + 右侧短注记），下方控件（输入框、下拉或分段选择器）通栏填满。用在设置类表单（S3.3 步骤检查面板、模板设置抽屉、转移规则面板等），详细版式见 design-spec.md「设置类表单行」一节。

取值控件分工：字段的互斥取值（二选一、三选一）用分段选择器（Segmented），在控件行内等分；Tabs 只做页面级页签（如 S3.3 面板的 Basic / I/O / Advanced），不承担字段取值。

（2026-11-07 第二次修订：当日早些时候的「左标签 72 + 右控件」两列形态作废，统一改回「标签在上、控件在下」的堆叠形态——用户反馈堆叠更顺眼；定稿图待重出，以 GitLab Wiki《Template 页面重设计方案（2026-11-07）》为准。2026-11-11 第三次修订，Issue #121：标签行右侧短注记与控件下方长说明全部移除，Field 只剩标签 + 控件，组件收敛为共享 Field 实现——详见「模板编辑器右栏面板组件（S3.3）」一节的标题与字段规范。）

### C / Skin Preview（皮肤缩略预览）— 200 × 132

一张皮肤的缩略示意：迷你顶栏 + 迷你侧栏 + 迷你对话区 + 迷你输入框。用在 S3 设置中心外观页的皮肤卡。组件只消费 16 个皮肤变量——`data-skin` 传内置皮肤名取 tokens.css 的静态变量，传自定义皮肤 id（musical Issue #123）取运行时注入的同名变量，对自定义皮肤零改动可用。

### C / ToolCall Row（工具调用行）— 400 × 27

消息区一行工具调用：glyph 字符 + 名称 + 标题 + 分隔空白 + 耗时 + 折叠箭头。用在 S2 时间线。悬停行头 1.5 秒后下方弹多行 tooltip（bg-elevated 底、border-strong 描边，同全局 Tooltip 规范）：id（tool_call_id）+ started（开始时间）+ duration（耗时；在途显示 running…）——2026-11-04 用户反馈定稿，行头本身只放耗时，调用 id 与开始时间只在 tooltip 呈现。

（2026-11-15 根外目标可点增补（Issue #232）：文件类动作（read / write / edit / delete / move）的目标路径在 turn workdir 之外时（典型如 `$HOME/.agents/tmp/` 下的临时产物），行头路径同样渲染为可点链接（toolFileLink 同款：正文同色浅下划线），点击打开文件查看抽屉、以文件所在目录为浏览根（取数走 podium api.md §13.6，chip 显示该目录，不能向上一级）；行上显示绝对路径。右栏 FILES 行的根外条目同口径：可点、显示绝对路径、文字保留弱化色区分根内外。另新增**正文文件路径链接**形态：agent 正文（think / message / 最终回复）markdown 里指向服务器文件的链接（`/` 绝对、`~` 家目录、`file://` 本地写法）渲染为文件链接——颜色与正文链接同源（`--info`）+ 常显浅下划线（55% 透明度）、hover 提亮下划线，键盘可点（role=button + Enter/Space）；URL / glob / shell 元字符路径按可信度过滤不渲染为链接，用户消息与抽屉内预览不接此形态。Penpot 画板待补画上述形态后重导出。）

### C / Thinking Row（推理块行）— 400 × 25

消息区一行推理块：标签 + 分隔空白 + 说明文字 + 折叠箭头。用在 S2 时间线。

### C / Artifact Row（产物行）— 400 × 26

消息区一行产物：文件图标 + 产物文字 + 分隔空白 + 下载图标。用在 S2 时间线。

### C / Queue Row（排队条目行）— 700 × 28

输入区上方排队列表的一行：抓手图标 + 序号 + 文字 + 附件标记 + 立即执行 ▶ + 编辑 ✎ + 删除 ✕。用在 S2 队列。

### C / Msg User（用户消息）— 760 × 49

用户发送的消息行。用在 S2 消息区。附件 resource_link 块：图片附件（扩展名识别）渲染为可点击缩略图（高 88、圆角 3、描边 subtle，hover 描边加深；字节走 GET …/attachments/{name}），点击打开文件查看抽屉以图片预览——2026-11-04 用户反馈定稿；非图片附件维持 📎 chip 不可点。

### C / Human Banner（人工请求横幅）— 三形态（Issue #204，2026-11-14）

等待人工输入时的横幅：warn 描边（人工请求语义），头部（手掌图标 + 类型 + 步骤 + wait_kind 注记）、标题、inputs 快照块（声明等待的待确认内容）。按等待类型分三种形态（提交体二选一协议：enum 步骤只交 `{verdict}`，默认步骤只交 `{text}`）：

- **agent_question（agent 提问）**：选项按钮（选项带说明时两行呈现）+ 选项行行尾 DECLINE 拒绝按钮（选项给不出拒绝出路时的唯一拒绝通路，如 ExitPlanMode 只发一个 Approve；`err` 色文字、描边与选项相同）+ 底部输入行（选填补充说明 / 自由回答，Issue #69：kind=question 带 SUBMIT 与 "Type a custom answer, or pick an option…" placeholder；授权类只有 "Add a note (optional)…"）+ INTERRUPT；多问题形态逐问选项作答。老服务端缺请求原文时退化为纯文本自由回答壳。
- **declared · verdict（enum 步骤，C-Human_Banner-Declared_Verdict 760 × 167）**：标题 + inputs 快照 + 选项按钮**点选即提交** `{verdict}`（n 选 1，无文本输入——协议下 enum 步骤不收 text）；无 DECLINE、无 INTERRUPT（取消走主输入区 STOP，此形态主输入区不被接管）。
- **declared · input（默认步骤，C-Human_Banner-Declared_Input 760 × 154）**：**只读信息条**——标题 + inputs 快照 + 提示行「请在下方输入区提交应答」（Inter Tight 11 / text-secondary）；提交入口在主输入区（见 C / Composer · Human Takeover）。老服务端缺请求原文同此形态。

用在 S2 消息区 waiting_human 状态。

### C / Composer · Human Takeover（输入区接管形态）— 800 × 158（Issue #204）

declared · input 形态等待期间，S2 主输入区整体切换为「人工步骤应答」输入（同一 Composer 组件按等待状态切换）：选择框行全部禁用（模板态为 TEMPLATE + AUTO CHOOSE 两框、单一模式五框；值保留、行不消失）；附件行与 📎 / 🎤 隐藏（排队消息草稿冻结不动，等待结束后原样恢复）；共享输入盒（PromptInput，三行默认高、自动长高）承载应答文本，placeholder "Type your input… ⏎ submit · ⇧⏎ newline"；右下按钮槽变 `[INTERRUPT][SUBMIT]`——INTERRUPT（err 色描边文字按钮，取消整轮，补回被 SUBMIT 占掉的 STOP 通路）+ SUBMIT（88 × 29 定宽、实心 accent 同 SEND 激活态，文本非空才可用）。接管随 job 状态帧出现与撤除，激活时焦点自动送进输入盒。verdict 形态不接管（点选在横幅内一步完成）。定稿图 C-Composer-Human_Takeover。

### C / Subagent Group Row（子代理分组行）— 760 × 32（收起态）

时间线里一个子代理的分组行，把该子代理的工具调用和消息收在一组，默认收起。构成（收起态头部）：折叠箭头 + 子代理名 + 概要 + 工具调用数 + 进行中状态点（仅运行中显示）+ 折叠箭头。整组收进 `bg-inset` 圆角面板（r3）与主时间线做底色分层，组内 `bg-panel` 工具行在凹槽底上自然浮起一级；左缘 2px 竖线做归属 indicator，进行中 `accent`、已完成降 `border-strong`（避免常驻 accent 与 turn 选中态打架）。定稿图从上到下四个状态：收起（进行中）、收起（已完成，无状态点，计数带总耗时）、展开（头部 + 组内工具行、推理行、助手正文，行组件与主时间线同款）、说明行（704 × 26，提供者不提供子代理内部过程时，在该轮 spawn_subagent 工具行展开区显示的说明文字）。用在 S2 时间线。（2026-11-04 改版：面板 + 左缘线，此前仅有 16px 缩进、与主时间线区分不足）

### C / Job Section Header（job 分段头）— 800 × 28

时间线里一个 job 的分段头。时间线改为事件流模型后，job 不再是包着消息的卡片，而是一个按开始时间插进时间轴的分段标记：分段头之后、下一个分段头之前的条目就属于这个 job。构成：折叠箭头 + JOB 芯片（`accent-soft` 底、`accent` 字）+ 目标（provider · agent）+ 分隔线 + 状态文字 + 折叠箭头。收起态额外显示事件计数（如「· 4 events」），进行中显示状态点。分段头可以带一条错误附属行（800 × 26，`err` 12% 透明度底色，错误编号与提示文字），紧跟在分段头下方，用来呈现这个 job 的失败信息。定稿图从上到下三个状态：展开（已完成）、收起（进行中，含事件计数）、错误附属行。用在 S2 时间线（多 job 的编排轮次；单 job 的直接对话轮次不渲染分段头）。

（2026-11-14 多 provider 候选增补：agent 步骤切换 provider 后的每次尝试是独立 job 行（各自的分段头、消息与用量），分段头的目标段即该次尝试的实际 provider；JOB 芯片在尝试序号 ≥ 2 时追加 ` · a{n}`（与 iteration 的 ` · i{n}` 同口径，第 1 次尝试不标）。画板 C-Job_Section_Header 定稿图待改板补画该形态后重导出。）

旧版 JobCard 形态（job 卡包着 thinking / 正文 / 错误盒 / VERDICT）已废弃：消息事件是时间轴上的平级条目，按顺序平铺，不再套卡片容器。

### C / Human Request Row（提问记录行）— 760 × 123（等待态）

时间线里一条代理提问的记录行，只做呈现，不接收输入；提交应答仍走人工请求横幅（横幅是唯一的操作入口）。数据来自已持久化的人工请求事件，turn 结束后仍可回看。构成：手掌图标 + `HUMAN REQUEST · 类型` 标签 + 请求编号 + 结局标记 + 标题 + 描述 + 选项文字（静态展示，不是按钮）。等待中显示警示色描边，并附提示文字“请在上方横幅中提交应答，此处仅做记录”。定稿图从上到下四个状态：等待应答（760 × 123）、已回答、已拒绝、已取消（各 760 × 104）。用在 S2 时间线。

### C / Scroll To Bottom Button（回到底部按钮）— 32 × 32

消息视口右下角的浮动按钮，上翻阅读后一键回到最新内容（2026-11-07 用户反馈定稿：消息区不便直接回底）。构成：32 圆底（`bg-elevated`、`radius-pill`）+ arrow-down 图标 16（`text-dim`，hover `text-secondary`，与图标按钮四态同口径）；绝对定位于消息视口右下（右 16 / 下 16），浮在内容之上不挤压布局，不加阴影（只用底色分层）。显隐：距底 ≥40px 显示、回到底部隐藏（阈值与贴底跟随判定同口径，「按钮消失 ⇔ 已贴底跟随」），150ms `opacity` 淡入淡出（同滚动条淡入淡出口径），打开会话的首次呈现直接显示不播淡入；显隐用 class 切换而非整体卸载（卸载瞬间元素即消失，做不出淡出），隐藏时关 pointer-events 防止透明按钮挡住点击。动作：点击平滑滚到内容末尾并恢复贴底跟随（后续新输出继续自动滚动）。用在 S2 消息区（Web 与移动端消息流同一组件，移动端自动生效）。

## 品牌组件

### C / Logo Conductor（主 Logo）— 400 × 400

完整 Logo 主稿，展示用。

### C / Logo Mark 17（顶栏图标）— 17 × 17

顶栏用的 Logo 图标。

### C / Logo Mark 40（空态图标）— 40 × 40

空状态页用的 Logo 图标。

注意（来自 S0 设计原则）：组件实例不支持缩放渲染，必须按目标尺寸出原生组件；Logo 图标颜色取 `accent`，随皮肤变化。

### C / Favicon（标签页图标）

浏览器标签页、书签、收藏用的图标，图形取 Logo Mark（指挥家），与页面内 Logo 保持一致：

- 图形：取 Logo Mark 组件的原生盒子，整体等比缩放到目标画布（宽和高按同一比例缩，不单独拉伸某个方向；盒内图形的相对位置不变）。
- 颜色：图形取 `accent`，背景取 `bg-base`，随皮肤（terminal / phantom / paper）变化。
- 文件是静态的，只能选一套皮肤：用默认皮肤 terminal（图形 `#4AFF8A`，背景 `#0A0E0A`）。换肤只影响页面内 Logo，不影响 favicon。
- 形状：圆角方块，圆角半径取 `radius-icon`（边长的 22.5%，见 design-tokens.md 圆角一节）；标签页用版本圆角外透明，`apple-touch-icon`（180 × 180）用满幅不透明方块（系统自己裁圆角）。
- 尺寸：`favicon.ico` 内含 16 / 32 / 48 三档 PNG；16px 小档用 Logo Mark 17（小尺寸原生档）渲染，32 / 48 用 Logo Mark 40；`favicon-180.png` 给现代浏览器和苹果收藏用。
- 生成与再生成：生成脚本 `musical/frontend/scripts/generate-favicon.mjs`（已入库），在 `musical/frontend/` 下执行 `npm run favicon` 即可按上述规范重新生成。重新生成后 `npm run build` 会把 `public/` 下的新图标同步到 `src/conductor/musical/` 构建产物目录（产物不入库，打包 / 发版前现场构建即可带上新图标）。脚本用无头浏览器渲染组件出图，并自检每一档的图形包围盒与组件原生位置等比一致（任一边偏差超过 1.5px 就报错退出）；中间产物不写入版本库。

## 编辑器组件

### C / List Editor（列表编辑器）— 320 × 85

列表值编辑器：条目行 + 新增行。五种状态（静态、行悬浮、点击值进入编辑、底部新增行、拖拽排序）见 S3.3.3 定稿图。用在 S3.3 步骤检查面板的列表和枚举值编辑。

### C / Additional Input Item — 720 × 500

附加输入条目的状态画板使用 320 × 150 参考条目。条目在步骤检查面板内填满可用宽度，窄面板保持相同的字段顺序和 150px 最小高度；来源 key、标题或错误文案换行时，条目随内容增高，不截断文字，也不覆盖后续条目。条目依次显示序号、拖动手柄、上移、下移、删除、Source、Prompt title 和最终标题预览。Source 第一行显示易读的产物名称，第二行显示完整 key。首项的上移按钮和末项的下移按钮使用 disabled 样式；键盘用户可以通过移动按钮完成与拖动相同的排序操作。

Prompt title 未填写时，输入框只显示 `Add a descriptive title` placeholder，不把来源 key 当成输入值；预览使用来源 key，并显示 `Using artifact name. Add a descriptive title.`。保存错误使用 `err` 描边和服务端错误文案。预览显示最终传入 prompt 的标题文本，ASCII 标点带反斜杠转义。定稿图为 [C-Additional_Input_Item.png](components/C-Additional_Input_Item.png)。

## 模板编辑器右栏面板组件（S3.3）

（2026-11-11 增补，Issue #121 / #122：右栏三面板集中改版的版式基准；S3.3 / S3.3.1 / S3.3.2 定稿图待 Penpot 回流，回流前以本节规格 + 偏差清单 visual/calibration/issue121 为准。）

### 面板骨架（Panel Shell）— 296 宽

右栏三个面板（Template level / Step Info / Transition）共用同一外壳，标题固定、内容区可滚动。标题为句式写法（body 11 600，text-secondary），面板底色 bg-panel + 左缘 border-subtle 分隔线，侧边距统一 20。Step Info 的 footer 放 Delete step；Transition 的删除操作属于单个分支，放在对应分支框的右上角菜单里，不显示删除 footer。副头插槽放页签行（步骤面板 Basic / I/O / Advanced），与标题一样固定不随内容滚动。

### 协议 v4 的 Transition 面板与 I/O 页签（2026-11-12，GitLab #151）

Transition 面板 = 选中步骤的**规则表**（保留与画布连线双向联动）：规则按声明序平铺为 if / else if / … / else 段（else = otherwise 规则，唯一、居末）；每条规则的条件区是 routingCondition 行列表——每行 = 条目选择器（只列本步骤声明的非 object 条目；detector 步骤只列内置布尔条目 loop，值用 true/false 二选一）+ 操作符（按条目类型定死：enum → match/in；number/boolean/string → match/in；list → contains/contains_any）+ 取值控件（enum 用枚举域 chips、清单操作符用清单编辑器、boolean 用二选一）+ 行删除；「+ 加条件」追加行 = AND 合取，多条同目标且不带 continue 的规则给「仅首条可达」提示。无条件规则（when: true）= 整表仅此一条（Always 模式），不渲染运算符与取值控件；切换到 Conditional 时首条规则条件置空待填。条件行宽度口径（2026-11-13，Issue #175）：条目选择器与取值控件弹性等分剩余宽度，操作符下拉取最短固定宽度（48px，只容单符号 + 下拉箭头；操作符折叠态只显示符号 = ∈ ∋ ∩，Issue #157）。

I/O 页签 Outputs 区首行显示 StepResponse 与 builtin 标识，名称、string 格式及 overwrite 固定，不可删除；其下 Consume 字段使用共享 Field / Segmented，always / once 二选一，默认 always。自定义输出配置保持独立。detector 只有 Basic 页签，在 Limit 后显示 StepResponse consume 字段，不新增 I/O 页签，loop 布尔条目不可配置。Inputs 与 Final response 选择器继续使用 StepResponse 显示名。Format 下拉不含 origin，human 自定义输出只允许 enum，无 via 控件，模板设置无 Deliverables 区。

Outputs 区的 StepResponse 标题行与 Consume 字段放进同一个外框，外框与自定义输出条目一致。Transition 的每个分支框右上角显示更多操作按钮，点击后打开菜单；当前菜单只有 Delete branch，删除按钮只删除所在分支。点击框的其他位置仍选中该分支。

### 标题与字段规范

面板标题不再使用步骤名 / 全大写规则名：三个面板固定为 "Template level" / "Step Info" / "Transition"。字段行沿用堆叠版式（标签在上、控件在下，共享 Field 组件；标签 body 11 text-dim）；步骤面板不再分 Step / Target 区块标题，字段平铺。界面文字一律 body 字体（mono 只留给代码与数据值：输入框 / 下拉 / 列表编辑器里的值、chip 上的产物 key 与步骤 id、画布连线标签与节点名）。字段不携带注释文字：标签行右侧短注记与控件下方长说明全部移除（取值范围约束由控件 placeholder 与服务端校验承担）；功能性空态提示（如产物无可选项的引导语）保留。

### Chip 移除标识（×）

选中态 chip 的行尾可选 ×（12 圆形热区，行负边距贴近文字；点 × 只移除，阻止冒泡不触发主体切换；主体点击行为保持原样）。用于步骤面板 Inputs 已选产物、转移面板 To 已选目标。× 不改变 chip 三态规范（S0.3），仅在 selected 且可移除时渲染。

### Follow-up prompts 区（human 步骤 Basic 页签，2026-11-18）

human 步骤的按选项补充输入区。显示条件：步骤类型 human 且唯一的 enum 输出条目存在；位于 Default value 之后。

- **Follow-up prompts**：每个 enum 值占一行，左侧为只读 value chip，右侧为对应提示输入框（34 高，占位 "No follow-up input"）。非空提示写入 `input_prompts[value]`；空提示表示该选项单段完成。
- enum 值改名或调整顺序时，先按值保留提示，再按原位置迁移仍未匹配的提示；删除值时删除对应提示。

定稿见 S3.3.12：同时展示桌面和移动端逐选项提示、字段定位、保存冲突弹窗与重试状态。

### To 目标选择器（下拉添加 + 已选 chips）

转移规则的目标选择：Select 下拉列出全部候选（未选中的步骤 + END / FAILED 终态，占位文案 "add target…"），选中即添加；已选目标以 chips 呈现（带 × 移除）。步骤目标可多选（协议 to.ids 为列表）；END / FAILED 是排他终态目标，进同一下拉、选中后不再出现，切换目标类型直接在下拉里另选。替代原「全量步骤 chips 平铺多选」形态——复杂模板下平铺不可扩展（Issue #121 第 13 条）。

### Providers 候选区（agent 步骤 Basic 页签，2026-11-14）

agent 步骤的多 provider 候选列表（按顺序执行，第一家失败切下一家）。两种写法互斥：

- **旧单候选格式**：界面维持原有 Provider / Agent / Thought / Model 四个平铺 Field，其后追加 Add provider 入口（公共 Button ghost 形态，与 Add output 同款，通栏占满）；未加行时继续按旧格式保存。
- **列表写法**（点 Add provider 加第二行起）：区块标题 "Providers · N"（复用 sectionTitle 版式）+ 每个候选一张卡片（结构与 outputs 条目卡片一致：通栏、`border-subtle` 描边、r4、内堆叠字段行、间距 8）。卡片头行 = grip（拖拽调优先级，同 ListEditor 的 grip 手感）+ `candidate N`（body 10 text-secondary）+ 首行 `default` 标记（body 10 700 accent 字，随皮肤）+ 行尾删除图标按钮（11px trash-2，与 outputs 条目删除同款）。卡片内字段：Provider（通栏）+ Agent / Thought（pair 两列等分，同 Min / max 版式）+ Model（通栏）；换某行 provider 清空该行其余三项（Issue #209 口径逐行生效）。Add provider 追加空候选行（provider 占位 required）。

数据写法：列表写法序列化只写 `providers`（每项只有 provider 必填，agent / model / thought_level 有值才写键），不再写四个单字段——与 podium 写入校验的互斥规则一致（服务端保存校验兜底形状合法性）。

行删除到零：把最后一个候选也删掉时，面板回到旧单候选格式（四个平铺字段），序列化恢复按四个单字段写——切列表前的旧值仍在字段里，删除全部候选 = 取消列表写法、回到切之前的单候选值（数据不丢；这是既定的回退行为，不是丢数据）。

**画板定稿图待改板重导出**（S3.3.1 基准图本轮未更新——Penpot 改板排期后重出；新增形态不触既有基准图：旧格式界面除 Add provider 按钮外零变化）。

### Reset Loop Count 开关（2026-11-13，GitLab #158）

转移规则段内、On Match Action 之后的分段开关（Off / On，共享 Field 行版式，标签 "Reset Loop Count"）：声明计数重置（进入被探测步骤的转移宣告新一轮循环，协议见 templates.md §4.4）。仅当规则满足全部条件时渲染——目标是单个步骤、该步骤是至少一个 loop_count_detector 的 watch、规则未声明 continue；其余形态不渲染（与服务端校验同口径，不做禁用 + 提示形态）。目标或 continue 变更导致不再满足时自动清除已勾选的 reset，避免保存被拒。

### 顶栏按钮（ADD STEP / SAVE）

几何对齐消息区 SEND 规格：高 29、圆角 radius-ctl、mono 10.5 700、字距 1px，宽度按内容自适应（SEND 的 88 定宽是单槽变形按钮的专属约束，不照搬）。配色语义沿用公共 Button 变体：SAVE primary（accent 实心 / 禁用 bg-inset）、ADD STEP ghost（描边）。

## C / Input Detail Drawer（模板步骤输入详情抽屉）— 720 宽

时间线上模板步骤 job 行点 `View prompt` 后打开的只读抽屉（2026-11-15 定稿，模板执行可见性；定稿图 [C-Input_Detail_Drawer.png](components/C-Input_Detail_Drawer.png) 一图含十一种形态，自上而下）。抽屉贴时间线右栏右缘，宽 720；顶部 header（标题 `步骤类型 · 步骤名 · 标识` + 右上关闭 ×，高 48，`bg-elevated` 底；formatter 抽屉的标识 = job_id，其余步骤为 `a{尝试序号}`），其下 OVERVIEW / INPUT 页签行（高 36，当前页签 accent 下划线），正文随步骤类型与数据状态变化：

| 形态 | header 标题 | 正文 |
|---|---|---|
| agent 已记录（Formatter 示例） | `Formatter · review · jb_01m7f3h2k4m6p8q0r2t4v6x8z`（标题末段 = job_id，区分同一步骤的不同 formatter job） | Initial input / Repair 1 / Repair 2 页签胶囊 + `◆ Dispatch attempted · repair 1 of 2` 记录条 + 等宽 prompt 正文（注入的提交令牌与服务器地址一律显示 `[redacted]`）+ `Attachments · plan.md` 与 `[redacted] hides the submit credential and the server address` 说明行 |
| agent legacy 回退（无逐条记录） | `Agent · run · a1` | `◆ Historical input · completeness: text only` 横幅（warn 底）+ `Initial input · from job columns` + Corrections 编号列表 |
| for each 未记录 | `For each · each · a1` | 单行 `Input was not recorded.`（text-dim） |
| 输入未就绪 | `Agent · run · a1` | `Input is not ready.`（text-dim）+ 次行 `The prompt appears here once the step dispatches.`（text-dim） |
| 执行记录加载失败 | `Agent · run · a1` | `Could not load input.`（text-dim）+ 次行 `Retry`（accent 文字操作，重新拉取执行记录） |
| human 问答 | `Human · verdict · a2` | `Request and response` 小节（text-dim）+ 提问 `Publish now or hold the release?`（text-primary）+ 回答 `Publish now.`（text-primary）+ 元信息 `Answered · from input`（text-dim） |
| builtin 输入与结果 | `Loop count detector · count · a3` | `Inputs and result` 小节（text-dim）+ `expect · 3 turns` / `reached · 3 turns`（text-dim）+ 结果行 `3 / 3 · reached`（text-primary；示例数字与实际计数一致—— reached 即次数达到 limit） |
| 移动端全屏 | `Human · verdict · a2` | 390 宽全屏形态，内容与 human 问答一致（提问与回答 text-primary）；关闭 × 位于 x≈356 |
| human 两段式问答 | `Human · continue · a2` | `Request and response` 小节 + 第一段问答 `Publish now or hold the release?` → `Publish now.` + 次段标签 `Phase 2 · text`（text-dim）+ 第二段问答 `Any notes for the next step?` → `Keep the retry short.`（text-primary）+ 元信息 `Answered · from input` |
| agent provider 切换 | `Agent · code · a2` | `← Previous attempt · jb_01m7f3g9w2k4m6p8q0r2t4v6x8y`（accent 链接，经 previous_job_id 跳转该 agent 步骤前一次尝试的 job；与本图 formatter 抽屉展示的 formatter job 不同）+ `◆ Dispatch attempted · attempt 1 of 1` + prompt 首行 `Review the login flow and summarize the failures`（text-primary）+ 元信息 `Provider · kimi · switched from opencode` |
| human 并行等待 | `Human · continue · a2` | `Waiting for input · 2 branches`（text-dim）+ 提问 `Publish now or hold the release?`（text-primary）+ 元信息 `Asked · 14:02:11`（text-dim）+ `Answer target · branch 1 · fix docs`（accent，本抽屉的回答目标 job）+ `Also waiting · branch 2 · rewrite tests`（text-dim，第二个等待作业）；两个分支同时等待时各自抽屉都列出全部等待作业并以其 accent 目标行区分回答归属 |

正文文字一律 mono 10–11px：header 标题、human 提问与回答、builtin 结果行、provider 切换的 prompt 首行用 `text-primary`（#D8E6D8）；状态行、小节标签与元信息用 `text-dim`（#54684F）；`Retry`、`← Previous attempt` 与记录条前缀 `◆` 用 accent（#4AFF8A）。Dispatch attempted / Historical input 横幅共用 accent / warn 语义色，不新增色彩。

时间线 Formatter 行（`⌞ JOB #n … · View prompt`）在 390 宽（移动端）下的换行形态见看板末尾的 `C / Input Detail Drawer · Mobile formatter row` 段：行内容在窄屏内换行后 `View prompt` 保持可见；换行后的行间距取间距变量 `--space-6`。

## 交互组件

### C / Confirm Modal（危险确认弹窗）

危险操作二次确认弹窗（2026-11-09 用户定稿，Issue #87，替代原「行内变小确认框」形态；定稿图待 Penpot 回流，暂以本条目规格为准）：复用 Modal 三段结构——标题（操作名，mono 12 700 全大写）+ 正文一句后果说明（body 字体）+ 底部右对齐两按钮（Cancel = ghost、确认 = danger）。Esc 与点遮罩 = 取消；确认按钮不抢焦点，避免误按 Enter 直接执行。用于 S3.1 服务器卡 🗑（DELETE SERVER）、S3.2 模板行 🗑（DELETE TEMPLATE）、S3.3 步骤检查器 Delete step（DELETE STEP）；开发态控件库 /#/_dev/controls 有演示。

### Template import wizard

S3.2 的导入向导复用 Modal、Select、Button、IconButton 与 ScrollViewport。桌面弹窗
使用三段结构：标题 `Import template`；中间为固定的文件与进度头、可滚动内容；底部为
固定操作区。provider 页的按钮顺序为 Back、弹性空隙、Cancel、Next；确认页把 Next
替换为 Import。Back 在第一页重新打开文件选择器，在后续页返回上一项；返回时保留已选值。

进度头从左到右显示文件名、`Target server · <name>` 与 `Provider n of m`；确认页显示
`Review`。进度条只表达当前页位置。步骤标题为
`Choose providers for step “<step id>”`，formatter 标题为
`Choose a provider for the template formatter`。候选卡按原顺序显示序号、SOURCE、
TARGET PROVIDER、MATCHED 状态、移除按钮与覆盖值说明；只有多候选时显示移除按钮。

内容区支持以下状态，并在当前步骤内直接显示，不打开第二个弹窗：

- metadata：Loading、Could not load providers + Retry、Collecting + Retry、
  `<n> providers available`、No providers available + Retry + Refresh providers；
- 文件错误：文件名、通用错误标题、JSON 字段路径、具体错误、Choose another file；
- 选择错误：未完成、重复 provider、已选 provider 失效；
- 确认：Validating、验证读取失败 + Retry、errors、warnings、验证通过、重名、
  保存失败与传输结果不明确。

Next 只在当前页的必选 provider 全部有效且没有重复时启用。Import 只在 provider 仍可用、
校验结果对应当前名称、errors 为空且没有重名错误时启用。传输结果不明确时只启用相同请求的
Import 重试。弹窗打开后焦点限制在其中；409 重名把焦点移到 Template name；关闭后焦点回到
启动按钮。窄屏保持 footer 可见，内容只在 ScrollViewport 内纵向滚动。

## S3.7 Statistics 图表组件（work item #292）

S3.7 使用同一组统计图表组件替换旧 provider token 环形占比图和每个 provider 五行 token
条形图。页面的主定稿图是 `screens/S3.7-settings-statistics.png`，状态图是
`screens/S3.7.1-statistics-states.png`。所有面板使用 `bg-panel`、`radius-page` 和现有字体、
颜色、间距变量；页面滚动由 Settings 内容区的 `ScrollViewport` 负责，图表和 provider 列表不
增加内部纵向滚动容器。

### Statistics summary cards — 四张等宽卡片 × 96 高

依次显示 Total tokens、Tasks、Median task time、P95 task time。Total tokens 显示已确认用量的
任务数与窗口任务数；两张耗时卡显示完整计时样本数；Tasks 显示成功任务占窗口任务总数的百分比，
窗口没有任务时显示 `No tasks`。缩写数值保留可读单位，完整 token 整数或毫秒值通过 title 提供。没有已确认
数据时显示 `—`，真实完整零值显示 `0`。

### Statistics chart panel — 主图通用面板 × 256 高

标题行由图名、可选筛选控件和 `Data table` 组成；图例、单位、UTC 日期、提示和空状态都在同一
面板内。Token trend 与 Task time trend 占网格两份宽度，Time breakdown 与 Duration
distribution 占一份宽度。内容宽度小于 960 时四个面板改为单列；小于 640 时页面缩小左右内边距，
摘要卡仍保持每行两张。

每张图表的可操作柱或明细行使用同一套操作：鼠标悬停、键盘焦点或触屏点选显示精确值；Tab
进入图表，左右方向键移动到相邻项目，Esc 清除高亮。键盘焦点使用 `border-strong`；触屏再次点选
同一项目取消。`Data table` 展开当前图表的数据，展开时面板在主网格内占满一行，图形保留在表格
上方，数据表在其下方显示。

### Token trend — 五类 token 每日堆叠柱

五类顺序固定为 Input、Cache read、Cache write、Output、Reasoning，颜色依次为 `accent`、
`info`、`text-secondary`、`ok`、`warn`；说明文字明确 Input 是不含 cache read 的输入。Y 轴从 0
开始，所有分段按真实数量绘制，不给小值增加宽度或高度。provider 选择只改变此图；30d + All
providers 时可切换 Daily 和 Last 7 days。日期高亮与 Task time trend、Activity 共用。

### Time breakdown — 单条耗时组成与三行明细

使用一个 100% 水平堆叠条显示 Agent execution、Tool calls、Wait for human，颜色固定为
`accent`、`info`、`warn`。条形图下方三行显示总时长和一位小数百分比，百分比使用最大余数法，
显示合计为 100.0%；图形仍按原始毫秒值绘制。选择一个组成时，其他组成降低透明度，并同步高亮
Task time trend 的相同组成；选择不改变统计样本。

### Task time trend — 每日平均耗时堆叠柱 + P95 虚线

每天的柱由 agent、tool、human 平均耗时组成，三段相加等于当天平均任务耗时；P95 使用同一 Y 轴
的细虚线。没有完整样本的日期不绘制 P95 连线，不把缺失日期当成 0。提示显示平均总耗时、三个
组成、P50、P95 和样本数。日期与 Token trend、Activity 共用，组成与 Time breakdown 共用。

### Duration distribution — 固定区间直方图

Total、Tool、Human、Agent 四个按钮切换当前直方图；Total 使用 `text-secondary`，其余沿用对应
耗时颜色。第一柱 `No time` 单独表示 0 值样本，其余柱使用服务端固定区间；标题行显示当前类型的
P50 和 P95。柱提示显示区间、任务数与样本百分比，不提供拖动选择范围。

### Provider usage — 每个 provider 一条堆叠条

provider 按 total 从高到低排列，共用绝对数量刻度；每行包含 provider 名、五类 token 堆叠条、
总量和全局占比。点击或键盘展开后显示五项精确数值。默认显示前 5 行，`Show all N` 展开其余行，
`Show first 5` 恢复前 5 行；所有行继续使用页面滚动。来源不明的完整用量保留为 `unknown`。

### Activity — 每日任务柱与窗口摘要

小型每日任务柱与两张趋势图共用日期高亮；旁边使用文字列出任务结果、job 数、formatter job 数
和当前会话数，末尾显示 Live 或 Idle。结果不使用同色分段条。Activity 的 `Data table` 展开每日
任务数；展开时保留每日任务柱和摘要文字，数据表显示在其下方。

### 更新与空状态

服务器或 7d / 30d 改变时，所有摘要和图表使用同一响应更新。首次加载显示固定区域内的加载状态；
已有数据更新时保留当前图表并显示 Updating。更新失败保留上次数据、更新时间和 Retry。页面不可见
时停止 30 秒更新，重新可见时再次请求。空状态分别使用 `No reported data`、`No timing samples`、
`No tasks`、`No time recorded` 和 `No verified usage`，不能把缺失值显示成 0。

## 设置扩展配置控件（S3.8）

S3.8 扩展配置页新增的控件，定稿见 S3.8 / S3.8.1 两张定稿图（2026-11-07 Issue #65 返工后待 Penpot 回流重出；原 S3.8.2 自定义 Agent 抽屉随功能移除作废）。全部复用既有 tokens（颜色、字号、圆角、间距均取自 design-tokens.md，没有新增值）；除「启用开关」外均为既有控件的尺寸 / 形态变体，不单独出组件定稿图。

### 启用开关（ENABLED 开关）— 24 × 14

条目级暂停 / 启用开关，用于 MCP 服务器列表行与编辑抽屉。开启态：`accent` 底胶囊（r7）+ `bg-base` 圆形滑块（10 × 10，靠右）；关闭态：`bg-inset` 底 + `border-subtle` 描边 + `text-dim` 滑块（靠左）。语义 = 条目级 `enabled`：关闭后该条目退出本轮同步 manifest 且豁免差集删除（目标文件保留上次写入不动），不是删除。

### 值页签组（base + provider 覆盖页签）

MCP 编辑抽屉（S3.8.1）承载「按 provider 覆盖」机制的控件：一个 base 页签 + 每个 provider 一个覆盖页签（opencode / kimi / zcode）。页签样式复用 chip 形态（active = `accent-soft` 底 + `accent` 描边 + `accent` 字 700；inactive = `border-subtle` 描边 + `text-secondary` 字）。语义：页签即值，给出的值完整生效，不与其他页签合并；无 base 页签时仅列出的覆盖页签生效；删除某覆盖页签 = 该家退出分发范围。

### 键值对编辑器（headers / env）— 308 宽

List Editor 的两列变体：行内左列键名（`text-primary`）、右列值（`text-secondary`），行尾悬浮 ✕ 删除；新增行占位文案 `key : value ⏎ add…`。用于 MCP 抽屉的 headers（HTTP 形态）与 env（STDIO 形态）。行尺寸同 List Editor（25 高，`bg-inset` 底，r3，`border-subtle` 描边）。

### 类型徽章（TYPE 徽章）— 高 16

MCP 列表行的 stdio / http 类型标识：`bg-elevated` 底、`border-subtle` 描边、r2、`text-secondary` 9.5px。同行的分发范围标签（SCOPE chips）复用既有 chip 形态：普通覆盖键 = `border-subtle` 描边 + `text-secondary` 字；`ALL · base`（有 base 值）= `accent-soft` 底 + `accent` 描边 + `accent` 字。

## S3.9 Debug 页复用组件（work item #271）

DEBUG 页（`#/settings/debug`，仅桌面）不新增组件，全部复用既有控件与形态；颜色、字号、
圆角、间距均取自 design-tokens.md，没有新增值：

- **目录输入与错误态**：共享 Input（default / filled / focus / error 四态同「输入框」规范；
  错误 = `err` 描边 + 错误文案，内容为真实接口错误 `code · message`）；
- **目录候选浮层**：S1 workdir 补全的同款行形态（folder 图标 + 目录名 + 全路径），展开推挤
  下方内容、不做绝对覆盖；滚动走统一浮动拇指规范；点选只填输入框并收起（同 S1 点选口径）；
- **SAVE / RESET**：公共 Button（primary / ghost 两变体），提交期间双双禁用（SUBMITTING 态
  SAVE 填充 accent-soft）；
- **成功轻提示**：全局 Toast（同复制成功的 `copied` 轻提示规格），文案
  `Web root updated. Reload the page to use it.`；
- **只读目录行**（Current / Startup directory）：字段标签 + mono 数据值，超长省略号截断、
  悬停 title 显示全路径。

四状态（SAVED / CANDIDATES / SUBMITTING / SAVE FAILED）见 screens/S3.9.1-debug-states.png；
偏差与实测留档 `musical/frontend/visual/calibration/s39-debug/README.md`。

## 终端面板组件（S2.7）

### C / Terminal 状态条 — 通栏 × 40

终端断连 / 退出后的状态条（2026-11-07 断线呈现重设计定稿，Issue #68；定稿图待 Penpot 回流 S2.7 断连态，暂以本条目规格为准）：贴终端区底部的通栏（left / right / bottom 均为 0），`bg-elevated` 底、上边框 1px `border-strong`、内边距 8px 12px，mono 11px `text-secondary`。内容三段：状态圆点（6px）+ 归因文案与断开时刻（HH:MM:SS）+ 右侧 `new session` 按钮（高 24、`accent-soft` 底、`border-strong` 描边、圆角 `radius-ctl`）。

四类形态共用同一容器，仅文案与语义色不同：

| 终点 | 圆点 | 文案 | 按钮 |
|---|---|---|---|
| 进程正常退出 | 无 | `session ended · code N · 时刻`（中性） | 可用 |
| 链路失效 | err | `terminal link lost · 时刻 · server online / offline` | 可用 |
| 建连失败 | err | `terminal connection failed · 时刻 · server online / offline` | 可用 |
| Basic 型不可用 | err | 完整提示（浏览器 WS 带不了 Basic 认证） | 禁用 |

链路失效与建连失败形态联动探活（GET /api/health，15 秒可见时轮询）显示服务端真实状态：`server online` 取 ok 色、`server offline` 取 err 色——终端断线不代表服务端不可达（2026-11-07 用户口径）。终端不自动重连（api.md §16.2：重连即新终端），重启只能通过 new session 显式触发。

### Template validation error state (Issue #227)

S3.3.4 adds a 2px `--err` border to invalid step nodes and transitions. Error borders take precedence over the selected accent border. The footer retains its existing typography and displays the error index/count, clickable message, Locate, and Next. Long messages truncate with the full text available on hover.


### Sub-template controls (Issue #248)

Sub-template uses the shared Step node, workflow icon and full target tooltip. Its Basic panel contains Name, Type, Find template, Template and Edit template. I/O begins with Additional inputs and the shared AdditionalInputsEditor, then shows Field + Select rows for declared input mappings, the built-in StepResponse with Consume, and custom outputs in the ordinary format editor. The editor includes `Original requirement · Turn input`, stored as `OriginalRequirement`, and displays `Select Original requirement to read the task's initial request.` A legacy template that already declares the same key keeps its declared label and writer; the built-in choice and helper are hidden for that template. Additional inputs remains available when the selected template declares no names. Advanced contains Join, Mode and Format retries. Selected inputs, their order and Prompt titles survive reference changes and explicit changes between agent, human and sub-template types; switching to for-each or loop-count detector clears the input list and title map. Existing unsupported source fields survive an unchanged round trip.

Template level does not render a ListEditor for named inputs or the `No inputs declared.` empty state. Existing saved declarations remain readable for legacy sub-template mappings. A selected template without saved declarations displays `No input mapping required.`. Missing references display `Template not found.` without removing saved values. Changed references retain same-name mappings and confirm removal of filled mappings. Template-input artifact choices are labelled by origin.


### Transition history and sub-template outputs (Issue #249)

The Transition panel places a Conversation segmented control after To. Reuse / New selects the history used by its targets. END hides the control and clears its value. Sub-template rules support Conditional mode using their declared outputs. The I/O tab uses the existing output editor (format, update and consume); Advanced includes Format retries. Mobile transition buttons open the same Transition panel in the existing bottom sheet. Editing a sub-template uses the same I/O and Advanced forms on desktop and mobile.
## C / Visual Execution Arena

S2.11 的桌面场景占满任务执行台可用区域。左右信息区和底部输入区覆盖在场景上方，不把三维画布
切成三列，也不随相机移动。当前版本只实现桌面组件；三张窄屏定稿图保留为后续参考。

### Provider crystal 与执行标记

- 每个实际 provider job 的执行区域中央放一个 provider 晶球；球下方必须显示真实 provider、步骤名
  和状态。晶球支持指针与键盘选择。
- Message、Reasoning、Tool 使用半尺寸外围晶球，标签显示对象类型；对象身份和输出块归属必须读取
  `job_id`、subagent、`message_id` 或 `tool_call_id`，不能按显示顺序建立关系。
- human 使用等待标记；for_each 与 loop detector 使用包含真实索引、总量、计数或结果的数据标记；
  子模板父任务使用调用标记。上述控制任务不使用 provider 晶球。
- 一个输出 chunk 对应一个立方体。飞行块与到达后的球面块是同一对象；详情入口必须能读到事件、
  job、产生者、时间和正文。装饰块不进入输出数量。

### Visual Messages

桌面左上固定高度区域，最多占可用高度的 40%。每条记录是一张独立卡片，使用自己的底色和细
边线，卡片之间透明，不增加连续底板。新记录放在顶部，旧卡片向下移动并在底部逐渐淡出。用户
滚动查看历史时暂停移动和自动跟随，新记录只增加 `New messages`；回到最新记录后恢复跟随。
指针进入列表、键盘焦点进入、触屏轻点卡片或手动滚动时，卡片停止位移，当前可见卡片恢复正常
文字对比度并保留阅读位置。离开指针悬停不自动恢复；只有 `Following latest` 或 `New messages`
恢复列表跟随。列表跟随与相机 Follow live 是两个独立状态。

标题区固定提供 `User input`，查看已提交原文、非文本块和附件。卡片提供 `Open` 和 `Locate`：
`Open` 只打开正文，`Locate` 才移动相机。记录区统一使用 `ScrollViewport`。

标题区同时固定提供 `Final response`，即使结果卡片已经移出可见区域也能打开完整结果或定位原
卡片。结果未产生时显示 `Pending`；turn 已结束但结果仍在读取时显示 `Loading final response`
和重试操作；读取失败显示错误和重试操作。结果关联已有消息时只更新原卡片的类型或标记，不新增
卡片或记录数；独立结果只创建一条稳定记录。

### Visual Turn info

桌面右上信息板使用右下偏移底层表达厚度，正面保持文字易读。顶部显示 turn 标识、模板和状态；
正文显示真实 elapsed、job 状态计数、provider 执行记录入口、token 合计与分类条形图。没有上报的
分类显示 `Not reported`；部分上报时 `PARTIAL USAGE` 放在已上报合计旁。执行列表列出全部
provider 执行记录，不能按 job 总数补写不存在的 provider 行。

Elapsed、token 合计和条形图只使用 `design-spec.md` 规定的 turn 计算规则；组件不得自行叠加
job 用量、重复快照或并行 job 耗时。连接断开时停止耗时刷新，并显示连接状态和数据更新时间。

### Visual Composer 与人工等待

底部输入区复用现有 Composer、当前会话草稿、附件和队列，最大宽度 800。空闲空草稿为禁用
SEND，空闲有草稿为 SEND，执行中空草稿为 STOP，执行中有草稿为 QUEUE。输入、选择附件和
操作队列不会移动场景相机，也不会创建晶球或输出块。

人工等待时用固定等待条替换普通输入操作，显示请求数量和 `OPEN MESSAGE`。Visual 不复制人工
选项、SUBMIT 或应答表单；现有草稿保持不变，用户回到同一会话的 Message 完成操作。

### 定稿图

- 桌面基准：[Running](screens/S2.11-visual-running.png)、[Waiting](screens/S2.11.1-visual-waiting.png)、
  [Composer states](screens/S2.11.3-visual-composer-states.png)、
  [Keyboard and reading](screens/S2.11.4-visual-accessibility.png)。
- 后续窄屏参考：[Narrow](screens/S2.11.2-visual-narrow.png)、
  [Messages drawer](screens/S2.11.5-visual-narrow-messages.png)、
  [Turn info drawer](screens/S2.11.6-visual-narrow-turn-info.png)。

## Conductor 网站组件（S4，work items 288、302）

S4 页面不新增独立组件定稿图。颜色、字体、圆角、间距均取自 `design-tokens.md`，
没有新增变量。首页和登录页的页面专用组成与尺寸在 [design-spec.md](design-spec.md)
「S4 conductor 网站」中定义：

- **Site header（网站顶栏）**：首页与登录页使用 40px 标志、CONDUCTOR 字标和 82 高顶栏；
  首页中部含四个定位链接，右端含 Sign in 与 Get Conductor。其他 S4 页面继续使用
  18px logo mark 与 50 高顶栏。
- **Product shot（产品图）**：首页分别使用模板编辑与已完成任务的定稿截图。图片随容器
  等比缩放，r8，使用 paper 文字色混合出的轻阴影；替代图不得改成只含文字的说明卡。
- **Download item（下载项）**：六项共享同一网格。可下载项是链接并在右上显示 accent 箭头；
  未提供安装包的项是普通容器，没有 hover、焦点和箭头。
- **Auth card（认证卡）**：登录与注册均为 400 宽。登录卡使用 paper、44 高输入和提交按钮，
  并可加入提供方按钮组；注册卡继续使用 terminal 与原有 34 高控件。
- **External provider button（第三方登录按钮）**：通栏、至少 44 高、r4，三列为 30px 标记、
  居中文字、30px 箭头。默认 `bg-elevated` + `border-strong`；hover 改为 `accent` 描边；
  键盘焦点为 2px `accent` 外框，外移 2px；请求中与 429 等待时整组 `disabled`，透明度
  0.55。标记是 22px 圆形 `bg-inset`；Google 显示 G、GitHub 显示 GH、自定义 OIDC
  显示 SSO。自定义名称使用纯文本，可换行。
- **External provider states（第三方登录状态）**：零项时按钮组与 “or” 同时隐藏；单项和三项
  按钮间距为 10；清单加载失败时用 `err-soft` 底、`err` 描边的 r4 信息框显示错误与 Retry，
  密码表单不禁用。普通发起错误和回调错误使用 `err` 文字，位于按钮组下方。Retry 是
  `accent` 文字按钮，hover 加下划线，键盘焦点与提供方按钮相同。所有状态消息通过
  `aria-live=polite` 播报。
- **Auth divider（认证分隔线）**：仅在至少一个提供方可用时显示。左右各一条
  `border-subtle` 细线，中间为 11px `text-dim` 的 “or”。
- **Service row（服务行）**：名称 / 状态点 / 上次连接 / Open Web / 删除图标一行，
  在线与离线两态、空值占位与禁用按钮形态见 design-spec「S4 conductor 网站」。
- **空状态（S4.3.1）**：logo mark + 标题 + 两行引导，无独立组件画板。
- **删除确认**：复用「C / Confirm Modal」三段结构，danger 按钮 + ghost Cancel。

画板在 Penpot 的 Conductor — iPhone 文件（06 · Conductor site 页），登记见
[README.md](README.md)「Conductor 网站（S4 系列）」。
