// S3.4 / S3.5 页面的数据显示映射纯函数：metadata 信封 → 表格行、
// stats 响应 → 卡片/图表模型。与组件渲染分离，便于 vitest 直接覆盖
// （字段口径以 api.md §6 / §14 为准）。

import type {
  MetadataEnvelope,
  MetadataModelEntry,
  MetadataProviderEntry,
  ProviderSummary,
  StatsResponse,
} from "../../lib/api/types";
import { formatDeltaPct, formatTokenCount } from "../../lib/format";

/** S3.4 Providers 表格行（失败 provider 的计数列按设计稿显示 "–"）。 */
export interface ProviderRow {
  provider: string;
  /** ok / 错误码（agent_start_failed 等，api.md §6 兜底边界） */
  status: string;
  statusOk: boolean;
  agent: string | null;
  /** 走查批 G17：MODELS 列 = 组数/条目数（如 "17/20"），同名模型按账户/套餐归组 */
  models: string | null;
  agents: number | null;
  skills: number | null;
  commands: number | null;
  thought: number | null;
}

/**
 * 模型分组口径（走查批 G17 定稿）：同名模型按账户/套餐归组。
 * baton 上报的模型 id 形如 "account:<套餐>/<模型名>"（zcode 聚合全部账户配置），
 * 这类条目归入 <模型名> 组；无 account: 前缀的条目按自身名字归组。
 * 返回组数与条目数（Providers 页 MODELS 列与输入区 MODELS 下拉同一口径）。
 */
export function groupModels(models: MetadataModelEntry[]): { groups: number; total: number } {
  const baseName = (entry: MetadataModelEntry): string => {
    if (entry.id.startsWith("account:")) {
      const slash = entry.id.lastIndexOf("/");
      if (slash >= 0) return entry.id.slice(slash + 1);
    }
    return entry.name;
  };
  return { groups: new Set(models.map(baseName)).size, total: models.length };
}

/** metadata 信封 → 表格行（保持信封内顺序）。 */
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
  // 走查批 G17：MODELS 列 = 组数/条目数（同名模型按账户/套餐归组）；
  // models 缺数据时与失败行一样显示 "–"
  const grouped = entry.models ? groupModels(entry.models) : null;
  return {
    provider: entry.provider,
    status: "ok",
    statusOk: true,
    // agent 名必有，版本可能为 null（真实 metadata 出现过）——没有数据就不放
    agent: entry.agent ? (entry.agent.version ? `${entry.agent.name} ${entry.agent.version}` : entry.agent.name) : null,
    models: grouped ? `${grouped.groups}/${grouped.total}` : null,
    agents: entry.agents?.length ?? null,
    skills: entry.skills?.length ?? null,
    commands: entry.commands?.length ?? null,
    thought: entry.thought_levels?.length ?? null,
  };
}

/** S3.5 指标卡主数字的显示值。 */
export interface StatCardsModel {
  turns: { count: string; delta: string | null };
  tokens: { total: string; input: string; output: string };
  jobs: { count: string; formatterCount: number };
  sessions: { total: number; active: number; waiting: number };
}

/** stats 响应 → 四张指标卡（tokens 卡仅在 available=true 时渲染，调用方判断）。 */
export function mapStatCards(stats: StatsResponse): StatCardsModel {
  return {
    turns: {
      count: String(stats.turns_7d.count),
      delta: formatDeltaPct(stats.turns_7d.delta_pct),
    },
    tokens: {
      total: formatTokenCount(stats.tokens_30d.total),
      input: formatTokenCount(stats.tokens_30d.input),
      output: formatTokenCount(stats.tokens_30d.output),
    },
    jobs: {
      count: String(stats.jobs_7d.count),
      formatterCount: stats.jobs_7d.formatter_count,
    },
    sessions: {
      total: stats.sessions.total,
      active: stats.sessions.active,
      waiting: stats.sessions.waiting,
    },
  };
}

/** S3.5 DAILY TURNS 柱状图条（最高条高亮，设计稿高亮条即窗口内最大值）。 */
export interface DailyBar {
  date: string;
  count: number;
  /** 0–100，相对窗口内最大值 */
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

/** S3.5 PROVIDER SHARE 条（颜色在皮肤状态色里按序号循环：ok / info / warn）。 */
export interface ShareBar {
  provider: string;
  pct: number;
  colorIndex: number;
}

export function mapShareBars(share: StatsResponse["provider_share_30d"]): ShareBar[] {
  return share.map((entry, index) => ({
    provider: entry.provider,
    pct: entry.pct,
    colorIndex: index % 3,
  }));
}

/** S3.5 TURN OUTCOMES 堆叠条段（cancelled 用 text-dim 灰，completed/failed 用 ok/err）。 */
export interface OutcomeSegment {
  status: string;
  pct: number;
  tone: "ok" | "err" | "dim";
}

export function mapOutcomeSegments(outcomes: StatsResponse["outcomes_30d"]): OutcomeSegment[] {
  return outcomes.map((entry) => ({
    status: entry.status,
    pct: entry.pct,
    tone: entry.status === "completed" ? "ok" : entry.status === "failed" || entry.status === "error" ? "err" : "dim",
  }));
}

/** provider 清单（/api/providers 轻量端点）→ collected_at 查找表（状态圆点的提示用）。 */
export function collectCollectedAt(items: ProviderSummary[]): Record<string, string | null> {
  const map: Record<string, string | null> = {};
  for (const item of items) {
    map[item.provider] = item.collected_at;
  }
  return map;
}
