// 输入框技能分词（设计方案 v2《输入框行内技能标签》§4.3）：
// draft.text 是唯一事实来源——技能以 "/技能名 " 纯文本形态存在于消息里，
// 输入框内的行内节点只是渲染结果。本文件的纯函数是「分词扫描」与「弹层
// 候选过滤 / 分组」的单一判定来源，供 ComposerInput 渲染行内节点、baton
// 翻译层（同一定义：空白分隔、整词精确命中）与弹层交互复用。
//
// 分词定义（与 baton skill_token.py 完全一致）：以空白分隔的连续字符；
// 整词精确命中技能清单才算技能分词——/etc/hosts、打了一半的 /how-to、
// 紧邻标点的 /name, 都不命中，按普通文本处理。

import type { MetadataProviderEntry, MetadataSkillEntry } from "../../lib/api/types";

/** 技能分词扫描结果：name 是命中的技能名，[start, end) 是文本中的字符区间。 */
export interface SkillTokenSpan {
  name: string;
  start: number;
  end: number;
}

/** 弹层候选条目（MetadataSkillEntry 加上所属 provider，供分组与联动）。 */
export interface SkillMenuItem extends MetadataSkillEntry {
  provider: string;
}

/** 弹层分组：head 是组头文案，items 为该组内按传入顺序的候选。 */
export interface SkillMenuGroup {
  head: string;
  items: SkillMenuItem[];
}

/** 弹层最大候选数（与浮层 10 行滚动上限同量级的显示口径，超出部分过滤掉）。 */
export const SKILL_QUERY_MAX_ITEMS = 30;

/**
 * 扫描文本中所有命中的技能分词（按出现顺序）。渲染面（输入框行内节点）
 * 与执行面（baton 翻译）共用这一定义：多分词共存合法，逐个渲染 / 逐个翻译。
 */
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

/**
 * 弹层候选：PROVIDER 已选 → 该 provider 的技能；未选 → 全部 ok provider 的
 * 技能并集（failed 条目不进候选）。顺序按 metadata 的 provider 顺序与条目
 * 原有顺序（走查批 G5 同款思路：不重排，保持采集顺序）。
 */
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

/**
 * 过滤候选：对 name 与 description 做包含匹配（ASCII 大小写不敏感），
 * 截断到 SKILL_QUERY_MAX_ITEMS。空过滤词返回原列表（同样截断）。
 */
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

/**
 * 弹层分组（设计 §4.6）：PROVIDER 已选时组头为 source 原文；未选时组头为
 * "provider · source"（先按 provider 分组、组内再按 source 的扁平化表达）。
 * 相邻同名条目归入同组，组顺序即候选传入顺序。
 */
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

/** 键盘高亮移动：delta ±1，首尾循环（末尾下一步回到 0，反之亦然）。 */
export function moveSkillActive(index: number, delta: number, total: number): number {
  if (total <= 0) {
    return 0;
  }
  return (((index + delta) % total) + total) % total;
}
