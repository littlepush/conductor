// terminalSessions store（终端按实例保活，多实例 2026-11-06）：ensure 保底 /
// create 追加同服务器多实例（local #N 编号单调不复用）/ activate 移位 LRU /
// close 挂断单个（关最后一个原地重启）/ 上限淘汰最久未用 /
// setOpen(false) 全挂断 / hangupServer 删除联动。

import { beforeEach, describe, expect, it } from "vitest";

import { MAX_TERMINAL_SESSIONS, useTerminalSessionsStore } from "./terminalSessions";

/** 便捷断言：当前保活表的实例 id 列表（LRU 顺序）。 */
function sessionIds(): string[] {
  return useTerminalSessionsStore.getState().sessions.map((inst) => inst.id);
}

describe("terminalSessions store（多终端实例）", () => {
  beforeEach(() => {
    useTerminalSessionsStore.setState({ open: false, sessions: [], activeId: null, counters: {} });
  });

  it("缺省收起、无活着的终端", () => {
    const state = useTerminalSessionsStore.getState();
    expect(state.open).toBe(false);
    expect(state.sessions).toEqual([]);
    expect(state.activeId).toBeNull();
  });

  it("ensure 新建：追加到表尾并激活，编号从 1 起", () => {
    useTerminalSessionsStore.getState().ensure("srv_a");
    expect(sessionIds()).toEqual(["srv_a#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#1");
  });

  it("ensure 复用：同服务器已有实例只激活最近的一个，不新建", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.create("srv_a");
    expect(sessionIds()).toEqual(["srv_a#1", "srv_a#2"]);
    useTerminalSessionsStore.getState().ensure("srv_a");
    expect(sessionIds()).toEqual(["srv_a#1", "srv_a#2"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#2");
  });

  it("ensure 另一台服务器：该服务器没有实例则新建并激活，旧服务器实例保留", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.ensure("srv_b");
    expect(sessionIds()).toEqual(["srv_a#1", "srv_b#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_b#1");
  });

  it("create 追加同服务器实例并激活；编号单调递增，挂断不回收", () => {
    const store = useTerminalSessionsStore.getState();
    store.create("srv_a");
    store.create("srv_a");
    useTerminalSessionsStore.getState().close("srv_a#2"); // 关激活实例，回落到 #1
    expect(sessionIds()).toEqual(["srv_a#1"]);
    useTerminalSessionsStore.getState().create("srv_a");
    expect(sessionIds()).toEqual(["srv_a#1", "srv_a#3"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#3");
  });

  it("activate 点页签：激活并移到表尾（LRU 保护）", () => {
    const store = useTerminalSessionsStore.getState();
    store.create("srv_a");
    store.create("srv_a");
    store.create("srv_a");
    useTerminalSessionsStore.getState().activate("srv_a#1");
    expect(sessionIds()).toEqual(["srv_a#2", "srv_a#3", "srv_a#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#1");
  });

  it(`上限 ${MAX_TERMINAL_SESSIONS}：新建超出上限挂断最久未用的（表首），返回被淘汰实例`, () => {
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

  it("上限内 ensure 无淘汰（返回 null）", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    expect(useTerminalSessionsStore.getState().ensure("srv_b")).toBeNull();
  });

  it("刚激活的实例不会被淘汰（淘汰顺序跟 LRU 走）", () => {
    for (let i = 0; i < MAX_TERMINAL_SESSIONS; i += 1) {
      useTerminalSessionsStore.getState().create("srv_a");
    }
    useTerminalSessionsStore.getState().activate("srv_a#1"); // #1 变最近使用
    const evicted = useTerminalSessionsStore.getState().create("srv_b");
    expect(evicted?.id).toBe("srv_a#2");
    expect(sessionIds()).toContain("srv_a#1");
  });

  it("close 非激活实例：只移除，激活项不变", () => {
    const store = useTerminalSessionsStore.getState();
    store.create("srv_a");
    store.create("srv_a");
    store.create("srv_b");
    useTerminalSessionsStore.getState().close("srv_a#1");
    expect(sessionIds()).toEqual(["srv_a#2", "srv_b#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_b#1");
  });

  it("close 激活实例：激活同服务器最近的剩余实例并移到表尾", () => {
    const store = useTerminalSessionsStore.getState();
    store.create("srv_a");
    store.create("srv_b");
    store.create("srv_a");
    useTerminalSessionsStore.getState().close("srv_a#2");
    expect(sessionIds()).toEqual(["srv_b#1", "srv_a#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#1");
  });

  it("close 同服务器最后一个实例：原地新建（面板开着当前服务器必有终端）", () => {
    const store = useTerminalSessionsStore.getState();
    store.create("srv_a");
    store.create("srv_b");
    // 激活 srv_a#1 后关掉它：srv_a 没有剩余实例 → 原地新建 srv_a#2 并激活
    useTerminalSessionsStore.getState().activate("srv_a#1");
    useTerminalSessionsStore.getState().close("srv_a#1");
    expect(sessionIds()).toEqual(["srv_b#1", "srv_a#2"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#2");
  });

  it("setOpen(true) 只开面板，不建终端（终端由 TerminalDock ensure 当前服务器）", () => {
    useTerminalSessionsStore.getState().setOpen(true);
    expect(useTerminalSessionsStore.getState().open).toBe(true);
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
  });

  it("setOpen(false) = 收起全挂断：开合复位、保活表与激活项清空", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.ensure("srv_b");
    store.setOpen(true);
    store.setOpen(false);
    expect(useTerminalSessionsStore.getState().open).toBe(false);
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
    expect(useTerminalSessionsStore.getState().activeId).toBeNull();
  });

  it("hangupServer 挂断该服务器全部实例，其他服务器保留", () => {
    const store = useTerminalSessionsStore.getState();
    store.create("srv_a");
    store.create("srv_a");
    store.create("srv_b");
    useTerminalSessionsStore.getState().hangupServer("srv_a");
    expect(sessionIds()).toEqual(["srv_b#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_b#1");
  });

  it("hangupServer 对不在表中的服务器是 no-op", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    useTerminalSessionsStore.getState().hangupServer("srv_gone");
    expect(sessionIds()).toEqual(["srv_a#1"]);
    expect(useTerminalSessionsStore.getState().activeId).toBe("srv_a#1");
  });

  it("hangupAll 清空保活表与激活项（面板开合不变）", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.setOpen(true);
    useTerminalSessionsStore.getState().hangupAll();
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
    expect(useTerminalSessionsStore.getState().activeId).toBeNull();
    expect(useTerminalSessionsStore.getState().open).toBe(true);
  });
});
