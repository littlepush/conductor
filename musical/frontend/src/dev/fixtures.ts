





import type { ServerEntry } from "../lib/api/types";
import type {
  MetadataAgentEntry,
  MetadataCommandEntry,
  MetadataEnvelope,
  MetadataModelEntry,
  MetadataSkillEntry,
  MetadataThoughtLevelEntry,
  ProviderSummary,
  StatsResponse,
} from "../lib/api/types";
import type { FixtureName } from "../lib/fixture";
import type { FixtureHealth } from "../features/settings/hooks";
import type { ConsoleFixture } from "../features/console/consoleFixture";
import { useOpenedSessionsStore } from "../stores/openedSessions";
import type { OpenSessionFixture } from "../features/open-session/OpenSessionModal";
import type { ServersPageFixture } from "../pages/settings/ServersPage";
import type { DebugFixture } from "../pages/settings/DebugPage";
import {
  FIXTURE_CANVAS_METADATA,
  FIXTURE_DEMO_BODY,
  FIXTURE_CODE_REVIEW_BODY,
  FIXTURE_DEV_PIPELINE_BODY,
  FIXTURE_FREE_JUDGE_BODY,
} from "./fixtureTemplates";
import { saveRecentWorkdirs } from "../lib/storage/recentWorkdirs";
import { DRAFT_KEY_BLANK, useDraftStore } from "../stores/draft";
import { useOpenSessionStore } from "../stores/openSession";
import { usePanelsStore } from "../stores/panels";
import { useServersStore } from "../stores/servers";
import { useTimelineStore } from "../features/console/timeline/store";
import { useUiStore } from "../stores/ui";
import {
  FIXTURE_S2,
  FIXTURE_S2_1,
  FIXTURE_S2_2,
  FIXTURE_S2_3,
  FIXTURE_S2_5,
  HINTS_S2,
  HINTS_S2_1,
  HINTS_S2_2,
  HINTS_S2_3,
  HINTS_S2_5,
} from "./fixturesS2";
import {
  FILE_VIEWER_CODE,
  FILE_VIEWER_MD,
  FILE_VIEWER_RICH,
  TERMINAL,
  seedTerminalOpen,
} from "./fixturesS2U7";

export interface FixtureEntry<T> {
  data: T;

  apply?: () => void;
}



export const FIXTURE_ABOUT = {
  status: "ok",
  version: "0.1.0",
  protocol: 1,
  baton_version: "1.0.0",
} as const;




const FIXTURE_SERVERS: ServerEntry[] = [
  {
    id: "srv_local",
    name: "LOCAL",
    baseUrl: window.location.origin,
    auth: { type: "none" },
    createdAt: "2026-10-18T08:00:00.000Z",
  },
  {
    id: "srv_devbox",
    name: "devbox",
    baseUrl: "http://devbox.local:4099",
    auth: { type: "none" },
    createdAt: "2026-10-19T08:00:00.000Z",
  },
  {
    id: "srv_gpu01",
    name: "gpu-01",
    baseUrl: "http://gpu-01.local:4099",
    auth: { type: "none" },
    createdAt: "2026-10-19T09:00:00.000Z",
  },
];

const FIXTURE_HEALTH: Record<string, FixtureHealth> = {
  srv_local: { ok: true, info: { ...FIXTURE_ABOUT } },
  srv_devbox: { ok: true, info: { ...FIXTURE_ABOUT } },
  srv_gpu01: { ok: false },
};


function seedServers(): void {
  useServersStore.setState({
    servers: FIXTURE_SERVERS,
    activeServerId: "srv_local",
  });
}


function seedRecentWorkdirs(): void {
  saveRecentWorkdirs([
    {
      serverId: "srv_local",
      workdir: "~/projects/conductor",
      usedAt: "2026-10-26T10:00:00.000Z",
    },
    {
      serverId: "srv_local",
      workdir: "~/projects/podium-ui",
      usedAt: "2026-10-24T15:30:00.000Z",
    },
    {
      serverId: "srv_devbox",
      workdir: "~/workspace/infra",
      usedAt: "2026-10-20T09:12:00.000Z",
    },
  ]);
}



function modelEntries(
  count: number,
  duplicateGroups = 0,
): MetadataModelEntry[] {


  return Array.from({ length: count }, (_, index) => {
    const uniqueName = `model-${index + 1}`;
    if (index >= count - duplicateGroups) {
      const groupIndex = index - (count - duplicateGroups);
      const base = `model-${groupIndex + 1}`;
      const plan =
        [
          "bigmodel-individual-coding-plan",
          "bigmodel-offpeak-idle-plan",
          "team-plan",
        ][groupIndex] ?? "team-plan";
      return {
        id: `account:${plan}/${base}`,
        provider_id: "p",
        model_id: base,
        name: base,
        variants: [],
        source: "fixture",
      };
    }
    return {
      id: `m_${index + 1}`,
      provider_id: "p",
      model_id: uniqueName,
      name: uniqueName,
      variants: [],
      source: "fixture",
    };
  });
}

function agentEntries(count: number): MetadataAgentEntry[] {
  return Array.from({ length: count }, (_, index) => ({
    id: `a_${index + 1}`,
    name: `agent-${index + 1}`,
    kind: index === 0 ? "primary" : "subagent",
    description: "",
    source: "fixture",
  }));
}

function skillEntries(count: number): MetadataSkillEntry[] {


  const sources = ["user", "user", "project", "plugin"];
  return Array.from({ length: count }, (_, index) => ({
    id: `s_${index + 1}`,
    name: `skill-${index + 1}`,
    description: `Fixture skill ${index + 1} for the / skill picker walkthrough`,
    source: sources[index % sources.length] ?? "user",
  }));
}

function commandEntries(count: number): MetadataCommandEntry[] {
  return Array.from({ length: count }, (_, index) => ({
    name: `command-${index + 1}`,
    description: "",
    source: "fixture",
  }));
}

function thoughtEntries(count: number): MetadataThoughtLevelEntry[] {
  return Array.from({ length: count }, (_, index) => ({
    value: `level-${index + 1}`,
    name: `level-${index + 1}`,
    source: "fixture",
  }));
}

const FIXTURE_METADATA: MetadataEnvelope = {
  baton_version: "1.0.0",
  generated_at: "2026-10-20T16:02:00",
  providers: [
    {
      provider: "opencode",
      ok: true,
      agent: { name: "OpenCode", version: "2.0.18" },
      scope: { mode: "global", workdir: null },
      duration_ms: 1200,
      models: modelEntries(20, 3),
      agents: agentEntries(13),
      skills: skillEntries(8),
      commands: commandEntries(2),
      thought_levels: thoughtEntries(4),
    },
    {
      provider: "claude",
      ok: true,
      agent: { name: "Claude Code", version: "2.1.7" },
      scope: { mode: "global", workdir: null },
      duration_ms: 900,
      models: modelEntries(6),
      agents: agentEntries(2),
      skills: skillEntries(3),
      commands: commandEntries(14),
      thought_levels: thoughtEntries(3),
    },
    {
      provider: "kimi",
      ok: true,
      agent: { name: "Kimi Code CLI", version: "2.1.1" },
      scope: { mode: "global", workdir: null },
      duration_ms: 800,
      models: modelEntries(4),
      agents: agentEntries(1),
      skills: skillEntries(0),
      commands: commandEntries(6),
      thought_levels: thoughtEntries(2),
    },
    {
      provider: "codex",
      ok: false,
      agent: null,
      scope: { mode: "global", workdir: null },
      duration_ms: null,
      error: {
        code: "agent_start_failed",
        message: "agent process exited during startup",
      },
    },
  ],
};

const FIXTURE_PROVIDERS_LIST: { items: ProviderSummary[] } = {
  items: [
    { provider: "opencode", ok: true, collected_at: "2026-10-20T16:02:00" },
    { provider: "claude", ok: true, collected_at: "2026-10-20T16:02:00" },
    { provider: "kimi", ok: true, collected_at: "2026-10-20T16:02:00" },
    { provider: "codex", ok: false, collected_at: null },
  ],
};

export interface ProvidersFixtureData {
  health: Record<string, FixtureHealth>;
  metadata: MetadataEnvelope;
  cache: "hit" | "miss" | null;
  providersList: { items: ProviderSummary[] };
}






const FIXTURE_SERVERS_U4: ServerEntry[] = [
  {
    id: "srv_local",
    name: "local",
    baseUrl: "http://127.0.0.1:4099",
    auth: { type: "token", token: "fx-local-0" },
    createdAt: "2026-10-18T08:00:00.000Z",
  },
  {
    id: "srv_devbox",
    name: "devbox",
    baseUrl: "http://devbox.lan:4099",
    auth: { type: "basic", username: "fixture-user", password: "fixture-pass" },
    createdAt: "2026-10-19T08:00:00.000Z",
  },
  {
    id: "srv_gpu01",
    name: "gpu-01",
    baseUrl: "http://gpu-01.lan:4099",
    auth: { type: "token", token: "fx-gpu-01" },
    createdAt: "2026-10-19T09:00:00.000Z",
  },
];

const FIXTURE_HEALTH_U4: Record<string, FixtureHealth> = {
  srv_local: { ok: true, info: { ...FIXTURE_ABOUT }, latencyMs: 12 },
  srv_devbox: { ok: true, info: { ...FIXTURE_ABOUT }, latencyMs: 48 },
  srv_gpu01: { ok: false },
};


const FIXTURE_SERVERS_PAGE_BASE = {
  sessionsTotal: { srv_local: 8, srv_devbox: 3 },
  providersOk: { srv_local: 3, srv_devbox: 3 },
  activeTurns: [
    {
      serverId: "srv_local",
      sessionId: "cs_dev_pipeline",
      title: "dev-pipeline: refactor the payment module",
      status: "waiting_human",
      elapsed: "01:12",
    },
    {
      serverId: "srv_local",
      sessionId: "cs_ws_reconnect",
      title: "fix podium WS reconnect",
      status: "running",
      elapsed: "04:33",
    },
    {
      serverId: "srv_devbox",
      sessionId: "cs_review_baton",
      title: "review baton reporting protocol implementation",
      status: "running",
      elapsed: "12:07",
    },
  ],
  lastSeenText: { srv_gpu01: "2h ago" },
};


function seedServersU4(): void {
  useServersStore.setState({
    servers: FIXTURE_SERVERS_U4,
    activeServerId: "srv_local",
  });
}


function seedRecentWorkdirsU4(): void {
  saveRecentWorkdirs([
    {
      serverId: "srv_local",
      workdir: "~/Projects/conductor",
      usedAt: "2026-10-27T09:00:00.000Z",
    },
    {
      serverId: "srv_devbox",
      workdir: "~/Projects/baton",
      usedAt: "2026-10-26T14:30:00.000Z",
    },
    {
      serverId: "srv_local",
      workdir: "~/work/release",
      usedAt: "2026-10-24T18:22:00.000Z",
    },
  ]);
}


const FIXTURE_S1_SESSIONS: Record<
  string,
  import("../lib/api/types").SessionItem[]
> = {
  srv_local: [
    {
      session_id: "cs_dev_pipeline",
      title: "dev-pipeline: refactor the payment module",
      default_provider: null,
      default_workdir: null,
      default_model: null,
      created_at: "2026-10-25T13:58:00",
      updated_at: "2026-10-25T14:02:00",
      active_turn: null,
    },
    {
      session_id: "cs_ws_reconnect",
      title: "fix podium WS reconnect",
      default_provider: null,
      default_workdir: null,
      default_model: null,
      created_at: "2026-10-25T12:31:00",
      updated_at: "2026-10-25T12:40:00",
      active_turn: null,
    },
    {
      session_id: "cs_checklist",
      title: "prepare the release checklist v0.2",
      default_provider: null,
      default_workdir: null,
      default_model: null,
      created_at: "2026-10-24T18:05:00",
      updated_at: "2026-10-24T18:22:00",
      active_turn: null,
    },
  ],
};



function dailyEntries(
  days: number,
  counts7: number[],
  total: number,
): StatsResponse["daily_turns"] {
  const start = Date.UTC(2026, 10, 25 - days);
  const weights = Array.from({ length: days }, (_, index) =>
    days === 7 ? counts7[index] : 20 + ((index * 11) % 19),
  );
  const weightTotal = weights.reduce((sum, value) => sum + value, 0);
  let assigned = 0;
  return weights.map((weight, index) => {
    const date = new Date(start + index * 86_400_000)
      .toISOString()
      .slice(0, 10);
    const count =
      index === days - 1
        ? total - assigned
        : Math.round((total * weight) / weightTotal);
    assigned += count;
    return { date, count };
  });
}


const FIXTURE_STATS_BY_WINDOW: Record<
  "7" | "30",
  Pick<StatsResponse, "turns" | "jobs">
> = {
  "7": {
    turns: { count: 286, prev_count: 260, delta_pct: 10.0 },
    jobs: { count: 318, formatter_count: 0 },
  },
  "30": {
    turns: { count: 842, prev_count: 760, delta_pct: 10.8 },
    jobs: { count: 874, formatter_count: 0 },
  },
};



const WINDOWED_STATS: Record<
  "7" | "30",
  Pick<StatsResponse, "tokens" | "provider_share" | "outcomes">
> = {
  "7": {
    tokens: {
      input: 740000,
      output: 250000,
      cache_read: 580000,
      cache_write: 150000,
      reasoning_output: 120000,
      total: 1840000,
      available: true,
    },
    provider_share: [
      { provider: "OpenAI", tokens: 1200000, pct: 65 },
      { provider: "Anthropic", tokens: 420000, pct: 23 },
      { provider: "Gemini", tokens: 160000, pct: 9 },
      { provider: "Other", tokens: 60000, pct: 3 },
    ],
    outcomes: [
      { status: "completed", count: 212, pct: 74 },
      { status: "failed", count: 48, pct: 17 },
      { status: "cancelled", count: 26, pct: 9 },
    ],
  },
  "30": {
    tokens: {
      input: 2180000,
      output: 740000,
      cache_read: 1710000,
      cache_write: 440000,
      reasoning_output: 350000,
      total: 5420000,
      available: true,
    },
    provider_share: [
      { provider: "OpenAI", tokens: 3540000, pct: 65 },
      { provider: "Anthropic", tokens: 1240000, pct: 23 },
      { provider: "Gemini", tokens: 470000, pct: 9 },
      { provider: "Other", tokens: 170000, pct: 3 },
    ],
    outcomes: [
      { status: "completed", count: 624, pct: 74 },
      { status: "failed", count: 140, pct: 17 },
      { status: "cancelled", count: 78, pct: 9 },
    ],
  },
};

const DESIGN_DAILY_COUNTS = [32, 41, 35, 52, 39, 48, 39];


const FIXTURE_SESSIONS: Pick<StatsResponse, "sessions"> = {
  sessions: { total: 8, active: 1, waiting: 1 },
};

function withChartData(stats: StatsResponse): StatsResponse {
  const keys = [
    "input",
    "output",
    "cache_read",
    "cache_write",
    "reasoning_output",
  ] as const;
  const providerTokens = stats.provider_share.map((share, index) => {
    const parts = Object.fromEntries(
      keys.map((key) => {
        const earlier = stats.provider_share
          .slice(0, index)
          .reduce(
            (sum, item) =>
              sum +
              Math.round(
                (stats.tokens[key] * item.tokens) / stats.tokens.total,
              ),
            0,
          );
        const value =
          index === stats.provider_share.length - 1
            ? stats.tokens[key] - earlier
            : Math.round(
                (stats.tokens[key] * share.tokens) / stats.tokens.total,
              );
        return [key, value];
      }),
    ) as Record<(typeof keys)[number], number>;
    return {
      provider: share.provider,
      ...parts,
      total: Object.values(parts).reduce((sum, value) => sum + value, 0),
      reported_turns: 30,
    };
  });
  const days = stats.daily_turns;
  const weights = days.map((day) => Math.max(day.count, 1));
  const weightTotal = weights.reduce((sum, value) => sum + value, 0);
  const dailyTokens = days.map((day, index) => {
    const parts = Object.fromEntries(
      keys.map((key) => {
        const earlier = weights
          .slice(0, index)
          .reduce(
            (sum, weight) =>
              sum + Math.round((stats.tokens[key] * weight) / weightTotal),
            0,
          );
        return [
          key,
          index === days.length - 1
            ? stats.tokens[key] - earlier
            : Math.round((stats.tokens[key] * weights[index]) / weightTotal),
        ];
      }),
    ) as Record<(typeof keys)[number], number>;
    return {
      date: day.date,
      ...parts,
      total: Object.values(parts).reduce((sum, value) => sum + value, 0),
      reported_turns: day.count,
      providers: providerTokens.map((provider) => ({
        ...provider,
        total: Math.round((provider.total * weights[index]) / weightTotal),
      })),
    };
  });
  const first = new Date(`${days[0].date}T00:00:00Z`);
  const trendHistory = Array.from({ length: 6 }, (_, index) => ({
    date: new Date(first.getTime() - (6 - index) * 86400000)
      .toISOString()
      .slice(0, 10),
    input: 0,
    output: 0,
    cache_read: 0,
    cache_write: 0,
    reasoning_output: 0,
    total: 0,
    reported_turns: 0,
  }));
  const timingCount = stats.turns.count;
  const wallMs = stats.daily_turns.length === 7 ? 115_200_000 : 340_000_000;
  const agentMs = stats.daily_turns.length === 7 ? 69_600_000 : Math.round(wallMs * 0.604);
  const toolMs = stats.daily_turns.length === 7 ? 29_100_000 : Math.round(wallMs * 0.253);
  const humanMs = wallMs - agentMs - toolMs;
  const p50WallMs = stats.daily_turns.length === 7 ? 154_000 : 161_000;
  const p95WallMs = stats.daily_turns.length === 7 ? 492_000 : 543_000;
  const assignedTiming = { wall: 0, agent: 0, tool: 0, human: 0 };
  const timingDaily = stats.daily_turns.map((day, index) => {
    const last = index === stats.daily_turns.length - 1;
    const share = day.count / timingCount;
    const dailyWall = last ? wallMs - assignedTiming.wall : Math.round(wallMs * share);
    const dailyAgent = last ? agentMs - assignedTiming.agent : Math.round(agentMs * share);
    const dailyTool = last ? toolMs - assignedTiming.tool : Math.round(toolMs * share);
    const dailyHuman = last ? humanMs - assignedTiming.human : dailyWall - dailyAgent - dailyTool;
    assignedTiming.wall += dailyWall;
    assignedTiming.agent += dailyAgent;
    assignedTiming.tool += dailyTool;
    assignedTiming.human += dailyHuman;
    const mean = day.count ? dailyWall / day.count : null;
    return {
      date: day.date,
      ended_turns: day.count,
      unreported_turns: 0,
      incomplete_turns: 0,
      interrupted_turns: 0,
      summary: {
        count: day.count,
        wall_ms: dailyWall,
        agent_ms: dailyAgent,
        tool_ms: dailyTool,
        human_ms: dailyHuman,
        mean_wall_ms: mean,
        p50_wall_ms: mean === null ? null : Math.round(p50WallMs * (0.9 + (index % 3) * 0.05)),
        p95_wall_ms: mean === null ? null : Math.round(p95WallMs * (0.85 + (index % 3) * 0.075)),
      },
    };
  });
  const histogramBins = [0.07, 0.12, 0.17, 0.22, 0.19, 0.15];
  const makeHistogram = (metric: "wall" | "tool" | "human" | "agent", zeroCount: number) => {
    let assigned = zeroCount;
    const counts = histogramBins.map((share, index) => {
      if (index === histogramBins.length - 1) return timingCount - assigned;
      const count = Math.round((timingCount - zeroCount) * share);
      assigned += count;
      return count;
    });
    return {
      metric,
      count: timingCount,
      zero_count: zeroCount,
      p50_ms: metric === "wall" ? p50WallMs : Math.round(p50WallMs / 3),
      p95_ms: metric === "wall" ? p95WallMs : Math.round(p95WallMs / 3),
      bins: [
        { lower_ms: 1, upper_ms: 1_000, count: counts[0] },
        { lower_ms: 1_000, upper_ms: 10_000, count: counts[1] },
        { lower_ms: 10_000, upper_ms: 60_000, count: counts[2] },
        { lower_ms: 60_000, upper_ms: 300_000, count: counts[3] },
        { lower_ms: 300_000, upper_ms: 900_000, count: counts[4] },
        { lower_ms: 900_000, upper_ms: 3_600_000, count: counts[5] },
        { lower_ms: 3_600_000, upper_ms: null, count: 0 },
      ],
    };
  };
  return {
    ...stats,
    generated_at: "2026-11-24T12:42:18.000Z",
    range: { start: days[0].date, end: days[days.length - 1].date },
    coverage: {
      turns: stats.turns.count,
      reported_turns: stats.turns.count,
    },
    provider_tokens: providerTokens,
    daily_tokens: dailyTokens,
    trend_history: trendHistory,
    timing: {
      version: 1,
      available: true,
      coverage: {
        ended_turns: timingCount,
        samples: timingCount,
        incomplete_turns: 0,
        interrupted_turns: 0,
        unreported_turns: 0,
        in_progress_turns: 0,
      },
      summary: {
        count: timingCount,
        wall_ms: wallMs,
        agent_ms: agentMs,
        tool_ms: toolMs,
        human_ms: humanMs,
        mean_wall_ms: wallMs / timingCount,
        p50_wall_ms: p50WallMs,
        p95_wall_ms: p95WallMs,
      },
      daily: timingDaily,
      histograms: [
        makeHistogram("wall", 0),
        makeHistogram("tool", Math.round(timingCount * 0.12)),
        makeHistogram("human", Math.round(timingCount * 0.2)),
        makeHistogram("agent", 0),
      ],
    },
  };
}

const FIXTURE_STATS: Record<"7" | "30", StatsResponse> = {
  "7": withChartData({
    ...FIXTURE_STATS_BY_WINDOW["7"],
    ...FIXTURE_SESSIONS,
    ...WINDOWED_STATS["7"],
    daily_turns: dailyEntries(7, DESIGN_DAILY_COUNTS, 286),
  }),
  "30": withChartData({
    ...FIXTURE_STATS_BY_WINDOW["30"],
    ...FIXTURE_SESSIONS,
    ...WINDOWED_STATS["30"],
    daily_turns: dailyEntries(30, DESIGN_DAILY_COUNTS, 842),
  }),
};

export interface StorageFixtureData {
  health: Record<string, FixtureHealth>;
  statsByDays: Record<"7" | "30", StatsResponse>;
}








function isoMinutesAgo(minutes: number): string {
  return new Date(Date.now() - minutes * 60_000).toISOString();
}


function isoYesterdayNoon(): string {
  const now = new Date();
  return new Date(
    now.getFullYear(),
    now.getMonth(),
    now.getDate() - 1,
    12,
    0,
    0,
  ).toISOString();
}


function isoLastMondayNoon(): string {
  const now = new Date();
  const daysSinceMonday = (now.getDay() + 6) % 7;
  const back = daysSinceMonday >= 2 ? daysSinceMonday : daysSinceMonday + 7;
  return new Date(
    now.getFullYear(),
    now.getMonth(),
    now.getDate() - back,
    12,
    0,
    0,
  ).toISOString();
}


function makeTurn(
  overrides: Partial<import("../lib/api/types").Turn>,
): import("../lib/api/types").Turn {
  return {
    turn_id: "tn_fixture",
    session_id: "",
    provider: "opencode",
    agent: null,
    thought_level: null,
    model: null,
    workdir: "~/Projects/conductor",
    status: "running",
    stop_reason: null,
    exit_code: null,
    baton_instance: null,
    baton_version: null,
    agent_session_id: null,
    error_code: null,
    error_message: null,
    created_at: isoMinutesAgo(5),
    started_at: null,
    finished_at: null,
    duration_ms: null,
    usage: null,
    prompt_summary: null,
    open_tool_calls: null,
    mode: "",
    template_name: null,
    template_version: null,
    response: null,
    resumed_from: null,
    wait_kind: null,
    waiting_request: null,
    steps_total: 1,
    ...overrides,
  };
}

function fixtureSession(
  sessionId: string,
  title: string,
  provider: string,
  workdir: string,
  updatedAt: string,
  activeTurn: import("../lib/api/types").Turn | null,
): import("../lib/api/types").SessionItem {
  return {
    session_id: sessionId,
    title,
    default_provider: provider,
    default_workdir: workdir,
    default_model: null,
    created_at: updatedAt,
    updated_at: updatedAt,
    active_turn: activeTurn,
  };
}


const FIXTURE_S2_SESSIONS: Record<
  string,
  import("../lib/api/types").SessionItem[]
> = {
  srv_local: [
    fixtureSession(
      "cs_dev_pipeline",
      "dev-pipeline: refactor the payment module",
      "opencode",
      "~/Projects/conductor",
      isoMinutesAgo(0.5),
      makeTurn({
        turn_id: "tn_01J9X4KM",
        status: "running",
        template_name: "dev-pipeline",
        template_version: 3,
      }),
    ),
    fixtureSession(
      "cs_ws_reconnect",
      "fix podium WS reconnect",
      "opencode",
      "~/Projects/conductor",
      isoMinutesAgo(70),
      null,
    ),
    fixtureSession(
      "cs_review_baton",
      "review baton reporting protocol implementation",
      "claude",
      "~/Projects/conductor",
      isoMinutesAgo(190),
      makeTurn({ status: "failed" }),
    ),
    fixtureSession(
      "cs_checklist",
      "prepare the release checklist v0.2",
      "kimi",
      "~/work/release",
      isoYesterdayNoon(),
      null,
    ),
  ],
  srv_devbox: [
    fixtureSession(
      "cs_acp",
      "research ACP elicitation state",
      "opencode",
      "~/Projects/baton",
      isoYesterdayNoon(),
      null,
    ),
    fixtureSession(
      "cs_package",
      "podium packaging verification script",
      "zcode",
      "~/Projects/conductor",
      isoLastMondayNoon(),
      null,
    ),
  ],
  srv_gpu01: [
    fixtureSession(
      "cs_gpu_a",
      "gpu-01 cached session A",
      "opencode",
      "~/work/gpu",
      isoYesterdayNoon(),
      null,
    ),
    fixtureSession(
      "cs_gpu_b",
      "gpu-01 cached session B",
      "opencode",
      "~/work/gpu",
      isoLastMondayNoon(),
      null,
    ),
  ],
};


const FIXTURE_S2_METADATA: import("../lib/api/types").MetadataEnvelope = {
  baton_version: "1.0.0",
  generated_at: "2026-10-27T10:00:00",
  providers: [
    {
      provider: "opencode",
      ok: true,
      agent: { name: "OpenCode", version: "2.0.18" },
      scope: { mode: "global", workdir: null },
      duration_ms: 1200,
      models: modelEntries(20, 3),
      agents: [
        {
          id: "build",
          name: "build",
          kind: "primary",
          description: "",
          source: "fixture",
          default: true,
        },
        {
          id: "review",
          name: "review",
          kind: "primary",
          description: "",
          source: "fixture",
        },
        {
          id: "explore",
          name: "explore",
          kind: "subagent",
          description: "",
          source: "fixture",
        },
      ],
      skills: skillEntries(8),
      commands: commandEntries(2),
      thought_levels: [
        { value: "low", name: "low", source: "fixture" },
        { value: "medium", name: "medium", source: "fixture" },
        { value: "high", name: "high", source: "fixture", default: true },
        { value: "xhigh", name: "xhigh", source: "fixture" },
      ],
    },
    {
      provider: "claude",
      ok: true,
      agent: { name: "Claude Code", version: "2.1.7" },
      scope: { mode: "global", workdir: null },
      duration_ms: 900,
      models: modelEntries(6),
      agents: agentEntries(2),
      skills: skillEntries(3),
      commands: commandEntries(14),
      thought_levels: thoughtEntries(3),
    },
    {
      provider: "kimi",
      ok: true,
      agent: { name: "Kimi Code CLI", version: "2.1.1" },
      scope: { mode: "global", workdir: null },
      duration_ms: 800,
      models: modelEntries(4),
      agents: agentEntries(1),
      skills: skillEntries(0),
      commands: commandEntries(6),
      thought_levels: thoughtEntries(2),
    },
  ],
};

const FIXTURE_S2_TEMPLATES: import("../lib/api/types").Template[] = [
  {
    name: "dev-pipeline",

    body: {},
    created_at: "2026-10-20T09:00:00",
    updated_at: "2026-10-25T14:00:00",
    warnings: [],
  },
];


function seedS2Draft(): void {
  useDraftStore.setState({
    drafts: {
      [DRAFT_KEY_BLANK]: {
        text: "",
        attachments: [],
        provider: "opencode",
        agent: null,
        thoughtLevel: "high",


        model: "m_1",
        template: null,
        workdir: "~/Projects/conductor",
        updatedAt: Date.now(),
      },
    },
  });
}






function seedS2ComposerDraft(text: string, withAttachments: boolean): void {
  useDraftStore.setState({
    drafts: {
      cs_dev_pipeline: {
        text,
        attachments: withAttachments
          ? [
              {
                name: "notes.txt",
                uri: "file:///uploads/staging/notes.txt",
                size: 12288,
              },
              {
                name: "payment-spec.pdf",
                uri: "file:///uploads/staging/payment-spec.pdf",
                size: 356352,
              },
            ]
          : [],
        provider: "opencode",
        agent: null,
        thoughtLevel: "high",

        model: "m_1",
        template: "dev-pipeline",
        workdir: "~/Projects/conductor",
        updatedAt: Date.now(),
      },
    },
  });
}


function s2SessionWith(
  activeTurn: import("../lib/api/types").Turn | null,
): import("../lib/api/types").SessionItem {
  return {
    session_id: "cs_dev_pipeline",
    title: "dev-pipeline: refactor the payment module",
    default_provider: "opencode",
    default_workdir: "~/Projects/conductor",
    default_model: null,
    created_at: "2026-10-25T13:58:00",
    updated_at: "2026-10-25T14:02:11",
    active_turn: activeTurn,
  };
}


function s2Sessions(
  activeTurn: import("../lib/api/types").Turn | null,
): Record<string, import("../lib/api/types").SessionItem[]> {
  const base = FIXTURE_S2_SESSIONS.srv_local.filter(
    (item) => item.session_id !== "cs_dev_pipeline",
  );
  return {
    ...FIXTURE_S2_SESSIONS,
    srv_local: [s2SessionWith(activeTurn), ...base],
  };
}


function seedPanelsCollapsed(): void {
  usePanelsStore.setState({
    byServer: {
      srv_local: { sidebarCollapsed: true },
    },
  });
  useUiStore.setState({ inspectorCollapsed: true });
}

const S2_ACTIVE_RUNNING = makeTurn({
  turn_id: "tn_01J9X4KM",
  status: "running",
  template_name: "dev-pipeline",
  template_version: 3,
});


const S2_ACTIVE_WAITING = makeTurn({
  turn_id: "tn_01J9X4KM",
  status: "waiting_human",
  template_name: "dev-pipeline",
  template_version: 3,
});
const S2_ACTIVE_COMPLETED = makeTurn({
  turn_id: "tn_01J9X4KM",
  status: "completed",
  template_name: "dev-pipeline",
  template_version: 3,
  duration_ms: 252000,
  finished_at: "2026-10-25T14:06:23",
});
const S2_ACTIVE_FAILED = makeTurn({
  turn_id: "tn_01J9X4KM",
  status: "failed",
  template_name: "dev-pipeline",
  template_version: 3,
  error_code: "output_format_error",
  duration_ms: 21300,
  finished_at: "2026-10-25T14:02:32",
});

// Mobile HOME test data: three server groups with stable row counts.
// The fourth local row is below the viewport and only affects the group count.
// The offline group stays collapsed, and relative time labels remain dynamic.
const M_HOME_SESSIONS: Record<
  string,
  import("../lib/api/types").SessionItem[]
> = {
  srv_local: [
    {
      ...fixtureSession(
        "cs_dev_pipeline",
        "dev-pipeline: refactor the payment module",
        "opencode",
        "~/Projects/conductor",
        isoMinutesAgo(12),
        makeTurn({
          turn_id: "tn_01J9X4KM",
          status: "running",
          template_name: "dev-pipeline",
          template_version: 3,
        }),
      ),
    },
    {
      ...fixtureSession(
        "cs_review",
        "Review the reconciliation plan",
        "zcode",
        "~/Projects/baton",
        isoMinutesAgo(65),
        null,
      ),
      last_turn_status: "cancelled",
    },
    {
      ...fixtureSession(
        "cs_baton_fix",
        "Fix Baton transport tests",
        "opencode",
        "~/Projects/baton",
        isoYesterdayNoon(),
        null,
      ),
      last_turn_status: "failed",
    },
    {
      ...fixtureSession(
        "cs_gateway",
        "Gateway load-test script",
        "opencode",
        "~/work/gateway",
        isoLastMondayNoon(),
        null,
      ),
      last_turn_status: "cancelled",
    },
  ],
  srv_devbox: [
    {
      ...fixtureSession(
        "cs_podium_doc",
        "Update the Podium API documentation",
        "kimi",
        "~/work/podium",
        isoYesterdayNoon(),
        null,
      ),
      last_turn_status: "completed",
    },
    {
      ...fixtureSession(
        "cs_rebase",
        "rebase script",
        "opencode",
        "~/work/rebase",
        isoLastMondayNoon(),
        null,
      ),
      last_turn_status: "cancelled",
    },
  ],
  srv_gpu01: [
    {
      ...fixtureSession(
        "cs_gpu_train",
        "GPU load-test task",
        "opencode",
        "~/work/bench",
        isoLastMondayNoon(),
        null,
      ),
      last_turn_status: "completed",
    },
  ],
};






const FIXTURE_EXTENSIONS = {
  sync: {
    running: false,
    last: {
      id: "sy_fixture",
      trigger: "auto",
      status: "success",
      started_at: "2026-11-06T10:32:00+08:00",
      finished_at: "2026-11-06T10:32:04+08:00",
      result: {
        providers: [
          { provider: "opencode", ok: true, targets: [], error: null },
          { provider: "kimi", ok: true, targets: [], error: null },
          { provider: "zcode", ok: true, targets: [], error: null },
        ],
      },
    },
    history: [],
  },
  agentsMd: {
    global: {
      content:
        "# Conductor global instructions\n\n* Write temporary files only under $HOME/.agents/tmp/.\n* Use Conventional Commits and explain what changed.\n* Read designs/web before changing the Web UI.\n* Inject sensitive values through environment variables or secrets.",
      updated_at: "2026-11-05T21:08:00+08:00",
    },
    providers: {
      opencode: {
        content: "OpenCode-specific instructions.",
        updated_at: "2026-11-05T21:08:00+08:00",
      },
    },
  },
  layouts: {
    opencode: {
      agents_md: {
        path: "~/.config/opencode/AGENTS.md",
        write_mode: "whole-file",
      },
      mcp: {
        path: "~/.config/opencode/opencode.jsonc",
        write_mode: "key-merge",
      },
      skills: { path: "~/.agents/skills", write_mode: "dir-overlay" },
    },
    kimi: {
      agents_md: { path: "~/.kimi-code/AGENTS.md", write_mode: "whole-file" },
      mcp: { path: "~/.kimi-code/mcp.json", write_mode: "key-merge" },
      skills: { path: "~/.agents/skills", write_mode: "dir-overlay" },
    },
    zcode: {
      agents_md: { path: "~/.zcode/AGENTS.md", write_mode: "whole-file" },
      mcp: { path: "~/.zcode/cli/config.json", write_mode: "key-merge" },
      skills: { path: "~/.agents/skills", write_mode: "dir-overlay" },
    },
  },
  mcp: [
    {
      id: "mc_fx_penpot",
      name: "penpot",
      base: null,
      overrides: {
        opencode: {
          type: "http",
          url: "https://penpot.example/mcp?userToken=oc",
        },
        kimi: {
          type: "http",
          url: "https://penpot.example/mcp?userToken=kimi",
        },
        zcode: { type: "http", url: "https://penpot.example/mcp?userToken=zc" },
      },
      enabled: true,
      created_at: "2026-11-05T21:08:00+08:00",
      updated_at: "2026-11-05T21:08:00+08:00",
    },
    {
      id: "mc_fx_kimicu",
      name: "kimi-cu",
      base: null,
      overrides: { kimi: { type: "http", url: "https://cu.example/mcp" } },
      enabled: true,
      created_at: "2026-11-05T21:08:00+08:00",
      updated_at: "2026-11-05T21:08:00+08:00",
    },
    {
      id: "mc_fx_runner",
      name: "runner",
      base: { type: "stdio", command: ["npx", "-y", "@example/runner"] },
      overrides: {},
      enabled: false,
      created_at: "2026-11-04T09:33:00+08:00",
      updated_at: "2026-11-04T09:33:00+08:00",
    },
  ],
  skills: [
    {
      id: "sk_fx_glab",
      name: "glab-cli",
      description: "GitLab manual for merge requests, pipelines, issues, and wikis.",
      file_count: 9,
      created_at: "2026-11-04T18:00:00+08:00",
      updated_at: "2026-11-04T18:00:00+08:00",
    },
    {
      id: "sk_fx_jargon",
      name: "jargon-blocklist",
      description: "Check wording in documentation, comments, and commit messages.",
      file_count: 3,
      created_at: "2026-11-02T10:00:00+08:00",
      updated_at: "2026-11-02T10:00:00+08:00",
    },
  ],
};

const FIXTURES: Record<FixtureName, () => FixtureEntry<unknown>> = {
  extensions: () => ({ data: FIXTURE_EXTENSIONS }),
  about: () => ({

    data: { health: FIXTURE_HEALTH, info: FIXTURE_ABOUT },
  }),


  appearance: () => ({
    data: { health: FIXTURE_HEALTH },
  }),
  providers: () => ({
    data: {
      health: FIXTURE_HEALTH,
      metadata: FIXTURE_METADATA,
      cache: "hit",
      providersList: FIXTURE_PROVIDERS_LIST,
    } satisfies ProvidersFixtureData,
    apply: seedServers,
  }),
  storage: () => ({
    data: {
      health: FIXTURE_HEALTH,
      statsByDays: FIXTURE_STATS,
    } satisfies StorageFixtureData,
    apply: () => {
      seedServers();
      seedRecentWorkdirs();
    },
  }),

  s1: () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      openSession: {
        tab: "blank",
        serverId: "srv_local",
        workdir: "~/Projects/conductor",
      },
    } satisfies OpenSessionFixture,
    apply: () => {
      seedServersU4();
      seedRecentWorkdirsU4();
      useOpenSessionStore.setState({ open: true, tab: "blank" });
    },
  }),
  "s1-1": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      openSession: {
        tab: "history",
        serverId: "srv_local",
        sessionsByServer: FIXTURE_S1_SESSIONS,
      },
    } satisfies OpenSessionFixture,
    apply: () => {
      seedServersU4();
      seedRecentWorkdirsU4();
      useOpenSessionStore.setState({ open: true, tab: "history" });
    },
  }),
  "s1-2": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      openSession: {
        tab: "blank",
        serverId: "srv_local",
        workdir: "~/Proj",
        completionOpen: true,
      },
    } satisfies OpenSessionFixture,
    apply: () => {
      seedServersU4();
      seedRecentWorkdirsU4();
      useOpenSessionStore.setState({ open: true, tab: "blank" });
    },
  }),

  "s3-1": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      serversPage: { ...FIXTURE_SERVERS_PAGE_BASE, filterOpen: true },
    } satisfies ServersPageFixture,
    apply: seedServersU4,
  }),
  "s3-1-1": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      serversPage: {
        ...FIXTURE_SERVERS_PAGE_BASE,


        highlightServerId: "srv_devbox",
        panel: { mode: "add" },
      },
    } satisfies ServersPageFixture,
    apply: seedServersU4,
  }),
  "s3-1-2": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      serversPage: {
        ...FIXTURE_SERVERS_PAGE_BASE,
        highlightServerId: "srv_devbox",


        panel: {
          mode: "edit",
          serverId: "srv_devbox",
          values: {
            name: "devbox",
            baseUrl: "https://devbox.lan:4099",
            authType: "token",
            credential: "fixture99",
          },
          testResult: {
            rest: { ok: true, line: "✓ GET /api/health · v0.1.0 · protocol 1" },
            ws: { ok: true, line: "✓ WS /ws/client · connected" },
          },
        },
      },
    } satisfies ServersPageFixture,
    apply: seedServersU4,
  }),

  "s2-4": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: FIXTURE_S2_SESSIONS,
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: "dev-pipeline v3",
      inspector: {
        status: { label: "DRAFT", tone: "dim" },
        turnId: "– (assigned on send)",
        template: "dev-pipeline v3",
        started: "–",
        duration: "–",
        usage: { input: 12400, output: 3100 },
      },
      composerPlaceholder: "Type the first message… ⏎ send creates the session",
      timeline: null,
      fileViewer: null,
      terminal: null,
      toast: null,
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      seedS2Draft();
    },
  }),



  s2: () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: s2Sessions(S2_ACTIVE_WAITING),
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: null,
      inspector: null,
      composerPlaceholder: null,
      fileViewer: null,
      terminal: null,
      timeline: { ...FIXTURE_S2, hints: HINTS_S2 },
      toast: null,
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      seedS2ComposerDraft("", true);
    },
  }),
  "s2-1": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: s2Sessions(S2_ACTIVE_RUNNING),
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: null,
      inspector: null,
      composerPlaceholder: null,
      fileViewer: null,
      terminal: null,
      timeline: { ...FIXTURE_S2_1, hints: HINTS_S2_1 },
      toast: null,
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      seedS2ComposerDraft("Update the README installation section too", false);
    },
  }),
  "s2-2": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: s2Sessions(S2_ACTIVE_COMPLETED),
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: null,
      inspector: null,
      composerPlaceholder: null,
      fileViewer: null,
      terminal: null,
      timeline: { ...FIXTURE_S2_2, hints: HINTS_S2_2 },
      toast: "copied",
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      seedS2ComposerDraft("", true);
    },
  }),
  "s2-3": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: s2Sessions(S2_ACTIVE_FAILED),
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: null,
      inspector: null,
      composerPlaceholder: null,
      fileViewer: null,
      terminal: null,
      timeline: { ...FIXTURE_S2_3, hints: HINTS_S2_3 },
      toast: null,
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      seedS2ComposerDraft("", true);
    },
  }),
  "s2-5": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: s2Sessions(S2_ACTIVE_RUNNING),
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: null,
      inspector: null,
      composerPlaceholder: null,
      fileViewer: null,
      terminal: null,
      timeline: { ...FIXTURE_S2_5, hints: HINTS_S2_5 },
      toast: null,
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      seedS2ComposerDraft("", true);
      seedPanelsCollapsed();
    },
  }),
  // The mobile HOME test data lists all sessions in three server groups.
  // HOME does not use the remaining fields; fixed values keep the object complete.
  "m-home": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: M_HOME_SESSIONS,
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: null,
      inspector: null,
      composerPlaceholder: null,
      fileViewer: null,
      terminal: null,
      timeline: null,
      toast: null,
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      // Mark dev-pipeline as the most recently opened session.
      useOpenedSessionsStore.setState({
        items: [
          {
            serverId: "srv_local",
            sid: "cs_dev_pipeline",
            openedAt: isoMinutesAgo(1),
          },
        ],
      });
    },
  }),
  // The mobile console test data reuses the shared two-turn timeline and queue.
  // cs_dev_pipeline remains in the running state.
  "m-console": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: s2Sessions(S2_ACTIVE_RUNNING),
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: "dev-pipeline v3",
      inspector: null,
      composerPlaceholder: null,
      fileViewer: null,
      terminal: null,
      timeline: { ...FIXTURE_S2_5, hints: HINTS_S2_5 },
      toast: null,
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      useOpenedSessionsStore.setState({
        items: [
          {
            serverId: "srv_local",
            sid: "cs_dev_pipeline",
            openedAt: isoMinutesAgo(1),
          },
        ],
      });
    },
  }),


  "s2-9": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: s2Sessions(S2_ACTIVE_RUNNING),
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: null,
      inspector: null,
      composerPlaceholder: null,
      fileViewer: null,
      terminal: null,
      timeline: { ...FIXTURE_S2_5, hints: HINTS_S2_5 },
      toast: null,
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      seedS2ComposerDraft("", true);
    },
  }),




  "s2-takeover": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: {},
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: null,
      inspector: null,
      composerPlaceholder: null,
      fileViewer: null,
      terminal: null,
      timeline: null,
      toast: null,
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      useDraftStore.setState({
        drafts: {
          cs_takeover: {
            text: "",
            attachments: [],
            provider: "opencode",
            agent: null,
            thoughtLevel: null,
            model: null,
            template: "dev-pipeline",
            workdir: "~/Projects/conductor",
            updatedAt: Date.now(),
          },
        },
      });
      const takeoverTimeline = {
        "srv_local/cs_takeover": {
            turns: {
              tn_takeover: {
                turn: {
                  turn_id: "tn_takeover",
                  session_id: "cs_takeover",
                  provider: "opencode",
                  status: "running",
                  template_name: "dev-pipeline",
                  wait_kind: "declared",
                },
                jobs: [
                  {
                    job_id: "jb_takeover",
                    turn_id: "tn_takeover",
                    status: "waiting_human",
                    step_id: "human_review",
                    wait_kind: "declared",
                    waiting_request: {
                      kind: "input",
                      title: "Please describe the next step",
                      description: "",
                      options: [],
                    },
                  },
                ],
              },
            },
          order: ["tn_takeover"],
          queue: [],
        },
      } as unknown as Record<string, import("../features/console/timeline/model").SessionTimeline>;
      useTimelineStore.setState({ sessions: takeoverTimeline });
    },
  }),



  "s2-6": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: s2Sessions(S2_ACTIVE_RUNNING),
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: null,
      inspector: null,
      composerPlaceholder: null,
      fileViewer: FILE_VIEWER_CODE,
      terminal: null,
      timeline: { ...FIXTURE_S2, hints: HINTS_S2 },
      toast: null,
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      seedS2ComposerDraft("", true);
    },
  }),
  "s2-7": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: s2Sessions(S2_ACTIVE_RUNNING),
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: null,
      inspector: null,
      composerPlaceholder: null,
      fileViewer: null,
      terminal: TERMINAL,
      timeline: { ...FIXTURE_S2, hints: HINTS_S2 },
      toast: null,
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      seedS2ComposerDraft("", true);
      seedTerminalOpen();
    },
  }),
  "s2-8": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: s2Sessions(S2_ACTIVE_RUNNING),
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: null,
      inspector: null,
      composerPlaceholder: null,
      fileViewer: FILE_VIEWER_MD,
      terminal: null,
      timeline: { ...FIXTURE_S2, hints: HINTS_S2 },
      toast: null,
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      seedS2ComposerDraft("", true);
    },
  }),


  "s2-10": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      sessionsByServer: s2Sessions(S2_ACTIVE_RUNNING),
      metadata: FIXTURE_S2_METADATA,
      templates: FIXTURE_S2_TEMPLATES,
      draft: null,
      draftTemplateChip: null,
      inspector: null,
      composerPlaceholder: null,
      fileViewer: FILE_VIEWER_RICH,
      terminal: null,
      timeline: { ...FIXTURE_S2, hints: HINTS_S2 },
      toast: null,
    } satisfies ConsoleFixture,
    apply: () => {
      seedServersU4();
      seedS2ComposerDraft("", true);
    },
  }),






  "s3-2": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      templates: {
        items: [
          {
            name: "dev-pipeline",

            body: { ...FIXTURE_DEV_PIPELINE_BODY },
            created_at: "2026-10-20T09:00:00",
            updated_at: "2026-10-25T14:02:00",
            warnings: [],
          },
          {
            name: "code-review",
            body: { ...FIXTURE_CODE_REVIEW_BODY },
            created_at: "2026-10-22T10:30:00",
            updated_at: "2026-10-24T18:40:00",
            warnings: [],
          },
          {
            name: "free-judge",

            body: { ...FIXTURE_FREE_JUDGE_BODY },
            created_at: "2026-10-21T09:00:00",
            updated_at: "2026-10-22T09:15:00",
            warnings: [],
          },
          {
            name: "demo",

            body: { ...FIXTURE_DEMO_BODY },
            created_at: "2026-10-20T16:00:00",
            updated_at: "2026-10-20T16:03:00",
            warnings: [],
          },
        ],
        total: 4,
      },
    } satisfies import("../pages/settings/TemplatesPage").TemplatesPageFixture,
    apply: seedServersU4,
  }),
  "s3-3": () => ({
    data: {
      health: FIXTURE_HEALTH_U4,
      metadata: FIXTURE_CANVAS_METADATA,
      canvas: {
        template: {
          name: "dev-pipeline",

          body: { ...FIXTURE_DEV_PIPELINE_BODY },
          created_at: "2026-10-20T09:00:00",
          updated_at: "2026-10-25T14:02:00",
          warnings: [],
        },


        positions: {
          archer: { x: 38 / 0.82, y: (190 + 48) / 0.82 },
          clara_review: { x: 292 / 0.82, y: (190 + 48) / 0.82 },
          cody: { x: 546 / 0.82, y: (190 + 48) / 0.82 },
          manual_review: { x: 38 / 0.82, y: (430 + 48) / 0.82 },
          saber: { x: 292 / 0.82, y: (430 + 48) / 0.82 },
          clara_code_review: { x: 546 / 0.82, y: (430 + 48) / 0.82 },
          verify: { x: 546 / 0.82, y: (670 + 48) / 0.82 },
          $end: { x: 295 / 0.82, y: (690 + 48) / 0.82 },
          $failed: { x: 41 / 0.82, y: (690 + 48) / 0.82 },
        },
        viewport: { x: 0, y: 0, zoom: 0.82 },
        selectedStep: "clara_review",
        tab: "basic",
        dirty: true,

        hideWarnings: true,
      },
    } satisfies import("../pages/settings/TemplateCanvasPage").TemplateCanvasFixture,
    apply: seedServersU4,
  }),
  "s3-3-1": () => ({
    data: { health: FIXTURE_HEALTH_U4, anatomy: null },
    apply: seedServersU4,
  }),
  "s3-3-2": () => ({
    data: { health: FIXTURE_HEALTH_U4, anatomy: null },
    apply: seedServersU4,
  }),
  "s3-3-3": () => ({
    data: { health: FIXTURE_HEALTH_U4, anatomy: null },
    apply: seedServersU4,
  }),
  // ---------- S3.9 Debug (designs/web/screens/S3.9-settings-debug.png; work item #271) ----------
  "s3-9": () => ({
    data: {
      health: FIXTURE_HEALTH,
      webroot: {
        path: "/Applications/Conductor.app/Contents/Resources/musical",
        startup_path: "/Applications/Conductor.app/Contents/Resources/musical",
      },
    } satisfies DebugFixture,
    apply: seedServers,
  }),
  // S3.9.1 four-state anatomy shell (/_dev/page/s3-9): the panel data is
  // static inside the component; the fixture carries the board scan values
  // (canvas color and panel corner of the exported benchmark) and keeps
  // screenshots stable.
  "s3-9-1": () => ({
    data: {
      health: FIXTURE_HEALTH,
      board: { canvas: "#e8e9ea", panelRadius: 6 },
    } satisfies import("../dev/S39AnatomyPage").S39BoardFixture,
  }),
};


export function getFixture(name: FixtureName): FixtureEntry<unknown> | null {
  const factory = FIXTURES[name];
  return factory ? factory() : null;
}
