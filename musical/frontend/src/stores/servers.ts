


//





import { create } from "zustand";

import type { AuthConfig, ServerEntry } from "../lib/api/types";
import { detectProxyEntry, proxyBaseUrl } from "../lib/proxyEntry";
import { loadServers } from "../lib/storage/servers";

/** Stable identifier for the Podium that serves the current page. */
export const LOCAL_SERVER_ID = "srv_local";


export function makeLocalServer(origin: string): ServerEntry {
  return {
    id: LOCAL_SERVER_ID,
    name: "LOCAL",
    baseUrl: origin,
    auth: { type: "none" },
    createdAt: new Date().toISOString(),
  };
}

export interface AddServerInput {
  name: string;
  baseUrl: string;
  auth: AuthConfig;
}

interface ServersState {
  servers: ServerEntry[];

  activeServerId: string | null;

  addServer: (input: AddServerInput) => ServerEntry;

  updateServer: (id: string, patch: Partial<Omit<ServerEntry, "id">>) => void;




  removeServer: (id: string) => void;

  setActiveServer: (id: string) => void;
}

export function initServers(origin: string, pathname = window.location.pathname): void {
  const proxyEntry = detectProxyEntry(pathname);
  const storedLocal = proxyEntry
    ? null
    : loadServers().find(
        (server) => server.id === LOCAL_SERVER_ID && server.baseUrl === origin,
      ) ?? null;
  const server: ServerEntry = {
    ...makeLocalServer(proxyEntry ? proxyBaseUrl(origin, proxyEntry.serviceId) : origin),
    auth: storedLocal?.auth ?? { type: "none" },
    createdAt: storedLocal?.createdAt ?? new Date().toISOString(),
  };
  useServersStore.setState({ servers: [server], activeServerId: server.id });
}

export const useServersStore = create<ServersState>((_set, get) => ({
  servers: [],
  activeServerId: null,

  addServer: (input) => {
    void input;
    return get().servers[0] ?? makeLocalServer(window.location.origin);
  },

  updateServer: (id, patch) => {
    void id;
    void patch;
  },

  removeServer: (id) => {
    void id;
  },

  setActiveServer: (id) => {
    void id;
  },
}));


export function selectActiveServer(state: ServersState): ServerEntry | null {
  return state.servers.find((server) => server.id === state.activeServerId) ?? null;
}


export function selectServerById(state: ServersState, id: string | null): ServerEntry | null {
  return state.servers.find((server) => server.id === id) ?? null;
}
