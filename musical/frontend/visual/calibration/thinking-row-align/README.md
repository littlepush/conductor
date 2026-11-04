# thinking-row-align 批（2026-11-04，用户反馈 THINKING 行左右不对齐）

## 问题与根因

用户反馈（附 podium 会话截图）：时间线 THINKING 行「前面没有空开一个完整的
icon 宽度，没有和其他的内容对齐，右侧的箭头也没有对齐」。

测量与历史追溯定位到两个原因：

1. **双层卡壳回归**——U6 定标时 `ThinkingRow` 自带唯一一层 `.thinkingCard`
   （与定稿图锚点一致，定标通过）；Issue #51 阶段 D 事件流重构（e130c2b）
   引入 `ThinkingBlock` 时又包了一层 `.thinkingCard`（行头 + 正文各垫
   10px），此后行头墨缘 20 / 箭头距右缘 20，与定稿图（11 / 约 10）系统性
   偏移，也从未复测定标。
2. **行头缺 glyph 槽**——定稿图本身是标签贴左 10、无图标位；工具行名处
   于「glyph 13 + 间距 7」之后的 28。用户要求预留完整 icon 宽度，THINKING
   标签与工具名同列（有意偏离定稿图，设计稿待改稿回流重导出）。

## 整改内容

- `rows.tsx`：行头组件不再自带卡壳（卡壳归 `ThinkingBlock`，行 + 正文共用
  一张卡）；行头首位加 `.thinkingGlyph` 空 13px 槽；live 圆点移到箭头之前
  （箭头列不随流式态移动，与 SUBAGENT 行右侧「● ›」形态一致）。
- `rows.module.css`：`.thinkingCard` 左内边距 10 → 8（同 `.card`）；
  `.thinkingRow` 间距 6 → 7（同 `.toolRow`）；新增 `.thinkingGlyph`。
- `ComponentPreviewPage`：`thinking-row` 预览补卡壳容器。

## 整改后几何（playwright 实测，fixture s2 页面，内容列 x 320..1088）

| 锚点 | 工具行 | THINKING 行 | 结论 |
| --- | --- | --- | --- |
| glyph 槽 | 328..341 | 328..341（空占位） | 同位 |
| 名称墨缘 x | 348（Read） | 348（THINKING） | 同列 |
| 箭头右缘 | 1078 | 1078 | 同列 |

## 像素对比定线（C-Thinking_Row）

- 首轮实测 7.865%（结构断言：包围盒左 17px + 旧起点锚带重心漂移 8.5 逻辑 px）。
- 偏差线重冻 8.4%（实测 + 0.5pp）；通过线 6.01% 不动。
- 原 THINK 起点锚检查带 `[2,23,0,58]` 因锚点有意右移已陈旧，下线；新增右
  端锚带 `[2,23,300,400]`（箭头列与定稿仍对位）；包围盒按类型覆盖
  `bboxTolerance: 18`（左边有意偏移 17px）。
- 复测 `npm run visual -- --milestone=thinking-row-align`：40/40 全部在阈
  值内，本目标 PASS (偏差清单)，结构断言过。
- 证据：本目录 `C-Thinking_Row.actual.png`（整改后形态：空 glyph 槽 + 标
  签 + 右缘箭头）与 `C-Thinking_Row.diff.png`（剩余差异 = 标签有意右移的
  墨迹位移 + 字形抗锯齿噪声）。

## S2 系页面影响

含 THINKING 行的页面（S2 8.827% / S2.1 8.553% / S2.3 8.533% / S2.5
4.162%）实测全部在既有冻结线内（9.4% / 9.0% / 9.5% / 4.6%，批 G P4
1x 基准重定口径），偏差线一律不动。

## 遗留项

- 定稿图 `C-Thinking_Row.png` 与 S2 系页面图仍是「贴左 10、无 glyph 槽」
  旧形态，待 Penpot 改稿回流重导出基准后按新图重定（同 S1 入口批改先例）。
