// panels store（S2 面板折叠记忆）：只持久化侧栏折叠 + 终端开关；旧数据的
// 右栏折叠偏好读取兼容（作新实例折叠初值），写回时丢弃；整存整取。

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

  it("侧栏折叠切换按服务器隔离并持久化（写回不含右栏折叠字段）", () => {
    usePanelsStore.getState().toggleSidebar("srv_a");
    expect(selectPanels(usePanelsStore.getState(), "srv_a").sidebarCollapsed).toBe(true);
    // 另一台不受影响
    expect(selectPanels(usePanelsStore.getState(), "srv_b").sidebarCollapsed).toBe(false);
    // 持久化保存到 conductor.panels（版本外层结构）
    const stored = loadPanelStates();
    expect(stored).toHaveLength(1);
    expect(stored[0]).toMatchObject({ serverId: "srv_a", sidebarCollapsed: true });
    expect(stored[0].inspectorCollapsed).toBeUndefined();
  });

  it("终端开关仍持久化（阶段 3 才移除）", () => {
    usePanelsStore.getState().toggleTerminal("srv_a");
    expect(selectPanels(usePanelsStore.getState(), "srv_a").terminalOpen).toBe(true);
    const stored = loadPanelStates();
    expect(stored[0]).toMatchObject({ serverId: "srv_a", terminalOpen: true });
  });

  it("initPanels 读回本地存储（含旧右栏折叠偏好作初值）", () => {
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

  it("旧数据含 inspectorCollapsed / 缺 terminalOpen：读取兼容，写回丢弃右栏字段", () => {
    // 模拟方案落地前写入的旧外层结构（右栏折叠按服务器记忆时代的完整形态）
    localStorage.setItem(
      "conductor.panels",
      JSON.stringify({
        version: 1,
        items: [{ serverId: "srv_old", sidebarCollapsed: true, inspectorCollapsed: true }],
      }),
    );
    initPanels();
    // 旧右栏偏好可读（新实例折叠初值），terminalOpen 缺省按 false
    expect(selectPanels(usePanelsStore.getState(), "srv_old")).toEqual({
      sidebarCollapsed: true,
      inspectorCollapsed: true,
      terminalOpen: false,
    });
    // 任意折叠动作触发整表写回：右栏字段不再写回，自然消失
    usePanelsStore.getState().toggleSidebar("srv_old");
    const stored = loadPanelStates();
    expect(stored[0]).toMatchObject({ serverId: "srv_old", sidebarCollapsed: false });
    expect(stored[0].inspectorCollapsed).toBeUndefined();
    expect(stored[0].terminalOpen).toBe(false);
  });
});
