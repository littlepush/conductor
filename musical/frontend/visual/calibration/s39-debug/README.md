# S3.9 / S3.9.1 Debug 页像素对比偏差清单（work item #271）

定稿图：designs/web/screens/S3.9-settings-debug.png、S3.9.1-debug-states.png。

实现与定稿图的对齐情况：错误文字样式（mono 12px、err 色、无 ✕ 前缀，内容为
真实接口错误）、SAVED 轻提示（等宽字体）、SAVE FAILED 的启动目录行间距均已按
定稿图实现。间距与圆角凡有对应 token 的一律使用 `--space-*` / `--radius-*`；
画板扫描值（26/27/22/34/18/13/4/28 等，无对应 token）按数值规则保留 px 并在
相邻注释标明画板来源。

设计变量边界：实现不新增设计变量——八套内置皮肤仍为 16 个颜色变量，tokens.css
与 design-tokens.md 保持原状。由此产生的两处已知差异：

1. **SUBMITTING 的 SAVE 填充色**：画板实测色（#216337 底 / #1b4c2b 字）不是
   已登记变量，实现取既有变量中最接近的 `--accent-soft` 底 + `--text-dim` 字，
   与该按钮的画板色存在小差异（待设计定夺：为提交态登记新变量，或画板改用
   既有变量并重出）。
2. **状态壳画布与圆角**：S3.9.1 基准图的浅灰画布与 6px 面板圆角是基准图复制
   值，随 s3-9-1 fixture 测试数据传入（S39AnatomyPage 内联样式），不进
   tokens.css / design-tokens.md。

实测（2026-11-20）：S3.9 1.107%（偏差线 1.4%）、S3.9.1 3.366%（偏差线 3.6%）。
S3.9.1 的差值按 100px 网格分区统计主要分布在全部文字行（字体渲染噪声地板，
与 C-Session_Item 13%、S3.3.3 12.8% 同形态）与上述提交态按钮色。

## 已确认偏差（非字体渲染噪声）

1. **SAVE FAILED 错误文案内容**：画板为示意文案（"Directory not found…"），
   页面按设计文档 §3.4 展示真实接口错误（`code · message`，样式已与画板对齐），
   文字内容不同，差异不可消除。
2. **SUBMITTING 按钮填充色**：见上文设计变量边界第 1 条。
3. **字体渲染**：画板字形整体比 Chromium 渲染更细更小（抗锯齿噪声地板形态），
   中段各行有 1-2px 偏移。
4. **面包屑图标**：画板用终端图标，实现沿用 SettingsShell 现有规则显示
   server 图标（未为本页改外壳规则）。

## 证据

- 复跑报告（覆盖更新）：$HOME/.agents/tmp/visual/u1/ 的 S3.9.diff.png、
  S3.9.1.diff.png。
