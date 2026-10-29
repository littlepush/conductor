# U12 定标：右栏 Turns/Files 手风琴前端落地（Issue #11 闭环）

- 日期：2026-10-29
- 性质：**设计定稿落地 + 复测定标**（MR !85 合入的右栏手风琴定稿图 → 前端实现；
  Issue #11「会话头与右栏 turn_id 钉死最新 turn、与滚动无关」随本批闭环）
- 改版方式：设计稿微调（单 turn 叙事对齐，4 张基准重导出）+ 前端实现 +
  fixture 补齐（prompt_summary / usage / duration 口径对齐设计稿）。

## 一、改版原因与范围

| 改动 | 说明 | 受影响图 |
| --- | --- | --- |
| 右栏 TURN 页签 = 手风琴 | 无计数标题；每行 = #n + input 前 n 字符单行截断 + 状态 + 耗时；点击展开该 turn 详情（状态芯片 / 字段 / tokens / JOBS / ARTIFACTS 均归属该 turn），同时只展开一个；展开块 accent-soft 底 + accent 左边线、块内 10px 统一节奏 | S2、S2.1、S2.3、S2.7 |
| 状态芯片状态着色 | 透明底 + 状态色描边/文字/圆点（failed 红 / waiting 橙 / running 强调绿 / completed 绿），替换旧统一 dim 芯片 | 同上 |
| JOBS / ARTIFACTS 行卡化 | bg-inset + border-subtle 圆角卡（原透明行）；✓/✗/● 状态色 + 耗时恒 dim；长名（step_id · iN）换行撑高行卡 | 同上 |
| FILES 页签 = 会话级汇总 | sessionFileRows：跨 turn 按路径合并（stats 累加、null 回退已知值）、job 序号会话级连续编号 | S2.2（FILES 演示帧） |
| 设计稿微调（单 turn 叙事） | 定稿图右栏原画 2 turn（#1 收起 + #2 展开），与各帧单 turn 时间线视口自相矛盾；统一为单展开 turn（S2.3 行时长 21.3s → 01:53 与字段一致），.pen 同步修正 | S2、S2.1、S2.3、S2.7 基准重导出 |
| fixture 口径补齐 | s2-1 / s2-3 补 prompt_summary（turn 行 input 截断文本）；s2-3 补 usage（失败 turn 也显示 tokens）、duration_ms 113000（与定稿 01:53 一致） | 实现侧 |

S2.6 / S2.8 右栏被 File Drawer 遮挡、S2.5 右栏收起态：基准未改、实测持平沿用原线。

## 二、复测定标结果（npm run visual 全量 38 目标通过）

| 目标 | U11 实测（冻结线） | U12 实测 | 新冻结线 | 说明 |
| --- | --- | --- | --- | --- |
| S2 | 4.300%（4.6%） | 4.566% | **4.8%** | 手风琴行卡 / 芯片换色后密行噪声底抬升，几何逐行对位 |
| S2.1 | 4.777%（5.1%） | 6.521% | **6.9%** | 六条 JOB 密行卡 + 长名换行（step_id · iN），CJK 抗锯齿噪声底最大帧 |
| S2.2 | 4.775%（5.1%） | 4.796% | 沿用 5.1% | FILES 页签演示帧，会话级汇总与定稿一致 |
| S2.3 | 4.644%（4.9%） | 5.069% | **5.4%** | failed 态芯片 / 行卡化 |
| S2.7 | 3.818%（4.1%） | 4.084% | **4.4%** | 同上；另登记 bboxTolerance 6（仅右边） |

S2.7 包围盒容差 6 归因（同 S2.2/S2.6 纪律）：基准终端头 Close 图标墨缘物理
x=2850（u11d 重导出右移），实现侧 TerminalDock Close 墨缘 x=2844（实现未改，
基准侧导出锚漂移），互差 6。

几何对位证据（实现侧 playwright 实测 vs 设计稿节点坐标）：状态芯片 y=45、
字段行 pitch 23（13 行高 + 10 间距）、usage y=170 h=46、JOBS 标题 y=226/227、
JOB 行 pitch 36、ARTIFACTS 标题 y=357/358，全部 ±1px 内。

diff 叠层证据：`S2.diff.png` / `S2.1.diff.png` / `S2.2.diff.png` / `S2.3.diff.png` /
`S2.7.diff.png`、`visual-run-final.txt`（全量 38 目标 PASS）。

## 三、同批修复（非像素项）

- **Issue #10**：Select 下拉视口边界检测——下方空间不足时向上展开（drop-up），
  输入区与设置表单底部的下拉条目完整可见。
- **timeline store resetSession 补拉缓存泄漏**（hugo 走查复现）：resetSession 现在
  一并清同会话的 hydrated / enriched / inflight 缓存，页面内关闭再打开同一会话
  时 JOBS / 时间线 job 卡不再为空。

## 复现

```bash
cd musical/frontend
npm run visual       # 全量 38 目标
npm run visual:self  # 三皮肤基线回归（零漂移）
```
