# 走查批 D（2026-10-29）像素复测定标

走查批 D 六项改版（Issue #17/#19/#22/#26/#27/#29，设计稿 conductor-web.pen
已重导出 12 张基准图）后的像素对比复测与偏差线重登记。

## 复测结论（visual/run.mjs --mode=designs，milestone=batch-d，38 目标全过）

| 目标 | 结果 | 改版项 | 说明 |
| --- | --- | --- | --- |
| S2 | 6.382% → 重登记 6.7% | #19 | 右栏倒序 + 时间线加 TURN #1 折叠行 / #2 组头（见下） |
| S2.1 | 8.116% → 重登记 8.4% | #19 | 同 S2 |
| S2.3 | 6.627% → 重登记 6.9% | #19 | 同 S2 |
| S2.7 | 5.648% → 重登记 5.9% | #19 | 同 S2 |
| S3.1 | 1.919%（沿用 2.4%） | #27 #29 | filter chip + 静态展开下拉；SERVERS 说明文删除 |
| S2.2 | 5.010%（沿用 5.1%） | #22 #17 | 右下角 "✓ copied" 浮层 + 页签文字下移 5px |
| S2.4 | 2.434%（沿用 2.7%） | #17 | 页签上内边距 12→17，实测无变化 |
| S2.5 | 3.761%（沿用 3.9%） | #26 | 12px 边条重建为 48 窄轨（« 行头 + 图标计数） |
| S2.6 / S2.8 | 3.712 / 3.957%（沿用 3.9 / 4.1%） | #17 | 页签居中 |
| S3.1.1 / S3.1.2 | 1.748 / 1.817%（沿用 2.1 / 2.2%） | #27 #29 | chip 在 ADD / EDIT 面板下不可见，视觉无变化 |

完整结果：visual-run-final.txt；叠层证据：S2.diff.png（时间线位移归因）、
S3.1.diff.png（filter 浮层归因）、S2.5.actual.png（窄轨形态）、S2.actual.png。

## 偏差线重登记（S2 / S2.1 / S2.3 / S2.7）

- 改动：右栏手风琴倒序（#2 最新展开在上、#1 收起行在下）+ 收起行换
  bg-elevated 浮起底；时间线数据增加一条更早完成的 turn（#1），渲染出
  TURN #1 折叠行 + TURN #2 组头，组头以下时间线内容整体下移约 35px。
- 时间线首帧从顶部渲染是 Timeline 既定行为（打开历史会话从顶部开始，
  注释明文「S2 定稿图形态」），不随新 turn 钉底——设计稿 S2 时间线顶部
  恰好是裁剪区（Step·archer y=-121 起），其「等效下移」无法在实现侧复刻。
- 几何核验（S2.diff.png 叠层扫描）：差异带集中在 TURN #2 组头行（新增）
  与其下内容的整体下移重影；TURN #1 折叠行、右栏 #2 展开块、右栏 #1
  收起行（bg-elevated + 加粗序号 + 42.1s）逐行对位，无错位漂移；
  包围盒四边结构断言全过（内部重分布形态，同 U4 S3.1 列重分布案纪律）。
- 余量惯例沿用 U12：实测 + 0.25~0.35pp → S2 6.7%、S2.1 8.4%、S2.3 6.9%、S2.7 5.9%。

## #29 filter 浮层的几何核验（S3.1 复测通过的前提）

- 改版前：无框文本 Select（"cross-server aggregate · filter by server ▾"
  一整条灰字，无按钮形态）。
- 改版后：9.5px 说明文 "cross-server aggregate" + chip 按钮（漏斗图标 +
  "filter by server" + 下箭头，bg-inset、圆角 3、高 24）+ 展开浮层
  （bg-elevated + border-strong 描边 + 投影，选项行高 23、整单高 110，
  all servers 选中 accent-soft + ✓，offline 项置灰带 "(offline)" 后缀）。
- 逐值对位（.pen 源 Filter Dropdown 节点）：菜单宽 180、行 pitch 25、
  单高 110、chip 底 → 菜单顶间距 11，全部落实现；fixture s3-1 静态展开
  复刻设计稿展开态。菜单顶缘初版差 4px（偏移 4 → 11 修正），底缘差 15px
  （选项行无定高 → 定高 23 修正），复测结构断言全过。

## #26 窄轨核验（S2.5 复测通过的前提）

- 改版前：12px 边条 + 悬浮 «| 图标（margin-right 30px 挂在主列右缘）。
- 改版后：48 宽 bg-panel 窄轨（与左栏窄轨同语言）：48 行头居中
  chevrons-left «，紧跟行头下 20px 两组「图标 + 计数」（activity =
  turn 数 / file-text = 会话 FILES 变更数，组间距 14）；无会话（空白
  草稿）不渲染计数组。主列 flex 自适应，内容列自动重新居中。
- 计数语义与设计的出入留档：设计稿窄轨画 3 turns / 2 files，fixture
  会话为 2 turns / 2 files（turn 数按真实时间线，不为对齐改数据）；
  单个数字位差异对整图占比贡献 < 0.01pp。

## #22 toast 核验（S2.2 复测通过的前提）

- 右下角浮层（距右 / 下边各 20）：✓ accent + "copied" 12px，底
  bg-elevated + 描边 border-strong + 圆角 radius-ctl + 投影；节奏
  150ms 淡入上移 4px → 停 1600ms → 150ms 淡出（toastStore 单测覆盖）。
- 接入点：workdir chip（替换原 copied 描边反馈，SessionHeader 的
  copied state / .workdirChip.copied 样式已删）、⋯ 菜单 Copy session_id、
  文件查看抽屉复制按钮。fixture s2-2 用 pinned toast 静态复刻设计稿。
