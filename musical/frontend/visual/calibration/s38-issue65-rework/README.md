# S3.8 偏差清单（s38-issue65-rework，2026-11-07）

## 结论

S3.8 扩展配置页实测像素差异 **3.606%**，冻结偏差线 **3.9%**（实测 + 0.3pp 余量）。

## 依据

本次偏差是**有意变更**，不是渲染噪声。Issue #65 页面返工，基准图
（`designs/web/screens/S3.8-settings-extensions.png`，五区中文版）尚未更新，
Penpot 定稿图回流重出后按新基准重定。返工内容：

1. CUSTOM AGENTS 区整体移除（五区 → 四区），页面下方整块缺席；
2. 界面系统元素一律英文：页首说明行与各区机制说明文字删除，「公共值」
   页签改 base，空态与按钮文案改英文；
3. AGENTS.md 编辑区高度从 122 提到 366（恢复可拖高），其后各区纵向位置
   整体上移 / 下移随之改变；
4. SKILLS 区头从单个 UPLOAD SKILL 变为 NEW SKILL + UPLOAD SKILL 两个按钮；
5. 修复区头按钮（ADD SERVER 等）被下方卡片裁切的布局问题。

差异分布（diff 叠层图核对）：被删说明行的整行重影、AGENTS.md 编辑区
加高引起的各区纵向错位、CUSTOM AGENTS 区原位置的整块差异、英文文案
与旧中文文案的字形差。AGENTS.md 编辑器内的中文正文是 fixture 用户数据
（保留原文，不属于界面系统元素）。

## 复核方式

`npm run visual -- --milestone=s38` 输出 `S3.8` 一行 + diff 叠层图
（$HOME/.agents/tmp/visual/<里程碑>/S3.8.diff.png）。上调偏差线须走新的偏差清单。

## 历史

- 2026-11-06 s38-cjk-raster：返工前清单（五区中文版，CJK 字体栅格差
  3.695% → 4.0%），目录保留作历史记录。
