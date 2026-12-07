


//





import { create } from "zustand";

import type { AuthConfig, ServerEntry } from "../lib/api/types";
import { loadActiveServerId, loadServers, saveActiveServerId, saveServers } from "../lib/storage/servers";
import { createUuid } from "../lib/uuid";

/** The local server entry id (first registration and rebuild-on-empty use it). */
export const LOCAL_SERVER_ID = "srv_local";


function newServerId(): string {
  const hex = createUuid().replace(/-/g, "").slice(0, 12);
  return `srv_${hex}`;
}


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

function persist(servers: ServerEntry[], activeServerId: string | null): void {
  saveServers(servers);
  if (activeServerId !== null) {
    saveActiveServerId(activeServerId);
  }
}


export function initServers(origin: string): void {
  let servers = loadServers();
  if (servers.length === 0) {
    servers = [makeLocalServer(origin)];
  }
  const storedActive = loadActiveServerId();
  const activeServerId = storedActive !== null && servers.some((server) => server.id === storedActive)
    ? storedActive
    : servers[0].id;
  saveServers(servers);
  saveActiveServerId(activeServerId);
  useServersStore.setState({ servers, activeServerId });
}

export const useServersStore = create<ServersState>((set, get) => ({
  servers: [],
  activeServerId: null,

  addServer: (input) => {
    const entry: ServerEntry = {
      id: newServerId(),
      name: input.name,
      baseUrl: input.baseUrl,
      auth: input.auth,
      createdAt: new Date().toISOString(),
    };
    const servers = [...get().servers, entry];
    const activeServerId = get().activeServerId ?? entry.id;
    persist(servers, activeServerId);
    set({ servers, activeServerId });
    return entry;
  },

  updateServer: (id, patch) => {
    const servers = get().servers.map((server) => (server.id === id ? { ...server, ...patch, id } : server));
    persist(servers, get().activeServerId);
    set({ servers });
  },

  removeServer: (id) => {
    const remaining = get().servers.filter((server) => server.id !== id);
    let servers = remaining;
    if (servers.length === 0) {

      servers = [makeLocalServer(window.location.origin)];
    }
    const wasActive = get().activeServerId === id;
    const activeServerId = wasActive ? servers[0].id : (get().activeServerId ?? servers[0].id);
    persist(servers, activeServerId);
    set({ servers, activeServerId });
  },

  setActiveServer: (id) => {
    if (!get().servers.some((server) => server.id === id)) {
      return;
    }


    if (get().activeServerId === id) {
      return;
    }
    persist(get().servers, id);
    set({ activeServerId: id });
  },
}));


export function selectActiveServer(state: ServersState): ServerEntry | null {
  return state.servers.find((server) => server.id === state.activeServerId) ?? null;
}


export function selectServerById(state: ServersState, id: string | null): ServerEntry | null {
  return state.servers.find((server) => server.id === id) ?? null;
}
