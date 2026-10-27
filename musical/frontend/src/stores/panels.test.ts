// panels store（S2 面板折叠记忆）：按服务器读写、整存整取持久化、旧数据缺 terminalOpen 兜底。

import { beforeEach, describe, expect, it } from "vitest";

import { loadPanelStates, savePanelStates } from "../lib/storage/panels";
import { initPanels, selectPanels, usePanelsStore } from "./panels";

describe("panels store", () => {
  beforeEach(() => {
    localStorage.clear();
    usePanelsStore.setState({ byServer: {} });
  });

  it("缺省全展开、终端关", () => {
    expect(selectPanels(usePanelsStore.getState(), "srv_a")).toEqual({
      sidebarCollapsed: false,
      inspectorCollapsed: false,
      terminalOpen: false,
    });
  });

  it("折叠切换按服务器隔离并持久化", () => {
    usePanelsStore.getState().toggleSidebar("srv_a");
    usePanelsStore.getState().toggleTerminal("srv_a");
    expect(selectPanels(usePanelsStore.getState(), "srv_a")).toEqual({
      sidebarCollapsed: true,
      inspectorCollapsed: false,
      terminalOpen: true,
    });
    // 另一台不受影响
    expect(selectPanels(usePanelsStore.getState(), "srv_b").sidebarCollapsed).toBe(false);
    // 持久化到 conductor.panels（版本信封）
    const stored = loadPanelStates();
    expect(stored).toHaveLength(1);
    expect(stored[0]).toMatchObject({ serverId: "srv_a", sidebarCollapsed: true, terminalOpen: true });
  });

  it("initPanels 读回本地存储", () => {
    savePanelStates([
      { serverId: "srv_x", sidebarCollapsed: true, inspectorCollapsed: true, terminalOpen: false },
    ]);
    initPanels();
    expect(selectPanels(usePanelsStore.getState(), "srv_x")).toEqual({
      sidebarCollapsed: true,
      inspectorCollapsed: true,
      terminalOpen: false,
    });
  });

  it("旧数据缺 terminalOpen 字段 → 兜底 false", () => {
    // 模拟 U5 之前写入的旧信封（无 terminalOpen）
    localStorage.setItem(
      "conductor.panels",
      JSON.stringify({
        version: 1,
        items: [{ serverId: "srv_old", sidebarCollapsed: true, inspectorCollapsed: false }],
      }),
    );
    initPanels();
    expect(selectPanels(usePanelsStore.getState(), "srv_old")).toEqual({
      sidebarCollapsed: true,
      inspectorCollapsed: false,
      terminalOpen: false,
    });
  });
});
