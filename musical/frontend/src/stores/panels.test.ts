// panels store（S2 面板折叠记忆）：只持久化侧栏折叠；旧数据的右栏折叠偏好
// 读取兼容（作新实例折叠初值），旧终端开关字段（terminalOpen）读取忽略；
// 两者写回时均丢弃；整存整取。

import { beforeEach, describe, expect, it } from "vitest";

import { loadPanelStates, savePanelStates } from "../lib/storage/panels";
import { initPanels, selectPanels, usePanelsStore } from "./panels";

describe("panels store", () => {
  beforeEach(() => {
    localStorage.clear();
    usePanelsStore.setState({ byServer: {} });
  });

  it("缺省侧栏展开、无旧右栏偏好", () => {
    expect(selectPanels(usePanelsStore.getState(), "srv_a")).toEqual({
      sidebarCollapsed: false,
      inspectorCollapsed: false,
    });
  });

  it("侧栏折叠切换按服务器隔离并持久化（旧右栏偏好透传保留）", () => {
    usePanelsStore.getState().toggleSidebar("srv_a");
    expect(selectPanels(usePanelsStore.getState(), "srv_a").sidebarCollapsed).toBe(true);
    // 另一台不受影响
    expect(selectPanels(usePanelsStore.getState(), "srv_b").sidebarCollapsed).toBe(false);
    // 持久化保存到 conductor.panels（版本外层结构）；无旧右栏偏好的条目按 false 透传
    const stored = loadPanelStates();
    expect(stored).toHaveLength(1);
    expect(stored[0]).toMatchObject({ serverId: "srv_a", sidebarCollapsed: true, inspectorCollapsed: false });
  });

  it("initPanels 读回本地存储（含旧右栏折叠偏好作初值）", () => {
    savePanelStates([
      { serverId: "srv_x", sidebarCollapsed: true, inspectorCollapsed: true },
    ]);
    initPanels();
    expect(selectPanels(usePanelsStore.getState(), "srv_x")).toEqual({
      sidebarCollapsed: true,
      inspectorCollapsed: true,
    });
  });

  it("旧数据含 inspectorCollapsed / terminalOpen：右栏偏好读取兼容并透传保留，终端字段忽略丢弃", () => {
    // 模拟阶段 3 之前写入的旧外层结构（终端开关按服务器持久化时代的完整形态）
    localStorage.setItem(
      "conductor.panels",
      JSON.stringify({
        version: 1,
        items: [{ serverId: "srv_old", sidebarCollapsed: true, inspectorCollapsed: true, terminalOpen: true }],
      }),
    );
    initPanels();
    // 旧右栏偏好可读（新实例折叠初值）；terminalOpen 不再进内存
    expect(selectPanels(usePanelsStore.getState(), "srv_old")).toEqual({
      sidebarCollapsed: true,
      inspectorCollapsed: true,
    });
    // 任意折叠动作触发整表写回：右栏偏好透传保留（修订说明见方案 §4.6），
    // terminalOpen 不再携带
    usePanelsStore.getState().toggleSidebar("srv_old");
    const stored = loadPanelStates();
    expect(stored[0]).toMatchObject({
      serverId: "srv_old",
      sidebarCollapsed: false,
      inspectorCollapsed: true,
    });
    expect("terminalOpen" in stored[0]).toBe(false);
  });
});
