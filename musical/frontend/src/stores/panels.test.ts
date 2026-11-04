// panels store（S2 面板折叠记忆）：只承载侧栏折叠（按服务器记忆）。
// 旧数据里的右栏折叠偏好（inspectorCollapsed）与终端开关（terminalOpen）
// 读取时均忽略、写回时不再携带；整存整取。
// 右栏折叠记忆已移到 ui store（conductor.inspectorCollapsed，全局唯一偏好）。

import { beforeEach, describe, expect, it } from "vitest";

import { loadPanelStates, savePanelStates } from "../lib/storage/panels";
import { initPanels, selectPanels, usePanelsStore } from "./panels";

describe("panels store", () => {
  beforeEach(() => {
    localStorage.clear();
    usePanelsStore.setState({ byServer: {} });
  });

  it("缺省侧栏展开", () => {
    expect(selectPanels(usePanelsStore.getState(), "srv_a")).toEqual({
      sidebarCollapsed: false,
    });
  });

  it("侧栏折叠切换按服务器隔离并持久化", () => {
    usePanelsStore.getState().toggleSidebar("srv_a");
    expect(selectPanels(usePanelsStore.getState(), "srv_a").sidebarCollapsed).toBe(true);
    // 另一台不受影响
    expect(selectPanels(usePanelsStore.getState(), "srv_b").sidebarCollapsed).toBe(false);
    // 持久化保存到 conductor.panels（版本外层结构）
    const stored = loadPanelStates();
    expect(stored).toHaveLength(1);
    expect(stored[0]).toMatchObject({ serverId: "srv_a", sidebarCollapsed: true });
  });

  it("initPanels 读回本地存储", () => {
    savePanelStates([{ serverId: "srv_x", sidebarCollapsed: true }]);
    initPanels();
    expect(selectPanels(usePanelsStore.getState(), "srv_x")).toEqual({
      sidebarCollapsed: true,
    });
  });

  it("旧数据含 inspectorCollapsed / terminalOpen：读取忽略、写回丢弃", () => {
    // 模拟旧版本写入的外层结构（右栏按服务器偏好 + 终端开关持久化时代的完整形态）
    localStorage.setItem(
      "conductor.panels",
      JSON.stringify({
        version: 1,
        items: [{ serverId: "srv_old", sidebarCollapsed: true, inspectorCollapsed: true, terminalOpen: true }],
      }),
    );
    initPanels();
    // 两个旧字段都不进内存，只剩侧栏折叠
    expect(selectPanels(usePanelsStore.getState(), "srv_old")).toEqual({
      sidebarCollapsed: true,
    });
    // 任意折叠动作触发整表写回：旧字段不再携带
    usePanelsStore.getState().toggleSidebar("srv_old");
    const stored = loadPanelStates();
    expect(stored[0]).toMatchObject({ serverId: "srv_old", sidebarCollapsed: false });
    expect("inspectorCollapsed" in stored[0]).toBe(false);
    expect("terminalOpen" in stored[0]).toBe(false);
  });
});
