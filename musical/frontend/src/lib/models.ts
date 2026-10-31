import type { MetadataModelEntry } from "./api/types";

// zcode 会把同一个模型在不同账户、套餐下的条目全部上报。
// Providers 页和输入区共用这里的分组规则，避免两处显示不一致。

export interface ModelSelectOption {
  value: string;
  label: string;
  group?: string;
  groupNote?: string;
  hint?: string;
}

interface ParsedModel {
  value: string;
  label: string;
  base: string;
  plan: string | null;
}

function accountParts(entry: MetadataModelEntry): { base: string; plan: string } | null {
  if (!entry.id.startsWith("account:")) return null;
  const slash = entry.id.lastIndexOf("/");
  if (slash <= "account:".length || slash >= entry.id.length - 1) return null;
  return {
    plan: entry.id.slice("account:".length, slash),
    base: entry.id.slice(slash + 1),
  };
}

function parseModel(entry: MetadataModelEntry): ParsedModel {
  const account = accountParts(entry);
  return {
    value: entry.id,
    label: entry.name,
    base: account?.base ?? entry.name,
    plan: account?.plan ?? null,
  };
}

function countLabel(count: number, singular: string, plural: string): string {
  return `${count} ${count === 1 ? singular : plural}`;
}

/** 返回模型分组数和条目总数，供 Providers 页的 MODELS 列显示。 */
export function groupModels(models: MetadataModelEntry[]): { groups: number; total: number } {
  return {
    groups: new Set(models.map((entry) => parseModel(entry).base)).size,
    total: models.length,
  };
}

/**
 * 生成输入区 MODELS 下拉选项。
 * 只有账户条目造成重名时才显示组头；普通条目自身重名时仍保持平铺，
 * 因为这种情况没有账户或套餐可以标注，加组头也不能帮助用户区分。
 */
export function buildModelOptions(models: MetadataModelEntry[]): ModelSelectOption[] {
  const parsed = models.map(parseModel);
  const counts = new Map<string, number>();
  for (const entry of parsed) {
    counts.set(entry.base, (counts.get(entry.base) ?? 0) + 1);
  }
  const hasAccountDuplicate = parsed.some((entry) => entry.plan !== null && (counts.get(entry.base) ?? 0) > 1);
  if (!hasAccountDuplicate) {
    return parsed.map(({ value, label }) => ({ value, label }));
  }

  const groupNotes = new Map<string, string>();
  for (const entry of parsed) {
    if (groupNotes.has(entry.base)) continue;
    const groupEntries = parsed.filter((candidate) => candidate.base === entry.base);
    const plans = new Set(groupEntries.flatMap((candidate) => (candidate.plan === null ? [] : [candidate.plan])));
    // 全为账户条目时显示套餐数；含普通条目时显示条目数，避免漏算普通条目。
    const note =
      plans.size > 0 && plans.size === groupEntries.length
        ? countLabel(plans.size, "plan", "plans")
        : countLabel(groupEntries.length, "entry", "entries");
    groupNotes.set(entry.base, note);
  }

  return parsed.map(({ value, label, base, plan }) => ({
    value,
    label,
    group: base,
    groupNote: groupNotes.get(base),
    hint: plan === null ? undefined : `account:${plan}`,
  }));
}
