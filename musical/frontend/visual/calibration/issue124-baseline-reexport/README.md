# 偏差清单（issue124-baseline-reexport，2026-11-11）

## 结论

Penpot 定稿图随 Issue #124（S3 页面布局统一 + 注释清理 + 字体混排）改版重出后，按新基准重冻结：

| 目标 | 新基准实测 | 冻结偏差线 | 结构断言 |
| --- | --- | --- | --- |
| S3（Appearance） | 10.874% | 11.3%（实测 + 0.4pp 余量） | bottom 漂移 235px，bboxTolerance 5 → 240 临时覆盖 |
| S3.8（Extensions） | 3.108% | 3.5%（实测 + 0.4pp 余量） | bottom 漂移 174px，bboxTolerance 20 → 190 临时覆盖 |

其余 S3 系目标（S3.1 / S3.1.1 / S3.1.2 / S3.2 / S3.4 / S3.5 / S3.6 / S3.7）新基准下全部 PASS 线内或原偏差线内。

## 依据

基准图变更是**有意变更**（Issue #124 三轮用户反馈）：

1. S3 / S3.1 / S3.1.1 / S3.1.2 / S3.2 / S3.4 / S3.5 / S3.7 / S3.8 九板按统一规范改稿：标题行（标题 + 计数左、primary 按钮右、同行垂直居中、行高 28）、标题与区头字体 mono→body、删机制注释、Providers REFRESH 进标题行并删元信息行。
2. S3.8 挂账解除：s38-issue65-rework 清单登记的「基准图待 Penpot 回流重出」本次完成（删机制注释与 CUSTOM AGENTS 区、补 NEW SKILL、Summary 改英文、AGENTS.md 区头改英文）。
3. About 画板 logo 修复（半途缩放遗留的内容溢出，改用定稿组件 0.26 等比实例），S3.6 定稿图随修复重导出。

## 差异构成

- **S3（10.874% + bottom 235px）——基准双重过期**：
  ① Penpot S3 画板仍是三皮肤旧版（皮肤卡 + 密度切换），main 已合入 Issue #123 八套内置皮肤 + 自定义皮肤 + 密度移除（本分支已 merge，走查确认实现正常）——定稿图待 Penpot 按新外观体系重出后重定；
  ② 本分支标题行改版（删副标题、标题 body 字体、标题行底→卡间隔 8）。
- **S3.8（3.108% + bottom 174px）**：实现与画板的垂直节奏差——AGENTS.md 编辑区卡高、页签右侧路径标注（实现有、画板未画）、SKILLS 行距等，属 s38-issue65-rework 既有挂账的显性化。实现↔画板节奏专项对齐后，bboxTolerance 恢复 20、偏差线重评。

## 复核方式

`npm run visual` 输出 S3 / S3.8 两行 + diff 叠层图
（$HOME/.agents/tmp/visual/<里程碑>/*.diff.png）。上调偏差线须走新的偏差清单。

## 历史

- u3（2026-10-28）：S3 / S3.5 重出前清单，保留不删。
- s38-cjk-raster（2026-11-06）/ s38-issue65-rework（2026-11-07）：S3.8 两代清单，保留不删。
