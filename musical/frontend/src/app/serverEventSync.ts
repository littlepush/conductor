














//




import { queryClient, queryKeys } from "../lib/query";
import { subscribeServerEvents } from "../lib/ws/client";
import type { ServerListFrame } from "../lib/ws/frames";
import { refreshCustomSkinsFor } from "../stores/customSkins";
import { refreshOpenedSessionsFor, useOpenedSessionsStore } from "../stores/openedSessions";
import { selectActiveServer, useServersStore } from "../stores/servers";


const INVALIDATE_THROTTLE_MS = 2_000;


export function installServerEventSync(): () => void {
  const throttleTimers = new Map<string, number | null>();

  const invalidateSessionsSoon = (serverId: string): void => {
    if (throttleTimers.get(serverId) !== undefined && throttleTimers.get(serverId) !== null) {
      return;
    }
    throttleTimers.set(
      serverId,
      window.setTimeout(() => {
        throttleTimers.set(serverId, null);
        void queryClient.invalidateQueries({ queryKey: queryKeys.sessions(serverId) });
      }, INVALIDATE_THROTTLE_MS),
    );
  };

  const clearThrottle = (serverId: string): void => {
    const timer = throttleTimers.get(serverId);
    if (timer !== undefined && timer !== null) {
      window.clearTimeout(timer);
    }
    throttleTimers.delete(serverId);
  };


  const invalidateMetadataSoon = (serverId: string): void => {
    const key = `metadata:${serverId}`;
    if (throttleTimers.get(key) !== undefined && throttleTimers.get(key) !== null) {
      return;
    }
    throttleTimers.set(
      key,
      window.setTimeout(() => {
        throttleTimers.set(key, null);


        void queryClient.invalidateQueries({ queryKey: [serverId, "metadata"] });
      }, INVALIDATE_THROTTLE_MS),
    );
  };

  const handleEvent = (serverId: string, frame: ServerListFrame): void => {
    if (frame.frame === "sessions_changed") {
      if (frame.action === "deleted") {

        useOpenedSessionsStore.getState().dropLocal(serverId, frame.session_id);
      }
      invalidateSessionsSoon(serverId);
      return;
    }
    if (frame.frame === "custom_skins_changed") {


      void refreshCustomSkinsFor(serverId);
      return;
    }
    if (frame.frame === "providers_changed") {




      invalidateMetadataSoon(serverId);
      return;
    }
    if (frame.frame === "metadata_updated") {



      invalidateMetadataSoon(serverId);
      return;
    }


    void refreshOpenedSessionsFor(serverId);
    if (frame.action === "registered") {
      invalidateSessionsSoon(serverId);
    }
  };

  const server = selectActiveServer(useServersStore.getState());
  if (!server) {
    return () => undefined;
  }
  const serverId = server.id;
  const unsubscribe = subscribeServerEvents(
    server,
    (frame) => handleEvent(serverId, frame),
    () => {
      invalidateSessionsSoon(serverId);
      invalidateMetadataSoon(serverId);
      void refreshOpenedSessionsFor(serverId);
      void refreshCustomSkinsFor(serverId);
    },
  );
  return () => {
    unsubscribe();
    clearThrottle(serverId);
    clearThrottle(`metadata:${serverId}`);
  };
}
