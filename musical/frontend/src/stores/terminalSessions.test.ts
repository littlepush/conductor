




import { beforeEach, describe, expect, it } from "vitest";

import { MAX_TERMINAL_SESSIONS, useTerminalSessionsStore } from "./terminalSessions";


function sessionIds(): string[] {
  return useTerminalSessionsStore.getState().sessions.map((inst) => inst.id);
}

describe("terminalSessions store()", () => {
  beforeEach(() => {
    useTerminalSessionsStore.setState({ open: false, sessions: [], activeId: null, counters: {} });
  });

  it("starts collapsed with no active terminals", () => {
    const state = useTerminalSessionsStore.getState();
    expect(state.open).toBe(false);
    expect(state.sessions).toEqual([]);
    expect(state.activeId).toBeNull();
  });

  it("ensure new create: 1 start", () => {
    useTerminalSessionsStore.getState().ensure("srv_a");
    expect(sessionIds()).toEqual(["srv_a#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#1");
  });

  it("ensure reuse: same server with instance only new create", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.create("srv_a");
    expect(sessionIds()).toEqual(["srv_a#1", "srv_a#2"]);
    useTerminalSessionsStore.getState().ensure("srv_a");
    expect(sessionIds()).toEqual(["srv_a#1", "srv_a#2"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#2");
  });

  it("ensure server: the server with new old server instance preserve", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.ensure("srv_b");
    expect(sessionIds()).toEqual(["srv_a#1", "srv_b#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_b#1");
  });

  it("create server", () => {
    const store = useTerminalSessionsStore.getState();
    store.create("srv_a");
    store.create("srv_a");
    useTerminalSessionsStore.getState().close("srv_a#2");
    expect(sessionIds()).toEqual(["srv_a#1"]);
    useTerminalSessionsStore.getState().create("srv_a");
    expect(sessionIds()).toEqual(["srv_a#1", "srv_a#3"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#3");
  });

  it("activate (LRU)", () => {
    const store = useTerminalSessionsStore.getState();
    store.create("srv_a");
    store.create("srv_a");
    store.create("srv_a");
    useTerminalSessionsStore.getState().activate("srv_a#1");
    expect(sessionIds()).toEqual(["srv_a#2", "srv_a#3", "srv_a#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#1");
  });

  it(`limits sessions to ${MAX_TERMINAL_SESSIONS}, evicts the least recently used entry, and returns the removed ID`, () => {
    const store = useTerminalSessionsStore.getState();
    store.create("srv_a");
    for (let i = 0; i < MAX_TERMINAL_SESSIONS - 1; i += 1) {
      useTerminalSessionsStore.getState().create("srv_b");
    }
    expect(sessionIds()).toHaveLength(MAX_TERMINAL_SESSIONS);
    const evicted = useTerminalSessionsStore.getState().create("srv_c");
    expect(evicted?.id).toBe("srv_a#1");
    expect(sessionIds()).toHaveLength(MAX_TERMINAL_SESSIONS);
    expect(sessionIds()[0]).toBe("srv_b#1");
  });

  it("ensure without evict (return null)", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    expect(useTerminalSessionsStore.getState().ensure("srv_b")).toBeNull();
  });

  it("does not (evict order LRU run)", () => {
    for (let i = 0; i < MAX_TERMINAL_SESSIONS; i += 1) {
      useTerminalSessionsStore.getState().create("srv_a");
    }
    useTerminalSessionsStore.getState().activate("srv_a#1");
    const evicted = useTerminalSessionsStore.getState().create("srv_b");
    expect(evicted?.id).toBe("srv_a#2");
    expect(sessionIds()).toContain("srv_a#1");
  });

  it("close only remove", () => {
    const store = useTerminalSessionsStore.getState();
    store.create("srv_a");
    store.create("srv_a");
    store.create("srv_b");
    useTerminalSessionsStore.getState().close("srv_a#1");
    expect(sessionIds()).toEqual(["srv_a#2", "srv_b#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_b#1");
  });

  it("close server", () => {
    const store = useTerminalSessionsStore.getState();
    store.create("srv_a");
    store.create("srv_b");
    store.create("srv_a");
    useTerminalSessionsStore.getState().close("srv_a#2");
    expect(sessionIds()).toEqual(["srv_b#1", "srv_a#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#1");
  });

  it("close same server last new create (panel current server with terminal)", () => {
    const store = useTerminalSessionsStore.getState();
    store.create("srv_a");
    store.create("srv_b");

    useTerminalSessionsStore.getState().activate("srv_a#1");
    useTerminalSessionsStore.getState().close("srv_a#1");
    expect(sessionIds()).toEqual(["srv_b#1", "srv_a#2"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#2");
  });

  it("setOpen(true) only open panel, (TerminalDock ensure current server)", () => {
    useTerminalSessionsStore.getState().setOpen(true);
    expect(useTerminalSessionsStore.getState().open).toBe(true);
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
  });

  it("setOpen(false) = heartbeat table and clear", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.ensure("srv_b");
    store.setOpen(true);
    store.setOpen(false);
    expect(useTerminalSessionsStore.getState().open).toBe(false);
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
    expect(useTerminalSessionsStore.getState().activeId).toBeNull();
  });

  it("hangupServer server other server preserve", () => {
    const store = useTerminalSessionsStore.getState();
    store.create("srv_a");
    store.create("srv_a");
    store.create("srv_b");
    useTerminalSessionsStore.getState().hangupServer("srv_a");
    expect(sessionIds()).toEqual(["srv_b#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_b#1");
  });

  it("hangupServer during of server is no-op", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    useTerminalSessionsStore.getState().hangupServer("srv_gone");
    expect(sessionIds()).toEqual(["srv_a#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#1");
  });

  it("hangupAll clear heartbeat table and (panel)", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.setOpen(true);
    useTerminalSessionsStore.getState().hangupAll();
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
    expect(useTerminalSessionsStore.getState().activeId).toBeNull();
    expect(useTerminalSessionsStore.getState().open).toBe(true);
  });
});
