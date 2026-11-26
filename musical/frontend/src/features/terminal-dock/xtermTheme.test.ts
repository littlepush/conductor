


import { describe, expect, it } from "vitest";

import { buildXtermTheme, type CssVarReader } from "./xtermTheme";


function stubReader(read: string[] = []) {
  return ((name: string) => {
    read.push(name);
    return `val(${name})`;
  }) satisfies CssVarReader;
}

describe("buildXtermTheme", () => {
  it("variable, without", () => {
    const read: string[] = [];
    const theme = buildXtermTheme(stubReader(read));
    for (const [key, value] of Object.entries(theme)) {
      expect(String(value), key).toMatch(/^val\(--/);
    }

  });

  it("maps ANSI green, red, blue, and yellow to semantic skin variables", () => {
    const theme = buildXtermTheme((name) => name);
    expect(theme.green).toBe("--ok");
    expect(theme.brightGreen).toBe("--ok");
    expect(theme.red).toBe("--err");
    expect(theme.brightRed).toBe("--err");
    expect(theme.blue).toBe("--info");
    expect(theme.yellow).toBe("--warn");
  });

  it("bg-inset, before --text-primary, --accent()", () => {
    const theme = buildXtermTheme((name) => name);
    expect(theme.background).toBe("--bg-inset");
    expect(theme.foreground).toBe("--text-primary");
    expect(theme.cursor).toBe("--accent");
    expect(theme.cursorAccent).toBe("--bg-inset");
  });

  it("scroll --border-strong:60% hover/follow under 100%()", () => {
    const theme = buildXtermTheme((name) => name);
    expect(theme.scrollbarSliderBackground).toBe("--border-strong99");
    expect(theme.scrollbarSliderHoverBackground).toBe("--border-strong");
    expect(theme.scrollbarSliderActiveBackground).toBe("--border-strong");
  });
});
