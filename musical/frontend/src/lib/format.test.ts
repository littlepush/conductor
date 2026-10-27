import { describe, expect, it } from "vitest";

import { formatDeltaPct, formatGeneratedAt, formatTokenCount } from "./format";

describe("formatTokenCount", () => {
  it("百万级缩略到 M（两位小数去尾零）", () => {
    expect(formatTokenCount(1420000)).toBe("1.42M");
    expect(formatTokenCount(1000000)).toBe("1M");
    expect(formatTokenCount(1500000)).toBe("1.5M");
  });

  it("千级缩略到 K", () => {
    expect(formatTokenCount(812000)).toBe("812K");
    expect(formatTokenCount(1000)).toBe("1K");
  });

  it("不足 1000 原样显示", () => {
    expect(formatTokenCount(436)).toBe("436");
    expect(formatTokenCount(0)).toBe("0");
  });
});

describe("formatDeltaPct", () => {
  it("截断取整（设计稿示例 18.5 → 18）", () => {
    expect(formatDeltaPct(18.5)).toBe("18");
    expect(formatDeltaPct(18.9)).toBe("18");
    expect(formatDeltaPct(-5.7)).toBe("-5");
  });

  it("上一个窗口无数（null）返回 null", () => {
    expect(formatDeltaPct(null)).toBeNull();
  });
});

describe("formatGeneratedAt", () => {
  it("ISO 时间截到分钟，T 换空格", () => {
    expect(formatGeneratedAt("2026-10-20T16:02:00")).toBe("2026-10-20 16:02");
    expect(formatGeneratedAt("2026-10-20T16:02:31.123456")).toBe("2026-10-20 16:02");
  });
});
