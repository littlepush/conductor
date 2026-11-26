


//




//






import { create } from "zustand";

import {
  createCustomSkin as apiCreate,
  listCustomSkins,
  removeCustomSkin as apiRemove,
  updateCustomSkin as apiUpdate,
  type CustomSkin,
  type CustomSkinPayload,
} from "../lib/api/customSkins";
import { rebuildCustomSkinStyles } from "../lib/customSkinRuntime";
import { selectActiveServer, useServersStore } from "./servers";
import { isCustomSkinId, useUiStore } from "./ui";

interface CustomSkinsState {

  byServer: Record<string, CustomSkin[]>;

  create: (serverId: string, payload: CustomSkinPayload) => Promise<CustomSkin>;

  update: (serverId: string, skinId: string, payload: Partial<CustomSkinPayload>) => Promise<CustomSkin>;

  remove: (serverId: string, skinId: string) => Promise<void>;
}

export const useCustomSkinsStore = create<CustomSkinsState>((_set, get) => ({
  byServer: {},

  create: async (serverId, payload) => {
    const server = findServer(serverId);
    if (!server) throw new Error(`Server not found: ${serverId}`);
    const skin = await apiCreate(server, payload);
    applyServerList(serverId, [...(get().byServer[serverId] ?? []), skin]);
    return skin;
  },

  update: async (serverId, skinId, payload) => {
    const server = findServer(serverId);
    if (!server) throw new Error(`Server not found: ${serverId}`);
    const skin = await apiUpdate(server, skinId, payload);
    const list = (get().byServer[serverId] ?? []).map((item) => (item.id === skinId ? skin : item));
    applyServerList(serverId, list);
    return skin;
  },

  remove: async (serverId, skinId) => {
    const server = findServer(serverId);
    if (!server) throw new Error(`Server not found: ${serverId}`);
    await apiRemove(server, skinId);
    applyServerList(serverId, (get().byServer[serverId] ?? []).filter((item) => item.id !== skinId));
  },
}));

function findServer(serverId: string) {
  return useServersStore.getState().servers.find((server) => server.id === serverId) ?? null;
}


function applyServerList(serverId: string, list: CustomSkin[]): void {
  const byServer = { ...useCustomSkinsStore.getState().byServer, [serverId]: list };
  useCustomSkinsStore.setState({ byServer });
  afterListsChanged();
}


function afterListsChanged(): void {
  const { byServer } = useCustomSkinsStore.getState();
  rebuildCustomSkinStyles(Object.values(byServer).flat());
  reconcileCustomSkinSelection();
}





export function reconcileCustomSkinSelection(): void {
  const { skin, setCustomSkin, fallbackToDefaultSkin } = useUiStore.getState();
  if (!isCustomSkinId(skin)) return;
  const active = selectActiveServer(useServersStore.getState());
  const list = active ? (useCustomSkinsStore.getState().byServer[active.id] ?? []) : [];
  const found = list.find((item) => item.id === skin);
  if (found) {
    if (document.documentElement.dataset.skin !== skin) {
      setCustomSkin(found);
    }
    return;
  }
  fallbackToDefaultSkin();
}


export async function refreshCustomSkins(): Promise<void> {
  const servers = useServersStore.getState().servers;
  await Promise.allSettled(servers.map((server) => refreshCustomSkinsFor(server.id)));
}


export async function refreshCustomSkinsFor(serverId: string): Promise<void> {
  const server = findServer(serverId);
  if (!server) {
    applyServerList(serverId, []);
    return;
  }
  try {
    const data = await listCustomSkins(server);

    applyServerList(serverId, data.items);
  } catch {
    // Ignore expected cleanup failures.
  }
}
