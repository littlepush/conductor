# S3.9 / S3.9.1 Debug 页像素对比偏差清单（work item #271）

定稿图：designs/web/screens/S3.9-settings-debug.png、S3.9.1-debug-states.png。
实测（2026-11-20，第一轮）：S3.9 1.216%、S3.9.1 4.241%；
间距按画板逐区扫描修正后（第二轮）：S3.9 1.107%、S3.9.1 3.277%。
冻结偏差线：S3.9 1.4%（实测 + 约 0.3pp 余量）、S3.9.1 3.6%（实测 + 约 0.3pp 余量）。
上调须走新的偏差清单，不得直接改数值。

## 已确认偏差（实现有意为之或与画板的渲染差异）

1. **导航 DEBUG 项高亮**：S3.9 画板把 DEBUG 项画成未选中态；实现按应用统一规则
   高亮当前页导航项（与 S3.6 ABOUT 等页一致）。
2. **字体渲染**：画板字形整体比 Chromium 渲染更细更小（同其他目标的抗锯齿
   噪声地板形态），中段各行有 1-2px 的累计偏移。
3. **SAVE FAILED 错误文案**：实现展示真实接口错误格式（`code · message`，
   共享 Input 错误规格 8.5px、err 色、✕ 前缀）；画板为示意文案
   （"Directory not found. Check the path and try again."，约 12px）。
4. **SUBMITTING 的 SAVE 禁用态**：实现用共享按钮禁用规格（inset 底 + dim 字）；
   画板画的是半透明 accent 底。
5. **SAVED 轻提示**：实现按全局 toast 规格（body 12px、内边距 10/14、外投影），
   画板为等宽字体画法，文本区宽度因此不同。

## 证据

- 报告目录（复跑时覆盖）：$HOME/.agents/tmp/visual/u1/ 的
  S3.9.diff.png、S3.9.1.diff.png。
- 逐区扫描脚本口径与测量值见本文件提交历史中的实现迭代记录。
