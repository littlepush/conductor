# S3.7 偏差清单（定稿图混合窗口矛盾态）

日期：2026-11-03。触发：连续多轮 visual 超标（4.734% > 冻结偏差线 4.5%），
按「case 跟不上设计 vs 实现缺失」专项排查后立案。

## 定稿图矛盾态（逐像素扫描证据）

S3.7-settings-statistics.png（定稿图）各区块的窗口标注互相矛盾：

| 区块 | 定稿图标注 | 数值 | 对应 fixture 数据 |
| --- | --- | --- | --- |
| DAILY TURNS | **7d**（7d 芯片高亮 + 恰好 7 根柱，值 18/24/12/30/26/33/21 = DESIGN_DAILY_COUNTS） | — | 7d |
| TOKENS | **30d** | 1.42M（in 912K · out 400K） | 30d（total 1420000） |
| PROVIDER SHARE | **30d** | 58% / 27% / 15% | 30d（同 pct） |
| TURN OUTCOMES | **30d** | completed 89% · failed 7% · cancelled 4%，进度条约六成 | 30d（90/6/4，全宽条） |

同一个页面态里三个区块是 30d、一个区块是 7d——任何一致的实现状态都无
法与定稿图逐像素对齐。实现的 7d/30d 切换是全页统一的（api.md §14 单
daily_days 参数），这是合理设计；定稿图是 Penpot 绘制时的混合残态。

## 实现侧核对（无缺失）

- 7d 态：全部数值与 FIXTURE_STATS["7"] 一致（330K / 58-27-15 / 90-6-4 /
  7 根柱）——实现正确渲染了 7d 数据；
- 30d 态：TOKENS 1.42M、PROVIDER 58/27/15 与定稿图逐值一致；
- SESSIONS 卡 "snapshot ·" 前缀为实现多出的说明文字（api.md §14 sessions
  为时点快照口径），量级极小。

结论：**case 跟不上一致的状态**，非实现缺失。出路 = Penpot 定稿图回流
（把三个窗口区块统一为同一窗口后重导出）或本偏差清单。

## 实测与定线

- 实测 4.734%（threshold=0.1，报告 $HOME/.agents/tmp/visual/queue-snapshot/）；
- 冻结偏差线 4.5% → **4.9%**（实测 + 约 0.2pp 余量）；
- 主要差异构成：TOKENS 数值（330K vs 1.42M）、三个区块窗口标注（7d vs
  30d）、TURN OUTCOMES 进度条填充（全宽 vs 六成）、SESSIONS 卡 snapshot
  前缀。

## 出路

Penpot 定稿图回流（推荐：把 TOKENS / PROVIDER SHARE / TURN OUTCOMES 统
一为 7d 态后重导出 S3.7，fixture 无需改动即可对齐）后，本偏差清单作废、
偏差线重新定标。

---

# 附：S2.6 / S2.8 包围盒容差追加（composer-3rows，2026-11-03）

输入框默认三行（用户决策，commit f62a9d4）使底部区域（排队区 + 输入区）
整体上移 36–39px：S2.6 / S2.8 的整图差异占比不变（4.342% / 4.697%，均在
各自冻结偏差线 4.8% / 5.1% 内），但结构断言包围盒 bottom 漂移 36px 超
8px 容差。处理：bboxTolerance 8 → 40（仅吸收底缘位移；抽屉内部几何由检
查带锁定）。出路与 S3.7 相同 = Penpot 定稿图回流后重定。

实测（queue-snapshot 轮）：S2.6 4.342%、S2.8 4.697%，与改前逐值一致。
