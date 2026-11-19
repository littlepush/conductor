# S3.9 / S3.9.1 Debug 页像素对比偏差清单（work item #271）

定稿图：designs/web/screens/S3.9-settings-debug.png、S3.9.1-debug-states.png。

代码评审后修复（2026-11-20）：错误文字改为画板样式（mono 12px、err 色、无 ✕
前缀，内容仍为真实接口错误 `code · message`）；SUBMITTING 的 SAVE 禁用态改为
画板的暗绿填充（color-mix 取变量，替代共享禁用样式）；SUBMITTING 输入框不再
禁用（画板文字保持主色）；SAVED 轻提示按画板用等宽字体；SAVE FAILED 的启动
目录行紧跟错误文字；间距与圆角 token 化。

修复后重测（2026-11-20）：S3.9 1.107%（偏差线 1.4%）、S3.9.1 3.276%
（偏差线 3.6%）。S3.9.1 的差值按 100px 网格分区统计均匀分布在全部文字行上，
属字体渲染噪声地板（与 C-Session_Item 13%、S3.3.3 12.8% 等同形态）。

## 已确认偏差（非字体渲染噪声）

1. **SAVE FAILED 错误文案内容**：画板为示意文案（"Directory not found…"），
   页面按设计文档 §3.4 展示真实接口错误（`code · message`，样式已与画板对齐），
   文字内容不同，差异不可消除。
2. **字体渲染**：画板字形整体比 Chromium 渲染更细更小（与其他目标的抗锯齿
   噪声地板同形态），中段各行有 1-2px 偏移。
3. **面包屑图标**：画板用终端图标，实现沿用 SettingsShell 现有规则显示
   server 图标（未为本页改外壳规则）。

## 证据

- 复跑报告（覆盖更新）：$HOME/.agents/tmp/visual/u1/ 的 S3.9.diff.png、
  S3.9.1.diff.png。
