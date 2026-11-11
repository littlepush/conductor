// 共享输入盒的自动长高几何（自 S2 的 sendLogic 原样搬出，Issue #122 WP4）：
// message 输入区与 Instruction 输入框共用同一实现，行数口径不允许可各自漂移。

/** 输入盒自动长高的行数上限（走查批 E 用户决策：最多 5 行，超出滚轮滚动）。 */
export const MAX_INPUT_LINES = 5;

/** 输入盒默认行数（2026-11-03 用户决策：默认三行高，比单行更容易看清上下文；
    自动长高行为保留，上限不变）。 */
export const MIN_INPUT_LINES = 3;

/** 输入盒高度上限（px）= 行数上限 × line-height + 上下内边距之和。 */
export function inputMaxHeight(lineHeight: number, padY: number): number {
  return lineHeight * MAX_INPUT_LINES + padY;
}

/** 输入盒默认高度（px）= 默认行数 × line-height + 上下内边距之和。 */
export function inputMinHeight(lineHeight: number, padY: number): number {
  return lineHeight * MIN_INPUT_LINES + padY;
}
