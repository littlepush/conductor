# U5 像素对比定标与偏差证据（S2 任务执行台骨架）

日期：2026-10-28（U5 实施；同日审阅整改后复测）。本目录归档 U5 三个对比目标的
定标证据与偏差清单依据。复现命令：`npm run visual -- --milestone u5`
（报告落 `$HOME/.agents/tmp/visual/u5/`）。

## 目标与结论（整改后复测）

| 目标 | 实测 | 通过线 | 结论 |
| --- | --- | --- | --- |
| S2.4（页面） | 2.439% | 1%（偏差线 2.7%，偏差清单待审阅确认） | PASS (偏差清单)，结构断言全过 |
| C-Session_Item（组件） | 11.116%（首次定标 11.348%） | 12.35%（地板 + 1pp） | PASS |
| C-Logo_Mark_40（组件） | 1.219% | 2.22%（地板 + 1pp） | PASS |

C-Session_Item / C-Logo_Mark_40 按定线纪律首次进矩阵定标：实测噪声地板 + 1pp
余量冻结通过线。C-Session_Item 地板偏高（11.3%）与 C-Field_Row（5.1%）/
C-Skin_Preview（8.5%）同形态：237×55 小画布上 13px 标题 + 9.5px mono 小字的
抗锯齿占比被小分母放大。

## 审阅整改记录（2026-10-28）

审阅方独立扫描发现两处真实几何偏差与一处门禁缺位，已修复：

1. **右侧面板字段行距**：初版实现用 30 逻辑行距（来源是 design-spec 文字表
   的「列表行高」推导值，与 U4 S3.1 同案——文字表行高不是本面板字段行的
   定稿依据），设计 PNG 实测 pitch ≈21.2 逻辑、字段块起始偏移也不一致。
   已按 PNG 实测整改：页签行 34 高（分隔线 83.5）、TURN 标题 97.5..106、
   chip 盒 117.5..139、字段行距 21、首行 turn_id 150..160、tokens 组
   （盒顶 232、行 pitch ≈18、in 242..248.5 / out 260..266.5）。
   **calibration README 初版所写「字段行高 30」即该错误实现值，特此更正。**
2. **会话头 chip 链**：初版 local chip 比定稿宽 15、workdir chip 上擅自加
   了复制图标（定稿图无此元素，已删除；点击 chip 复制路径的行为保留，
   复制成功给 accent 描边瞬时反馈）、template chip 级联右偏 38 逻辑。
   已按 PNG 实测整改：chip 盒 24 高、链间距 10、字号 10.5，
   local 439.5..500 → workdir 509.5..671 → template 681..809.5。
3. **检查带缺位**：S2.4 初版未声明 bands，上述两处纵向/链式偏移全部被
   「四边包围盒 + 横向 cluster 不可见」漏网。已补齐 bands（见下），并在
   run.mjs 记录 bandDrift 的纵向行带重分布盲区限制。

## S2.4 检查带（manifest bands，逻辑 y 区间）

- 会话头 chip 链逐 chip 一条（整条链一个宽带时基准图带内众数背景会把链
  并成单 cluster，数量断言失效；窄到单 chip 后两侧都是行底色，cluster 成立）。
- 右栏页签一条；字段行逐行窄带兜底纵向行距（bandDrift 横向 cluster 对
  「同 x 剖面多行聚成一簇」的纵向重分布不可见，run.mjs 注释已登记该限制）。
- turn_id 只锁标签列（值「(assigned on send)」词间隙 >16 物理会拆簇）；
  template 值单簇，标签/值分列各一条；tokens 只锁标签列与值列（轨道/填充
  的可见性与基准图不同，不入带）。

## 偏差清单依据（拟冻结偏差线 2.7% = 整改后实测 2.439% + ~0.3pp 余量）

**结构断言全过**：全图墨迹包围盒四边 ≤3px + 上述全部检查带（chip 链 3 条、
页签、字段 5 行、tokens 4 条）cluster 数量与重心比对通过。

**剩余差异（2.439%）构成**：约 70 处文字簇的字形边缘抗锯齿与子像素覆盖度——
- 含 CJK 的会话标题 6 行：设计稿 CJK 字形度量与实现侧不同（U4 S3.1 已确认
  同一噪声形态，142 vs 154.5px 案）；
- 13-16px 英文标题 / 区块标题（JetBrains Mono 700 字重笔画覆盖度差异）；
- meta 行（9.5px mono）与右栏字段（11px）在逐值对位后已与基准逐行对齐。

差异集中在文字抗锯齿，无布局错位、无颜色错误、无缺失元素；diff 叠层图见
`$HOME/.agents/tmp/visual/u5/S2.4.diff.png`。

## C-Session_Item 定标说明

组件定稿图（474×110 @2x）呈现 **bg-elevated 底 + accent 描边 + × 常显**，与
S2.4 页面里选中条目的 **accent-soft 填充、无描边** 是两种呈现。两张都是定稿图，
组件两种呈现都实现：页面用 `selected`（填充），组件预览用 `framed`（描边，
容器底 bg-elevated）。依据在 SessionItem.module.css 文件头注释。

## 复现

```bash
cd musical/frontend
npm run visual -- --milestone u5        # 对设计稿（本表结论）
npm run visual:layout                    # 布局尺寸断言（16 项，四布局状态 A/B/C/D）
npm run visual:self -- --milestone u5    # 自身基线零漂移（三皮肤）
```
