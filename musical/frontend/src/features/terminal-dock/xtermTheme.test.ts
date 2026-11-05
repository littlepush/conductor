// xterm 主题构建测试：验证 16 色 + 底/前景全部来自皮肤变量（不硬编码色值），
// ANSI 语义映射（绿=--ok、红=--err、蓝=--info、黄=--warn）正确。

import { describe, expect, it } from "vitest";

import { buildXtermTheme, type CssVarReader } from "./xtermTheme";

/** 桩变量表：每读一个变量记录一次，返回可辨认的哨兵值。 */
function stubReader(read: string[] = []) {
  return ((name: string) => {
    read.push(name);
    return `val(${name})`;
  }) satisfies CssVarReader;
}

describe("buildXtermTheme", () => {
  it("每个颜色位都取自皮肤变量，无硬编码", () => {
    const read: string[] = [];
    const theme = buildXtermTheme(stubReader(read));
    for (const [key, value] of Object.entries(theme)) {
      expect(String(value), key).toMatch(/^val\(--/);
    }
    // 每个颜色位都取自皮肤变量，无硬编码（magenta/cyan 与同族亮色共享变量是有意映射）
  });

  it("ANSI 语义映射：绿=--ok、红=--err、蓝=--info、黄=--warn", () => {
    const theme = buildXtermTheme((name) => name);
    expect(theme.green).toBe("--ok");
    expect(theme.brightGreen).toBe("--ok");
    expect(theme.red).toBe("--err");
    expect(theme.brightRed).toBe("--err");
    expect(theme.blue).toBe("--info");
    expect(theme.yellow).toBe("--warn");
  });

  it("底色取 --bg-inset、前景 --text-primary、光标 --accent（定稿图口径）", () => {
    const theme = buildXtermTheme((name) => name);
    expect(theme.background).toBe("--bg-inset");
    expect(theme.foreground).toBe("--text-primary");
    expect(theme.cursor).toBe("--accent");
    expect(theme.cursorAccent).toBe("--bg-inset");
  });

  it("滚动条滑块取 --border-strong：60% 透明度，悬停/按下 100%（设计规范拇指口径）", () => {
    const theme = buildXtermTheme((name) => name);
    expect(theme.scrollbarSliderBackground).toBe("--border-strong99");
    expect(theme.scrollbarSliderHoverBackground).toBe("--border-strong");
    expect(theme.scrollbarSliderActiveBackground).toBe("--border-strong");
  });
});
