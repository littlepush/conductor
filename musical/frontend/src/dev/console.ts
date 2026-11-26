




import { fetchHealth } from "../lib/api/health";
import * as sessionsApi from "../lib/api/sessions";
import { loadServers, loadActiveServerId } from "../lib/storage/servers";
import { loadRecentWorkdirs } from "../lib/storage/recentWorkdirs";
import { useServersStore, selectActiveServer, initServers } from "../stores/servers";
import { useDraftStore } from "../stores/draft";
import { useInstanceUiStore } from "../stores/instanceUi";
import { useTerminalSessionsStore } from "../stores/terminalSessions";
import { useTimelineStore } from "../features/console/timeline/store";
import { queryClient } from "../lib/query";
import { subscribeSession, kickChannel } from "../lib/ws/client";

export interface ConductorDevHandle {
  stores: {
    servers: typeof useServersStore;
    draft: typeof useDraftStore;

    timeline: typeof useTimelineStore;

    instanceUi: typeof useInstanceUiStore;

    terminalSessions: typeof useTerminalSessionsStore;
  };

  queryClient: typeof queryClient;
  actions: {
    initServers: typeof initServers;
    selectActiveServer: typeof selectActiveServer;
  };
  api: {
    fetchHealth: typeof fetchHealth;
    sessions: typeof sessionsApi;
  };
  ws: {
    subscribeSession: typeof subscribeSession;
    kickChannel: typeof kickChannel;
  };
  storage: {
    loadServers: typeof loadServers;
    loadActiveServerId: typeof loadActiveServerId;
    loadRecentWorkdirs: typeof loadRecentWorkdirs;
  };
}


export function installDevConsole(): void {
  const target = window as unknown as { __conductor?: ConductorDevHandle };
  if (target.__conductor) {
    return;
  }
  target.__conductor = {
    stores: {
      servers: useServersStore,
      draft: useDraftStore,
      timeline: useTimelineStore,
      instanceUi: useInstanceUiStore,
      terminalSessions: useTerminalSessionsStore,
    },
    queryClient,
    actions: { initServers, selectActiveServer },
    api: { fetchHealth, sessions: sessionsApi },
    ws: { subscribeSession, kickChannel },
    storage: { loadServers, loadActiveServerId, loadRecentWorkdirs },
  };
}
