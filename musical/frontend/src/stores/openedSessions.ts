



//






//



//



//






import { create } from "zustand";

import {
  listOpenedSessions,
  registerOpenedSession,
  removeOpenedSession,
} from "../lib/api/openedSessions";
import { selectActiveServer, useServersStore } from "./servers";


export interface OpenedSession {
  serverId: string;
  sid: string;

  openedAt: string;
}

interface OpenedSessionsState {





  items: OpenedSession[];

  register: (serverId: string, sid: string) => void;

  remove: (serverId: string, sid: string) => void;






  dropLocal: (serverId: string, sid: string) => void;

  removeServer: (serverId: string) => void;
}


function itemKey(serverId: string, sid: string): string {
  return `${serverId}/${sid}`;
}


function sortByOpenedAtDesc(items: OpenedSession[]): OpenedSession[] {
  return [...items].sort((a, b) => (a.openedAt < b.openedAt ? 1 : a.openedAt > b.openedAt ? -1 : 0));
}


function findServer(serverId: string) {
  return useServersStore.getState().servers.find((server) => server.id === serverId) ?? null;
}

export const useOpenedSessionsStore = create<OpenedSessionsState>((set, get) => ({
  items: [],

  register: (serverId, sid) => {
    const key = itemKey(serverId, sid);


    if (get().items.some((item) => itemKey(item.serverId, item.sid) === key)) {
      return;
    }
    const openedAt = new Date().toISOString();
    set({ items: sortByOpenedAtDesc([{ serverId, sid, openedAt }, ...get().items]) });
    const server = findServer(serverId);
    if (!server) {
      return;
    }
    void registerOpenedSession(server, sid)
      .then(() => {


        if (!get().items.some((item) => itemKey(item.serverId, item.sid) === key)) {
          set({
            items: sortByOpenedAtDesc(
              [{ serverId, sid, openedAt: new Date().toISOString() }, ...get().items],
            ),
          });
        }
      })
      .catch(() => undefined);
  },

  remove: (serverId, sid) => {
    const key = itemKey(serverId, sid);
    const next = get().items.filter((item) => itemKey(item.serverId, item.sid) !== key);
    if (next.length === get().items.length) {
      return;
    }
    set({ items: next });
    const server = findServer(serverId);
    if (!server) {
      return;
    }
    void removeOpenedSession(server, sid).catch(() => undefined);
  },

  removeServer: (serverId) => {
    const next = get().items.filter((item) => item.serverId !== serverId);
    if (next.length === get().items.length) {
      return;
    }
    set({ items: next });
  },

  dropLocal: (serverId, sid) => {
    const key = itemKey(serverId, sid);
    const next = get().items.filter((item) => itemKey(item.serverId, item.sid) !== key);
    if (next.length === get().items.length) {
      return;
    }
    set({ items: next });
  },
}));






export async function refreshOpenedSessions(): Promise<void> {
  const server = selectActiveServer(useServersStore.getState());
  if (!server) {
    useOpenedSessionsStore.setState({ items: [] });
    return;
  }
  let items: OpenedSession[] = [];
  try {
    const data = await listOpenedSessions(server);
    items = data.items.map((item) => ({
      serverId: server.id,
      sid: item.session_id,
      openedAt: item.opened_at,
    }));
  } catch {
    // Keep startup available while the current Podium is offline.
  }
  useOpenedSessionsStore.setState({
    items: sortByOpenedAtDesc(items),
  });
}







export async function refreshOpenedSessionsFor(serverId: string): Promise<void> {
  const server = findServer(serverId);
  if (!server) {
    useOpenedSessionsStore.getState().removeServer(serverId);
    return;
  }
  try {
    const data = await listOpenedSessions(server);
    const items = data.items.map((item) => ({
      serverId: server.id,
      sid: item.session_id,
      openedAt: item.opened_at,
    }));
    useOpenedSessionsStore.setState({
      items: sortByOpenedAtDesc([
        ...useOpenedSessionsStore.getState().items.filter((item) => item.serverId !== serverId),
        ...items,
      ]),
    });
  } catch {
    // Ignore expected cleanup failures.
  }
}
