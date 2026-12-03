




//




import { useDraftStore } from "../../stores/draft";
import { useFileViewerStore } from "../../stores/fileViewer";
import { useOpenedSessionsStore } from "../../stores/openedSessions";
import { useServersStore } from "../../stores/servers";
import { useSessionInstancesStore, type SessionInstanceRef } from "../../stores/sessionInstances";





export type CloseNavigate = (to: string) => void;


export interface CurrentInstanceRef {
  serverId: string;
  sessionId: string;
}


export function currentInstanceFromLocation(location: {
  pathname: string;
  search: string;
}): CurrentInstanceRef | null {
  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  if (!match) {
    return null;
  }
  const serverId = useServersStore.getState().activeServerId;
  return serverId ? { serverId, sessionId: decodeURIComponent(match[1]) } : null;
}


function purgeInstance(ref: SessionInstanceRef): void {
  useDraftStore.getState().clearDraft(ref.sessionId);

  const target = useFileViewerStore.getState().target;
  if (target && target.serverId === ref.serverId && target.sessionId === ref.sessionId) {
    useFileViewerStore.getState().close();
  }
  useSessionInstancesStore.getState().evict(ref);


  useOpenedSessionsStore.getState().remove(ref.serverId, ref.sessionId);
}

function navigateToNext(excluding: SessionInstanceRef, navigate: CloseNavigate): void {
  const next = useSessionInstancesStore.getState().nextActivate(excluding);
  if (next) {
    navigate(`/session/${encodeURIComponent(next.sessionId)}`);
  } else {
    navigate("/");
  }
}


export function closeInstance(
  ref: SessionInstanceRef,
  current: CurrentInstanceRef | null,
  navigate: CloseNavigate,
): void {
  const wasCurrent =
    current !== null && current.serverId === ref.serverId && current.sessionId === ref.sessionId;
  purgeInstance(ref);
  if (wasCurrent) {
    navigateToNext(ref, navigate);
  }
}
