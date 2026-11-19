# 设计变量（design tokens）

这个文件列出设计稿里定义的全部设计变量：颜色、字体、圆角、间距。实现 Web 界面时，颜色、字体、圆角、间距必须从这里取值，不允许另起新值。

颜色变量按皮肤（skin）分八组取值，通过主题轴 `skin` 切换。内置八套皮肤：`terminal`（默认，荧光绿）、`phantom`（暗色，电青）、`paper`（亮色，纸面），以及 `ember`（参考 Monokai）、`orchid`（参考 Dracula）、`glacier`（参考 Nord）、`dusk`（参考 Tokyo Night）、`slate`（参考 One Dark Pro）五套暗色皮肤（2026-11-11 新增）。换皮肤只换颜色，不换字体、字号、圆角、间距、布局。自定义皮肤（podium 存储）复用同一组 16 个变量键，取值规则见本节末尾。

## 一、颜色变量

### 1. 随皮肤变化的变量（18 个）

18 个变量在各皮肤下的用途固定，取值按皮肤分表：

| 变量名 | 用途 |
| --- | --- |
| `bg-base` | 页面底色 |
| `bg-panel` | 侧栏、卡片底、消息条目底 |
| `bg-elevated` | 浮层、下拉、选中行 |
| `bg-inset` | 输入框、凹槽 |
| `border-subtle` | 分隔线、默认描边 |
| `border-strong` | 强调描边、浮层边 |
| `text-primary` | 主文字 |
| `text-secondary` | 次文字、区块标题 |
| `text-dim` | 辅助文字、placeholder |
| `accent` | 主强调、focus、主要操作按钮 |
| `accent-soft` | 选中底色（页签、chip、行） |
| `accent-disabled` | 提交中主按钮填充（S3.9.1 定稿色） |
| `accent-disabled-text` | 提交中主按钮文字（S3.9.1 定稿色） |
| `ok` | 在线、成功 |
| `warn` | 警告、draft 标记、人工请求 |
| `err` | 错误、失败、danger |
| `err-soft` | 危险操作底色（danger 按钮悬浮、确认弹窗按钮悬浮） |
| `info` | 信息、链接辅助 |

#### terminal（默认，荧光绿）

| 变量名 | 取值 |
| --- | --- |
| `bg-base` | `#0A0E0A` |
| `bg-panel` | `#0E140E` |
| `bg-elevated` | `#141C14` |
| `bg-inset` | `#070A07` |
| `border-subtle` | `#1D281D` |
| `border-strong` | `#2E4030` |
| `text-primary` | `#D8E6D8` |
| `text-secondary` | `#8DA68D` |
| `text-dim` | `#54684F` |
| `accent` | `#4AFF8A` |
| `accent-soft` | `#16301F` |
| `accent-disabled` | `#216337` |
| `accent-disabled-text` | `#1B4C2B` |
| `ok` | `#4AFF8A` |
| `warn` | `#FFB84A` |
| `err` | `#FF5F5F` |
| `err-soft` | `#FF5F571F` |
| `info` | `#4AC8FF` |

#### phantom（暗色，电青）

| 变量名 | 取值 |
| --- | --- |
| `bg-base` | `#0B0B14` |
| `bg-panel` | `#10101C` |
| `bg-elevated` | `#171728` |
| `bg-inset` | `#080812` |
| `border-subtle` | `#24243E` |
| `border-strong` | `#38385C` |
| `text-primary` | `#E4E4F6` |
| `text-secondary` | `#9595BA` |
| `text-dim` | `#5D5D82` |
| `accent` | `#5AE0FF` |
| `accent-soft` | `#12303C` |
| `accent-disabled` | `#275666` |
| `accent-disabled-text` | `#1F404F` |
| `ok` | `#5AFFC8` |
| `warn` | `#FFB84A` |
| `err` | `#FF6A8A` |
| `err-soft` | `#FF6B8A1F` |
| `info` | `#8A7AFF` |

#### paper（亮色，纸面）

| 变量名 | 取值 |
| --- | --- |
| `bg-base` | `#F2F0E9` |
| `bg-panel` | `#FAF8F2` |
| `bg-elevated` | `#FFFFFF` |
| `bg-inset` | `#E9E6DC` |
| `border-subtle` | `#DCD8CC` |
| `border-strong` | `#C2BDAE` |
| `text-primary` | `#242720` |
| `text-secondary` | `#5D6152` |
| `text-dim` | `#9A9E8B` |
| `accent` | `#0E7A3D` |
| `accent-soft` | `#DDEEDD` |
| `accent-disabled` | `#A2C7AD` |
| `accent-disabled-text` | `#B9D2BE` |
| `ok` | `#1D8A4C` |
| `warn` | `#B06900` |
| `err` | `#C23A3A` |
| `err-soft` | `#C6282814` |
| `info` | `#2266CC` |

#### ember（参考 Monokai：暖炭底、荧光黄主强调）

| 变量名 | 取值 |
| --- | --- |
| `bg-base` | `#1D1E18` |
| `bg-panel` | `#242520` |
| `bg-elevated` | `#2E2F27` |
| `bg-inset` | `#161711` |
| `border-subtle` | `#34352B` |
| `border-strong` | `#4A493E` |
| `text-primary` | `#F4F4EE` |
| `text-secondary` | `#A6A499` |
| `text-dim` | `#75715E` |
| `accent` | `#FFD866` |
| `accent-soft` | `#383115` |
| `accent-disabled` | `#6C5F33` |
| `accent-disabled-text` | `#564C2C` |
| `ok` | `#A6E22E` |
| `warn` | `#FD971F` |
| `err` | `#F92672` |
| `err-soft` | `#F926721F` |
| `info` | `#66D9EF` |

#### orchid（参考 Dracula：深紫夜底、紫罗兰主强调）

| 变量名 | 取值 |
| --- | --- |
| `bg-base` | `#191A24` |
| `bg-panel` | `#1F202B` |
| `bg-elevated` | `#2A2C3A` |
| `bg-inset` | `#14151E` |
| `border-subtle` | `#303348` |
| `border-strong` | `#44475A` |
| `text-primary` | `#F1F1F7` |
| `text-secondary` | `#A3AAC6` |
| `text-dim` | `#6272A4` |
| `accent` | `#BD93F9` |
| `accent-soft` | `#302A4D` |
| `accent-disabled` | `#52446F` |
| `accent-disabled-text` | `#423859` |
| `ok` | `#50FA7B` |
| `warn` | `#FFB86C` |
| `err` | `#FF5555` |
| `err-soft` | `#FF55551F` |
| `info` | `#8BE9FD` |

#### glacier（参考 Nord：冷蓝灰底、冰青主强调）

| 变量名 | 取值 |
| --- | --- |
| `bg-base` | `#262B35` |
| `bg-panel` | `#2E3440` |
| `bg-elevated` | `#3B4252` |
| `bg-inset` | `#20252E` |
| `border-subtle` | `#3A4150` |
| `border-strong` | `#4C566A` |
| `text-primary` | `#ECEFF4` |
| `text-secondary` | `#A7B1C2` |
| `text-dim` | `#6F7D94` |
| `accent` | `#88C0D0` |
| `accent-soft` | `#2C3E49` |
| `accent-disabled` | `#485F6B` |
| `accent-disabled-text` | `#3E505C` |
| `ok` | `#A3BE8C` |
| `warn` | `#EBCB8B` |
| `err` | `#BF616A` |
| `err-soft` | `#BF616A1F` |
| `info` | `#81A1C1` |

#### dusk（参考 Tokyo Night：深夜蓝底、晴蓝主强调）

| 变量名 | 取值 |
| --- | --- |
| `bg-base` | `#14141D` |
| `bg-panel` | `#1A1B26` |
| `bg-elevated` | `#24283B` |
| `bg-inset` | `#0F0F16` |
| `border-subtle` | `#292E42` |
| `border-strong` | `#414868` |
| `text-primary` | `#C8D3F5` |
| `text-secondary` | `#9AA5CE` |
| `text-dim` | `#565F89` |
| `accent` | `#7AA2F7` |
| `accent-soft` | `#20304F` |
| `accent-disabled` | `#384669` |
| `accent-disabled-text` | `#2E3854` |
| `ok` | `#9ECE6A` |
| `warn` | `#E0AF68` |
| `err` | `#F7768E` |
| `err-soft` | `#F7768E1F` |
| `info` | `#7DCFFF` |

#### slate（参考 One Dark Pro：中性石板底、晴空蓝主强调）

| 变量名 | 取值 |
| --- | --- |
| `bg-base` | `#21252B` |
| `bg-panel` | `#282C34` |
| `bg-elevated` | `#333842` |
| `bg-inset` | `#1B1E24` |
| `border-subtle` | `#353B45` |
| `border-strong` | `#4D5566` |
| `text-primary` | `#DCDFE4` |
| `text-secondary` | `#9DA5B4` |
| `text-dim` | `#5C6370` |
| `accent` | `#61AFEF` |
| `accent-soft` | `#26344A` |
| `accent-disabled` | `#375570` |
| `accent-disabled-text` | `#31485C` |
| `ok` | `#98C379` |
| `warn` | `#E5C07B` |
| `err` | `#E06C75` |
| `err-soft` | `#E06C751F` |
| `info` | `#C678DD` |

#### 自定义皮肤颜色键

自定义皮肤（存 podium，api.md §4.8）复用上面原 16 个变量键（不含 `accent-disabled` / `accent-disabled-text`，键名一致、不得增删）；每个值为 `#` 开头的 6 位或 8 位十六进制颜色（8 位用于 `err-soft` 这类带透明度的值）。五套 2026-11-11 新增皮肤的配色取各家标志性底色、强调色与状态色的意象，按本项目 18 变量的结构与对比度要求重新定值，不逐字节照抄任何主题文件。自定义皮肤不存 `accent-disabled` / `accent-disabled-text`：这两个变量缺失时组件按 `--accent-soft` / `--text-dim` 回退渲染（S3.9 Debug 提交中按钮）。

随皮肤不变的基准 token（work item #271 新增）：`board-canvas` = `#E8E9EA`（像素对比画板的外框画布色，S3.9.1 导出图底色，见 visual/calibration/s39-debug/README.md）。

### 2. 不随皮肤变化的固定遮罩（2 个）

| 变量名 | 用途 | 取值 |
| --- | --- | --- |
| `scrim` | 弹窗（modal）遮罩 | `#00000099` |
| `scrim-soft` | 抽屉（drawer）背板 | `#00000066` |

### 3. 半透明玻璃效果变量（3 个，不随皮肤）

| 变量名 | 取值 | 用途 |
| --- | --- | --- |
| `glass-fill` | `#FFFFFF12` | 玻璃底 |
| `glass-fill-hover` | `#FFFFFF1E` | 玻璃底（悬浮） |
| `glass-stroke` | `#FFFFFF2E` | 玻璃描边 |

### 4. 服务器分组颜色（6 个，不随皮肤）

侧栏按服务器分组，每个服务类型一个颜色：

| 变量名 | 取值 | 对应服务 |
| --- | --- | --- |
| `svc-codebase` | `#A78BFA` | codebase |
| `svc-registry` | `#22D3EE` | registry |
| `svc-devbox` | `#34D399` | devbox |
| `svc-dns` | `#FBBF24` | dns |
| `svc-ce` | `#60A5FA` | ce |
| `svc-iam` | `#F472B6` | iam |

## 二、字体

| 变量名 | 取值 | 用途 |
| --- | --- | --- |
| `font-display` | JetBrains Mono | 标识、数据、终端 |
| `font-mono` | JetBrains Mono | 代码、等宽数据 |
| `font-body` | Inter | 正文、对话 |
| `font` | Noto Sans SC | 全局默认回退字体 |

字体不开放用户自定义，随 Web 包内置，保证终端质感一致。

### 字号层级（字阶）

| 字号 | 用途 |
| --- | --- |
| 8.5 | 注记 |
| 9.5 | 字段标签（句子式大小写、字距 0；全大写 + 字距 1 的写法已废弃） |
| 10 – 11 | 数据值 |
| 11.5 | 小正文 |
| 13 | 正文 |
| 20 | 页面标题 |

字重：字段标签用 700（加粗），其余常规。

## 三、圆角

设计稿变量值：

| 变量名 | 取值 |
| --- | --- |
| `radius-card` | 16 |
| `radius-ctl` | 10 |
| `radius-pill` | 99（胶囊，全圆角） |
| `radius-row` | 3（行、小块） |
| `radius-panel` | 4（按钮、面板） |
| `radius-page` | 8（页面卡） |
| `radius-chip` | 14（chip） |
| `radius-board` | 6（S3.9.1 状态面板圆角） |
| `radius-icon` | 边长的 22.5%（仅 favicon 这类静态图标按边长百分比取圆角，页面内控件不用） |

控件规范里的圆角档位：

新页面按用途使用 `radius-row`、`radius-panel`、`radius-page`、`radius-chip`。已有的 `radius-card`、`radius-ctl`、`radius-pill` 保留给使用旧规格的控件；不能把 `radius-card` 的 16 当作 r8，也不能把 `radius-ctl` 的 10 当作 r4。

| 档位 | 用途 |
| --- | --- |
| r3 | 行、小块 |
| r4 | 按钮、面板 |
| r8 | 页面卡 |
| r14 | 胶囊 chip |

## 四、间距

设计稿变量值：

| 变量名 | 取值 |
| --- | --- |
| `space-xs` | 8 |
| `space-sm` | 12 |
| `space-md` | 16 |
| `space-lg` | 24 |
| `space-6` | 6 |
| `space-10` | 10 |
| `space-14` | 14 |
| `space-20` | 20 |
| `space-32` | 32 |
| `space-44` | 44 |

布局常用间距（来自皮肤构成规范）：6 / 8 / 10 / 12 / 14 / 16 / 20 / 24 / 32 / 44。已有的 `space-xs`、`space-sm`、`space-md`、`space-lg` 分别对应 8、12、16、24；其余用同名数字变量。

CSS 写法：颜色和字体只使用本文件的变量；圆角按用途使用 `--radius-*`；上述常用间距使用 `--space-*`。画板明确标出的控件尺寸、页面内边距、图表几何尺寸等，可直接写 `px`，但必须在相邻注释中写明画板及其数值来源。仅为凑近旧截图而新增的数值不属于设计值，须先修改 Penpot 画板。圆形图例的 `50%` 圆角和零值不需要变量。

布局基准值：

| 项目 | 取值 |
| --- | --- |
| 侧栏宽度 | 224 – 264（S2 用 264，可收起为 52 的窄栏） |
| S2 内容列最大宽度 | 800，在主列内水平居中 |
| S3 内容列 | 满宽 |
| 右侧面板（inspector） | 296 |
| 底部终端面板 | 高 280，页面级全宽 |
| 文件查看抽屉 | 宽 720，右侧全高 |

## 五、状态语义

状态颜色固定对应以下含义，实现时不要换：

| 状态 | 颜色 |
| --- | --- |
| 执行中（running） | `accent` |
| 等待人工（waiting_human） | `warn` 色空心圆环 + 呼吸动画（透明度 1 与 0.35 往返，周期 1.8 秒；侧栏圆点外径 10、边框 2，会话头与移动状态行前缀圆环缩小版；系统开启减少动态效果时动画停止、保留圆环形态） |
| 失败（failed） | `err` |
| 人工请求 | `warn` 描边 |
| 最终交付 | `accent` 描边 |
| 输入框 focus / 错误 | `border-strong` 提亮 / `err` |

描边只表达语义：只有状态高亮和输入态（focus、error）才用描边，其余一律只用底色分层（`bg-panel` / `bg-elevated`）。

## Visual 模式取值

S2.11 系列不新增颜色、字体、圆角或常用间距。Visual 在全部皮肤下使用同一组语义变量，
不能把 terminal 皮肤的具体色值写进组件。

| Visual 内容 | 变量规则 |
| --- | --- |
| 场景底与地面网格 | 场景底用 `bg-base`，地面与网格用 `bg-inset` / `border-subtle`；网格只表达距离，不表达任务状态 |
| provider、Message、Reasoning、Tool 晶球 | 主体从 `info` / `accent` 取色；状态仍按本文件状态语义表覆盖，不按对象数量产生新颜色 |
| 输出立方体与轨迹提示 | 复用 `accent` / `info`；立方体大小和透明度不表达 token、字数、质量或成功率 |
| Messages 独立卡片 | 每张卡片使用 `bg-panel`、`border-subtle`、`text-primary` / `text-secondary` / `text-dim`；卡片之间保持透明，不增加整列底色 |
| Turn info | 正面使用 `bg-panel`，表达厚度的偏移层使用 `bg-elevated`，分隔与条形图只用既有边框和状态变量 |
| 输入区 | 完整复用 S2 Composer 的颜色、字体、圆角、间距及 SEND / STOP / QUEUE 状态，不增加 Visual 专用变体 |
| 选中与键盘焦点 | 选中使用 `accent-soft`，焦点使用 `border-strong` / `accent`；必须同时保留文字标签或可访问名称 |
| 人工等待、失败、完成 | 分别使用 `warn`、`err`、`ok`；减少动态效果时停止动画，但保留颜色、图形和文字状态 |

三维深度只通过已有底色分层、描边、透明度、缩放和阴影表达。阴影、透明度和缩放不能作为
唯一的数据说明。Visual 画布属于内容区内部；Messages、Turn info、场景控制和输入区使用
1–20 层级，详情弹窗和后续窄屏抽屉继续使用全局 40 / 50 层级，不另设层级数值。

## 六、浮层层级（z-index）

浮层按用途分档取层级。新增浮层从表里就近取档，不允许另起新值；同档元素之间不互相重叠，如重叠则由渲染顺序保证该在上面的后渲染。

| 取值 | 档位 | 用途举例（取值为现状，改动需同步本表） |
| --- | --- | --- |
| 1 – 20 | 内容区内部 | 消息区浮动滚动条（5）、输入区内部浮层（20） |
| 30 | 下拉 / 面板 | Select 下拉、底部终端面板 |
| 35 | 栏覆盖层 | 执行台左右栏收起态窄轨 / 窄条（含悬停展宽浮层） |
| 40 | 顶栏 / 头部下拉 / 抽屉 | 顶栏 TopBar、会话头菜单（需盖过栏覆盖层，故高于 35）、Drawer 全屏背板（文件查看抽屉等） |
| 50 | 弹窗 | Modal 全屏背板（确认弹窗、打开会话弹窗） |
| 60 | 全屏覆盖层 / 提示跟随 | 设置中心覆盖层、Tooltip |
| 90 | 全局轻提示 | Toast |

规则：

1. 全屏浮层（抽屉、弹窗、设置中心覆盖层）必须盖住左右栏（含收起态窄轨 / 窄条）和内容区。窄轨 / 窄条曾是 60，盖住了抽屉（40）和弹窗（50）（issue #94，2026-11-09 用户反馈），2026-11-09 起归入 35 的「栏覆盖层」档。
2. 栏覆盖层必须盖住内容区内部所有元素（≤ 20），保证悬停展宽时面板完整可见。
3. 移动端页面（mobile/）内部的层级独立取值，不使用本表。
