# 设计规范（design spec）

这个文件整理设计稿里全部设计要求：设计原则、布局状态、控件规范、皮肤构成。内容整理自设计稿的 S0（导航地图与控件清单）、S0.2（布局状态说明）、S0.3（控件规范）、S0.4（皮肤构成规范）四张定稿图。规范里的颜色、字号取值见 `design-tokens.md`。

## 一、设计原则（全页面生效）

1. **界面语言用英文**：导航、按钮、标签、提示、状态、菜单一律英文；用户和 agent 的内容保持原文（会话标题、消息、推理内容、结论值、模板指令）。界面文案一律句子式大小写（只有句首字母大写），不用全大写；`I/O`、`ID` 这类固定缩写除外。
2. **控件必有去向**：任何可点元素都要有明确目的地或动作（页面、弹窗、浮层、状态、动作），不允许有没有去向的交互。页面展示的每个字段都要能指回数据来源（api.md / templates.md）；不虚构事件、不虚构文案、没有数据就不放这一栏。
3. **消息事件平级排列**：时间线是一个按时间排序的事件列表，每一条是一个独立事件（用户输入、thinking、tool_call、message、代理提问、产物、结论值等），按事件类型选对应的行组件、按发生顺序逐行平铺。thinking、tool_call、message、formatter、artifact 是同级别的一等消息，禁止套分组容器。条目卡统一：`bg-panel` 底色、无描边、圆角 r3、内边距 [6,10]。折叠箭头一律放在右侧（收起 ▸ / 展开 ▾）。message 正文散文不套卡。
   - **子代理嵌套是唯一允许的嵌套分组**：归属同一个子代理的事件收进一个子代理分组行（C/Subagent Group Row，默认收起），组内保持时间顺序；不归属于任何子代理的事件直接平铺。
   - **job 是分段头不是容器**：多 job 的编排轮次，job 以分段头形式（C/Job Section Header）按开始时间插进时间轴，分段头之后到下一个分段头之间的条目属于这个 job；分段头可折叠，折叠时收起该分段内的条目；job 的失败信息用紧跟分段头的错误附属行呈现。单 job 的直接对话轮次不渲染分段头，条目直接平铺。旧的 job 卡片形态（卡内装 thinking / 正文 / 错误盒）已废弃。
4. **描边只表达语义**：只有状态高亮（见 design-tokens.md 状态语义表）和输入态（focus、error）才用描边，其余一律只用底色分层（`bg-panel` / `bg-elevated`）。
5. **遮罩分两种**：弹窗（modal）用 `scrim`；抽屉背板用 `scrim-soft`。遮罩颜色固定，不随皮肤变化。浮层一律用绝对定位 + 对齐触发位置，不挤压布局。

## 二、布局状态（S2 任务执行台）

### 四种布局状态

- **A · 默认**：左侧栏 264 + 中间内容 + 右侧面板 296。
- **B · 侧栏收起**：左栏收成 52 宽的图标窄栏，窄栏上的 » 按钮展开。
- **C · 双栏收起**：左右都收起，内容最大化，边条上的 « 展开面板。
- **D · 21:9 超宽屏**：消息、输入列最大 800 并居中，页面框架（顶栏等）全宽。

### 发送按钮四态（同一个按钮位置，宽度固定）

| 当前 turn 状态 | 输入框是否有内容 | 按钮 |
| --- | --- | --- |
| 无执行中 | 无输入 | SEND（禁用） |
| 无执行中 | 有输入 | SEND |
| 执行中 | 无输入 | STOP |
| 执行中 | 有输入 | QUEUE（进入排队） |
| 接管（declared input 等待） | 有应答文本 | SUBMIT（空文本禁用，文案恒为 SUBMIT） |

发送按钮定宽 88 × 29，单槽变形（SEND 禁用 / SEND / STOP / QUEUE / SUBMIT，Issue #204 增补第五态），宽度不随文字变化，切换状态时输入区不跳动。

接管形态（Issue #204）：模板默认人工步骤（declared · input 等待）期间主输入区切换为人工步骤应答输入——选择框行全部禁用（模板态 TEMPLATE + AUTO CHOOSE 两框；值保留）、附件行与 📎 / 🎤 隐藏（草稿冻结）、共享输入盒承载应答文本、按钮槽变 [INTERRUPT][SUBMIT]（SUBMIT 实心 accent 同 SEND 激活态；INTERRUPT 取消整轮）。组件定义见 components.md「C / Composer · Human Takeover」。

选中模板后，输入区只显示 TEMPLATE 与 AUTO CHOOSE；AUTO CHOOSE 默认 OFF，开启仅影响本次 turn。human 步骤可配置 enum 的 DEFAULT VALUE；未配置时继续等待人工，仅显示提示。见 S2.4.2 与 S3.3.2 定稿图。

### 布局规则

- 收起、展开由各自面板管理：侧栏头 «（收起后窄栏上 » 展开）；面板页签行 »（收起后边条 « 展开）。顶栏是全局区域，不含布局按钮。
- **三栏头线对齐**：侧栏头、会话头、右侧面板页签行同高 48（顶栏 50 之下），三栏分隔线落在同一水平面；激活页签下划线贴页签行底。
- 顶栏全局统一：S2 与 S3 同一规格（Logo 组 14/700/字距 2.5 + 版本号 mono 10 垂直居中；右侧徽章与图标按钮同一居中线），页面跳转不跳变。
- 取消 turn 用输入区独立的 STOP 按钮；进行中发送变为 QUEUE 进入排队。
- 内容列（message / timeline）最大宽度 800，在主列内水平居中；侧栏和面板折叠只增加空白，内容列宽度不变。
- 滚动条是浮动覆盖式：默认隐藏，滚动或悬停时淡入，不占内容宽度，出现和消失时内容宽度不变（同 macOS 行为）。详见控件规范的滚动条一节。
- 全局底部面板位（Terminal）：页面级全宽，在顶栏和三栏之下，高 280，topbar 的 >_ 按钮开关。File Viewer：顶层右侧全高抽屉，宽 720，Explorer + 内容区，`scrim-soft` 背板，入口是文件链接、产物行、FILES 行。

## 三、控件规范

全局唯一的控件样式定义。各页面只画默认态，交互状态（悬浮、按下、禁用、focus、错误）一律以这一节为准。

### 按钮

| 类型 | 默认 | 悬浮 | 按下 | 禁用 |
| --- | --- | --- | --- | --- |
| primary（主按钮） | 实心 `accent` | 描边提亮 | 按下态 | 无悬浮态 |
| ghost（幽灵按钮） | 透明底 | 底色提亮 | — | — |
| danger（危险按钮） | 实心 `err` | 加深 | — | — |

定位规则：区块级操作右对齐（danger zone）；弹窗主操作按钮放底部满宽；行内操作在行尾（图标按钮）；表单提交在表单底部。

### 下拉选择器

closed / focus（打开中）/ disabled 三态；打开的面板里有 default / hover / selected / disabled 四种条目态。

### 输入框

default（placeholder）/ filled / focus（光标）/ error（错误文案 + `err` 描边，例如路径不存在、bad_request）/ disabled。

### S3 页面骨架与标题行

S3 系列全部页面（Appearance / Servers / Templates / Providers / Storage / Statistics / Extensions / Debug / About）共用同一套页面骨架（2026-11-11 统一，GitLab Issue #124；DEBUG 为 work item #271 新增）：

- **页面骨架**：内容区上内边距 22（左右 28）；第一行是页面标题行；标题行之下直接进入首块内容，中间不设副标题、机制说明、模块间导航提示等任何注释文字。
- **页面标题行**：`[标题 + 计数]`（左）+ 弹性空隙 + `[页面主操作按钮]`（右，可无），单行水平排列，整行垂直居中，行高 28。
- **标题**：body 15、700、字距 2、全大写、`text-primary`（2026-11-11 改稿：原 mono 按下方字体混排原则换为 body；设计稿内以 Inter Tight 呈现，实现取 `font-body`）。
- **计数**：紧跟标题右侧 6，同字号、400、`accent`；页面有主列表数据时才显示。
- **主操作按钮**：primary 变体（accent 实心底 + 深色文字 + 深色描边图标），高 26、水平内边距 14、字号 10.5。页面级新增类、刷新类动作进标题行（Servers `ADD SERVER`、Templates `NEW TEMPLATE`、Providers `REFRESH`）；危险动作与表单提交不进标题行；无页面级动作的页面不放假按钮。
- **列头行**（模板列表的 NAME/ENTRY 等列标题）独立成行，放标题行之下，不与标题同行。
- **区块级区头**（ALL ACTIVE TURNS、MCP SERVERS、SKILLS、BROWSER、DAILY TURNS 等）沿用小号区头模式，不适用标题行结构规范，但字体遵守下方混排原则。
- **字体混排（2026-11-11 原则推广到 S3 全页面，源自 Issue #83）**：mono 只留给代码与数据值——服务器名、URL、版本号、延迟、计数数值、时间戳、模板名、provider 名、百分比等；表格列头与数据列同宽对齐，保持 mono；按钮文字是控件的一部分，保持 mono；状态徽章保持 mono。叙述性文字一律 body 字体：页面标题、页面标题行计数、区块级区头及区头计数。
- 设计稿字体说明：Penpot 内 body 字体以 Inter Tight 呈现（Penpot 字体库可用的同族展示变体），实现取 `--font-body`（Inter），视觉一致。

### S3.2 Template 导入与导出

Templates 标题行右侧依次放 `IMPORT` ghost 按钮与 `NEW TEMPLATE` primary 按钮。
列表每行的操作顺序固定为 Edit、Delete、Export；Export 使用下载图标，悬停提示与
无障碍名称为 `export <template name>`。空列表仍显示 IMPORT 与 NEW TEMPLATE。

Export 打开标准 Modal，标题为 `Export template`。正文显示模板名与
`Include provider settings` 复选框，复选框默认不选中；辅助说明明确包含的字段是
provider、agent、model 和 thought level。导出文件结构不会额外写入账号凭证、
服务器地址、provider 安装配置或 metadata。除未勾选时删除或替换约定的 provider
配置字段外，模板正文的其他字段与画布保持不变；作者写入这些内容的敏感信息不会被
检查或删除，分享前需要自行检查。
底部右对齐 Cancel / Export，读取期间禁用关闭和重复提交；读取失败在弹窗内显示，
保留当前选项供重试。

Import 使用同一个 Modal 位置完成文件错误、provider 选择和确认：

- 文件错误状态显示文件名、`Choose a valid template JSON file.`、字段路径和具体原因，
  提供 Cancel / Choose another file；再次选择相同文件也必须触发读取。
- provider 选择页顶部显示文件名、目标服务器、`Provider n of m` 与进度条。一个
  agent 步骤占一页，同一步骤的候选按原顺序排在同一页，显式 formatter 排在最后。
  底部操作固定为 Back、Cancel、Next；必选项未完成时禁用 Next。
- provider 行同时显示来源、目标 Select、原覆盖值摘要和匹配状态。同名且可用时预选；
  改选后摘要改为 `Use provider defaults`。同一步骤不能重复选择同一 provider；多候选
  可以从末尾或中间删除，但至少保留一项，剩余顺序不变。formatter 额外提供
  `Use template default`。
- provider metadata 加载、失败、采集中、可用与空列表都在内容区显示。Retry 只重新
  读取缓存；仅在没有可用 provider 且未采集时显示 `Refresh providers`。收到当前
  服务器的 metadata 更新后刷新选项，已失效的选择显示错误并阻止确认。
- 确认页进度文案为 `Review`，名称输入框可编辑；下方列出每个步骤的最终 provider、
  服务端 errors / warnings 与画布是否包含。errors 阻止 Import，warnings 不阻止。
  409 重名错误显示在名称输入框，保留全部选择并把焦点移到名称。

Modal 打开后焦点限制在弹窗内；关闭后回到原 Import 或 Export 按钮。创建请求进行中
禁止关闭和重复提交。传输结果不明确时锁定名称、provider 选择、Back 和 Cancel，只允许
用同一内容重试。窄屏沿用相同步骤和按钮顺序，正文使用 `ScrollViewport`，底部操作始终
可见；390px 定稿图中的候选卡与提示文字允许换行，不增加横向滚动。

### S3.7 Statistics 图表几何与响应式

S3.7 的完整定稿图为 `S3.7-settings-statistics.png`（1440 × 1100），
`S3.7.1-statistics-states.png` 包含 30 天、数据表、空数据、覆盖不足、刷新失败、
provider 展开和窄屏状态。1440 × 900 的首屏必须完整显示四张摘要卡和第一行主图。
页面继续使用 Settings 内容区的 `ScrollViewport`；图表、provider 列表和数据表不增加
内部纵向滚动容器。

#### 页面与图表几何

- 内容区沿用 S3 的上内边距 22、左右内边距 28。常用间距只使用
  `space-md` 和 `space-lg`：卡片与网格列间距为 `space-md`，主要区块之间为
  `space-lg`。面板内边距为 `space-md`。
- 四张摘要卡等宽且固定高 96，使用 `bg-panel` 与 `radius-page`，不加普通描边。
  卡片值使用 20px `font-mono`；标签使用现有 9.5px 字号和 `font-body`。
- 两行主图使用相同的三份网格：左图占两份，右图占一份。Token trend 和
  Task time trend 在左列，Time breakdown 和 Duration distribution 在右列。
  每个主图面板固定高 256，绘图区高 168；标题、筛选控件和 Data table 操作位于
  同一行。图例和说明文字使用现有 11.5px 及更小字号，不新增字号。
- Token trend 与 Task time trend 共用线性纵轴规则，零值位于绘图区底部；柱段按
  原始比例绘制。Task time trend 的 P95 虚线使用同一纵轴。Duration distribution
  使用等宽柱位，第一柱单独表示零耗时任务，其余柱对应服务端返回的固定区间。
- Time breakdown 的单条水平堆叠条与三行明细放在同一个 256 高面板内。
  Provider usage 和 Activity 位于两行主图之后并占满内容宽度；provider 展开时随页面
  增高，不限制为内部滚动区域。
- Data table 展开时，该图表面板占满整行并按内容增高；图形保留在表格上方。
  30 天图和数据表都必须在内容宽度内排版，不能增加横向页面滚动条。

#### 内容宽度规则

响应式判断使用 Statistics 内容容器宽度，不使用整个浏览器窗口宽度。

| 内容宽度 | 摘要卡 | 主图 | Provider usage 与 Activity |
| --- | --- | --- | --- |
| `>= 960` | 四张同一行 | 两列 2:1，两行保持相同列宽 | 通栏；provider 名、堆叠条和总量同一行 |
| `640–959` | 每行两张 | 四个面板改为单列，顺序保持 Token trend、Time breakdown、Task time trend、Duration distribution | 通栏；图例可换行，展开内容仍随页面增高 |
| `< 640` | 每行两张，卡内次要值可换到下一行 | 单列；标题、图例和类型按钮允许换行，柱间距缩小但不改变数据比例 | provider 展开明细改为键值列表；Activity 改为多行，不横向压缩文字 |

窄屏左右内边距改为 `space-md`，其余颜色、字体、圆角和常用间距保持不变。
最小走查宽度为 390px。7 天和 30 天趋势都使用可用宽度；30 天状态减少横轴日期文字，
但保留首日、末日和均匀间隔的日期，不隐藏任何数据柱。

#### 现有设计变量对应

- 面板和轨道分别使用 `bg-panel`、`bg-inset`；分隔线使用 `border-subtle`；键盘焦点
  使用 `border-strong`。不使用渐变背景或装饰阴影。
- Token 顺序和颜色固定为 Input / `accent`、Cache read / `info`、Cache write /
  `text-secondary`、Output / `ok`、Reasoning / `warn`。如果一个皮肤的 `accent` 与
  `ok` 难以区分，使用实心和斜线纹理补充区分，不新增颜色。
- 时间顺序和颜色固定为 Agent execution / `accent`、Tool calls / `info`、Wait for
  human / `warn`；Duration distribution 的 Total 使用 `text-secondary`。
- 叙述文字使用 `font-body`，数字、日期、单位和数据表使用 `font-mono`。卡片和图表面板
  使用 `radius-page`，短轨道使用 `radius-row`，按钮和提示使用 `radius-panel`。
- 八套内置皮肤和自定义皮肤都复用上述变量。本页不增加或修改 `design-tokens.md` 中的
  颜色、字体、圆角、间距和皮肤变量。

### 设置类表单行

设置类面板（S3.3 步骤检查面板、模板设置抽屉、转移规则面板等）的字段行统一用堆叠布局：标签在上、控件在下。For each 的 Items 使用同一 Select 和 Field 规格；Agent 的 Conversation 使用既有 Segmented 规格，标签与控件间距沿用本页规定。

- 字段行 = 纵向堆叠：上方标签行（左标签 + 右侧短注记），下方控件通栏填满。所有控件左右边缘成一条直线。
- 标签样式：body 11、常规字重、`text-dim`、句子式大小写（如 `Name`、`Timeout (s)`）、字距 0；短注记 body 9.5、`text-dim`，放标签行右侧（如 `0-2 · default 1`）。
  **字体混排原则（2026-11-09 改稿，musical Issue #83）**：mono 只留给代码与数据值（步骤名、provider · agent、超时数字等），标签、说明、注记、空态等叙述性文字一律 body 字体——设置类表单字段长短不一、无法严格对齐，等宽小字是「松散感」的来源（用户原话：mono 需要大段整齐的代码片段才舒服）。
- 控件统一 34px 高：输入框、下拉、分段选择器在设置表单内都对齐 34px（分段选择器 = 段 30 + 容器内边距 4，输入框、下拉向它对齐）。
- 间距节奏：字段行之间 10；标签行与控件 6；区块与上一字段 20，区块标题与首个字段 8。
- 区块标题：body 11、600、`text-secondary`、句子式（`Step`、`Advanced`）、字距 0.2。
- 辅助说明：短注记放标签行右侧；放不下的长说明放在控件下方通栏（body 11、行高 1.5、`text-dim`）。
- 取值控件分工：互斥取值（二选一、三选一）一律用分段选择器（Segmented），在控件行内严格等分；Tabs 只做页面级页签，不承担字段取值。
- 列表类内容（文本域、列表编辑器、规则行、chip 多选）不受字段行约束，通栏放置。
- 危险操作（删除步骤）固定在面板底部 footer：通栏 danger 按钮，上方加分隔线；删除规则的 danger 按钮在转移规则面板内右对齐，上方加分隔线。

### Additional inputs 有序列表

agent、human 与 Sub-template 的 I/O 页签使用同一个 Additional inputs 列表。数组顺序
就是 prompt 顺序；每个条目把序号、来源与 Prompt title 作为一个整体移动。桌面端
支持拖动排序，并提供 Move up / Move down 图标按钮作为键盘可操作的同等入口；首项
禁用 Move up，末项禁用 Move down。Add input 把新来源追加到末尾，并把焦点移到该项
的 Prompt title。Remove 删除该项及其标题。

Prompt title 使用单行输入框，下面始终显示最终标题预览
`# Additional Input: <title>`。空输入框显示 `Add a descriptive title` placeholder；
预览改用 artifact key，并显示 `Using artifact name. Add a descriptive title.`。标题
含 ASCII 标点时，预览显示实际传给 agent 的反斜杠转义文本。服务端返回标题错误时，
对应输入框使用 error 状态并在下方显示完整错误；错误 footer 的 Locate 打开 I/O 并
定位步骤，标题框保留用户输入。

列表为空时显示 `No additional inputs selected.`，Add input 仍在空态下可用。窄屏沿用
相同字段顺序，操作按钮保持可点，来源、预览与错误文字允许换行，条目高度随内容增加。
右侧检查面板和移动端 sheet 继续使用各自现有的 `ScrollViewport`，列表不增加内层滚动
容器。颜色、字体、圆角和间距全部复用现有设计变量。

### 文字

| 用途 | 样式 |
| --- | --- |
| 字段标签（设置类表单，如 Name） | body 11、`text-dim`、字距 0（2026-11-09 改稿，Issue #83） |
| 字段标签（控制台右栏大写标签，如 PROVIDER） | mono 9.5、`text-dim`、字距 1 |
| S3 页面标题行标题（如 SERVERS） | body 15、700、字距 2、`text-primary`（2026-11-11 改稿，Issue #124） |
| S3 页面标题行计数 | body 15、400、`accent`（2026-11-11 改稿，Issue #124） |
| S3 区块级区头（如 MCP SERVERS、DAILY TURNS） | body 11、700、`text-secondary`（区头计数 body 400、`accent`；2026-11-11 改稿，Issue #124） |
| 区块标题（设置类表单，如 Step） | body 11、600、`text-secondary`、字距 0.2（2026-11-09 改稿，Issue #83） |
| 区块标题（控制台右栏，如 JOBS / ARTIFACTS） | mono 10、700、`text-secondary`、字距 2 |
| 正文 | Inter 13、`text-primary`、行高 1.6 |
| 辅助、来源注（控制台） | mono 9、`text-dim` |
| 辅助说明（设置类表单长句） | body 11、`text-dim`、行高 1.5（2026-11-09 改稿，Issue #83） |
| 数据值（如 sess-8F3K2A） | mono 11、`text-primary` |

S3 页面标题行下不出现机制说明、导航提示类注释文字（2026-11-11，Issue #124）：原 Providers / Storage / Statistics 标题下的机制注释、Providers 表格上方的 baton/generated/scope/cache/TTL 元信息行已全部移除。

右侧面板页签（TURN / FILES）本身就是区块标题：TURN 页签下内容区**不再重复**区块标题，状态芯片直接置顶（页签行保留文字页签，去掉内容区重复的 TURN 大写标题）。

### 边框与圆角

- 边框三档：面板分隔、输入默认（`border-subtle`）；浮层、强调（`border-strong`）；focus（`border-strong` 提亮）；错误（`err`）。
- 圆角四档：r3 行、小块；r4 按钮、面板；r8 页面卡；r14 胶囊 chip。

### 标签页（tab）和 chip

- tab：active / inactive 两态，用在弹窗页签等位置。
- chip：selected / default / disabled 三态，用在服务器选择等位置。

### 图标按钮

default（`text-dim`）/ hover（`text-secondary`）/ danger（`err`）/ disabled（40% 透明度）。危险操作二次确认用确认弹窗（ConfirmModal：标题 + 一句后果说明，底部右对齐 Cancel + 危险按钮；Esc 与点遮罩 = 取消，2026-11-09 用户定稿，替代原行内小确认框，见 components.md「C / Confirm Modal」）。

### 链接

default（`accent`）/ hover（下划线）。列表行 hover 时整行提亮。

### 滚动条

- 实现要求：Web 页面所有产生滚动的 `div`、`main`、列表等容器必须由共用的 `ScrollViewport` 提供滚动与浮动拇指；原生滚动条必须通过 `.overlay-scroll` 隐藏。文本域等不能套该组件的控件，须实现同规格拇指。不得只写 `overflow: auto` 或 `overflow-y: auto` 后交给浏览器显示原生滚动条。
- 浮动覆盖式，不占布局宽度：没有轨道槽，出现、消失时内容宽度恒定，绝不推动布局。
- 默认隐藏，滚动中或悬停滚动区域时淡入，停止滚动约 1 秒后淡出。
- 只有拇指没有轨道：拇指宽 8（悬停 10），圆角 4，颜色 `border-strong` 60% 透明度，悬停 100%；无箭头、无轨道底色。
- 文本域同样适用（走查批 G4，2026-10-31）：S2 输入区文本域超 5 行滚动时走本规范——文本域自身是滚动容器，不套 ScrollViewport 的 div 结构，单独实现同规格拇指（Composer 内联实现，几何与淡入淡出口径与本节一致）。
- 移动端页面同样适用（2026-11-15，Issue #222 补记）：移动端原生滚动条一律用 `.overlay-scroll` 隐藏；触屏设备靠手势滚动，不要求浮动拇指（既有移动端实现即此口径，本次只是把漏网的容器补齐）。
- 滚动容器归属：S2 消息区滚动的是 timeline 视口（顶栏和输入区之间的中列区域），拇指贴视口右缘、内缩 2px，不跟 800 内容列的右缘；侧栏会话列表、右侧面板内容各自独立滚动。S3 设置页由右侧内容区统一滚动；统计页 provider 列表随内容展开，不再套第二层滚动。编排画布是自由平移，没有滚动条。
- 页面级保护：应用全部滚动都发生在内部滚动容器，页面本身不滚动，且必须由 CSS 强制，不能只靠约定。html / body 设 `overflow: hidden`（任何缺陷导致的 body 溢出都不会推动布局宽度，2026-11-09，Issue #86：mermaid 渲染顶出页面级滚动条引发整页抖动）加 `overscroll-behavior: none`（触屏设备上整页不可被手指拖动回弹，2026-11-15，Issue #240：iPad 上整页可被拖出内容范围）；内部滚动容器统一挂 `.overlay-scroll`，该类除隐藏原生滚动条外设 `overscroll-behavior: contain`，容器滚到头后剩余惯性不传递给页面；html 元素的原生滚动条按本节规范隐藏（`scrollbar-width: none` + `::-webkit-scrollbar` 置零）。
- 嵌套横向滚动：代码块、表格等使用共用 `HorizontalScroll`，设置 `overscroll-behavior-x: contain` 与 `overscroll-behavior-y: auto`，纵向滚轮和触屏手势继续传给外层滚动视口。该规则优先于 `.overlay-scroll` 的双轴限制，外层视口负责在纵向边界处限制滚动传递（2026-11-17，Issue #252）。

### 语法高亮（文件查看、代码块）

语法高亮颜色全部复用皮肤变量，不新增颜色：

| 元素 | 颜色 |
| --- | --- |
| keyword | `info` |
| string | `ok` |
| type | `warn` |
| comment | `text-dim` |
| default | `text-primary` |
| punctuation | `text-secondary` |

Markdown 文件 = PREVIEW / SOURCE 切换（preview 用界面字体渲染，代码块用 `bg-panel`）。代码文件 = SOURCE / DIFF（DIFF 只在从编辑类 tool_call 打开时出现）。

## 四、皮肤构成规范

- 一套皮肤 = 16 个随皮肤颜色变量的一组取值 + 2 个固定遮罩色。皮肤只换颜色，不改字体、字号、圆角、间距、布局。
- 八套内置皮肤（2026-11-11 从三套扩展）：terminal（默认）、phantom、paper、ember、orchid、glacier、dusk、slate，定义见 `design-tokens.md` 的颜色变量表。
- 选中项存浏览器本地存储 `conductor.skin`，值 = 内置皮肤名或自定义皮肤 id（`skin_` 前缀），切换即时生效、无需刷新。
- 自定义皮肤（musical Issue #123，2026-11-11 定稿）：本体存 podium 的 `custom_skins` 表（api.md §4.8，`GET/POST /api/custom-skins`、`PUT/DELETE /api/custom-skins/{id}`），任何浏览器连同一台服务器看到同一份皮肤库；外观页入口是「New custom skin」虚线卡（编辑器子页面 `/settings/appearance/custom/:skinId`，复制基板 + 16 色全量编辑，hex 文本框为唯一权威值）与「Import skin file」虚线卡（`.skin.json` 文件导入，导出在编辑器 footer——格式 `type: "conductor-skin"` + version + name + base_skin + 16 键 colors，导入解析经编辑器预填、SAVE 才落库）。自定义皮肤的 CSS 变量由前端运行时注入（`:root[data-skin="…"]` 与 `.skin-def[data-skin="…"]` 双选择器，与 tokens.css 同构）；失效回退规则：选中的自定义皮肤不在激活服务器清单里（被删 / 换服务器）→ 回退 terminal 并清本地缓存，绝不出现半套配色。
- 密度设置已于 2026-11-11 整体移除（musical Issue #123）：行高 / 控件内边距 / 正文字号为固定取值（原 STANDARD 档），不再有切换入口。
- 系统固定项（皮肤不可改）：字体（JetBrains Mono + Inter，内置不开放自定义）、字阶、圆角档位、间距。


## StepResponse Consume（Issue #183）

agent / human 的 Step Inspector → I/O → Outputs，在 StepResponse builtin 行下
新增 Consume 字段；StepResponse 行与 Consume 放在同一个外框，外框样式与自定义输出一致。
detector 保持只有 Basic，在 Limit 后新增 StepResponse consume。
均使用现有 Field 和 Segmented，取值 always / once，默认 always；只配置内置
原文的读取行为，名称、格式、删除不开放。颜色、字体、间距及尺寸沿用现有
设计变量与表单控件，不新增取值。移动端复用同一 StepInspector。


### Sub-template panels (Issue #248)

The 296 px inspector uses the existing fixed header, tab row and delete footer. PanelShell delegates scrolling to ScrollViewport. Input mappings use stacked fields and shared Select controls. The mobile sheet uses the same three tabs at full sheet width, with one content scroller; its header settings icon opens Template level. Terminal and paper skins use the existing tokens. Missing-reference, no-input and confirmation states are documented in S3.3.9.
## S2.11 Visual 执行视图

### 范围与模式边界

Visual 是 Message 的同会话替代视图，不创建新的执行模型。两种视图共享当前会话、turn、草稿、
附件和队列；切换视图不重启任务、不重复订阅，也不重放历史动画。Visual 不提供会话列表或会话
切换器，需要切换会话时回到 Message。当前版本只实现和验收桌面布局；S2.11.2、S2.11.5、
S2.11.6 只登记为后续窄屏参考。

### 场景对象与输出块

- 地面、晶球与输出块使用同一个透视相机投影，在环绕与缩放时保持三维位置关系。单个运行中的
  provider job 使用位于执行区域中央的晶球；并行 provider job 各自拥有独立执行区域。
- human、for_each、loop detector 和子模板父任务使用等待、数据或调用标记，不显示为 provider
  晶球。子模板内部只有实际 provider job 使用中心晶球，归属只读取服务端记录的真实调用身份。
- 同一步骤只保留当前运行或最近一次结束的 provider job。每个 Focus 区域最多完整显示 8 个外围
  对象；超过上限的消息由一个 `More outputs` 晶球承接真实输出块。
- Message、Reasoning 与 Tool 使用外围半尺寸晶球。消息身份包含 `job_id`、subagent 和
  `message_id`；输出块按完整身份从所属 provider 飞向对应晶球。缺少归属时显示
  `Unassigned output`，不得按顺序、数量、颜色或位置推断归属。
- 一个标准化 `message_chunk` 事件只产生一个立方体。轨迹按实际起点和终点计算，使用
  `h = 0.6R`、`g = 30R/s²`，常见飞行时间约 0.4–0.5 秒；到达前只显示飞行位置，到达后才
  固定到晶球表面。立方体尺寸由事件身份稳定决定，不表达 token、字数、质量或成功率。
- 同屏最多绘制 96 个飞行块，外围晶球最多保留最近 512 个真实 chunk。已结束消息缺少 chunk
  历史时显示 `Chunk history unavailable`；尚未产生首块的进行中消息不显示该提示。每个稳定块
  都能打开事件、消息、job、产生者、时间和正文详情。
- 运行中的 turn 按顺序读取全部事件页，不能只读取首屏或最新页。最近块接口除最多 512 个可绘制
  chunk 外，还必须返回全部曾保存 chunk 的消息身份。已结束消息的完整身份不在接口返回的
  `identities` 中时显示 `Chunk history unavailable`；不能根据绘制数量限制、消息时间或当前是否
  可见推断。
- 历史加载、断线恢复和迟到历史数据不播放轨迹；只为当前连接期间新到达的块播放。消息和工具的
  结束状态只读取已保存事实，不用静默时间或其他 job 的活动推断。

### Messages、Turn info 与输入区

左侧 Messages 是固定高度的独立卡片列表，不使用整列底色，桌面高度不超过可用区域的 40%。
已提交原始输入、附件与非文本块使用固定 `User input` 入口；每个已闭合消息或终态工具调用使用
一张独立卡片，`prompt_summary` 不能替代原始输入。新记录置顶，旧记录向下移动并在底部逐渐
淡出。用户阅读历史时保持当前卡片位置并暂停跟随；后补旧记录不计为新记录，也不播放卡片移动。
内容区使用统一 `ScrollViewport`，`New messages` 返回最新记录。

指针进入卡片列表、键盘焦点进入、触屏轻点卡片或用户手动滚动历史时，暂停卡片位移，恢复当前
可见卡片的正常文字对比度，取消底部文字渐隐并保留阅读位置。离开指针悬停不能自动恢复跟随；
只有用户点击 `Following latest` 或 `New messages` 才返回最新记录并恢复卡片移动与底部渐隐。
Messages 的阅读跟随状态与场景相机的 Follow live 分开保存，改变其中一项不能改变另一项。

Messages 标题区必须固定提供 `Final response` 入口，不受卡片移动、渐隐或可见数量限制影响。
真实结果到达后，入口打开完整正文或定位对应卡片；若结果已关联现有消息，只更新该消息的类型或
标记，不重复创建卡片或增加记录数。服务端提供独立结果时只创建一个稳定的 turn 结果记录。
结果尚未产生时显示 `Pending`；turn 已结束但结果仍在读取时显示 `Loading final response` 和重试
操作；读取失败显示错误和重试操作。失败、取消和人工中断显示真实状态及已有结果，不显示成功文案。

右侧 Turn info 使用右下偏移层表达厚度，顶部显示 turn 标识、模板和状态，并展示真实 elapsed、
job 状态计数、全部 provider 执行记录入口和 provider 上报的 token 分类。执行记录入口可以临时
显示没有完成记录的旧 job。缺失分类显示 `Not reported`；部分上报时，`PARTIAL USAGE` 必须紧邻
已上报 token 合计，不得把未知值显示为 0。

Turn info 的数字按以下规则计算：

- Elapsed 优先使用已保存的 `duration_ms`；终态缺少该字段时使用 `finished_at - started_at`；
  运行中从 `started_at` 计算并每秒更新。未开始或终态缺少足够时间信息时显示 `—`，并行 job
  耗时不相加。连接断开时显示连接状态和数据更新时间，并停止耗时刷新；恢复连接后按已保存状态
  重新计算。
- Reported tokens 只对当前 `turn.usage` 已上报的 input、output、cache read、cache write 和
  reasoning output 分类求和，不叠加 `job.usage`，不累加重复快照，也不把 `used`、`size` 或
  `cost` 当作 token 分类。
- 每个条形图的分母是当前 turn 已上报分类之和。缺失分类显示 `Not reported`，不按 0 参与分母；
  分类不完整时在已知合计旁显示 `PARTIAL USAGE`。全部已知分类真实为 0 时显示 0 和空条形图，
  不执行除法。

普通状态复用 Message Composer，并覆盖在完整场景上方，不缩小三维画布。S2.11.3 定义四种状态：

| 当前 turn | 草稿 | 按钮 |
| --- | --- | --- |
| 无执行中 | 空 | SEND（禁用） |
| 无执行中 | 有内容 | SEND |
| 执行中 | 空 | STOP |
| 执行中 | 有内容 | QUEUE |

等待人工时 Visual 不复制选项、确认按钮或应答表单，只显示请求数量与 `Open Message`；现有普通
草稿保持不变。`Open Message` 返回同一会话的等待界面并把焦点移到现有输入控件。未结束的人工
请求不进入完成卡片列表；已处理请求必须按同一 job 和 `request_id` 显示结果与处理时间。

### 相机、状态保存与无障碍

场景支持 Focus、Overview、Fit、Follow live、拖拽环绕、滚轮缩放和键盘对象选择。用户手动定位
后关闭 Follow live；滚动卡片、阅读详情或编辑草稿不改变相机。相机、选择对象、记录阅读位置、
相机 Follow live、Messages 阅读跟随状态和未读数按浏览器标签页与会话分别保存，关闭对应实例时
删除。

晶球和标记必须有可读文字，不能只靠颜色、大小或运动表达状态。详情弹窗打开后将焦点移入弹窗，
Tab 焦点限制在弹窗内，关闭后恢复触发控件焦点。减少动态效果开启时停止晶球、输出块和列表移动
动画，滚动立即完成，但所有状态、对象标签和操作仍由文字与 DOM 结构提供。S2.11.4 是键盘焦点、
暂停跟随、`New messages` 和减少动态效果的桌面定稿依据。

## S3.9 Debug 页（work item #271）

桌面 Settings 的 DEBUG 子页（路由 `#/settings/debug`，ABOUT 之前；移动端无入口）只有一个
WEB ROOT 区块，沿用 S3 页面骨架（标题行与首块内容之间不设任何说明文字，见「S3 页面骨架
与标题行」）与设置类表单规范。功能是进程运行期间临时切换 Web 界面静态目录，请求只发
提供页面的本机 podium。

- **结构自上而下**：标题行 `DEBUG` → WEB ROOT 区头 → Current directory 行（标签 + 只读目录值，
  mono 数据值，超长省略号截断、悬停 title 全路径）→ Directory 字段行（标签 + 输入框，
  错误时 err 描边 + 错误文案）→ 操作行右对齐（RESET ghost + SAVE primary）→ Startup directory
  行（只读）→ 页面说明文 `Temporary setting. Restarting podium restores the startup directory.`
  （body 11、`text-dim`、行高 1.5）。
- **目录候选浮层**：复用 S1 workdir 补全形态——输入下方展开、下方内容随之下移（随内容流
  展开，不是绝对定位浮层），每行 = folder 图标 + 目录名 + 全路径，无组头无页脚；行数多走统一
  滚动规范。点选候选只填入输入框并收起浮层，不自动保存、不动最近工作目录。
- **交互状态（S3.9.1 定稿图四态）**：SAVED（成功轻提示，等宽文字 + 对勾，同全局复制轻提示
  规格）；CANDIDATES（候选浮层展开）；SUBMITTING（SAVE / RESET 禁用，SAVE 填充 accent-soft）；
  SAVE FAILED（输入框 err 描边 + 接口错误原文 `code · message`，输入保留，Startup directory
  行随错误文案下移）。
- **取值与控件**：颜色、字号、圆角、间距全部取既有设计变量与既有组件（Input、Button、
  Toast、目录补全），不新增设计变量；画板扫描值无对应 token 的按数值规则保留 px 并注明来源，
  实测差异留档 `musical/frontend/visual/calibration/s39-debug/README.md`。

## S4 conductor 网站（work items 288、302）

conductor 服务自己的页面（首页、登录、注册、服务列表），画板登记与导出说明见
[README.md](README.md)「Conductor 网站（S4 系列）」，控件去向见
[navigation.md](navigation.md)「S4 conductor 网站」。与 S1–S3 的 musical 控制台不同，
这些页面由 conductor 服务端直接提供。

- **取值**：颜色、字体、圆角、间距全部取 `design-tokens.md`，不新增变量。首页 S4 与
  登录页 S4.1 固定使用 paper；首页中的深色能力横条单独使用 terminal 的对应颜色。
  注册、服务列表、设备授权确认等其他 S4 页面继续使用 terminal。
- **首页与登录顶栏**：1440 宽时高 82，最大内容宽 1312，两侧各留 64；左端为 40 × 40
  标志与 CONDUCTOR 字标。首页中部是 Product、Templates、Task flow、Download，右端是
  Sign in 与 Get Conductor；登录页右端只显示 Create account。内容宽度低于 1200 时两侧
  留 32，低于 600 时留 16；低于 1024 时首页导航另起一行并允许换行。其他 S4 页面继续
  使用原有 50 高顶栏、18 × 18 标志与右侧页面操作。
- **首页首屏（S4）**：1440 × 2200 定稿图为尺寸来源。首屏左列 430，列间距 70；主标题
  “One template. Every agent. One result.” 使用 Inter 600、61px、行高 1.04、字距
  -3px，中间一行取 `accent`。右列显示 `S3.3-template-editor.png` 的网站资源副本，图下按
  Plan、Review、Build、Approve、Deliver 排列。标题下方提供 macOS 下载和 Templates
  定位链接，提供方列表仅作说明。
- **首页任务与下载**：模板说明之后，任务区左列使用 `S2.2-console-completed.png` 的网站
  资源副本，右列说明执行记录、人工输入和产物。其后是深色能力横条。下载目录按 macOS、
  Linux、Windows、iOS、iPadOS、Android 排列；只有 macOS arm64 DMG 与 Linux x86_64
  是链接并显示下载箭头，其他平台没有链接、箭头或键盘焦点。页脚保留品牌与分隔线。
- **首页窄屏**：内容宽度低于 1024 时，首屏按标题、操作、模板图排列；任务说明与任务图
  相邻排列；下载目录为三列。低于 600 时，两侧留 16，流程步骤换行，任务区改为单列，
  能力条目纵向排列，下载目录改为两列。图片随容器缩放，页面不得横向溢出。
- **登录卡（S4.1）**：桌面为 400 宽居中卡，`bg-panel` r8、`border-subtle` 描边；小屏
  最大宽度为视口减 32。标题 Sign in 使用 Inter 26/600。已启用的 Google、GitHub、
  自定义 OIDC 按此顺序显示在密码表单之前；按钮通栏且至少 44 高，左侧 22px 标记，
  中间为 Continue with {display name}，右侧为跳转箭头。按钮组存在时显示 “or” 分隔线，
  零项启用时同时省略按钮组和分隔线。Email、Password 与 Sign in 均为 44 高，输入框取
  `bg-elevated`，提交按钮取 `text-primary` 底与 `bg-panel` 字。
- **登录状态图与窄屏**：S4.1 主图显示三个提供方；S4.1.1 只显示密码表单；S4.1.2 显示
  单个提供方；S4.1.3 显示 “Sign-in options could not be loaded.”、Retry 和仍可使用的
  密码表单。第三方回调错误显示在按钮组下方并由 `aria-live` 播报。发起请求期间按钮禁用；
  429 显示剩余等待秒数后恢复。低于 600 时顶栏标志缩为 34，卡片内边距取 24，卡片离顶
  32；长的自定义名称可换行，不能挤出按钮。
- **注册认证卡（S4.2）**：继续使用原有 400 宽 terminal 卡片。标题 mono 20/700；输入框
  34 高，提交按钮 34 高，卡底链接 Inter 12 `accent`。Password 下显示 “Use 12–128
  characters.”。
- **服务列表（S4.3）**：标题行按「S3 页面骨架与标题行」——SERVICES（body 15/700/
  字距 2/全大写）+ accent 计数；列头 NAME / STATUS / LAST SEEN（mono 9.5/700/
  字距 1/`text-dim`）；服务行 1160 × 48、`bg-panel` r3：名称 mono 11/600
  `text-primary`，状态 = 6px 圆点（Online 取 `ok`（terminal 皮肤下与 `accent`
  同值），Offline 取 `text-dim`）+ mono 10 文字，上次连接 mono 10/`text-dim`
  （空值显示 `—`），行尾「Open Web」26 高小按钮（在线 primary，offline 同尺寸
  disabled：`bg-inset` + `text-dim`）与删除图标（12 宽 trash 简形，`text-secondary`，
  悬停 `err`）。行下脚注 mono 9.5/`text-dim`。
- **空状态（S4.3.1）**：40px accent logo mark 居中，No services yet（Inter 13/600/
  `text-primary` 居中），两行引导（Inter 11.5/`text-dim` 居中）。
- **删除确认（S4.3.2）**：复用「C / Confirm Modal」——`scrim` 遮罩 + 420 宽
  `bg-elevated` r8 弹窗：标题 mono 12/700 全大写，正文 Inter 12.5/行高 1.6
  `text-secondary`，底部右对齐 Cancel（ghost）+ Delete service（danger），均为
  29 高。
- **设备授权确认（S4.4，`/activate?code=...`）**：stand 或 podium CLI 发起登录时
  打开的确认页。未登录先跳 `/login`，登录成功后回到本页。页面复用认证卡骨架：
  400 宽居中卡 `bg-panel` r8、内边距 28、标题 mono 20/700。卡内两段信息——
  Device 标签（body 11 `text-dim`）+ 设备名（mono 12 `text-primary`，取数为
  `GET /api/conductor/device-codes/{user_code}`，设计方案 §6 已定案：只读查询、
  网站会话 Cookie 保护、404 无此码或已过期、独立 IP 限流 `device_info_ip`）；
  Access 说明（Inter 12.5/行高 1.6/`text-secondary`，讲清批准后授予的访问范围：
  账号经由 conductor 访问该 podium 的 web 控制台、API 与 WebSocket）。按钮通栏：
  Authorize device（primary 34 高）在上，Cancel（ghost 34 高）在下，间距 8。
  批准 = `POST /api/conductor/device-codes/approve`（带 Cookie 与 `user_code`），
  成功后卡内显示确认文（Inter 12/`accent`），该页不再有可点按钮；409 已使用、
  404 已过期或 400 参数不合法时，卡内显示 `code · message` 错误行（Inter 12/
  `err`）并只保留 Cancel。打开该页本身不产生批准动作（不通过 GET 完成批准）。
- **错误与会话**：字段错误 = `err` 描边 + 字段下方 `code · message`（接口错误原文，
  全英文）；429 附剩余秒数；401 会话过期跳 `/login`，登录成功后回到原页面；登出清
  Cookie 回首页。S4 页面整页滚动（营销页与账号页不受应用内滚动组件约束），页面内部
  不出现独立滚动容器。
