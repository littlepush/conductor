import type { MetadataModelEntry } from "./api/types";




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


export function groupModels(models: MetadataModelEntry[]): { groups: number; total: number } {
  return {
    groups: new Set(models.map((entry) => parseModel(entry).base)).size,
    total: models.length,
  };
}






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
