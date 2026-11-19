# S3.9 / S3.9.1 Debug 页像素对比偏差清单（work item #271）

定稿图：designs/web/screens/S3.9-settings-debug.png、S3.9.1-debug-states.png。

实现与定稿图的对齐情况：错误文字样式（mono 12px、err 色、无 ✕ 前缀）、
SUBMITTING 的 SAVE 填充色与文字色（已登记为 `--accent-disabled` /
`--accent-disabled-text` 设计变量，terminal 取画板实测值，其余皮肤按同一比例
推导，见 designs/web/design-tokens.md）、SAVED 轻提示（等宽字体）、SAVE FAILED
的启动目录行间距均已按定稿图实现。间距与圆角凡有对应 token 的一律使用
`--space-*` / `--radius-*`；画板扫描值（26/27/22/34/18/13/4/28 等，无对应
token）按数值规则保留 px 并在相邻注释标明画板来源。

实测（2026-11-20）：S3.9 1.107%（偏差线 1.4%）、S3.9.1 3.276%（偏差线 3.6%）。
S3.9.1 的差值按 100px 网格分区统计均匀分布在全部文字行上，属字体渲染噪声
地板（与 C-Session_Item 13%、S3.3.3 12.8% 等同形态）。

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
