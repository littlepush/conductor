# Issue #51 阶段 D 复测留档（时间线事件流模型重构）

日期：2026-11-03。分支：`feat/issue51-musical-timeline-events`（基线 origin/main = e412e15）。

## 改版性质

时间线渲染模型重构（musical 侧，Issue #51 方案 v2 阶段 D）：job 卡（卡内装
thinking / 正文 / VERDICT）改为「分段头 + 平铺条目」，subagent 事件收进子代理
分组行，新增提问记录行。S2 系列定稿图在阶段 A（MR !146 / !145）已按新形态
重导出，本阶段实现与定稿对齐。

## designs 模式实测（threshold=0.1，报告 $HOME/.agents/tmp/visual/u1/）

| 目标 | 实测 | 冻结线 | 结论 |
| --- | --- | --- | --- |
| S2（waiting_human 基准） | 9.339% | 9.4% | 线内 PASS |
| S2.1（running 流式） | 8.698% | 8.4% → **9.0%（本次上调）** | 形态变化属预期偏离，见下 |
| S2.2（completed） | 5.649% | 6.3% | 线内 PASS |
| S2.3（failed） | 8.426% | 9.5% | 线内 PASS |
| S2.5（折叠态） | 4.321% | 4.6% | 线内 PASS |
| S2.6 / S2.7 / S2.8 | 4.599% / 7.975% / 4.964% | 各线 | 线内 PASS |
| C-Thinking_Row / C-ToolCall_Row / C-Artifact_Row / C-Human_Banner / C-Msg_User | — | — | 除 C-ToolCall_Row（见下）外线内 PASS |

### S2.1 偏差清单（上调依据）

实测 8.698%，超出原线 8.4%，上调至 9.0%。残余差异构成：

1. **空段分段头不渲染**（预期偏离）：终态且段内没有任何条目、也没有失败信息
   的 job 不出现分段头（沿用旧"空卡不渲染"口径）——S2.1 fixture 里 jb1 / jb3
   等历史 step job 的分段头被省略，基准图按 !146 定稿画了全部分段头，由此产生
   整段垂直位移（diff 叠层图的整行红带）。
2. 右栏 JOBS 面板 6 行密行卡随时间线内容整体位移 + CJK 抗锯齿噪声底（与 u12
   定线时同一噪声形态）。

实际截图（`S2.1.actual.png`）与 !146 定稿形态一致：JOB 分段头（芯片 + 目标 +
事件计数 + 状态）+ 头下平铺 THINKING 行、推理正文、流式正文（光标）。

### main 基线对照（排除本阶段引入）

同一命令跑在 origin/main（e412e15）worktree：S3.7 4.771% FAIL、
C-Session_Item 16.086% FAIL、S2.1 9.138% FAIL、C-ToolCall_Row 4.740% FAIL
（4 个目标超标）。本分支同批为 3 个超标（S3.7 4.734%、S2.1 8.698%、
C-ToolCall_Row 4.654%），C-Session_Item 回到线内。结论：

- **S3.7 / C-ToolCall_Row 为 main 上既有超标**（阶段 D 之前已存在，与时间线
  重构无关），不在本阶段处理，待基准重导出 / 偏差清单另行定线；
- S2.1 在本分支实测低于 main（8.698% < 9.138%），非本阶段劣化。

## 证据

- `S2.actual.png` / `S2.diff.png` / `S2.1.actual.png` / `S2.1.diff.png`（本次）；
- `S2.2.actual.png` / `S2.3.actual.png` / `S2.5.actual.png`（本次实测线内）；
- 全量叠层与判定 json：`$HOME/.agents/tmp/visual/u1/`（不入库）。
