





//




//













import { create } from "zustand";


export interface UnreadSnapshotItem {
  sessionId: string;
  updatedAt: string;
}

interface UnreadSessionsState {





  seenAt: Record<string, string>;









  sync: (snapshots: Record<string, UnreadSnapshotItem[]>, openKey: string | null) => void;
}


export function unreadItemKey(serverId: string, sessionId: string): string {
  return `${serverId}/${sessionId}`;
}





export function isUnread(seenAt: Record<string, string>, key: string, updatedAt: string): boolean {
  const seen = seenAt[key];
  return seen !== undefined && seen !== updatedAt;
}


function sameSeenAt(a: Record<string, string>, b: Record<string, string>): boolean {
  const aKeys = Object.keys(a);
  if (aKeys.length !== Object.keys(b).length) {
    return false;
  }
  return aKeys.every((key) => a[key] === b[key]);
}

export const useUnreadSessionsStore = create<UnreadSessionsState>((set, get) => ({
  seenAt: {},

  sync: (snapshots, openKey) => {
    const prev = get().seenAt;
    const seenAt: Record<string, string> = {};
    for (const [serverId, items] of Object.entries(snapshots)) {
      for (const item of items) {
        const key = unreadItemKey(serverId, item.sessionId);
        if (key === openKey) {



          seenAt[key] = item.updatedAt;
          continue;
        }
        const seen = prev[key];
        if (seen === undefined) {

          seenAt[key] = item.updatedAt;
          continue;
        }
        seenAt[key] = seen;
      }
    }
    if (sameSeenAt(prev, seenAt)) {
      return;
    }
    set({ seenAt });
  },
}));
