// fixture 数据态：为像素对比提供确定性状态（方案 §4.7-4）。
// 每个基准图一组固定数据，复刻设计稿示例内容；URL 参数 ?fixture=<名> 激活。
// 本文件只进 DEV 构建（lib/fixture.ts 的动态 import 被 import.meta.env.DEV 门挡住，
// 生产构建整棵 dev 树被裁掉）。seed() 的副作用（注入服务器清单 / 密度等）
// 必须幂等：StrictMode 会重复触发 effect。

import type { ServerEntry } from "../lib/api/types";
import type { MetadataAgentEntry, MetadataCommandEntry, MetadataEnvelope, MetadataModelEntry, MetadataSkillEntry, MetadataThoughtLevelEntry, ProviderSummary, StatsResponse } from "../lib/api/types";
import type { FixtureName } from "../lib/fixture";
import type { FixtureHealth } from "../features/settings/hooks";
import { saveRecentWorkdirs } from "../lib/storage/recentWorkdirs";
import { useServersStore } from "../stores/servers";
import { useUiStore } from "../stores/ui";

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
  useServersStore.setState({ servers: FIXTURE_SERVERS, activeServerId: "srv_local" });
}

/** 注入 3 条最近 workdir（S3.5 BROWSER 区「Recent workdirs」行计数用）。 */
function seedRecentWorkdirs(): void {
  saveRecentWorkdirs([
    { serverId: "srv_local", workdir: "~/projects/conductor", usedAt: "2026-10-26T10:00:00.000Z" },
    { serverId: "srv_local", workdir: "~/projects/podium-ui", usedAt: "2026-10-24T15:30:00.000Z" },
    { serverId: "srv_devbox", workdir: "~/workspace/infra", usedAt: "2026-10-20T09:12:00.000Z" },
  ]);
}

// ---------- S3.4 Providers：metadata 信封（api.md §6，baton 信封原样形态） ----------

function modelEntries(count: number): MetadataModelEntry[] {
  return Array.from({ length: count }, (_, index) => ({
    id: `m_${index + 1}`,
    provider_id: "p",
    model_id: `model-${index + 1}`,
    name: `model-${index + 1}`,
    variants: [],
    source: "fixture",
  }));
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
  return Array.from({ length: count }, (_, index) => ({
    id: `s_${index + 1}`,
    name: `skill-${index + 1}`,
    description: "",
    source: "fixture",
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
      models: modelEntries(20),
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
      error: { code: "agent_start_failed", message: "agent process exited during startup" },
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

// ---------- S3.5 Storage：stats 七组指标（api.md §14，daily_days 7 与 30 两版） ----------

function dailyEntries(days: number, counts7: number[]): StatsResponse["daily_turns"] {
  // 窗口按 UTC 日期升序填满；7 天窗口用设计稿示例值，30 天窗口头部同 7 天，
  // 其余日期补确定性小数值（复现 7d/30d 切换的形态差异）
  const start = Date.UTC(2026, 9, 27 - days); // 2026-10 月末往回推（月份 9 = 十月）
  return Array.from({ length: days }, (_, index) => {
    const date = new Date(start + index * 86_400_000).toISOString().slice(0, 10);
    const count = index < counts7.length ? (counts7[index] ?? 0) : (index * 7) % 28;
    return { date, count };
  });
}

const FIXTURE_STATS_SHARED: Pick<
  StatsResponse,
  "turns_7d" | "jobs_7d" | "tokens_30d" | "sessions" | "provider_share_30d" | "outcomes_30d"
> = {
  turns_7d: { count: 128, prev_count: 108, delta_pct: 18.5 },
  jobs_7d: { count: 436, formatter_count: 41 },
  tokens_30d: { input: 812000, output: 608000, total: 1420000, available: true },
  sessions: { total: 8, active: 1, waiting: 1 },
  provider_share_30d: [
    { provider: "opencode", tokens: 823600, pct: 58 },
    { provider: "claude", tokens: 383400, pct: 27 },
    { provider: "kimi", tokens: 213000, pct: 15 },
  ],
  outcomes_30d: [
    { status: "completed", count: 89, pct: 89 },
    { status: "failed", count: 7, pct: 7 },
    { status: "cancelled", count: 4, pct: 4 },
  ],
};

const DESIGN_DAILY_COUNTS = [18, 24, 12, 30, 26, 33, 21];

const FIXTURE_STATS: Record<"7" | "30", StatsResponse> = {
  "7": { ...FIXTURE_STATS_SHARED, daily_turns: dailyEntries(7, DESIGN_DAILY_COUNTS) },
  "30": { ...FIXTURE_STATS_SHARED, daily_turns: dailyEntries(30, DESIGN_DAILY_COUNTS) },
};

export interface StorageFixtureData {
  health: Record<string, FixtureHealth>;
  statsByDays: Record<"7" | "30", StatsResponse>;
}

// ---------- fixture 注册表 ----------

const FIXTURES: Record<FixtureName, () => FixtureEntry<unknown>> = {
  about: () => ({
    // health 供外壳顶栏版本号 / chips 状态点；info 是版本卡本体数据
    data: { health: FIXTURE_HEALTH, info: FIXTURE_ABOUT },
  }),
  // 外观页：密度切到 COMPACT（复刻设计稿示例状态）；皮肤跟随当前值
  // （对设计稿对比时是默认 terminal；visual:self 换肤回归时随皮肤走）
  appearance: () => ({
    data: { health: FIXTURE_HEALTH },
    apply: () => {
      useUiStore.getState().setDensity("compact");
    },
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
    data: { health: FIXTURE_HEALTH, statsByDays: FIXTURE_STATS } satisfies StorageFixtureData,
    apply: () => {
      seedServers();
      seedRecentWorkdirs();
    },
  }),
};

/** 按名取 fixture（lib/fixture.ts 的 useFixture 动态 import 本模块后调用）。 */
export function getFixture(name: FixtureName): FixtureEntry<unknown> | null {
  const factory = FIXTURES[name];
  return factory ? factory() : null;
}
