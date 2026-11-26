



import type { MetadataEnvelope, MetadataProviderEntry, ProviderSummary, StatsResponse } from "../../lib/api/types";
import { groupModels } from "../../lib/models";
import { formatDeltaPct, formatTokenCount } from "../../lib/format";


export interface ProviderRow {
  provider: string;

  status: string;
  statusOk: boolean;
  agent: string | null;

  models: string | null;
  agents: number | null;
  skills: number | null;
  commands: number | null;
  thought: number | null;
}


export function mapProviderRows(envelope: MetadataEnvelope): ProviderRow[] {
  return envelope.providers.map(mapProviderEntry);
}

function mapProviderEntry(entry: MetadataProviderEntry): ProviderRow {
  if (!entry.ok) {
    return {
      provider: entry.provider,
      status: entry.error?.code ?? "error",
      statusOk: false,
      agent: null,
      models: null,
      agents: null,
      skills: null,
      commands: null,
      thought: null,
    };
  }


  const grouped = entry.models ? groupModels(entry.models) : null;
  return {
    provider: entry.provider,
    status: "ok",
    statusOk: true,

    agent: entry.agent ? (entry.agent.version ? `${entry.agent.name} ${entry.agent.version}` : entry.agent.name) : null,
    models: grouped ? `${grouped.groups}/${grouped.total}` : null,
    agents: entry.agents?.length ?? null,
    skills: entry.skills?.length ?? null,
    commands: entry.commands?.length ?? null,
    thought: entry.thought_levels?.length ?? null,
  };
}


export interface StatCardsModel {
  turns: { count: string; delta: string | null };
  tokens: {
    total: string;
    input: string;
    output: string;
    cacheRead: string;
    cacheWrite: string;
    reasoningOutput: string;
  };
  jobs: { count: string; formatterCount: number };
  sessions: { total: number; active: number; waiting: number };
}


export function mapStatCards(stats: StatsResponse): StatCardsModel {
  return {
    turns: {
      count: String(stats.turns.count),
      delta: formatDeltaPct(stats.turns.delta_pct),
    },
    tokens: {
      total: formatTokenCount(stats.tokens.total),
      input: formatTokenCount(stats.tokens.input),
      output: formatTokenCount(stats.tokens.output),
      cacheRead: formatTokenCount(stats.tokens.cache_read),
      cacheWrite: formatTokenCount(stats.tokens.cache_write),
      reasoningOutput: formatTokenCount(stats.tokens.reasoning_output),
    },
    jobs: {
      count: String(stats.jobs.count),
      formatterCount: stats.jobs.formatter_count,
    },
    sessions: {
      total: stats.sessions.total,
      active: stats.sessions.active,
      waiting: stats.sessions.waiting,
    },
  };
}


export interface DailyBar {
  date: string;
  count: number;

  heightPct: number;
  highlight: boolean;
}

export function mapDailyBars(dailyTurns: StatsResponse["daily_turns"]): DailyBar[] {
  const max = Math.max(0, ...dailyTurns.map((day) => day.count));
  return dailyTurns.map((day) => ({
    date: day.date,
    count: day.count,
    heightPct: max === 0 ? 0 : Math.round((day.count / max) * 100),
    highlight: max > 0 && day.count === max,
  }));
}


export interface ShareBar {
  provider: string;
  pct: number;
  colorIndex: number;
}

export function mapShareBars(share: StatsResponse["provider_share"]): ShareBar[] {
  return share.map((entry, index) => ({
    provider: entry.provider,
    pct: entry.pct,
    colorIndex: index % 3,
  }));
}


export interface OutcomeSegment {
  status: string;
  pct: number;
  tone: "ok" | "err" | "dim";
}

export function mapOutcomeSegments(outcomes: StatsResponse["outcomes"]): OutcomeSegment[] {
  return outcomes.map((entry) => ({
    status: entry.status,
    pct: entry.pct,
    tone: entry.status === "completed" ? "ok" : entry.status === "failed" || entry.status === "error" ? "err" : "dim",
  }));
}


export function collectCollectedAt(items: ProviderSummary[]): Record<string, string | null> {
  const map: Record<string, string | null> = {};
  for (const item of items) {
    map[item.provider] = item.collected_at;
  }
  return map;
}
