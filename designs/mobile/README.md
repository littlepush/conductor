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

## 令牌与规范

颜色、字体、字阶、圆角、间距与 web 完全同源，见 `designs/web/design-tokens.md`，mobile 不另设值。mobile 专属适配规范（状态栏 44 / home 34 / 边距 16 / 顶栏 48 / 列表行 44 / 最小可点 44×44 / chips 横滚渐隐 / bottom sheet 圆角 16 + 抓手 / 发送按钮 88×29 / 不画滚动条）见 M0.1 画板右侧「MOBILE · 适配规范」区。

## 页面定稿图清单（screens/）

| 文件 | 内容 |
| --- | --- |
| `M0-导航地图.png` | mobile 全能力映射：三栏 → 单栏 + 抽屉的完整导航地图 |
| `M0.1-皮肤与令牌.png` | 三套皮肤 + 令牌 + mobile 适配规范 |
| `M1-打开会话-新建空白.png` | bottom sheet：新建空白（CREATE 行内） |
| `M1.1-打开会话-打开历史.png` | bottom sheet：打开历史（搜索 / 行尾 ✕ / 默认 5 条） |
| `M1.2-打开会话-workdir补全态.png` | workdir 补全浮层（服务器目录候选 + 本地最近） |
| `M1.3-打开会话-OPENHISTORY空态.png` | 打开历史空状态 |
| `M2-任务执行台-基准-waiting_human.png` | 执行台基准：等待人工输入 |
| `M2.1-任务执行台-running流式.png` | 执行中流式输出（含子代理分组行收起态） |
| `M2.1.1-SUBAGENT分组行-状态.png` | 子代理分组行四态（收起进行中 / 收起完成 / 展开 / 说明行） |
| `M2.2-任务执行台-completed.png` | 执行完成状态 |
| `M2.2.1-HUMAN-REQUEST-结局三态.png` | 人工请求记录行结局三态 |
| `M2.3-任务执行台-failed.png` | 执行失败状态 |
| `M2.4-任务执行台-空白draft.png` | 空白草稿（首次发送前） |
| `M2.5-任务执行台-输入展开-MODELS分组.png` | 输入区展开态：TEMPLATE=none + MODELS 分组下拉 |
| `M2.6-任务执行台-排队队列.png` | 排队队列（▶ ✎ ✕） |
| `M2.7-任务执行台-会话抽屉.png` | 左缘会话抽屉（web 侧栏等价物，含 × 关闭实例） |
| `M2.8-TURN-FILES底部抽屉-TURN.png` | TURN/FILES 底部抽屉：TURN 页签 |
| `M2.8.1-TURN-FILES底部抽屉-FILES.png` | TURN/FILES 底部抽屉：FILES 页签（全会话文件汇总） |
| `M2.9-文件查看-文件树.png` | 文件查看全屏：文件树 |
| `M2.10-文件查看-代码-SOURCE-DIFF.png` | 文件查看全屏：代码 SOURCE/DIFF |
| `M2.11-文件查看-Markdown预览.png` | 文件查看全屏：Markdown 预览 |
| `M2.12-任务执行台-终端面板.png` | 底部终端面板（服务器级共享，>_ 激活态） |
| `M2.13-任务执行台-会话菜单.png` | ⋯ 菜单（Rename / Copy session_id / Copy workdir / Export / Delete） |
| `M2.14-会话列表页-HOME.png` | HOME 会话列表页（mobile 特有启动容器） |
| `M2.14.1-会话列表页-空态.png` | HOME 空状态 |
| `M3-设置中心-根列表.png` | 设置根列表（web 左导航 → push 栈） |
| `M3.1-设置-外观.png` | 外观：皮肤 ×3 + CUSTOM + 密度 |
| `M3.2-设置-服务器管理.png` | 服务器管理 + 在途 turn 过滤 |
| `M3.2.1-设置-服务器-ADD.png` | 新增服务器表单 |
| `M3.3-设置-模板列表.png` | 编排模板列表 |
| `M3.4-设置-编排画布-纵向流水线.png` | 模板编辑器：纵向流水线（拓扑排序 + 条件胶囊 + 捏合缩放） |
| `M3.4.1-编排画布-StepInspector.png` | 步骤检查面板（BASIC / I/O / ROUTES） |
| `M3.5-设置-Providers.png` | 模型服务商列表 |
| `M3.6-设置-Storage.png` | 存储指标卡 |
| `M3.7-设置-About.png` | 关于 |
| `M3.8-设置-Statistics.png` | 统计（服务器侧指标，与 Storage 同源） |

## 使用规则

1. 实现 mobile 页面时按上面的清单找对应定稿图，按图实现布局和内容。
2. 颜色、字体、圆角、间距不允许凭感觉取新值，取自 `designs/web/design-tokens.md`。
3. 组件行为口径（门控、结局推导、删除语义等）以图内注释与 `designs/web/navigation.md` 为准。
4. 新增页面或控件时，先在 Penpot 的 conductor-mobile 文件里画出定稿，再导出图片、更新这里的清单。
