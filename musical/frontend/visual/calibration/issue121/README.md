# 偏差清单：S3.3 结构断言放宽（issue121 批次）

- 日期：2026-11-11
- 关联：Issue #121（右栏面板集中反馈）/ Issue #122（改版实施方案）/ MR feat/template-panel-revamp

## 现象

`npm run visual` 中 S3.3 差异占比 4.425%（低于冻结偏差线 4.7%，通过），但结构断言
（墨迹包围盒四边容差，默认 2px）报「包围盒漂移：top 3px」。

## 归因（见 S3.3.diff.png）

本次改版（用户逐条确认的 Issue #121 决策）有意更换了界面文字字体：顶栏标题
（TEMPLATES / 模板名按钮、状态栏、unsaved、saveError）从 mono 改为 body
（决策记录 2）。字形上缘不同导致整屏墨迹包围盒顶边位移 3px。右栏面板内容
（Step Info 平铺、Transfer 下拉、Deliverables / Formatter 移除、注释文字清理）
均为设计内变更，差异占比在既有冻结偏差线内。

## 处理

按 U8 以来的既有机制（S3.2 同款先例）：S3.3 目标增加 `bboxTolerance: 7`
（manifest.mjs），冻结偏差线 4.7% 不变。后续 Penpot 回流新定稿图后重新定标。

## 证据

- `S3.3.diff.png`：差异叠层（2026-11-11 实测存档）
- 实测数据：差异 4.425%（57348 px），结构断言 top 3px（唯一超标项）
