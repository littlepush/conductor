





//








//








import { useFileViewerStore } from "../stores/fileViewer";
import { useOpenedSessionsStore } from "../stores/openedSessions";
import { useServersStore } from "../stores/servers";
import { useSessionInstancesStore, type SessionInstanceRef } from "../stores/sessionInstances";


export interface RouteLocation {
  pathname: string;
  search: string;
}

const SESSION_PATH = /^\/session\/([^/]+)$/;





export function syncSessionRoute(location: RouteLocation): boolean {
  const match = SESSION_PATH.exec(location.pathname);
  if (!match) {
    return false;
  }
  const sessionId = decodeURIComponent(match[1]);
  const servers = useServersStore.getState();
  const serverId =
    new URLSearchParams(location.search).get("server") ?? servers.activeServerId;

  if (!serverId || !servers.servers.some((item) => item.id === serverId)) {
    return false;
  }
  const ref: SessionInstanceRef = { serverId, sessionId };
  const evicted = useSessionInstancesStore.getState().touch(ref);



  useOpenedSessionsStore.getState().register(serverId, sessionId);
  if (evicted) {


    const target = useFileViewerStore.getState().target;
    if (
      target &&
      target.serverId === evicted.serverId &&
      target.sessionId === evicted.sessionId
    ) {
      useFileViewerStore.getState().close();
    }
  }
  servers.setActiveServer(serverId);
  return true;
}








export function sessionRouteWithServerParam(location: RouteLocation): string | null {
  const match = SESSION_PATH.exec(location.pathname);
  if (!match) {
    return null;
  }
  const search = new URLSearchParams(location.search);
  if (search.get("server")) {
    return null;
  }
  const servers = useServersStore.getState();
  if (!servers.activeServerId || !servers.servers.some((item) => item.id === servers.activeServerId)) {

    return null;
  }
  search.set("server", servers.activeServerId);
  return `${location.pathname}?${search.toString()}`;
}


export function currentRouteLocation(): RouteLocation {
  const raw = window.location.hash.replace(/^#/, "");
  const queryAt = raw.indexOf("?");
  if (queryAt < 0) {
    return { pathname: raw || "/", search: "" };
  }
  return { pathname: raw.slice(0, queryAt), search: raw.slice(queryAt) };
}






export function installSessionRouteSync(router: {
  subscribe: (listener: (args: { location: RouteLocation }) => void) => () => void;
  navigate: (to: string, options?: { replace?: boolean }) => unknown;
}): void {
  const normalize = (location: RouteLocation) => {
    const target = sessionRouteWithServerParam(location);
    if (target) {
      void router.navigate(target, { replace: true });
    }
  };
  syncSessionRoute(currentRouteLocation());
  normalize(currentRouteLocation());
  router.subscribe(({ location }) => {
    syncSessionRoute(location);
    normalize(location);
  });
}
