// terminalSessions store（终端按服务器保活，方案 §4.7）：ensure 新建 / 复用移位 /
// 上限 3 淘汰最久未用；setOpen(false) 全挂断；hangupServer 删除联动。

import { beforeEach, describe, expect, it } from "vitest";

import { MAX_TERMINAL_SESSIONS, useTerminalSessionsStore } from "./terminalSessions";

describe("terminalSessions store", () => {
  beforeEach(() => {
    useTerminalSessionsStore.setState({ open: false, sessions: [] });
  });

  it("缺省收起、无活着的终端", () => {
    const state = useTerminalSessionsStore.getState();
    expect(state.open).toBe(false);
    expect(state.sessions).toEqual([]);
  });

  it("ensure 新建：追加到表尾", () => {
    useTerminalSessionsStore.getState().ensure("srv_a");
    useTerminalSessionsStore.getState().ensure("srv_b");
    expect(useTerminalSessionsStore.getState().sessions).toEqual(["srv_a", "srv_b"]);
  });

  it("ensure 复用：已在表内只移到表尾（纯显隐，不重建）", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.ensure("srv_b");
    store.ensure("srv_a"); // 复用 A：移到表尾
    expect(useTerminalSessionsStore.getState().sessions).toEqual(["srv_b", "srv_a"]);
  });

  it(`上限 ${MAX_TERMINAL_SESSIONS}：ensure 第 4 台挂断最久未用的（表首），返回被淘汰者`, () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.ensure("srv_b");
    store.ensure("srv_c");
    const evicted = useTerminalSessionsStore.getState().ensure("srv_d");
    expect(evicted).toBe("srv_a");
    expect(useTerminalSessionsStore.getState().sessions).toEqual(["srv_b", "srv_c", "srv_d"]);
  });

  it("上限内 ensure 无淘汰（返回 null）", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    expect(useTerminalSessionsStore.getState().ensure("srv_b")).toBeNull();
  });

  it("复用移位后淘汰顺序跟着走（刚看过的不会被卸）", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.ensure("srv_b");
    store.ensure("srv_c");
    store.ensure("srv_a"); // A 变最近使用
    const evicted = useTerminalSessionsStore.getState().ensure("srv_d");
    expect(evicted).toBe("srv_b");
    expect(useTerminalSessionsStore.getState().sessions).toEqual(["srv_c", "srv_a", "srv_d"]);
  });

  it("setOpen(true) 只开面板，不建终端（终端由 TerminalDock ensure 当前服务器）", () => {
    useTerminalSessionsStore.getState().setOpen(true);
    expect(useTerminalSessionsStore.getState().open).toBe(true);
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
  });

  it("setOpen(false) = 收起全挂断：开合复位、保活表清空", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.ensure("srv_b");
    store.setOpen(true);
    store.setOpen(false);
    expect(useTerminalSessionsStore.getState().open).toBe(false);
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
  });

  it("hangupServer 只挂断指定的一台", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.ensure("srv_b");
    store.ensure("srv_c");
    useTerminalSessionsStore.getState().hangupServer("srv_b");
    expect(useTerminalSessionsStore.getState().sessions).toEqual(["srv_a", "srv_c"]);
  });

  it("hangupServer 对不在表中的服务器是 no-op", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    useTerminalSessionsStore.getState().hangupServer("srv_gone");
    expect(useTerminalSessionsStore.getState().sessions).toEqual(["srv_a"]);
  });

  it("hangupAll 清空保活表（面板开合不变）", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.setOpen(true);
    useTerminalSessionsStore.getState().hangupAll();
    expect(useTerminalSessionsStore.getState().sessions).toEqual([]);
    expect(useTerminalSessionsStore.getState().open).toBe(true);
  });
});
