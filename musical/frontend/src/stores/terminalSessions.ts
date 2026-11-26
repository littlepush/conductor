




//


//



//




//



import { create } from "zustand";



export const MAX_TERMINAL_SESSIONS = 8;


export interface TerminalInstanceRef {

  id: string;
  serverId: string;


  index: number;
}

interface TerminalSessionsState {

  open: boolean;

  sessions: TerminalInstanceRef[];

  activeId: string | null;

  counters: Record<string, number>;

  setOpen: (open: boolean) => void;






  ensure: (serverId: string) => TerminalInstanceRef | null;

  create: (serverId: string) => TerminalInstanceRef | null;

  activate: (id: string) => void;






  close: (id: string) => void;

  hangupServer: (serverId: string) => void;

  hangupAll: () => void;
}

export const useTerminalSessionsStore = create<TerminalSessionsState>((set, get) => {

  function spawn(serverId: string): { created: TerminalInstanceRef; evicted: TerminalInstanceRef | null } {
    const { sessions, counters } = get();
    const index = (counters[serverId] ?? 0) + 1;
    const created: TerminalInstanceRef = { id: `${serverId}#${index}`, serverId, index };
    const next = [...sessions, created];
    let evicted: TerminalInstanceRef | null = null;
    while (next.length > MAX_TERMINAL_SESSIONS) {
      evicted = next.shift() ?? null;
    }
    set({ sessions: next, counters: { ...counters, [serverId]: index } });
    return { created, evicted };
  }


  function touch(target: TerminalInstanceRef): void {
    const { sessions, activeId } = get();
    if (activeId === target.id && sessions[sessions.length - 1]?.id === target.id) {
      return;
    }
    set({
      sessions: [...sessions.filter((inst) => inst.id !== target.id), target],
      activeId: target.id,
    });
  }

  return {
    open: false,
    sessions: [],
    activeId: null,
    counters: {},

    setOpen: (open) => {

      set(open ? { open } : { open, sessions: [], activeId: null });
    },

    ensure: (serverId) => {
      const existing = [...get().sessions].reverse().find((inst) => inst.serverId === serverId);
      if (existing) {
        touch(existing);
        return null;
      }
      const { created, evicted } = spawn(serverId);
      set({ activeId: created.id });
      return evicted;
    },

    create: (serverId) => {
      const { created, evicted } = spawn(serverId);
      set({ activeId: created.id });
      return evicted;
    },

    activate: (id) => {
      const target = get().sessions.find((inst) => inst.id === id);
      if (target) {
        touch(target);
      }
    },

    close: (id) => {
      const { sessions, activeId } = get();
      const target = sessions.find((inst) => inst.id === id);
      if (!target) {
        return;
      }
      const rest = sessions.filter((inst) => inst.id !== id);
      if (id !== activeId) {
        set({ sessions: rest });
        return;
      }
      const sibling = [...rest].reverse().find((inst) => inst.serverId === target.serverId);
      if (sibling) {


        set({ sessions: [...rest.filter((inst) => inst.id !== sibling.id), sibling], activeId: sibling.id });
        return;
      }


      set({ sessions: rest });
      const { created } = spawn(target.serverId);
      set({ activeId: created.id });
    },

    hangupServer: (serverId) => {
      const { sessions, activeId } = get();
      const rest = sessions.filter((inst) => inst.serverId !== serverId);
      if (rest.length === sessions.length) {
        return;
      }


      const activeGone = activeId !== null && !rest.some((inst) => inst.id === activeId);
      set({
        sessions: rest,
        ...(activeGone ? { activeId: rest[rest.length - 1]?.id ?? null } : {}),
      });
    },

    hangupAll: () => {
      set({ sessions: [], activeId: null });
    },
  };
});
