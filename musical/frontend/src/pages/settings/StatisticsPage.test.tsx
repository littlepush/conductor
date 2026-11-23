import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type {
  StatsResponse,
  StatsTiming,
  StatsTimingHistogram,
  TokenBreakdown,
} from "../../lib/api/types";
import { ServerStats, statisticsRefetchInterval } from "./StatisticsPage";

const usage = (total: number, reported_turns = 1): TokenBreakdown => ({
  input: total,
  output: 0,
  cache_read: 0,
  cache_write: 0,
  reasoning_output: 0,
  total,
  reported_turns,
});

const bins = (counts: number[]) => [
  { lower_ms: 1, upper_ms: 1_000, count: counts[0] ?? 0 },
  { lower_ms: 1_000, upper_ms: 10_000, count: counts[1] ?? 0 },
  { lower_ms: 10_000, upper_ms: 60_000, count: counts[2] ?? 0 },
  { lower_ms: 60_000, upper_ms: 300_000, count: counts[3] ?? 0 },
  { lower_ms: 300_000, upper_ms: 900_000, count: counts[4] ?? 0 },
  { lower_ms: 900_000, upper_ms: 3_600_000, count: counts[5] ?? 0 },
  { lower_ms: 3_600_000, upper_ms: null, count: counts[6] ?? 0 },
];

const histogram = (
  metric: StatsTimingHistogram["metric"],
  zeroCount = 0,
): StatsTimingHistogram => ({
  metric,
  count: 3,
  zero_count: zeroCount,
  p50_ms: 20_000,
  p95_ms: 70_000,
  bins: bins([0, 0, 2, 1, 0, 0, 0]),
});

const summary = {
  count: 3,
  wall_ms: 120_000,
  tool_ms: 30_000,
  human_ms: 30_000,
  agent_ms: 60_000,
  mean_wall_ms: 40_000,
  p50_wall_ms: 20_000,
  p95_wall_ms: 70_000,
};

const timing: StatsTiming = {
  version: 1,
  available: true,
  coverage: {
    ended_turns: 3,
    samples: 3,
    incomplete_turns: 0,
    interrupted_turns: 0,
    unreported_turns: 0,
    in_progress_turns: 0,
  },
  summary,
  daily: [
    {
      date: "2026-11-12",
      ended_turns: 1,
      unreported_turns: 0,
      incomplete_turns: 0,
      interrupted_turns: 0,
      summary: { ...summary, count: 1, wall_ms: 50_000 },
    },
    {
      date: "2026-11-13",
      ended_turns: 2,
      unreported_turns: 0,
      incomplete_turns: 0,
      interrupted_turns: 0,
      summary: { ...summary, count: 2, wall_ms: 70_000 },
    },
  ],
  histograms: [
    histogram("wall"),
    histogram("tool", 1),
    histogram("human", 1),
    histogram("agent"),
  ],
};

const stats: StatsResponse = {
  turns: { count: 3, prev_count: 1, delta_pct: 200 },
  jobs: { count: 4, formatter_count: 1 },
  tokens: { input: 30, output: 0, cache_read: 0, cache_write: 0, reasoning_output: 0, total: 30, available: true },
  sessions: { total: 1, active: 0, waiting: 0 },
  daily_turns: [{ date: "2026-11-12", count: 1 }, { date: "2026-11-13", count: 2 }],
  provider_share: [{ provider: "codex", tokens: 30, pct: 100 }],
  provider_tokens: [{ provider: "codex", ...usage(30, 2) }],
  daily_tokens: [
    { date: "2026-11-12", ...usage(10), providers: [{ provider: "codex", ...usage(10) }] },
    { date: "2026-11-13", ...usage(20), providers: [{ provider: "codex", ...usage(20) }] },
  ],
  trend_history: Array.from({ length: 6 }, (_, index) => ({ date: `2026-11-0${index + 6}`, ...usage(1) })),
  coverage: { turns: 3, reported_turns: 2 },
  range: { start: "2026-11-12", end: "2026-11-13" },
  outcomes: [{ status: "completed", count: 3, pct: 100 }],
  timing,
};

describe("StatisticsPage layout", () => {
  it("renders the four summary cards and two primary chart rows", () => {
    render(<ServerStats stats={stats} dailyDays="7" />);

    expect(screen.getByText("Total tokens")).toBeTruthy();
    expect(screen.getAllByText("Tasks").length).toBeGreaterThan(0);
    expect(screen.getByText("Median task time")).toBeTruthy();
    expect(screen.getByText("P95 task time")).toBeTruthy();
    expect(screen.getByLabelText("Token trend")).toBeTruthy();
    expect(screen.getByLabelText("Time breakdown")).toBeTruthy();
    expect(screen.getByLabelText("Task time trend")).toBeTruthy();
    expect(screen.getByLabelText("Duration distribution")).toBeTruthy();
    expect(
      screen.getByTitle(
        "2026-11-12 · Mean 2m · Agent 1m · Tool 30s · Human 30s · P50 20s · P95 1m 10s · 1 samples",
      ),
    ).toBeTruthy();
  });

  it("draws the time breakdown from raw durations", () => {
    const rawTimingStats: StatsResponse = {
      ...stats,
      timing: {
        ...timing,
        summary: { ...summary, agent_ms: 1, tool_ms: 1, human_ms: 1 },
      },
    };
    render(<ServerStats stats={rawTimingStats} dailyDays="7" />);

    const bar = screen.getByLabelText("Time breakdown").querySelector('[class*="breakdownBar"]');
    expect(bar?.querySelector("span")?.style.width).toBe("33.33333333333333%");
    expect(screen.getByTitle("Agent execution: 1ms · 33.4%")).toBeTruthy();
  });

  it("polls every 30 seconds only while the page is visible", () => {
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
    expect(statisticsRefetchInterval()).toBe(30_000);

    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
    expect(statisticsRefetchInterval()).toBe(false);

    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  });

  it("shares the selected date across daily charts and supports arrow keys", () => {
    render(<ServerStats stats={stats} dailyDays="7" />);

    const tokenPanel = screen.getByLabelText("Token trend");
    const timingPanel = screen.getByLabelText("Task time trend");
    const firstTokenDay = tokenPanel.querySelector<HTMLElement>('[aria-label^="2026-11-12 ·"]');
    const secondTokenDay = tokenPanel.querySelector<HTMLElement>('[aria-label^="2026-11-13 ·"]');
    const firstTimingDay = timingPanel.querySelector<HTMLElement>('[aria-label^="2026-11-12 ·"]');
    const secondTimingDay = timingPanel.querySelector<HTMLElement>('[aria-label^="2026-11-13 ·"]');

    expect(firstTokenDay).toBeTruthy();
    fireEvent.focus(firstTokenDay!);
    expect(firstTokenDay?.getAttribute("aria-current")).toBe("date");
    expect(firstTimingDay?.getAttribute("aria-current")).toBe("date");

    fireEvent.keyDown(firstTokenDay!, { key: "ArrowRight" });
    expect(document.activeElement).toBe(secondTokenDay);
    expect(secondTokenDay?.getAttribute("aria-current")).toBe("date");
    expect(secondTimingDay?.getAttribute("aria-current")).toBe("date");

    fireEvent.keyDown(secondTokenDay!, { key: "Escape" });
    expect(secondTokenDay?.getAttribute("aria-current")).toBeNull();
    expect(secondTimingDay?.getAttribute("aria-current")).toBeNull();
  });

  it("restores a tab stop when refreshed data no longer contains the selected date", () => {
    const { rerender } = render(<ServerStats stats={stats} dailyDays="7" />);

    const firstTokenDay = screen.getByLabelText("Token trend").querySelector<HTMLElement>('[aria-label^="2026-11-12 ·"]');
    fireEvent.focus(firstTokenDay!);

    const refreshedStats: StatsResponse = {
      ...stats,
      daily_turns: stats.daily_turns.slice(1),
      daily_tokens: (stats.daily_tokens ?? []).slice(1),
      timing: { ...timing, daily: timing.daily.slice(1) },
    };
    rerender(<ServerStats stats={refreshedStats} dailyDays="7" />);

    const tokenDay = screen.getByLabelText("Token trend").querySelector<HTMLElement>('[aria-label^="2026-11-13 ·"]');
    const timingDay = screen.getByLabelText("Task time trend").querySelector<HTMLElement>('[aria-label^="2026-11-13 ·"]');
    const activityDay = screen.getByLabelText("2026-11-13: 2 tasks");
    expect(tokenDay?.getAttribute("tabindex")).toBe("0");
    expect(timingDay?.getAttribute("tabindex")).toBe("0");
    expect(activityDay.getAttribute("tabindex")).toBe("0");
  });

  it("shares the selected time category across charts", () => {
    render(<ServerStats stats={stats} dailyDays="7" />);

    const agent = screen.getByRole("button", { name: /^Agent execution:/ });
    const tool = screen.getByRole("button", { name: /^Tool calls:/ });
    const trend = screen.getByLabelText("Task time trend");

    fireEvent.focus(agent);
    expect(agent.getAttribute("aria-pressed")).toBe("true");
    expect(trend.querySelector('[data-timing-part="agent"]')?.getAttribute("data-highlighted")).toBe("true");
    expect(trend.querySelector('[data-timing-part="tool"]')?.getAttribute("data-highlighted")).toBe("false");

    fireEvent.keyDown(agent, { key: "ArrowRight" });
    expect(document.activeElement).toBe(tool);
    expect(tool.getAttribute("aria-pressed")).toBe("true");

    fireEvent.keyDown(tool, { key: "Escape" });
    expect(tool.getAttribute("aria-pressed")).toBe("false");
    expect(trend.querySelector('[data-timing-part="human"]')?.getAttribute("data-highlighted")).toBe("true");
  });

  it("toggles a shared date with touch input", () => {
    render(<ServerStats stats={stats} dailyDays="7" />);

    const tokenDay = screen.getByLabelText("Token trend").querySelector<HTMLElement>('[aria-label^="2026-11-12 ·"]');
    const activityDay = screen.getByLabelText("2026-11-12: 1 tasks");

    fireEvent.pointerUp(tokenDay!, { pointerType: "touch" });
    expect(tokenDay?.getAttribute("aria-current")).toBe("date");
    expect(activityDay.getAttribute("aria-current")).toBe("date");

    fireEvent.pointerUp(tokenDay!, { pointerType: "touch" });
    expect(tokenDay?.getAttribute("aria-current")).toBeNull();
    expect(activityDay.getAttribute("aria-current")).toBeNull();
  });

  it("clears date and time category together when a selected day is touched again", () => {
    render(<ServerStats stats={stats} dailyDays="7" />);

    const trend = screen.getByLabelText("Task time trend");
    const day = trend.querySelector<HTMLElement>('[aria-label^="2026-11-12 ·"]');
    const agentPart = day?.querySelector<HTMLElement>('[data-timing-part="agent"]');
    const toolPart = day?.querySelector<HTMLElement>('[data-timing-part="tool"]');

    fireEvent.pointerUp(day!, { pointerType: "touch" });
    expect(day?.getAttribute("aria-current")).toBe("date");

    fireEvent.pointerUp(agentPart!, { pointerType: "touch" });
    expect(day?.getAttribute("aria-current")).toBeNull();
    expect(agentPart?.getAttribute("data-highlighted")).toBe("true");
    expect(toolPart?.getAttribute("data-highlighted")).toBe("true");
  });

  it("keeps exact token values accessible on the stacked trend", () => {
    render(<ServerStats stats={stats} dailyDays="7" />);

    expect(
      screen.getByTitle(
        "2026-11-12 · Input: 10 · Cache read: 0 · Cache write: 0 · Output: 0 · Reasoning: 0 · Total: 10",
      ),
    ).toBeTruthy();
    expect(screen.getByText("2 / 3 reported")).toBeTruthy();
  });

  it("switches the duration distribution metric", () => {
    render(<ServerStats stats={stats} dailyDays="7" />);

    fireEvent.click(screen.getByRole("button", { name: "Human" }));
    expect(screen.getByText("Duration distribution · Human")).toBeTruthy();
    expect(screen.getByTitle("No time: 1 tasks · 33.3% of samples")).toBeTruthy();
    expect(
      screen.getByTitle("No time: 1 tasks · 33.3% of samples").querySelector("span")?.style.background,
    ).toBe("var(--warn)");
    fireEvent.click(screen.getByText("Duration distribution data"));
    expect(screen.getAllByText("33.3%").length).toBeGreaterThan(0);
  });

  it("makes each daily activity value keyboard accessible", () => {
    render(<ServerStats stats={stats} dailyDays="7" />);

    const activityBar = screen.getByLabelText("2026-11-12: 1 tasks");
    expect(activityBar.getAttribute("tabindex")).toBe("0");
    activityBar.focus();
    expect(document.activeElement).toBe(activityBar);
    fireEvent.click(screen.getByText("Activity data"));
    expect(screen.getByLabelText("Activity").querySelector("table")?.textContent).toContain("2026-11-12");
    expect(screen.getByLabelText("Activity").querySelector("table")?.textContent).toContain("2026-11-13");
  });

  it("uses the preceding six days for the first rolling seven-day total", () => {
    render(<ServerStats stats={stats} dailyDays="30" />);

    fireEvent.change(screen.getByLabelText("Trend grouping"), { target: { value: "rolling" } });
    expect(screen.getByTitle(/2026-11-12 .* Total: 16$/)).toBeTruthy();
    expect(screen.getByTitle(/2026-11-13 .* Total: 35$/)).toBeTruthy();
  });

  it("uses one compact row per provider and expands additional providers", () => {
    const providers = ["openai", "anthropic", "gemini", "mistral", "qwen", "kimi"];
    const largeStats: StatsResponse = {
      ...stats,
      tokens: { ...stats.tokens, input: 210, total: 210 },
      provider_tokens: providers.map((provider, index) => ({ provider, ...usage(60 - index * 10) })),
    };
    render(<ServerStats stats={largeStats} dailyDays="7" />);

    expect(screen.getByLabelText("Provider usage").querySelectorAll("summary")).toHaveLength(5);
    fireEvent.click(screen.getByRole("button", { name: "Show all 6" }));
    expect(screen.getByLabelText("Provider usage").querySelectorAll("summary")).toHaveLength(6);
  });

  it("shows distinct empty states for usage and timing", () => {
    const emptyStats: StatsResponse = {
      ...stats,
      turns: { count: 0, prev_count: 0, delta_pct: null },
      tokens: { ...stats.tokens, total: 0, available: false },
      provider_share: [],
      provider_tokens: [],
      daily_tokens: [],
      timing: {
        ...timing,
        available: false,
        coverage: { ...timing.coverage, samples: 0 },
        summary: { ...summary, count: 0, p50_wall_ms: null, p95_wall_ms: null },
        daily: [],
        histograms: timing.histograms.map((item) => ({ ...item, count: 0, zero_count: 0, bins: bins([]) })),
      },
    };
    render(<ServerStats stats={emptyStats} dailyDays="7" />);

    expect(screen.getByText("No reported data")).toBeTruthy();
    expect(screen.getByText("No timing samples")).toBeTruthy();
    expect(screen.getByText("No tasks")).toBeTruthy();
    expect(screen.getByText("No time recorded")).toBeTruthy();
    expect(screen.getByText("No verified usage")).toBeTruthy();
  });
});
