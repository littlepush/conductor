import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { StatsResponse, TokenBreakdown } from "../../lib/api/types";
import { ServerStats } from "./StatisticsPage";

const usage = (total: number, reported_turns = 1): TokenBreakdown => ({
  input: total,
  output: 0,
  cache_read: 0,
  cache_write: 0,
  reasoning_output: 0,
  total,
  reported_turns,
});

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
};

describe("StatisticsPage charts", () => {
  it("shows provider categories and exact daily values", () => {
    render(<ServerStats stats={stats} dailyDays="7" onDailyDays={() => {}} />);
    expect(screen.getByRole("img", { name: "Provider token share chart" })).toBeTruthy();
    expect(screen.getByTitle("codex · Input: 30 tokens")).toBeTruthy();
    expect(screen.getByTitle("2026-11-12: 10 tokens")).toBeTruthy();
    expect(screen.getByText("2 / 3 turns reported")).toBeTruthy();
  });

  it("uses six preceding days for the first seven-day total", () => {
    render(<ServerStats stats={stats} dailyDays="30" onDailyDays={() => {}} />);
    fireEvent.change(screen.getByLabelText("Trend grouping"), { target: { value: "rolling" } });
    expect(screen.getByTitle("2026-11-12: 16 tokens")).toBeTruthy();
    expect(screen.getByTitle("2026-11-13: 35 tokens")).toBeTruthy();
  });

  it("shows billion-scale totals and keeps additional providers accessible", () => {
    const shares = [
      ["openai", 2_058_000_000],
      ["anthropic", 1_519_000_000],
      ["google", 882_000_000],
      ["mistral", 245_000_000],
      ["qwen", 147_000_000],
      ["kimi", 49_000_000],
    ] as const;
    const largeStats: StatsResponse = {
      ...stats,
      tokens: { ...stats.tokens, input: 4_900_000_000, total: 4_900_000_000 },
      provider_share: shares.map(([provider, tokens]) => ({ provider, tokens, pct: tokens / 49_000_000 })),
      provider_tokens: shares.map(([provider, tokens]) => ({ provider, ...usage(tokens) })),
    };
    render(<ServerStats stats={largeStats} dailyDays="7" onDailyDays={() => {}} />);
    expect(screen.getAllByText("4.9B").length).toBeGreaterThan(0);
    expect(screen.getByText("Show providers in Other")).toBeTruthy();
    expect(screen.getAllByText("kimi").length).toBeGreaterThan(0);
  });

  it("shows the empty state when token reporting is unavailable", () => {
    const emptyStats: StatsResponse = {
      ...stats,
      tokens: { ...stats.tokens, total: 0, available: false },
      provider_share: [],
      provider_tokens: [],
      daily_tokens: [],
    };
    render(<ServerStats stats={emptyStats} dailyDays="7" onDailyDays={() => {}} />);
    expect(screen.getAllByText("No token data reported").length).toBe(2);
    expect(screen.getByText("No provider token breakdown")).toBeTruthy();
  });
});
