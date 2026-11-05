// xterm 主题构建（方案 §4.6 风险表：xterm 是 canvas 渲染，不识别 CSS 变量——
// 皮肤切换时必须从 getComputedStyle 取变量值重建主题）。
//
// 颜色取值纪律：全部来自皮肤变量，不硬编码色值（AGENTS.md）；
// ANSI 标准色与皮肤变量的对应是语义映射（绿=--ok、红=--err、蓝=--info、
// 黄=--warn），magenta/cyan 在 16 变量里没有对应色，取语义最接近的变量，
// 亮色系与同色变量一致（shell 输出的亮绿与普通绿在三个皮肤上本就同色族）。

import type { ITheme } from "@xterm/xterm";

/** 读 CSS 变量值的注入口：生产用 getComputedStyle，测试可注入桩。 */
export type CssVarReader = (name: string) => string;

/** 从文档根元素读皮肤变量（皮肤切换后调用方重新执行本函数再赋给 xterm）。 */
export function documentVarReader(): CssVarReader {
  return (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** 用皮肤变量构建一套 xterm 主题（背景取 --bg-inset，与定稿图终端区底色一致）。
 *  滚动条颜色走 xterm 6 的 DOM 滑块（.xterm-scrollable-element）：设计规范
 *  滚动条拇指 = border-strong 60%、悬停 100%，这里用 8 位 hex 表达透明度
 *  （0.6 × 255 = 0x99；皮肤变量均为 6 位 hex，xterm 颜色解析支持 #rrggbbaa）。 */
export function buildXtermTheme(getVar: CssVarReader): ITheme {
  const borderStrong = getVar("--border-strong");
  return {
    background: getVar("--bg-inset"),
    foreground: getVar("--text-primary"),
    scrollbarSliderBackground: `${borderStrong}99`,
    scrollbarSliderHoverBackground: borderStrong,
    scrollbarSliderActiveBackground: borderStrong,
    cursor: getVar("--accent"),
    cursorAccent: getVar("--bg-inset"),
    selectionBackground: getVar("--accent-soft"),
    selectionForeground: getVar("--text-primary"),
    black: getVar("--bg-base"),
    red: getVar("--err"),
    green: getVar("--ok"),
    yellow: getVar("--warn"),
    blue: getVar("--info"),
    magenta: getVar("--err"),
    cyan: getVar("--info"),
    white: getVar("--text-primary"),
    brightBlack: getVar("--text-dim"),
    brightRed: getVar("--err"),
    brightGreen: getVar("--ok"),
    brightYellow: getVar("--warn"),
    brightBlue: getVar("--info"),
    brightMagenta: getVar("--err"),
    brightCyan: getVar("--info"),
    brightWhite: getVar("--text-primary"),
  };
}
