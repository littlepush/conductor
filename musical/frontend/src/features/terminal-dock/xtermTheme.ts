

//





import type { ITheme } from "@xterm/xterm";


export type CssVarReader = (name: string) => string;


export function documentVarReader(): CssVarReader {
  return (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}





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
