# 走查批 E（2026-10-29）像素复测定标

走查批 E 五项修复（Issue #31–#35，纯实现改版，无设计稿回流）后的像素对比复测。
复现命令：`npm run visual -- --milestone batch-e`（报告与叠层证据同时归档本目录）。

## 改版项与受影响图

| Issue | 改动 | 受影响图 |
| --- | --- | --- |
| #31 | xterm fontFamily 取真实字体栈 + fonts.ready 重测重 fit（真实终端，非 fixture） | S2.7（fixture 静态体不受影响） |
| #32 | 终端行高 1.4→1.2（cell 20 = 设计稿行距 40 物理 px ÷ 2，u7 口径） | S2.7（同上） |
| #33 | 删 .groups 旧 border-top + margin-top（NEW SESSION 下方双线合一） | S2.4（展开侧栏） |
| #34 | 分组头 hover 高亮改 turn 选中态同款（hover 态不进静态截图） | S2.4（静态无变化） |
| #35 | 输入盒上限 5 行 + SEND 排 bottom-right 对齐（单行视觉居中不变） | S2 / S2.1 / S2.2 / S2.3 / S2.4 / S2.5（输入区在底部） |

## 复测结论（visual/run.mjs --mode=designs，38 目标全过，summary.designs.json）

| 目标 | 批 D 实测 | 批 E 实测 | 偏差线 | 结论 |
| --- | --- | --- | --- | --- |
| S2 | 6.382% | 6.275% | 6.7% | 线内下降（噪声抖动） |
| S2.1 | 8.116% | 8.000% | 8.4% | 线内下降 |
| S2.2 | 5.010% | 4.911% | 5.1% | 线内下降 |
| S2.3 | 6.627% | 6.521% | 6.9% | 线内下降 |
| S2.4 | 2.434% | 2.298% | 2.7% | 线内下降（双线合一少一条线） |
| S2.5 | 3.761% | 3.763% | 3.9% | 线内持平 |
| S2.6 | 3.665% | 3.643% | 3.9% | 线内持平 |
| S2.7 | 5.648% | 5.538% | 5.9% | 线内下降（#31/#32 为真实终端路径，fixture 静态体行距 20 未动） |
| S2.8 | 3.909% | 3.888% | 4.1% | 线内持平 |
| 其余 28 目标 | — | — | — | 全部在冻结线内（见 summary.designs.json） |

- 全部实测不升反降或持平：本批没有任何偏差线上调需求，manifest 偏差线一律不动。
- 结构断言（包围盒四边 + S2.4 检查带 cluster）38/38 全过。
- S2.4 叠层（S2.4.diff.png）核对：差异集中在常规字形度量噪声；NEW SESSION 下方
  原双线位置的重影消失（双线合一）；输入区 SEND 排微移（亚像素级，单行居中形态
  由 .input min-height 35 + .inputActions 底内边距 4 保证，见 Composer.module.css）。

## 几何核验（#32 行高校准依据）

- 设计稿行距：S2.7 基准图输出 baseline-to-baseline 40 物理 px = 20 逻辑 px
  （u7 定标口径，TerminalDock fixture line-height 20 同源）。
- xterm 行高口径（@xterm/xterm 6 DomRenderer）：cellHeight =
  floor(ceil(boundingBox × dpr) × lineHeight) / dpr；Chromium 实测 JetBrains Mono
  13px boundingBox = 17px → lineHeight 1.2 时 cell = 20（dpr 1/2 均成立，
  测量脚本口径留档 $HOME/.agents/tmp/measure-font.cjs）。
- **fit 取数口径残留（截行第二根因，同批修复）**：FitAddon 用「父元素计算高 −
  xterm 自身 padding」算行列；内边距挂在 .termHost 上时被重复计入
  （全局 box-sizing: border-box 下 abs-pos inset:0 的计算高含 padding）：
  250 − 0 = 250 → 12 行 × 20 = 240 > xterm 内容盒 229，末行被 .xterm 的
  overflow hidden 截断（水平同病，右侧约 8px 被裁）。内边距改挂 .xterm 元素后
  250 − 20 = 230 = 内容盒，11 行 × 20 = 220 整行渲染。
- 终端区可用高 230（dock 294 − 头 44 − xterm 上下 padding 20）→ 11 行整行显示。

## 浏览器走查（walkthrough.cjs，16/16 PASS）

真实 podium :4099 + vite dev :5173：#31 字体族/字宽 7.8px/#32 行距 20px、
11 行、屏幕 1396×220 不溢出内容盒 1416×229、marker 行完整不截/#33 单线/
#34 hover 三令牌/#35 封定 110px + 滚动 + SEND 排 bottom-right + 单行居中。
结果留档 walkthrough-results.txt，截图在 $HOME/.agents/tmp/batch-e-walkthrough/。

## 遗留说明

- #31/#32 的效果（真实终端字体/行高/不截行）不在像素矩阵覆盖内
  （fixture 静态体口径），由浏览器走查验证（见 MR 描述与
  $HOME/.agents/tmp/batch-e-walkthrough/ 截图）。
