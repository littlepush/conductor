// fixture 数据态：为像素对比提供确定性状态（方案 §4.7-4）。
// 每个基准图一组固定数据，复刻设计稿示例内容；URL 参数 ?fixture=<名> 激活。
// 本文件只进 DEV 构建（lib/fixture.ts 的动态 import 被 import.meta.env.DEV 门挡住，
// 生产构建整棵 dev 树被裁掉）。seed() 的副作用（注入服务器清单 / 密度等）
// 必须幂等：StrictMode 会重复触发 effect。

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
  /** 激活时的种子副作用（幂等）：让 store / 本地存储进入设计稿示例状态 */
  apply?: () => void;
}

// ---------- S3.6 About：health 固定值（api.md §3 响应形态） ----------

export const FIXTURE_ABOUT = {
  status: "ok",
  version: "0.1.0",
  protocol: 1,
  baton_version: "1.0.0",
} as const;

// ---------- 多服务器清单种子（S3.4 / S3.5 的 chips 与设计稿对齐） ----------
// 地址用 .local 主机名（mDNS 占位），不写真内网 IP；凭证形态只用 NONE（chips 不展示凭证）。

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

/** 注入服务器清单并指到 local（幂等：直接覆盖 store，不写 localStorage）。 */
function seedServers(): void {
  useServersStore.setState({
    servers: FIXTURE_SERVERS,
    activeServerId: "srv_local",
  });
}

/** 注入 3 条最近 workdir（S3.5 BROWSER 区「Recent workdirs」行计数用）。 */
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

// ---------- S3.4 Providers：metadata 信封（api.md §6，baton 信封原样形态） ----------

function modelEntries(
  count: number,
  duplicateGroups = 0,
): MetadataModelEntry[] {
  // duplicateGroups > 0 时，末尾若干条目改成 account 前缀的重复模型
  // （走查批 G17：zcode 聚合全部账户/套餐配置的真实形态；opencode 示例 = 17 组 / 20 条）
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
  // / 技能弹层走查（设计方案 §4.6）：来源循环覆盖 user / project / plugin
  // 三种分组头，描述非空供候选行的截断展示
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

// ---------- U4：S3.1 服务器管理 + S1 打开会话 ----------
// 三台服务器同时复刻 S3.1 卡片（local TOKEN / devbox BASIC / gpu-01 TOKEN offline）
// 与 S1 chips（local 选中 / devbox / gpu-01 · offline）。凭证是明显的假占位串，
// 只用于 EDIT 面板的掩码渲染，不指向任何真实系统。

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

/** S3.1 页面 fixture 的固定数据（s3-1 / s3-1-1 / s3-1-2 共用）。 */
const FIXTURE_SERVERS_PAGE_BASE = {
  sessionsTotal: { srv_local: 8, srv_devbox: 3 },
  providersOk: { srv_local: 3, srv_devbox: 3 },
  activeTurns: [
    {
      serverId: "srv_local",
      sessionId: "cs_dev_pipeline",
      title: "dev-pipeline: 支付模块重构",
      status: "waiting_human",
      elapsed: "01:12",
    },
    {
      serverId: "srv_local",
      sessionId: "cs_ws_reconnect",
      title: "修复 podium WS 断线重连",
      status: "running",
      elapsed: "04:33",
    },
    {
      serverId: "srv_devbox",
      sessionId: "cs_review_baton",
      title: "review baton 上报协议实现",
      status: "running",
      elapsed: "12:07",
    },
  ],
  lastSeenText: { srv_gpu01: "2h ago" },
};

/** 注入 U4 三服务器清单并指到 local（不写 localStorage）。 */
function seedServersU4(): void {
  useServersStore.setState({
    servers: FIXTURE_SERVERS_U4,
    activeServerId: "srv_local",
  });
}

/** S1 的三条最近 workdir（复刻设计稿 RECENT 行与 S1.2 补全源）。 */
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

/** S1 历史页签的三条会话（复刻设计稿 S1.1 列表）。 */
const FIXTURE_S1_SESSIONS: Record<
  string,
  import("../lib/api/types").SessionItem[]
> = {
  srv_local: [
    {
      session_id: "cs_dev_pipeline",
      title: "dev-pipeline: 支付模块重构",
      default_provider: null,
      default_workdir: null,
      default_model: null,
      created_at: "2026-10-25T13:58:00",
      updated_at: "2026-10-25T14:02:00",
      active_turn: null,
    },
    {
      session_id: "cs_ws_reconnect",
      title: "修复 podium WS 断线重连",
      default_provider: null,
      default_workdir: null,
      default_model: null,
      created_at: "2026-10-25T12:31:00",
      updated_at: "2026-10-25T12:40:00",
      active_turn: null,
    },
    {
      session_id: "cs_checklist",
      title: "整理发布 checklist v0.2",
      default_provider: null,
      default_workdir: null,
      default_model: null,
      created_at: "2026-10-24T18:05:00",
      updated_at: "2026-10-24T18:22:00",
      active_turn: null,
    },
  ],
};

// ---------- S3.7 Statistics：stats 指标组（api.md §14，daily_days 7 与 30 两版） ----------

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

// sessions 是当前时点快照，不随窗口切换；turns / jobs 跟随窗口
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

// tokens / provider_share / outcomes 跟随窗口切换：7 天窗口的数值明显小于 30 天窗口，
// 复现切换后卡片与面板的形态差异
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

// sessions 是当前时点快照（api.md §14），两版共用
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

// ---------- U5：S2 任务执行台骨架（s2-4 空白草稿态） ----------
// 三台服务器（local 在线 12ms / devbox 在线 48ms / gpu-01 离线）+ 空白草稿条目，
// 复刻 S2.4 定稿图：侧栏 8 会话（local 4 + devbox 2 + gpu-01 2 缓存）、
// 四下拉（TEMPLATE none / PROVIDER opencode / AGENT auto / THOUGHT high）、
// 输入区占位、右栏 TURN 面板（DRAFT + tokens 条）、空态 Logo Mark40。

/** 相对当前时刻构造 ISO 时间（条目右侧相对时间标签的数据源）。 */
function isoMinutesAgo(minutes: number): string {
  return new Date(Date.now() - minutes * 60_000).toISOString();
}

/** 昨天正午（日历差恒为 1 天 → 标签 "昨天"）。 */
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

/** 最近的一个周一正午（标签 "周一"）；今天/昨天是周一时取再上一周，避免撞 "昨天"。 */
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

/** 造一个在途 turn 快照（api.md §4.3 active_turn 形态；只填渲染关心的字段）。 */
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

/** S2.4 侧栏会话（圆点：dev-pipeline 在途橙、review 失败红、其余绿、ACP 灰见偏差注）。 */
const FIXTURE_S2_SESSIONS: Record<
  string,
  import("../lib/api/types").SessionItem[]
> = {
  srv_local: [
    fixtureSession(
      "cs_dev_pipeline",
      "dev-pipeline: 支付模块重构",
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
      "修复 podium WS 断线重连",
      "opencode",
      "~/Projects/conductor",
      isoMinutesAgo(70),
      null,
    ),
    fixtureSession(
      "cs_review_baton",
      "review baton 上报协议实现",
      "claude",
      "~/Projects/conductor",
      isoMinutesAgo(190),
      makeTurn({ status: "failed" }),
    ),
    fixtureSession(
      "cs_checklist",
      "整理发布 checklist v0.2",
      "kimi",
      "~/work/release",
      isoYesterdayNoon(),
      null,
    ),
  ],
  srv_devbox: [
    fixtureSession(
      "cs_acp",
      "调研 ACP elicitation 形态",
      "opencode",
      "~/Projects/baton",
      isoYesterdayNoon(),
      null,
    ),
    fixtureSession(
      "cs_package",
      "podium 打包验证脚本",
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

/** S2.4 输入区四下拉的 metadata（opencode 为主：agents primary + thought 四档，high 默认）。 */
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

/** 注入 S2.4 空白草稿（四下拉取值 + workdir；会话头发送时才建立）。 */
function seedS2Draft(): void {
  useDraftStore.setState({
    drafts: {
      [DRAFT_KEY_BLANK]: {
        text: "",
        attachments: [],
        provider: "opencode",
        agent: null,
        thoughtLevel: "high",
        // MODELS 下拉选中值（Issue #21；metadata models 条目 id）——single 模式
        // （TEMPLATE = none）下渲染并随发送带出
        model: "m_1",
        template: null,
        workdir: "~/Projects/conductor",
        updatedAt: Date.now(),
      },
    },
  });
}

// ---------- fixture 注册表 ----------

// ---------- U6：S2 系列时间线 fixture 的数据种子辅助 ----------

/** S2 会话页的输入区草稿种子（附件 chip 复刻设计稿；键 = 会话 id，会话页输入区读它）。 */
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
        // 会话页草稿选了模板：MODELS 下拉隐藏（编排 turn 模型由步骤配置承载）
        model: "m_1",
        template: "dev-pipeline",
        workdir: "~/Projects/conductor",
        updatedAt: Date.now(),
      },
    },
  });
}

/** 侧栏 cs_dev_pipeline 条目：active_turn 决定圆点（running 橙 / 终态快照保持高亮）。 */
function s2SessionWith(
  activeTurn: import("../lib/api/types").Turn | null,
): import("../lib/api/types").SessionItem {
  return {
    session_id: "cs_dev_pipeline",
    title: "dev-pipeline: 支付模块重构",
    default_provider: "opencode",
    default_workdir: "~/Projects/conductor",
    default_model: null,
    created_at: "2026-10-25T13:58:00",
    updated_at: "2026-10-25T14:02:11",
    active_turn: activeTurn,
  };
}

/** S2 系列侧栏会话（替换 cs_dev_pipeline 的 active_turn，其余复用 U5 数据）。 */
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

/** 双栏收起（S2.5 布局 C 状态）：侧栏折叠按服务器记忆，右栏折叠是全局偏好。 */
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
// S2 基准页是 waiting_human：侧栏快照同样置 waiting_human（podium 口径：等待中
// 回合的 active_turn.status 就是 waiting_human）——圆点走 wait 橙环，与执行中实心点区分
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
        "dev-pipeline: 支付模块重构",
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
        "对账模块方案评审",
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
        "baton 传输层测试修复",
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
        "网关压测脚本",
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
        "podium api 文档整理",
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
        "rebase 脚本",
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
        "gpu 压测任务",
        "opencode",
        "~/work/bench",
        isoLastMondayNoon(),
        null,
      ),
      last_turn_status: "completed",
    },
  ],
};

// ---------- S3.8 扩展配置（designs/web/screens/S3.8-settings-extensions.png）----------
// 四区示例数据（penpot / kimi-cu / runner 三条 MCP，glab-cli / jargon-blocklist
// 两个技能包）；2026-11-07 Issue #65 返工后定稿图待 Penpot 回流重出。

/** S3.8 页面 fixture 的固定数据（ExtensionsFixtureData 同构）。 */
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
        "# Conductor 全局指令（所有 provider 共享）\n\n* 临时文件只写入 $HOME/.agents/tmp/，禁止写入 /tmp 或项目其他位置。\n* 提交信息遵循 Conventional Commits，说清楚改了什么、为什么改。\n* 涉及 Web UI 的变更，动手前先读 designs/web/ 下的定稿文档。\n* 敏感信息一律走环境变量或 Secret 注入，禁止硬编码。",
      updated_at: "2026-11-05T21:08:00+08:00",
    },
    providers: {
      opencode: {
        content: "opencode 专属差异段（示例）",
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
      description: "Gitlab 使用手册：MR、Pipeline、Issue、Wiki 全流程",
      file_count: 9,
      created_at: "2026-11-04T18:00:00+08:00",
      updated_at: "2026-11-04T18:00:00+08:00",
    },
    {
      id: "sk_fx_jargon",
      name: "jargon-blocklist",
      description: "写文档 / 注释 / 提交说明前的用词检查，禁用自造词",
      file_count: 3,
      created_at: "2026-11-02T10:00:00+08:00",
      updated_at: "2026-11-02T10:00:00+08:00",
    },
  ],
};

const FIXTURES: Record<FixtureName, () => FixtureEntry<unknown>> = {
  extensions: () => ({ data: FIXTURE_EXTENSIONS }),
  about: () => ({
    // health 供外壳顶栏版本号 / chips 状态点；info 是版本卡本体数据
    data: { health: FIXTURE_HEALTH, info: FIXTURE_ABOUT },
  }),
  // 外观页：无种子动作（密度档已随 Issue #123 移除）；皮肤跟随当前值
  // （对设计稿对比时是默认 terminal；visual:self 换肤回归时随皮肤走）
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
  // ---------- U4：S1 打开会话（s1 新建空白 / s1-1 打开历史 / s1-2 补全浮层） ----------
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
  // ---------- U4：S3.1 服务器管理（s3-1 列表 / s3-1-1 ADD / s3-1-2 EDIT） ----------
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
        // 设计稿 S3.1.1 中 devbox 卡带绿框：ADD 态没有「正在编辑」的卡，
        // 该高亮为设计稿示例形态，仅 fixture 态复刻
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
        // 设计稿 S3.1.2：表单为 TOKEN 型（与卡片 BASIC 徽章并存，按定稿图复刻）；
        // 探测结果 REST / WS 两行（§3.3-④ 定稿；S3.1.2 PNG 已重导出补 WS 行）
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
  // ---------- U5：S2.4 空白草稿态（任务执行台骨架像素对比目标） ----------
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
  // ---------- U6：S2 任务执行台五个状态变体 ----------
  // 时间线数据 + UI 默认值在 fixturesS2.ts；侧栏会话的 active_turn 按状态替换
  //（决定圆点与输入区按钮），输入区草稿复刻设计稿附件 chip。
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
      seedS2ComposerDraft("把 README 安装章节也一并更新", false);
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
  // 走查专用：双 turn + 右栏展开（S2.5 的时间线数据，面板不收起），
  // 验证右栏手风琴点选 → 左侧定位高亮 + 详情 / JOBS / ARTIFACTS 联动。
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
  // ---------- Issue #204：declared · input 形态接管（C-Composer-Human_Takeover）----------
  // 组件级预览用：Composer 渲染 cs_takeover 会话（srv_local），时间线带一个
  // declared input 等待 job（human_review 步骤，无 enum 输出），草稿选中
  // dev-pipeline 模板——五下拉呈模板态值、接管期间全部禁用。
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
                      title: "请写下下一步指示",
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
  // ---------- U7：文件查看抽屉 + 终端面板 ----------
  // 三张图底层同为 S2 waiting_human 页（FIXTURE_S2）；s2-6 抽屉开代码文件、
  // s2-8 抽屉开 README.md（PREVIEW 激活）、s2-7 终端面板开（静态输出复刻）。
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
  // PREVIEW 全能力走查态（2026-11-06 用户反馈修复：GFM 表格 / mermaid /
  // 围栏高亮 / 图片预览一次看全；无像素基线，仅人工走查与测试用）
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
  // ---------- U8：S3.2 模板列表 + S3.3 编排画布 ----------
  // s3-2 复刻设计稿四行列表（dev-pipeline / code-review / free-judge / demo，
  // 计数与 UPDATED 逐值对齐定稿图；dev-pipeline 转移数 = templates.md §10
  // 原文 15 条，即 S3.2/S3.3 定稿图的 15 / 64、15 TRANSITIONS 口径）；
  // ROUTES 页签、+ADD STEP 浮层开、unsaved 标记。节点坐标 = 定稿图屏幕坐标
  // ÷ 0.82（视口 zoom 0.82 / pan 0，几何证据 visual/calibration/u8/scan.mjs）。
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
        // 定稿图屏幕坐标 → flow 坐标：(y + 顶栏 48) ÷ 0.82（视口 zoom 0.82 /
        // pan 0；几何证据 visual/calibration/u8/scan.mjs）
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
        // 定稿图状态栏只画 ✓ VALID（示例本身含环 / 缺 otherwise 的 warning）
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

/** 按名取 fixture（lib/fixture.ts 的 useFixture 动态 import 本模块后调用）。 */
export function getFixture(name: FixtureName): FixtureEntry<unknown> | null {
  const factory = FIXTURES[name];
  return factory ? factory() : null;
}
