import { describe, expect, it } from "vitest";

import { formatDateTimeWithSeconds, formatDeltaPct, formatElapsed, formatGeneratedAt, formatLastSeen, formatRelativeDay, formatSessionTime, formatTokenCount, workdirName } from "./format";

describe("formatTokenCount", () => {
  it("abbreviates millions and removes trailing zeros", () => {
    expect(formatTokenCount(1420000)).toBe("1.42M");
    expect(formatTokenCount(1000000)).toBe("1M");
    expect(formatTokenCount(1500000)).toBe("1.5M");
  });

  it("abbreviates thousands", () => {
    expect(formatTokenCount(812000)).toBe("812K");
    expect(formatTokenCount(1000)).toBe("1K");
  });

  it("insufficient 1000 unchanged show", () => {
    expect(formatTokenCount(436)).toBe("436");
    expect(formatTokenCount(0)).toBe("0");
  });
});

describe("formatDeltaPct", () => {
  it("(18.5 → 18)", () => {
    expect(formatDeltaPct(18.5)).toBe("18");
    expect(formatDeltaPct(18.9)).toBe("18");
    expect(formatDeltaPct(-5.7)).toBe("-5");
  });

  it("window without count (null) return null", () => {
    expect(formatDeltaPct(null)).toBeNull();
  });
});

describe("formatGeneratedAt", () => {
  it("formats ISO timestamps to the minute with a space instead of T", () => {
    expect(formatGeneratedAt("2026-10-20T16:02:00")).toBe("2026-10-20 16:02");
    expect(formatGeneratedAt("2026-10-20T16:02:31.123456")).toBe("2026-10-20 16:02");
  });

  it("UTC Z when area show (2026-11-07 when area fix: UTC when)", () => {

    const local = new Date(2026, 9, 20, 16, 2, 0);
    expect(formatGeneratedAt(local.toISOString())).toBe("2026-10-20 16:02");
  });

  it("parse failure", () => {
    expect(formatGeneratedAt("not-a-date")).toBe("not-a-date");
  });
});

describe("formatDateTimeWithSeconds", () => {
  it("UTC Z when area show", () => {
    const local = new Date(2026, 10, 7, 9, 30, 45);
    expect(formatDateTimeWithSeconds(local.toISOString())).toBe("2026-11-07 09:30:45");
  });

  it("without when show", () => {
    expect(formatDateTimeWithSeconds("2026-11-07T09:30:45")).toBe("2026-11-07 09:30:45");
  });

  it("parse failure", () => {
    expect(formatDateTimeWithSeconds("not-a-date")).toBe("not-a-date");
  });
});

describe("formatSessionTime", () => {
  it("formats session history timestamps as month-day and hour-minute", () => {
    expect(formatSessionTime("2026-10-25T14:02:00")).toBe("10-25 14:02");
    expect(formatSessionTime("2026-10-24T18:22:00")).toBe("10-24 18:22");
  });
});

describe("formatElapsed", () => {
  it("in progress when long mm:ss(S3.1 in progress turn)", () => {
    expect(formatElapsed(72_000)).toBe("01:12");
    expect(formatElapsed(273_000)).toBe("04:33");
    expect(formatElapsed(727_000)).toBe("12:07");
    expect(formatElapsed(0)).toBe("00:00");
  });

  it("when when position", () => {
    expect(formatElapsed(3_723_000)).toBe("1:02:03");
  });
});

describe("formatLastSeen", () => {
  const now = Date.parse("2026-10-28T12:00:00.000Z");

  it("/ when /", () => {
    expect(formatLastSeen(now - 5 * 60_000, now)).toBe("5m ago");
    expect(formatLastSeen(now - 2 * 3_600_000, now)).toBe("2h ago");
    expect(formatLastSeen(now - 3 * 86_400_000, now)).toBe("3d ago");
  });

  it("insufficient 1 just now", () => {
    expect(formatLastSeen(now - 10_000, now)).toBe("just now");
  });
});

describe("formatRelativeDay", () => {

  const now = new Date(2026, 9, 28, 14, 0, 0);

  it("1 now / when inside Nm / 24 when inside Nh", () => {
    expect(formatRelativeDay(new Date(2026, 9, 28, 13, 59, 30).toISOString(), now)).toBe("now");
    expect(formatRelativeDay(new Date(2026, 9, 28, 13, 30, 0).toISOString(), now)).toBe("30m");
    expect(formatRelativeDay(new Date(2026, 9, 28, 11, 0, 0).toISOString(), now)).toBe("3h");
  });

  it("labels the previous calendar day as yesterday", () => {
    expect(formatRelativeDay(new Date(2026, 9, 27, 12, 0, 0).toISOString(), now)).toBe("Yesterday");
  });

  it("labels earlier dates with the weekday", () => {

    expect(formatRelativeDay(new Date(2026, 9, 26, 12, 0, 0).toISOString(), now)).toBe("Mon");
  });

  it("return empty string", () => {
    expect(formatRelativeDay("not-a-date", now)).toBe("");
  });
});

describe("workdirName for session workdir paths", () => {
  it("absolute path only get last one section directory", () => {
    expect(workdirName("/Users/example/projects/conductor")).toBe("conductor");
  });

  it("with ~ path also only get last one section", () => {
    expect(workdirName("~/Projects/conductor")).toBe("conductor");
  });

  it("last one section", () => {
    expect(workdirName("/Users/example/projects/conductor/")).toBe("conductor");
  });

  it("root path unchanged return", () => {
    expect(workdirName("/")).toBe("/");
  });

  it("empty string unchanged return (directory)", () => {
    expect(workdirName("")).toBe("");
  });
});
