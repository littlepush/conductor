




//













//




import { create } from "zustand";


export interface SessionInstanceRef {
  serverId: string;
  sessionId: string;
}


export const MAX_SESSION_INSTANCES = 8;

interface SessionInstancesState {

  instances: SessionInstanceRef[];





  touch: (ref: SessionInstanceRef) => SessionInstanceRef | null;

  evict: (ref: SessionInstanceRef) => void;




  nextActivate: (excluding: SessionInstanceRef) => SessionInstanceRef | null;
}

function instanceKey(ref: SessionInstanceRef): string {
  return `${ref.serverId}/${ref.sessionId}`;
}

export const useSessionInstancesStore = create<SessionInstancesState>((set, get) => ({
  instances: [],

  touch: (ref) => {
    const key = instanceKey(ref);
    const rest = get().instances.filter((item) => instanceKey(item) !== key);
    const next = [...rest, ref];
    let evicted: SessionInstanceRef | null = null;
    while (next.length > MAX_SESSION_INSTANCES) {
      evicted = next.shift() ?? null;
    }
    set({ instances: next });
    return evicted;
  },

  evict: (ref) => {
    const key = instanceKey(ref);
    set({ instances: get().instances.filter((item) => instanceKey(item) !== key) });
  },

  nextActivate: (excluding) => {
    const key = instanceKey(excluding);
    const rest = get().instances.filter((item) => instanceKey(item) !== key);
    return rest[rest.length - 1] ?? null;
  },
}));
