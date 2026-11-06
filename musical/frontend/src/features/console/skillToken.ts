// 输入框技能分词（设计方案《Musical 输入框斜杠选择 skill》§4.3）：
// draft.text 是唯一事实来源——选中技能 = 往文本写入 "/技能名 "，标签（chip）只是
// 文本首个分词命中技能清单后的渲染结果，不是独立的草稿状态。本文件的纯函数是
// 分词解析 / 插入 / 移除 / 弹层候选过滤与分组的单一判定来源，供 Composer 渲染
// chip、弹层交互与未来其他位置（如时间线）复用。
//
// 解析规则：取文本第一个空白分隔分词（正则 ^\/(\S+)），名字对技能清单做区分
// 大小写的精确匹配。/etc/hosts、打了一半的 /how-to 都不命中，按普通文本处理。

import type { MetadataProviderEntry, MetadataSkillEntry } from "../../lib/api/types";

/** 技能分词解析结果：name 是命中的技能名，end 是分词在文本中的结束下标（不含）。 */
export interface SkillTokenInfo {
  name: string;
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
 * 解析文本首个分词是否命中技能清单：
 * - PROVIDER 已选时清单传该 provider 的技能名，未选时传全部 provider 的并集；
 * - 命中返回 {name, end}，未命中（含文本为空 / 首分词不以 / 开头）返回 null。
 */
export function parseSkillToken(text: string, names: Set<string>): SkillTokenInfo | null {
  const match = /^\/(\S+)/.exec(text);
  if (!match) {
    return null;
  }
  const name = match[1];
  return names.has(name) ? { name, end: match[0].length } : null;
}

/** 选中候选：把文本首个分词（用户正在输入的 /过滤词）替换为规范的 "/技能名 "。 */
export function insertSkillToken(text: string, name: string): string {
  const replaced = /^[^\s]+/.test(text) ? text.replace(/^[^\s]+/, "") : text;
  return `/${name} ${replaced}`;
}

/** 移除技能分词：从文本头部删掉 "/技能名" 及紧随的一个空格，其余文本不动。 */
export function removeSkillToken(text: string, name: string): string {
  const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return text.replace(new RegExp(`^/${escaped}( |$)`), "");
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
