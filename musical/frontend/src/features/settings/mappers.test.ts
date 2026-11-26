import { describe, expect, it } from "vitest";

import type { MetadataEnvelope, StatsResponse } from "../../lib/api/types";
import {
  collectCollectedAt,
  mapDailyBars,
  mapOutcomeSegments,
  mapProviderRows,
  mapShareBars,
  mapStatCards,
} from "./mappers";

const envelope = (providers: MetadataEnvelope["providers"]): MetadataEnvelope => ({
  baton_version: "1.0.0",
  generated_at: "2026-10-20T16:02:00",
  providers,
});

describe("mapProviderRows", () => {
  it("maps a successful provider to its agent name, version, and counts", () => {
    const rows = mapProviderRows(
      envelope([
        {
          provider: "opencode",
          ok: true,
          agent: { name: "OpenCode", version: "2.0.18" },
          scope: { mode: "global", workdir: null },
          duration_ms: 1,
          models: [
            { id: "m_1", provider_id: "p", model_id: "glm-4.7", name: "glm-4.7", variants: [], source: "fixture" },
            { id: "m_2", provider_id: "p", model_id: "glm-5.3", name: "glm-5.3", variants: [], source: "fixture" },
          ] as never[],
          agents: [{}] as never[],
          skills: [] as never[],
          commands: [{}] as never[],
          thought_levels: [{}, {}, {}] as never[],
        },
      ]),
    );
    expect(rows).toEqual([
      {
        provider: "opencode",
        status: "ok",
        statusOk: true,
        agent: "OpenCode 2.0.18",
        models: "2/2",
        agents: 1,
        skills: 0,
        commands: 1,
        thought: 3,
      },
    ]);
  });

  it("renders the MODELS column as account before model", () => {
    const rows = mapProviderRows(
      envelope([
        {
          provider: "zcode",
          ok: true,
          agent: { name: "zcode", version: "1.0" },
          scope: { mode: "global", workdir: null },
          duration_ms: 1,
          models: [
            { id: "account:bigmodel-individual-coding-plan/GLM-5.3", provider_id: "p", model_id: "GLM-5.3", name: "GLM-5.3", variants: [], source: "baton" },
            { id: "account:bigmodel-offpeak-idle-plan/GLM-5.3", provider_id: "p", model_id: "GLM-5.3", name: "GLM-5.3", variants: [], source: "baton" },
            { id: "m_3", provider_id: "p", model_id: "kimi-k3.1-pro", name: "kimi-k3.1-pro", variants: [], source: "baton" },
          ] as never[],
          agents: [] as never[],
          skills: [] as never[],
          commands: [] as never[],
          thought_levels: [] as never[],
        },
      ]),
    );

    expect(rows[0]?.models).toBe("2/3");
  });

  it("agent null when only show name (do not render null)", () => {
    const rows = mapProviderRows(
      envelope([
        {
          provider: "zcode",
          ok: true,
          agent: { name: "zcode", version: null },
          scope: { mode: "global", workdir: null },
          duration_ms: 1,
        },
      ]),
    );
    expect(rows[0]?.agent).toBe("zcode");
  });

  it("failure state = error code,agent and null(interface show –)", () => {
    const rows = mapProviderRows(
      envelope([
        {
          provider: "codex",
          ok: false,
          agent: null,
          scope: { mode: "global", workdir: null },
          duration_ms: null,
          error: { code: "agent_start_failed", message: "boom" },
        },
      ]),
    );
    expect(rows[0]).toMatchObject({
      provider: "codex",
      status: "agent_start_failed",
      statusOk: false,
      agent: null,
      models: null,
    });
  });

  it("failure error state when status=error", () => {
    const rows = mapProviderRows(
      envelope([
        {
          provider: "codex",
          ok: false,
          agent: null,
          scope: { mode: "global", workdir: null },
          duration_ms: null,
        },
      ]),
    );
    expect(rows[0]?.status).toBe("error");
  });
});

const stats: StatsResponse = {
  turns: { count: 128, prev_count: 108, delta_pct: 18.5 },
  jobs: { count: 436, formatter_count: 41 },
  tokens: {
    input: 812000,
    output: 608000,
    cache_read: 2400000,
    cache_write: 300000,
    reasoning_output: 80000,
    total: 4200000,
    available: true,
  },
  sessions: { total: 8, active: 1, waiting: 1 },
  daily_turns: [
    { date: "2026-10-25", count: 18 },
    { date: "2026-10-26", count: 33 },
    { date: "2026-10-27", count: 21 },
  ],
  provider_share: [
    { provider: "opencode", tokens: 823600, pct: 58 },
    { provider: "claude", tokens: 383400, pct: 27 },
    { provider: "kimi", tokens: 213000, pct: 15 },
    { provider: "again", tokens: 1, pct: 0 },
  ],
  outcomes: [
    { status: "completed", count: 89, pct: 89 },
    { status: "failed", count: 7, pct: 7 },
    { status: "cancelled", count: 4, pct: 4 },
  ],
};

describe("mapStatCards", () => {
  it("formats token counts and truncates percentage deltas", () => {
    const cards = mapStatCards(stats);
    expect(cards.turns).toEqual({ count: "128", delta: "18" });
    expect(cards.tokens).toEqual({
      total: "4.2M",
      input: "812K",
      output: "608K",
      cacheRead: "2.4M",
      cacheWrite: "300K",
      reasoningOutput: "80K",
    });
    expect(cards.jobs).toEqual({ count: "436", formatterCount: 41 });
    expect(cards.sessions).toEqual({ total: 8, active: 1, waiting: 1 });
  });
});

describe("mapDailyBars", () => {
  it("height relative window", () => {
    const bars = mapDailyBars(stats.daily_turns);
    expect(bars.map((bar) => bar.heightPct)).toEqual([55, 100, 64]);
    expect(bars.map((bar) => bar.highlight)).toEqual([false, true, false]);
  });

  it("empty window when height full 0", () => {
    const bars = mapDailyBars([
      { date: "2026-10-25", count: 0 },
      { date: "2026-10-26", count: 0 },
    ]);
    expect(bars.every((bar) => !bar.highlight && bar.heightPct === 0)).toBe(true);
  });
});

describe("mapShareBars", () => {
  it("(ok / info / warn)", () => {
    const bars = mapShareBars(stats.provider_share);
    expect(bars.map((bar) => bar.colorIndex)).toEqual([0, 1, 2, 0]);
    expect(bars[0]).toMatchObject({ provider: "opencode", pct: 58 });
  });
});

describe("mapOutcomeSegments", () => {
  it("maps completed to ok, failures to error, and other outcomes to dim", () => {
    const segments = mapOutcomeSegments([
      { status: "completed", count: 89, pct: 89 },
      { status: "error", count: 3, pct: 3 },
      { status: "cancelled", count: 4, pct: 4 },
    ]);
    expect(segments.map((segment) => segment.tone)).toEqual(["ok", "err", "dim"]);
  });
});

describe("collectCollectedAt", () => {
  it("provider → collected_at", () => {
    const map = collectCollectedAt([
      { provider: "opencode", ok: true, collected_at: "2026-10-20T16:02:00" },
      { provider: "codex", ok: false, collected_at: null },
    ]);
    expect(map.opencode).toBe("2026-10-20T16:02:00");
    expect(map.codex).toBeNull();
  });
});
