# U11 定标：会话头 session_id + 右栏 turn 选中态（Issue #11）

- 日期：2026-10-29
- 性质：**设计改版**（Issue #11：会话头与右栏 turn_id 钉死最新 turn、与滚动无关；
  用户裁决：① 头部状态文不展示 turn_id，改展示 session_id；② 右栏放弃滚动联动，
  改为点击 turn 组选中、右栏展示选中 turn 详情、默认最新 turn、选中态高亮）
- 改版方式：直接修改 `designs/conductor-web.pen` 设计源（应用内存，叠加在 U9/U10
  未写盘改版之上）并重导出受影响定稿图；前端实现按新定稿图落地后复测定标。

## 一、改版原因与范围

| 改动 | 设计源改动 | 受影响图 |
| --- | --- | --- |
| 会话头状态文去 turn_id 前缀，改 session_id 短格式（`cs_` + 8 位，如 `cs_01J9X4KM`；S2/S2.1/S2.2/S2.3/S2.5/S2.7/S2.8 会话头 Turn Status 文本 `tn_…` → `cs_…`） | 8 处文本 | S2、S2.1、S2.2、S2.3、S2.5、S2.7 |
| 右栏 turn info 选中态重构：点击时间线 turn 组头选中（+ 折叠/展开），默认最新 turn，选中态 accent-soft 底 + accent 左边线 + accent TURN #n 字（S2.5 TURN #2 为选中演示）；右栏 TURN / FILES 页签改绑选中 turn，不随滚动联动 | S2.5 TURN #2 组头 | S2.5（交互与右栏口径，其余 S2 系右栏结构不变） |

重导出的定稿图（6 张，2x）：S2、S2.1、S2.2、S2.3、S2.5、S2.7。
S2.6 / S2.8 的会话头状态文在 File Drawer 之下被遮挡，重导出字节不变，基准与偏差线不动。

前端落地：

- `SessionHeader`：状态文前缀 = session_id 短格式（`shortId`，前缀 + 8 位），
  不再出现 turn_id；⋯ 菜单 Copy session_id 与 URL hash 不变。
- `timeline/store`：新增 `selection`（sessionKey → turnId）与 `selectTurn`；
  `ingestFrame` 新 turn 到达时未选或选中原最新 → 跟随新 turn，用户回看历史
  turn 时不打断；`seedSession` 显式选中最新（fixture 确定性）；`resetSession`
  连选中态丢弃。
- `Timeline`：turn 组头点击 = 选中 + 折叠/展开，`aria-pressed`，选中态
  accent-soft 底 + inset accent 左边线 + TURN #n accent 字。
- `Inspector`：TURN / FILES 页签数据源 = 选中 turn（缺省/失效回退最新 turn）。

## 二、复测定标结果（npm run visual 全量 38 目标通过）

改版后实测与 U10 冻结线对比（基准已重导出）：

| 目标 | U10 实测（冻结线） | U11 实测 | 结论 |
| --- | --- | --- | --- |
| S2 | 4.298%（4.6%） | 4.300% | 持平，沿用 4.6% |
| S2.1 | 4.776%（5.1%） | 4.777% | 持平，沿用 5.1% |
| S2.2 | 4.775%（5.1%） | 4.775% | 持平，沿用 5.1% |
| S2.3 | 4.643%（4.9%） | 4.644% | 持平，沿用 4.9% |
| S2.5 | 3.662%（3.9%） | 3.778% | 选中态高亮引入 +0.116pp，仍在 3.9% 线内，沿用 |
| S2.7 | 3.815%（4.1%） | 3.818% | 持平，沿用 4.1% |

S2.5 增量来源：选中组头高亮（accent-soft 底 + accent 左边线）的实现渲染与
导出的抗锯齿差异；几何由结构断言与包围盒锁定，非布局错位。

diff 叠层证据：`S2.diff.png` / `S2.1.diff.png` / `S2.2.diff.png` / `S2.3.diff.png` /
`S2.5.diff.png` / `S2.7.diff.png`、`visual-run-final.txt`（全量 38 目标 PASS）。
`visual:self` 三皮肤基线随改版 `--update` 刷新后零漂移。

> 遗留说明：同 U10——`conductor-web.pen` 磁盘文件仍旧（git 内为 83aa5e5 初版），
> pencil 应用内存含 U9 S3.1.2 + U10 + U11 改版；`.pen` 源需在 pencil 应用内
> 保存后方可入库，本目录证据与偏差线以重导出 PNG 为基准。

## 复现

```bash
cd musical/frontend
npm run visual            # 全量 38 目标
npm run visual:self       # 三皮肤基线回归（零漂移）
```
