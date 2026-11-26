



//







import type { SessionItem as SessionItemData } from "../../lib/api/types";


export interface SidebarEntryItem {
  entry: { serverId: string; sid: string; openedAt: string };
  meta: SessionItemData | null;
}


export function sidebarSortKey(item: SidebarEntryItem): string {
  return item.meta?.last_turn_created_at ?? item.entry.openedAt;
}


export function sortByLastInputDesc<T extends SidebarEntryItem>(items: T[]): T[] {
  return [...items].sort((a, b) => {
    const keyA = sidebarSortKey(a);
    const keyB = sidebarSortKey(b);
    return keyA < keyB ? 1 : keyA > keyB ? -1 : 0;
  });
}
