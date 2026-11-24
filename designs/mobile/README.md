# Conductor Mobile 定稿设计图

这个目录存放 Conductor 移动端（390×844 手机竖屏）的定稿设计图。设计源文件在 Penpot：自建实例 `https://penpot.impush.cc`，团队 **PushLab**，项目 **conductor-mobile**，文件 **conductor-mobile**。改动设计时先在 Penpot 改画板，再导出图片替换本目录同名文件，不要直接改图片。

2026-11-05 已完成与最新 web 版（2026-11-04 定稿口径）的对齐改稿，作为 mobile 实现基线。改动要点：

- 输入区五选择器重排为 **TEMPLATE 第一 + 总开关门控**（编排态其余四框 disabled 值 dim），所有 M2 帧同步。
- M2 顶栏补 `>_` 终端入口（原 M0 地图声称但画板未画，导致导航死角）。
- 新增 **M2.1.1 子代理分组行** 四态帧（同 web C-Subagent_Group_Row，面板 + 左缘线）。
- 新增 **M2.2.1 人工请求结局三态** 帧（已回答 / 已拒绝 / 已取消，按请求推导）。
- M1 新建空白：CREATE 移入 workdir 输入行内（补全浮层盖不住），删底部主按钮。
- M1.1 打开历史：补服务端全局搜索框、行尾 ✕ 物理删除、默认 5 条 + 总数脚注、不再列出已打开会话。
- THINKING 行尾提示文字删除（随 web）；turn 默认全部展开口径注明（G21）。
- 会话条目与会话头 workdir 改短名（末段目录）；M2.7 抽屉条目补 × 关闭实例；M2.13 ⋯ 菜单补 Copy workdir（五项）。
- M3.4 模板设置抽屉字段补 `final_response`（六组）；M3.1 密度存 `conductor.density.mobile`（与 web 分 key）。
- M0.1 服务器分组色对齐 web 的 6 个（去掉 local）。

## 目录内容

| 路径 | 内容 |
| --- | --- |
| `screens/` | 36 张定稿图（390×844，规范图两张为 1560 宽） |
| [`screens/campus/`](screens/campus/README.md) | 校园风原生 iPhone 与 iPad 设计稿，含页面、组件和交互状态，共 568 张；清单可按画板名查图 |
| `native/` | 原生 iPhone 客户端（c_major_ios）新增画板的定稿图（N 开头，402×874） |

## 令牌与规范

颜色、字体、字阶、圆角、间距与 web 完全同源，见 `designs/web/design-tokens.md`，mobile 不另设值。mobile 专属适配规范（状态栏 44 / home 34 / 边距 16 / 顶栏 48 / 列表行 44 / 最小可点 44×44 / chips 横滚渐隐 / bottom sheet 圆角 16 + 抓手 / 发送按钮 88×29 / 不画滚动条）见 M0.1 画板右侧「MOBILE · 适配规范」区。

## 页面定稿图清单（screens/）

| 文件 | 内容 |
| --- | --- |
| `M0-navigation.png` | mobile 全能力映射：三栏 → 单栏 + 抽屉的完整导航地图 |
| `M0.1-skins-and-tokens.png` | 三套皮肤 + 令牌 + mobile 适配规范 |
| `M1-open-session-new.png` | bottom sheet：新建空白（CREATE 行内） |
| `M1.1-open-session-history.png` | bottom sheet：打开历史（搜索 / 行尾 ✕ / 默认 5 条） |
| `M1.2-open-session-workdir.png` | workdir 补全浮层（服务器目录候选 + 本地最近） |
| `M1.3-open-session-history-empty.png` | 打开历史空状态 |
| `M2-console-waiting-human.png` | 执行台基准：等待人工输入 |
| `M2.1-console-running.png` | 执行中流式输出（含子代理分组行收起态） |
| `M2.1.1-subagent-group-states.png` | 子代理分组行四态（收起进行中 / 收起完成 / 展开 / 说明行） |
| `M2.2-console-completed.png` | 执行完成状态 |
| `M2.2.1-human-request-outcomes.png` | 人工请求记录行结局三态 |
| `M2.3-console-failed.png` | 执行失败状态 |
| `M2.4-console-draft.png` | 空白草稿（首次发送前） |
| `M2.5-console-model-groups.png` | 输入区展开态：TEMPLATE=none + MODELS 分组下拉 |
| `M2.6-console-queue.png` | 排队队列（▶ ✎ ✕） |
| `M2.7-console-session-drawer.png` | 左缘会话抽屉（web 侧栏等价物，含 × 关闭实例） |
| `M2.8-turn-drawer.png` | TURN/FILES 底部抽屉：TURN 页签 |
| `M2.8.1-files-drawer.png` | TURN/FILES 底部抽屉：FILES 页签（全会话文件汇总） |
| `M2.9-file-tree.png` | 文件查看全屏：文件树 |
| `M2.10-file-source-diff.png` | 文件查看全屏：代码 SOURCE/DIFF |
| `M2.11-markdown-preview.png` | 文件查看全屏：Markdown 预览 |
| `M2.12-console-terminal.png` | 底部终端面板（服务器级共享，>_ 激活态） |
| `M2.13-console-session-menu.png` | ⋯ 菜单（Rename / Copy session_id / Copy workdir / Export / Delete） |
| `M2.14-session-list.png` | HOME 会话列表页（mobile 特有启动容器） |
| `M2.14.1-session-list-empty.png` | HOME 空状态 |
| `M3-settings.png` | 设置根列表（web 左导航 → push 栈） |
| `M3.1-settings-appearance.png` | 外观：皮肤 ×3 + CUSTOM + 密度 |
| `M3.2-settings-servers.png` | 服务器管理 + 在途 turn 过滤 |
| `M3.2.1-settings-server-add.png` | 新增服务器表单 |
| `M3.3-settings-templates.png` | 编排模板列表 |
| `M3.4-template-editor.png` | 模板编辑器：纵向流水线（拓扑排序 + 条件胶囊 + 捏合缩放） |
| `M3.4.1-step-inspector.png` | 步骤检查面板（BASIC / I/O / ROUTES） |
| `M3.5-settings-providers.png` | 模型服务商列表 |
| `M3.6-settings-storage.png` | 存储指标卡 |
| `M3.7-settings-about.png` | 关于 |
| `M3.8-settings-statistics.png` | 统计（服务器侧指标，与 Storage 同源） |

## 原生 iPhone 客户端的定稿来源（c_major_ios，2026-11 Glass 批次）

原生 iPhone / iPad 客户端（`c_major/`，工程说明见
[`c_major/c_major_ios/README.md`](../../c_major/c_major_ios/README.md)）已按
GitLab work item #290 完成整体重写。重写后 iPhone 界面不再以本目录 M 系列画板为
依据：唯一设计文档是 `$HOME/.agents/plans/conductor-native-ios-design.md`，
唯一视觉依据是 2026-11 本地导出的 Glass 定稿批次
`$HOME/.agents/tmp/conductor-glass-tCUx5r1q/exports/`，其中 iPhone 页面为
`exports/iphone/` 下的 67 张 PNG（源自 Penpot 文件 Conductor — iPhone Glass）。
重写不安排 Penpot 源稿核对或重新导出，直接以这批 PNG 实现与验收。

### 67 张 iPhone 页面分类

| 分类 | 文件（`iphone/`，编号为文件名前缀） | 说明 |
| --- | --- | --- |
| 连接与首页（第一版直连） | 03、04、05、29、30、32、33 | 已打开会话列表、打开会话（最近会话 + 全局搜索）、连接测试通过、空会话、连接未授权、搜索有 / 无结果 |
| #288 账号与服务（预留） | 06–11 | Conductor 登录（Silver / Graphite）、服务列表（空 / 普通 / 令牌过期）、账号页；待 #288 可用后接入，第一版不开放入口 |
| 新会话与选项 | 12、34、67 | 工作目录补全、新建会话表单（工作目录 + 模板 / 服务商 / agent / 思考 / 模型五个选择器 + 首条消息）、首轮发送后的会话页；首次发送才创建会话 |
| 消息执行台 | 01、02、21 | 运行中会话（Graphite / Silver）；21 为子代理分组展开的会话详情示例（工具行 + 助手消息） |
| 人工请求 | 13–15、60–66 | 等待应答、作答、提交枚举判定；60–66 为应答形态系列（直接输入、修改上下文、枚举选择、多问题逐问展示）；只做单选或文字输入，不做多选控件 |
| `/` 技能候选 | 43–47 | 输入 `/`、按名称与说明筛选、无匹配、插入 `/技能名 `、项目技能选中；候选来自 provider metadata 接口，不是 `GET /api/skills` |
| 附件 | 26、35–39、40–42 | 输入区附件列表（1–3 个）、消息附件列表、系统选文件、消息内附件预览（图片 / 文本 / 二进制） |
| 队列 | 16–20、48–53 | 排队卡片堆叠（展开 / 收起中 / 展开到底）、编辑回填、停止确认、派发、立即执行、已撤销、空队列、重试；展开形态以已修正的 `18 Queue – Deck · tall.png` 为准 |
| 文件与产物 | 22–25、31、56–59 | 会话文件汇总、文件树、代码 / Markdown / 图片预览、图片加载失败重试、代码文件；产物预览（计划 / 等待判定 / turn 产物列表） |
| 终端 | 27、28、54、55 | ANSI 输出、已退出、第二个 PTY、Silver 外观；服务器级全屏终端 |

### 硬性口径

- iPhone 无系统设置页：M3 系列设置画板对原生 iPhone 不适用；模板、服务商、
  统计、存储、关于等设置只在 iPad 提供，直连信息编辑从首页进入。
- 无 Diff 形态；产物只预览，不提供下载按钮。
- 消息里的 `http` / `https` 链接在应用内网页容器打开，收起后是可拖动的贴边
  浮动按钮，恢复时回到同一网页实例。
- 两套外观 Graphite / Silver；输入区、子代理分组行、用户输入、会话标题四组
  组件的双外观细节见 `exports/components/` 01–08，执行选项（选择字段 /
  选项菜单 / 自动选择）见 32–34；新建会话与会话内选项复用同一组件。

本目录 `screens/`（M 系列）仍是移动版 Web 的实现与验收基线；原生 iPhone 按
上述 Glass 批次实现，不改这些画板，也不对原生版做 Web 的像素对比。上面旧
版本的「原生 iPhone 画板对应」关系不再使用。

## 原生 iPhone 客户端的 Conductor 账号与服务画板（N 系列，work item 288）

conductor 总代理服务为原生 iPhone 客户端新增「Conductor 账号 + 服务选择」流程，
画板在 Penpot PushLab 团队的 **Conductor — iPhone** 文件（就是本客户端的画板文件），
页面 **03 · iPhone**，放在 y=12220 与 y=13160 两条空行上：

| 画板 | Penpot ID | 导出图 |
| --- | --- | --- |
| Conductor sign-in / Graphite | `370e516b-7936-80c2-8008-fc7ac22ac8d3` | [N1-conductor-sign-in.png](native/N1-conductor-sign-in.png) |
| Conductor sign-in / Silver | `370e516b-7936-80c2-8008-fc7ac21537d4` | [N1.1-conductor-sign-in-silver.png](native/N1.1-conductor-sign-in-silver.png) |
| Conductor account / Graphite | `370e516b-7936-80c2-8008-fc7ad0ac55c5` | [N2-conductor-account.png](native/N2-conductor-account.png) |
| Conductor services / Graphite | `370e516b-7936-80c2-8008-fc7adfbbd337` | [N3-conductor-services.png](native/N3-conductor-services.png) |
| Conductor services / Empty / Graphite | `370e516b-7936-80c2-8008-fc7aea195c2e` | [N3.1-conductor-services-empty.png](native/N3.1-conductor-services-empty.png) |
| Conductor services / Token expired / Graphite | `370e516b-7936-80c2-8008-fc7af455e008` | [N3.2-conductor-token-expired.png](native/N3.2-conductor-token-expired.png) |

画板沿用本文件既有的 iPhone 形态语言（Inter、系统状态栏 / 灵动岛 / Home indicator、
字段 = 标签 + `inset` 圆角输入面、底部 44 高主按钮），两套外观：Graphite（深色）为
基准，Silver（浅色）给登录入口配了对版。流程与令牌失效口径：

- **登录（N1 / N1.1）**：Email + Password 换取账号令牌（`POST /api/conductor/app-tokens`），
  令牌只存设备钥匙串；卡底链接指向 conductor 网站注册页（App 内不做注册）。
- **账号页（N2）**：登录后显示账号邮箱、令牌到期日（签发后 30 天）与服务数；Your
  services 行进服务列表；Sign out 调 `DELETE /api/conductor/app-tokens/current`
  撤销当前令牌，并移除本机保存的该账号远程服务记录；conductor 不可达时报错并
  保留令牌，可重试。podium 设备与其服务不受 iOS 退出影响——那属于 podium 自己
  的登录态，只有 podium 侧退出才会删除设备与服务（见设计方案 §6）。N2 定稿图
  的 Sign out 说明文已按此口径更新（"revokes this device's token and removes
  its saved remote services"）。
- **服务列表（N3）**：行 = 状态点（在线 good / 离线 soft）+ 服务名 + 最近连接时间 +
  行尾动作（已添加 = Added，未添加 = Add）。选中服务后以 `app_base_url` 作为既有
  服务地址接入，API 与 WebSocket 走 `/p/{service_id}` 前缀并用同一账号令牌。
- **空状态（N3.1）**：账号下没有服务时显示 logo、No services yet 与引导文。
- **令牌失效（N3.2）**：接口返回 401 时列表顶部出现 wait 色横幅「Your session
  expired. Sign in again.」，行内容置灰，主按钮变 Sign in again 回登录页；重新登录
  签发新令牌。

导出方式：定稿 SVG 在 Chromium 里按 1 倍栅格化（402×874），字体内嵌 Inter。
实现与走查按这些定稿图执行；原生端不做 Web 的像素对比。

实现说明（2026-11-24）：登录页在 Email / Password 之外多了 Server 地址
字段——conductor 的部署地址应用内无法预知，用户需要填一次，重新登录时
预填上次地址；其余布局与三张画板一致。

画板口径：上表六张 N 系列画板均在 Penpot（Conductor — iPhone 文件，03 · iPhone
页）。N2 的 Sign out 说明文已按 §6 口径更新到画板与定稿图（2026-11-23 同步，
"Signing out revokes this device's token and removes its saved remote services."），
其余五张画板与定稿图内容一致。

## 使用规则

1. 实现 mobile 页面时按上面的清单找对应定稿图，按图实现布局和内容。
2. 颜色、字体、圆角、间距不允许凭感觉取新值，取自 `designs/web/design-tokens.md`。
3. 组件行为口径（门控、结局推导、删除语义等）以图内注释与 `designs/web/navigation.md` 为准。
4. 新增页面或控件时，先在 Penpot 的 conductor-mobile 文件里画出定稿，再导出图片、更新这里的清单。
