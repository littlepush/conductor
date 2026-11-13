# issue204-takeover 定标记录（2026-11-14，Issue #204）

人工步骤应答复用共享输入框（提交体二选一协议 + 主输入区接管）新增三个
组件目标的首轮定标。既有目标全量通过（零回归），此处只登记三个新目标的
噪声地板与通过线。

## 新目标与定标值

| 目标 | 定稿图（Penpot conductor-web） | 实测地板 | 通过线（地板 + 1pp） |
|---|---|---|---|
| C-Human_Banner-Declared_Verdict | C / Human Banner · Declared Verdict（760×167） | 6.328% | 7.3% |
| C-Human_Banner-Declared_Input | C / Human Banner · Declared Input（760×154） | 6.721% | 7.7% |
| C-Composer-Human_Takeover | C / Composer · Human Takeover（800×158） | 10.698%（合流自动选择特性后复测，选择框行为模板态两框） | 11.7% |

## 地板构成（diff 叠层逐带核对）

- 两个横幅形态：差异分布在头部标签（mono 10/700）、标题（Inter Tight 14/700）、
  输入快照块（key 名 + CJK 正文）、提示行 / 选项按钮文字——与 C-Human_Banner
 （agent_question 形态，5%）同一噪声形态：设计工具字形度量与 Chromium 的
  系统性偏差。几何由包围盒断言锁定（四边 0 漂移）。
- 接管形态：选择框行的 label / value（mono 9 / 10.5 小字；合流自动选择特性后为
  模板态两框 TEMPLATE + AUTO CHOOSE，原五框等分形态随之作废）+ 占位文 + 按钮
  文字的字形度量差在 800×158 的小分母上放大——与 C-Step_Node（11.967%）、
  C-Session_Item（11.348%）同族。几何由包围盒断言锁定（四边 0 漂移）。

## 定稿图对齐实现口径的取值（Penpot 画板 → 实现 CSS 一一对应）

- 横幅：warn 描边 r4 / padding 11-14 / kind mono 10-700-ls1.5 / title 14-700 /
  选项按钮透明底 r4 pad4-14 高 27 / inputs 块 white@3% + white@8% 描边 r8
  pad10-12 / 提示行 Inter Tight 11 text-secondary mt10
- 接管：内容列 768（容器 800 两侧 16）/ 模板态选择框 TEMPLATE 180 + AUTO
  CHOOSE 160（高 35，label mono 9-ls1 + value mono 10.5 同排）
  value mono 10.5，同排）/ 输入盒 768×85 bg-inset r4 / INTERRUPT 描边 err /
  SUBMIT 实心 accent（同 .sendActive）

## 结论

三个目标按「地板 + 1pp 余量」冻结通过线（manifest budget），全部 PASS；
上调须走新的偏差清单，不得直接改数值。diff 叠层图与本 README 同目录归档。
