




//




import type { MetadataProviderEntry, MetadataSkillEntry } from "../../lib/api/types";


export interface SkillTokenSpan {
  name: string;
  start: number;
  end: number;
}


export interface SkillMenuItem extends MetadataSkillEntry {
  provider: string;
}


export interface SkillMenuGroup {
  head: string;
  items: SkillMenuItem[];
}


export const SKILL_QUERY_MAX_ITEMS = 30;





export function scanSkillTokens(text: string, names: Set<string>): SkillTokenSpan[] {
  const spans: SkillTokenSpan[] = [];
  for (const match of text.matchAll(/\S+/g)) {
    const token = match[0];
    if (!token.startsWith("/")) {
      continue;
    }
    const name = token.slice(1);
    if (names.has(name)) {
      spans.push({ name, start: match.index, end: match.index + token.length });
    }
  }
  return spans;
}






export function buildSkillItems(
  providers: MetadataProviderEntry[],
  selectedProvider: string | null,
): SkillMenuItem[] {
  const items: SkillMenuItem[] = [];
  for (const entry of providers) {
    if (!entry.ok) {
      continue;
    }
    if (selectedProvider !== null && entry.provider !== selectedProvider) {
      continue;
    }
    for (const skill of entry.skills ?? []) {
      items.push({ ...skill, provider: entry.provider });
    }
  }
  return items;
}





export function filterSkillItems(items: SkillMenuItem[], query: string): SkillMenuItem[] {
  const needle = query.trim().toLowerCase();
  const matched =
    needle === ""
      ? items
      : items.filter(
          (item) =>
            item.name.toLowerCase().includes(needle) ||
            item.description.toLowerCase().includes(needle),
        );
  return matched.slice(0, SKILL_QUERY_MAX_ITEMS);
}






export function groupSkillItems(
  items: SkillMenuItem[],
  selectedProvider: string | null,
): SkillMenuGroup[] {
  const groups: SkillMenuGroup[] = [];
  const indexByHead = new Map<string, number>();
  for (const item of items) {
    const head =
      selectedProvider === null ? `${item.provider} · ${item.source}` : item.source;
    const existing = indexByHead.get(head);
    if (existing !== undefined) {
      groups[existing].items.push(item);
    } else {
      indexByHead.set(head, groups.length);
      groups.push({ head, items: [item] });
    }
  }
  return groups;
}


export function moveSkillActive(index: number, delta: number, total: number): number {
  if (total <= 0) {
    return 0;
  }
  return (((index + delta) % total) + total) % total;
}
