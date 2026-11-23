# Conductor Web 定稿设计图与设计规范

这个目录存放 Conductor Web 界面的定稿设计图和设计规范。所有 Web 页面的视觉样式、控件状态、颜色变量、布局规则，都以这个目录为准。

设计图源文件在 Penpot 上：自建实例 `https://penpot.impush.cc`，团队 **PushLab**，项目 **conductor**，文件 **conductor-web**（用浏览器登录后打开即可编辑）。改动设计时，先在 Penpot 里改画板，再从 Penpot 导出图片替换本目录同名文件，不要直接改图片。页面结构或控件形态发生变化时，更新画板和定稿图是写页面代码的前提；不能拿旧图提高视觉测试阈值来代替。

`designs/conductor-web.pen`（pen.dev 格式）已于 2026-11-01 删除：pencil 工具停止服务后，定稿已全部迁到 Penpot 并按走查批次 G 完成改稿，以 Penpot 文件为唯一源。

导出说明：本目录图片用 Penpot 的画板导出功能按 1 倍清晰度导出（画板尺寸即图片尺寸，如 1440x900）。2026-11-01 批 G 之前的旧图为 2 倍清晰度，重新做像素对比校准时注意分辨率差异。

## 目录内容

| 路径 | 内容 |
| --- | --- |
| `screens/` | 62 张页面定稿图，每张对应设计稿里的一个页面（S 开头） |
| `components/` | 24 个组件定稿图，每张对应一个可复用组件（C 开头） |
| `design-tokens.md` | 颜色变量、字体、圆角、间距的全部取值 |
| `design-spec.md` | 设计原则、布局状态、控件规范、皮肤构成、密度规范 |
| `navigation.md` | 页面导航地图：每个页面有什么控件、点了去哪 |
| `components.md` | 组件清单：每个组件的尺寸、用途、使用位置 |

## 页面定稿图清单（screens/）

| 文件 | 内容 |
| --- | --- |
| `S0-navigation-and-controls.png` | 全部页面的导航地图和控件去向总览 |
| `S0.1-skins-and-tokens.png` | 三套皮肤预览、字体展示、terminal 皮肤颜色变量 |
| `S0.2-layout-states.png` | 四种布局状态（默认、侧栏收起、双栏收起、超宽屏）和发送按钮四态 |
| `S0.3-control-library.png` | 全部控件的默认态和交互状态样式（按钮、下拉、输入框、文字、边框圆角、标签页、图标按钮、链接、滚动条、语法高亮） |
| `S0.4-appearance-spec.png` | 一套皮肤由哪些颜色变量组成、固定不变的项目、皮肤从哪来、密度规范 |
| `S1-open-session-new.png` | 新建会话弹窗（空白页签） |
| `S1.1-open-session-history.png` | 新建会话弹窗（打开历史页签，按服务器筛选） |
| `S1.2-open-session-workdir.png` | workdir 输入时的补全浮层（本地最近记录置顶 + 服务器目录候选） |
| `S1.3-open-session-history-empty.png` | 打开历史页签的空状态（服务器还没有任何会话） |
| `S2-console-waiting-human.png` | 任务执行台主界面基准稿：等待人工输入状态 |
| `S2.1-console-running.png` | 任务执行台：执行中流式输出状态（直接对话轮次，事件平铺、无 job 分段头） |
| `S2.2-console-completed.png` | 任务执行台：执行完成状态 |
| `S2.3-console-failed.png` | 任务执行台：执行失败状态 |
| `S2.4-console-draft.png` | 任务执行台：空白会话（首次发送前） |
| `S2.4.1-console-model-groups.png` | 输入区 MODELS 下拉的分组展示（同名模型按账户/套餐归组） |
| `S2.4.2-console-template-auto-choose.png` | 已选模板时输入区只显示 TEMPLATE 与 AUTO CHOOSE |
| `S2.5-console-collapsed.png` | 任务执行台：侧栏收起、历史 turn 折叠 |
| `S2.6-console-file-viewer.png` | 任务执行台：文件查看抽屉（代码文件） |
| `S2.7-console-terminal.png` | 任务执行台：底部终端面板（高 280） |
| `S2.8-console-markdown-preview.png` | 任务执行台：文件查看抽屉（Markdown 预览） |
| `S2.9-console-sidebar-empty.png` | 任务执行台：侧栏没有已打开会话时的空状态 |
| `S2.11-visual-running.png` | 任务执行台 Visual 模式：执行中、输出块轨迹、独立消息卡片、固定结果入口与完整 Turn info 执行列表 |
| `S2.11.1-visual-waiting.png` | 任务执行台 Visual 模式：等待人工输入与 Open Message 入口 |
| `S2.11.2-visual-narrow.png` | 任务执行台 Visual 模式：390 × 844 窄屏参考稿（不属于当前桌面版本的实现和验收范围） |
| `S2.11.3-visual-composer-states.png` | Visual 输入区：空闲空草稿、空闲有草稿、执行中空草稿、执行中有草稿四种状态 |
| `S2.11.4-visual-accessibility.png` | Visual 键盘焦点、暂停跟随、新消息入口及减少动态效果说明 |
| `S2.11.5-visual-narrow-messages.png` | Visual 390 × 844 窄屏 Messages 抽屉参考稿（后续版本使用） |
| `S2.11.6-visual-narrow-turn-info.png` | Visual 390 × 844 窄屏 Turn info 抽屉与执行列表参考稿（后续版本使用） |
| `S3-settings.png` | 设置中心：外观（皮肤卡、密度） |
| `S3.1-settings-servers.png` | 设置：服务器管理列表 |
| `S3.1.1-settings-server-add.png` | 设置：新增服务器面板（展开态） |
| `S3.1.2-settings-server-edit.png` | 设置：编辑服务器面板 |
| `S3.2-settings-templates.png` | 设置：编排模板列表 |
| `S3.3-template-editor.png` | 设置：编排画布（模板编辑器） |
| `S3.3.1-step-inspector-agent.png` | 步骤检查面板：agent 步骤的全部字段（BASIC / I/O / ROUTES 三个页签） |
| `S3.3.2-step-inspector-human.png` | 步骤检查面板：human 步骤的字段差异 |
| `S3.3.3-list-editor-states.png` | 列表编辑器的五种状态（静态、行悬浮、编辑、新增、拖拽排序） |
| `S3.3.13-additional-inputs-editor.png` | 步骤附加输入编辑器：有序条目、Prompt title、缺省标题、保存错误与窄屏状态 |
| `S3.4-settings-providers.png` | 设置：模型服务商列表 |
| `S3.5-settings-storage.png` | 设置：存储 |
| `S3.6-settings-about.png` | 设置：关于（版本信息 + 居中大 Logo） |
| `S3.7-settings-statistics.png` | 设置：统计页 7 天窗口、四个 provider、较大 token 数值的定稿图；占比图、五类 token 柱图与趋势图同屏展示，更多内容通过设置页统一滚动 |
| `S3.8-settings-extensions.png` | 设置：扩展配置基准态（2026-11-07 Issue #65 返工后 = 同步状态条 + AGENTS.md 编辑 + MCP 服务器 + Skills 四区、全英文；此图仍为旧五区版，待 Penpot 回流重出） |
| `S3.8.1-settings-mcp-editor.png` | 设置：MCP 编辑抽屉（http 形态场景 + stdio 形态解剖条带；值页签组 = base + 按 provider 覆盖；待 Penpot 回流重出，页签原标注「公共值」现界面为英文 base） |
| `S3.9-settings-debug.png` | 设置：Debug（work item #271）——Web 界面静态目录临时切换：当前目录、目录输入、SAVE / RESET、只读启动目录与临时设置说明文 |
| `S3.9.1-debug-states.png` | 设置：Debug 页四种状态（SAVED 成功轻提示 / CANDIDATES 目录候选 / SUBMITTING 提交中 / SAVE FAILED 错误保留输入） |
| `S4-site-home.png` | conductor 网站首页：顶栏（logo + CONDUCTOR + Sign in / Create account）、主标题、说明、双按钮入口与三张能力卡（单账号 / 代理 web 控制台 / API 与 WebSocket），底部署名行 |
| `S4.1-site-login.png` | conductor 网站登录页：居中登录卡（Email、Password、Sign in、指向注册的链接）与卡下会话说明 |
| `S4.2-site-register.png` | conductor 网站注册页：注册卡（Email、Password 与 12–128 字符提示、Create account、指向登录的链接） |
| `S4.3-site-services.png` | conductor 网站服务列表（已登录）：顶栏邮箱 + Sign out、SERVICES 标题与计数、NAME / STATUS / LAST SEEN 列、两行服务（在线 studio 可打开，离线 build-box 禁用）、行尾删除入口与页脚说明 |
| `S4.3.1-site-services-empty.png` | conductor 网站服务列表空状态：logo、No services yet 与两条引导说明 |
| `S4.3.2-site-delete-confirm.png` | conductor 网站删除服务确认弹窗：遮罩 + 确认卡（DELETE SERVICE 标题、后果说明、Cancel 与红色 Delete service） |
| `S4.4-site-device-authorization.png` | conductor 网站设备授权确认页（`/activate?code=...`）：Authorize device 卡（Device 设备名、Access 授权范围说明、Authorize device 主按钮与 Cancel） |

## 组件定稿图清单（components/）

| 文件 | 尺寸（设计稿像素） | 用途 |
| --- | --- | --- |
| `C-Session_Item.png` | 236 × 54 | 侧栏会话条目 |
| `C-Step_Node.png` | 190 × 79 | 编排画布上的步骤节点 |
| `C-Step_Node-For_Each.png` | 190 × 75 | For each 步骤节点的 Penpot 变体；运行界面按 190 × 79 规格实现 |
| `C-Field_Row.png` | 232 × 46 | 表单项行（标签 + 输入框） |
| `C-Skin_Preview.png` | 200 × 132 | 皮肤缩略预览图 |
| `C-ToolCall_Row.png` | 400 × 27 | 消息区工具调用行 |
| `C-Thinking_Row.png` | 400 × 25 | 消息区推理块行 |
| `C-Artifact_Row.png` | 400 × 26 | 消息区产物行 |
| `C-Queue_Row.png` | 700 × 28 | 输入区上方排队条目行 |
| `C-Msg_User.png` | 760 × 49 | 用户发送的消息 |
| `C-Human_Banner.png` | 760 × 131 | 人工请求横幅 |
| `C-Job_Section_Header.png` | 800 × 114 | 消息区 job 分段头（一图含展开 / 收起进行中 / 错误附属行三个状态，行高 28 / 26；多 job 编排轮次用，单 job 直接对话轮次不渲染） |
| `C-Subagent_Group_Row.png` | 760 × 294 | 消息区子代理分组行（一图含收起进行中 / 收起已完成 / 展开 / 内部不可见说明行四个状态，行高 32 / 156 / 26） |
| `C-Human_Request_Row.png` | 760 × 483 | 消息区提问记录行（一图含等待应答 / 已回答 / 已拒绝 / 已取消四个状态，行高 123 / 104） |
| `C-Input_Detail_Drawer.png` | 720 × 3920 | 模板步骤输入详情抽屉（一图含十一种形态 + 移动端宽度（390）下的 Formatter 行：`View prompt` 在窄屏换行进入视口；规格见 components.md「C / Input Detail Drawer」） |
| `C-Logo_Conductor.png` | 400 × 400 | 主 Logo（展示用） |
| `C-List_Editor.png` | 320 × 85 | 列表值编辑器 |
| `C-Logo_Mark_17.png` | 17 × 17 | 顶栏用图标 |
| `C-Logo_Mark_40.png` | 40 × 40 | 空态用图标 |
| `C-Composer-Human_Takeover.png` | 800 × 158 | 人工步骤输入区 |
| `C-Human_Banner-Declared_Input.png` | 760 × 154 | 人工输入步骤提示 |
| `C-Human_Banner-Declared_Verdict.png` | 760 × 167 | 人工枚举选择 |
| `C-Additional_Input_Item.png` | 720 × 500 | 附加输入条目的首项、末项、缺省标题和保存错误状态 |

## 原生 iPad 客户端的画板对应（c_major_ios）

原生 iPhone / iPad 客户端（`c_major/`，设计说明见
[`c_major/c_major_ios/README.md`](../../c_major/c_major_ios/README.md)）的
iPad 版沿用本目录的页面结构，不重新规划页面：

- **主界面按 S2**：顶栏、左栏 264 pt、中央消息与输入列最大 800 pt、右栏
  TURN/FILES 296 pt；收起后左栏 52 pt、右栏 48 pt，展开收起动画 180 ms。
  与 Web 的交互差异：点击切换收展，不做 S0.2 的悬停 1.5 秒展开（触屏没有
  稳定的悬停动作）；收展状态保存在本机，切换会话不变；系统「减少动态效果」
  开启时不播位移动画。可用宽度放不下三栏时改用 iPhone 的页面导航，窗口恢复
  后回到原会话和详情；不压缩消息列文字。
- **文件查看沿用 S2.6**：右侧 720 pt 全高覆盖抽屉，文件树与内容同屏、背景
  遮罩与关闭动作不变；打开或关闭后三栏与阅读位置不变。iPad 的其他 Web 抽屉
  也按对应桌面页面呈现，只有 iPhone 把抽屉入口改为推入新页面。
- **设置按 S3**：左导航与内容区。Templates 沿用 S3.3「画布 + 检查区」的
  操作关系（左栏列模板层与步骤，右栏按选中对象显示检查区），但步骤连线
  画布不在原生端绘制或编辑，画布数据随保存原样带回。范围：Appearance
  （含 CUSTOM 自定义皮肤）、Servers、Templates、Providers、Storage、
  Statistics、Extensions、About。Web 独有的 Debug（S3.9）只用于切换 Web 静态
  目录，原生客户端没有对应资源，不进入。内置外观八套：terminal、phantom、
  paper、ember、orchid、glacier、dusk、slate，首次 terminal；颜色取值见
  [design-tokens.md](design-tokens.md)，自定义皮肤走 podium 的 custom-skins
  接口。
- **不进入 iPad 原生版的画板**：S2.11 系列 Visual 执行视图（原生客户端不做
  Visual）；S2.11.2 / S2.11.5 / S2.11.6 窄屏参考稿同属 Visual 范围。

本目录画板仍是 Web 的实现与验收基线；原生 iPad 版按上述对应实现，不改这些
画板，也不对原生版做像素对比。

## 使用规则

1. 实现 Web 页面时，先按上面的清单找到对应定稿图，按图实现布局和内容。
2. 颜色、字体、圆角、常用间距必须取自 `design-tokens.md` 对应的 CSS 变量；画板明确标出的尺寸与位置可按该文件的数值规则写入 CSS。
3. 控件的默认态和交互状态必须遵守 `design-spec.md` 里的控件规范。
4. 新增或改动页面、控件时，先在 Penpot 的 conductor-web 文件里画出定稿，再导出图片、更新这里的清单和文档。滚动区域必须按 `design-spec.md` 的统一组件实现。

### S2.11 Visual 画板

下表登记 S2.11 的全部 Penpot 定稿画板。当前 Visual 版本只实现和验收桌面画板：
`S2.11`、`S2.11.1`、`S2.11.3`、`S2.11.4`。三张 390 × 844 画板保留为后续窄屏
实现参考，本轮不得因这些画板扩大开发和验收范围。

| 画板 | Penpot ID | 导出图 | 当前范围 |
| --- | --- | --- | --- |
| Running and queue | `5692d1be-897c-80fe-8008-f5d2b60579b5` | `screens/S2.11-visual-running.png` | 桌面基准 |
| Waiting and Open Message | `5692d1be-897c-80fe-8008-f5d2b7c9306a` | `screens/S2.11.1-visual-waiting.png` | 桌面基准 |
| Narrow screen | `5692d1be-897c-80fe-8008-f5d2b97543b2` | `screens/S2.11.2-visual-narrow.png` | 后续参考 |
| Composer states | `e0a5f27e-c432-8029-8008-f6b693539bad` | `screens/S2.11.3-visual-composer-states.png` | 桌面状态 |
| Keyboard and reading | `e0a5f27e-c432-8029-8008-f6b6a3233dc3` | `screens/S2.11.4-visual-accessibility.png` | 桌面状态 |
| Narrow messages | `e0a5f27e-c432-8029-8008-f6b6dfe9548b` | `screens/S2.11.5-visual-narrow-messages.png` | 后续参考 |
| Narrow turn info | `e0a5f27e-c432-8029-8008-f6b6e18bf67c` | `screens/S2.11.6-visual-narrow-turn-info.png` | 后续参考 |

实现 S2.11 时必须同时读取五份设计文档：本文件负责画板登记；`design-tokens.md` 负责变量；
`design-spec.md` 负责对象、数据和交互规则；`navigation.md` 负责控件去向；`components.md`
负责场景对象与覆盖信息区的组成。画板中的示例文字和数字只用于排版，实际界面必须读取真实会话、
任务、消息、输出块和用量数据。


## Providers 候选区补充（多 provider 顺序切换，2026-11-14）

agent 步骤新增 `providers` 候选列表（交互与写法规格见 [components.md](components.md)
「Providers 候选区」与「C / Step Node」「C / Job Section Header」的 2026-11-14 增补）：
Basic 页签旧单候选格式四个平铺字段 + Add provider 入口，加第二行起切候选卡片
（grip 拖拽排序、首行 default 标记、行删除、每行独立四项选择）；画布节点与移动端
节点执行者行显示第一家与候选总数 ×N；时间线 job 芯片对切换后的尝试追加 a{n} 标记。
**S3.3 / S3.3.1 / C-Step_Node 画板更新与定稿图重导出待 Penpot 改板后补**
（2026-11-14 登记，musical/README 偏差表同条目）；新增形态不触既有基准图——旧
格式界面除 Add provider 按钮外零变化，不修改其他区域和现有像素阈值。

## StepResponse Consume 补充（Issue #183）

S3.3.1 / S3.3.2 的 Outputs 内置 StepResponse 行下增加 Consume（always / once）；
StepResponse 行与 Consume 共用一个外框，和自定义输出条目保持一致。
detector Basic 的 Limit 后增加 StepResponse consume。复用既有表单控件，
准确字段位置见 components.md。对应旧定稿图尚未包含此配置，新增行及其后内容
下移为本次明确的设计偏差；不修改其他区域和现有像素阈值，验收须实际打开页面。

### S3.3.4 — Template validation errors

Penpot board `a5f27f67-90b3-8038-8008-f233682c29d3`, exported as [S3.3.4-template-validation.png](screens/S3.3.4-template-validation.png), specifies the red error border and footer navigation. This state variant uses the existing S3.3 board; the previously documented full inspector redesign remains separate.


### Sub-template editor (Issue #248)

The saved-template call controls are specified by these editable Penpot boards on the S3 settings page:

| Board | ID | Export |
| --- | --- | --- |
| S3.3.5 Basic | `2b66c613-add9-80a6-8008-f5123e79852a` | [Basic](screens/S3.3.5-sub-template-basic.png) |
| S3.3.6 I/O | `2b66c613-add9-80a6-8008-f512608b667d` | [I/O](screens/S3.3.6-sub-template-io.png) |
| S3.3.7 Advanced | `2b66c613-add9-80a6-8008-f51261206b62` | [Advanced](screens/S3.3.7-sub-template-advanced.png) |
| S3.3.8 Template level without named inputs | `2b66c613-add9-80a6-8008-f512618cea1a` | [Template level](screens/S3.3.8-sub-template-inputs.png) |
| S3.3.9 States and mobile | `05b9aaf9-3994-8062-8008-f51b220d63c6` | [States](screens/S3.3.9-sub-template-states.png) |
| S3.3.13 Additional inputs | `ff478610-3b95-8076-8008-f73aa339d51d` | [Additional inputs](screens/S3.3.13-additional-inputs-editor.png) |

S3.3.6 places the ordered Additional inputs list before the legacy declared-name Input mapping. S3.3.8 shows Template level without a named inputs editor. S3.3.9 specifies a selected artifact for a called template with no declared inputs and the matching mobile form. The called template remains independent of parent step names.

### Additional inputs editor (Issue #270)

Penpot board `ff478610-3b95-8076-8008-f73aa339d51d`, exported as [S3.3.13-additional-inputs-editor.png](screens/S3.3.13-additional-inputs-editor.png), defines the ordered additional-input list shared by agent, human and sub-template steps. It includes the built-in `Original requirement · Turn input` source, its helper text, the current-turn startup note, two selected inputs, source keys, editable prompt titles, generated heading previews, move and remove actions, the empty state, the artifact-name fallback, the save error, a long value and the 390 px layout.

The S3.3.6 sub-template I/O board uses the same list before Input mapping. Its export now has a height of 890 px so both ordered items and the existing output controls remain visible.

The agent board `613007c9-e650-8079-8008-ded9ec6a825b` and human board `613007c9-e650-8079-8008-ded64dbd98c9` show the same ordered list in their I/O columns. The component board `ff478610-3b95-8076-8008-f73e9999cca3`, exported as [C-Additional_Input_Item.png](components/C-Additional_Input_Item.png), defines the first-item, last-item, missing-title and save-error states.

Issue #249 adds formatted outputs and Format retries to S3.3.6 / S3.3.7, plus:

| Board | ID | Export |
| --- | --- | --- |
| S3.3.10 Transition conversation | `a408edec-5827-8078-8008-f53229da1a6e` | [Transition](screens/S3.3.10-transition-conversation.png) |
| S3.3.11 Mobile transition | `fb34fdd6-5951-8011-8008-f534c01b54d4` | [Mobile interaction](screens/S3.3.11-mobile-transition.png) |
| S3.3.12 Human prompts and save conflict | `f4e31fe5-b60b-8025-8008-f6456431a9b6` | [Prompts and conflict](screens/S3.3.12-human-follow-up-prompts.png) |

Exports use Penpot-generated SVG rasterized at 1× in Chromium with embedded Inter and JetBrains Mono fonts, because the export service falls back to a serif font. The SVG geometry and text remain unchanged. S3.3.5–8 are pixel-comparison targets at the existing 1% threshold; S3.3.8 is 296 × 520 and the other inspector targets remain 296 × 620. S3.3.9 documents selected-input, missing, empty, confirmation, node and shared mobile states. These boards supplement the existing S3.3 canvas rather than changing its routing layout.

### Debug 页面（S3.9 / S3.9.1，work item #271）

桌面 Settings 左侧导航在 ABOUT 前新增 DEBUG 项（terminal 图标，路由 `#/settings/debug`；
移动端无入口）。画板在 Penpot conductor-web 文件的 S3 设置页：`S3.9 / Debug`（默认态）
导出 [S3.9-settings-debug.png](screens/S3.9-settings-debug.png)，`S3.9.1 / Debug states`
（四状态解剖）导出 [S3.9.1-debug-states.png](screens/S3.9.1-debug-states.png)。

受导航变化影响的 Settings 画板已同步重绘 DEBUG 项并重新导出：S3、S3.1、S3.1.1、S3.1.2、
S3.2、S3.4、S3.5、S3.6、S3.7、S3.8、S3.8.1 共 11 张；其中 S3.6 About 画板同时移除超出
范围的 Web UI 目录表单、恢复原布局（版本信息 + 居中大 Logo）。页面规格见
[navigation.md](navigation.md)「S3.9 Debug」、[design-spec.md](design-spec.md)「S3.9 Debug 页」与
[components.md](components.md)「S3.9 Debug 页复用组件」；像素对比已入矩阵（页面图 1% 通过线，
画板改稿重导出前按实测量失败），消除差异与复测定线流程见
`musical/frontend/visual/calibration/s39-debug/README.md`。

## Conductor 网站（S4 系列，work item 288）

S4 系列是 conductor 网站本身的定稿：首页、登录、注册与登录后的服务列表。它和 S1–S3 的
musical 控制台是两个产品面：S4 的页面由 conductor 服务端直接提供，访问规则见仓库协议
文档（`/`、`/login`、`/register` 无需登录，`/services` 需要网站会话 Cookie，musical 走
`/p/{service_id}/web/` 代理前缀）。

画板源文件在 Penpot PushLab 团队的 **Conductor — iPhone** 文件（与 iOS 原生端同一文件），
页面 **06 · Conductor site**；musical 控制台的画板仍以 conductor-web 文件为准，不变。
本轮 Penpot MCP 连接挂在该文件上，因此 S4 与 stand、iOS 的画板都在这个文件里，画板
ID 如下：

| 画板 | Penpot ID | 导出图 |
| --- | --- | --- |
| S4 / Site home | `370e516b-7936-80c2-8008-fc7b3bb8f357` | [S4-site-home.png](screens/S4-site-home.png) |
| S4.1 / Login | `370e516b-7936-80c2-8008-fc7b5295a56b` | [S4.1-site-login.png](screens/S4.1-site-login.png) |
| S4.2 / Register | `370e516b-7936-80c2-8008-fc7b531e521c` | [S4.2-site-register.png](screens/S4.2-site-register.png) |
| S4.3 / Services | `370e516b-7936-80c2-8008-fc7b6c0ace4e` | [S4.3-site-services.png](screens/S4.3-site-services.png) |
| S4.3.1 / Services empty | `370e516b-7936-80c2-8008-fc7b6cae23dd` | [S4.3.1-site-services-empty.png](screens/S4.3.1-site-services-empty.png) |
| S4.3.2 / Delete service confirm | `370e516b-7936-80c2-8008-fc7b8e2ae20b` | [S4.3.2-site-delete-confirm.png](screens/S4.3.2-site-delete-confirm.png) |
| S4.4 / Device authorization | `370e516b-7936-80c2-8008-fc7b52e80569` | [S4.4-site-device-authorization.png](screens/S4.4-site-device-authorization.png) |

导出方式与既有约定一致：定稿 SVG 在 Chromium 里按 1 倍清晰度栅格化（1440 × 900，
画板尺寸即图片尺寸），字体按 `design-tokens.md` 内嵌 Inter 与 JetBrains Mono。
S4 系列本轮 SVG 的实际来源见下方「已知画板偏差」；页面规格见
[design-spec.md](design-spec.md)「S4 conductor 网站」，控件去向见
[navigation.md](navigation.md)「S4 conductor 网站」，复用组件见
[components.md](components.md)「Conductor 网站组件」。

页面级要点（详见上述规范条目）：

- 网站固定使用 terminal 皮肤的 16 个颜色变量，不提供换肤入口；字体、圆角、间距全部
  取自 `design-tokens.md`，不新增值。
- 已知画板偏差：S4 系列导出图为本地生成的定稿 SVG（penpot.impush.cc 服务端故障
  期间按 design-spec 定义直接产出，尺寸、配色、文案与规格一致——`get-profile`
  接口对所有会话 30 秒超时后 500，登录页与插件页均无法加载，MCP 配对无法建立）；
  顶栏与空状态的 logo mark 为简化矢量 chip（accent 底 + 深色指挥棒简形）。Penpot
  恢复后按同一 SVG 重建画板即可 1:1 对齐；实现按 design-spec 的口径取 accent 色
  标准 `C / Logo Mark` 资源。
- 首页只做用途介绍与登录 / 注册两个入口；服务列表显示名称、在线状态、上次连接时间、
  打开 Web 与删除服务；离线服务不可打开但可删除；无服务时显示空状态画板。
- 删除服务复用 Confirm Modal 形态，动作是 `DELETE /api/conductor/devices/{device_id}`；
  成功后列表条目移除，podium 本身继续本地运行。
- 设备授权确认页（S4.4）服务 stand 的 `Sign in…` 与 podium CLI 登录：未登录先跳
  `/login`，页内显示设备名与批准后的访问范围，`POST /api/conductor/device-codes/approve`
  完成批准；打开页面本身不触发批准，409 / 404 / 400 在卡内显示错误行。控件去向与
  规格见 navigation.md 与 design-spec.md 的「S4.4」条目。
- 会话过期（401）跳回 `/login`，登录成功后回到原页面；表单错误在字段下方显示
  `code · message`，429 显示剩余等待秒数。
