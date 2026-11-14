import { describe, expect, it } from "vitest";

import { formatDateTimeWithSeconds, formatDeltaPct, formatElapsed, formatGeneratedAt, formatLastSeen, formatRelativeDay, formatSessionTime, formatTokenCount, workdirName } from "./format";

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

  it("UTC Z 字符串按本地时区显示（2026-11-07 时区修复：不再打印 UTC 时钟）", () => {
    // 先取本地 2026-10-20 16:02:00，序列化成 UTC Z 再喂进来，显示的应还是本地时钟
    const local = new Date(2026, 9, 20, 16, 2, 0);
    expect(formatGeneratedAt(local.toISOString())).toBe("2026-10-20 16:02");
  });

  it("解析失败回退为截断原字符串", () => {
    expect(formatGeneratedAt("not-a-date")).toBe("not-a-date");
  });
});

describe("formatDateTimeWithSeconds", () => {
  it("UTC Z 字符串按本地时区显示到秒", () => {
    const local = new Date(2026, 10, 7, 9, 30, 45);
    expect(formatDateTimeWithSeconds(local.toISOString())).toBe("2026-11-07 09:30:45");
  });

  it("无时区标记的字符串按本地解析显示", () => {
    expect(formatDateTimeWithSeconds("2026-11-07T09:30:45")).toBe("2026-11-07 09:30:45");
  });

  it("解析失败回退为截断原字符串", () => {
    expect(formatDateTimeWithSeconds("not-a-date")).toBe("not-a-date");
  });
});

describe("formatSessionTime", () => {
  it("会话历史行：月-日 时:分（S1.1 定稿形态）", () => {
    expect(formatSessionTime("2026-10-25T14:02:00")).toBe("10-25 14:02");
    expect(formatSessionTime("2026-10-24T18:22:00")).toBe("10-24 18:22");
  });
});

describe("formatElapsed", () => {
  it("在途时长 mm:ss（S3.1 在途 turn 行）", () => {
    expect(formatElapsed(72_000)).toBe("01:12");
    expect(formatElapsed(273_000)).toBe("04:33");
    expect(formatElapsed(727_000)).toBe("12:07");
    expect(formatElapsed(0)).toBe("00:00");
  });

  it("超一小时带小时位", () => {
    expect(formatElapsed(3_723_000)).toBe("1:02:03");
  });
});

describe("formatLastSeen", () => {
  const now = Date.parse("2026-10-28T12:00:00.000Z");

  it("分钟 / 小时 / 天三档", () => {
    expect(formatLastSeen(now - 5 * 60_000, now)).toBe("5m ago");
    expect(formatLastSeen(now - 2 * 3_600_000, now)).toBe("2h ago");
    expect(formatLastSeen(now - 3 * 86_400_000, now)).toBe("3d ago");
  });

  it("不足 1 分钟 just now", () => {
    expect(formatLastSeen(now - 10_000, now)).toBe("just now");
  });
});

describe("formatRelativeDay", () => {
  // 固定「现在」为 2026-10-28（周三）14:00 本地时间
  const now = new Date(2026, 9, 28, 14, 0, 0);

  it("1 分钟内 now / 小时内 Nm / 24 小时内 Nh", () => {
    expect(formatRelativeDay(new Date(2026, 9, 28, 13, 59, 30).toISOString(), now)).toBe("now");
    expect(formatRelativeDay(new Date(2026, 9, 28, 13, 30, 0).toISOString(), now)).toBe("30m");
    expect(formatRelativeDay(new Date(2026, 9, 28, 11, 0, 0).toISOString(), now)).toBe("3h");
  });

  it("日历昨天 → 昨天", () => {
    expect(formatRelativeDay(new Date(2026, 9, 27, 12, 0, 0).toISOString(), now)).toBe("Yesterday");
  });

  it("更早 → 周N", () => {
    // 2026-10-26 是周一
    expect(formatRelativeDay(new Date(2026, 9, 26, 12, 0, 0).toISOString(), now)).toBe("Mon");
  });

  it("坏数据返回空串", () => {
    expect(formatRelativeDay("not-a-date", now)).toBe("");
  });
});

describe("workdirName（会话条目 workdir 短名，2026-11-05 用户反馈全路径太长）", () => {
  it("绝对路径只取最后一段目录名", () => {
    expect(workdirName("/Users/littlepush/projects/conductor")).toBe("conductor");
  });

  it("带 ~ 的相对路径同样只取最后一段", () => {
    expect(workdirName("~/Projects/conductor")).toBe("conductor");
  });

  it("尾斜杠先剥掉再取最后一段", () => {
    expect(workdirName("/Users/littlepush/projects/conductor/")).toBe("conductor");
  });

  it("根路径原样返回", () => {
    expect(workdirName("/")).toBe("/");
  });

  it("空串原样返回（草稿未选目录）", () => {
    expect(workdirName("")).toBe("");
  });
});
