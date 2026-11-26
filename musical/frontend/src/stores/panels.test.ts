




import { beforeEach, describe, expect, it } from "vitest";

import { loadPanelStates, savePanelStates } from "../lib/storage/panels";
import { initPanels, selectPanels, usePanelsStore } from "./panels";

describe("panels store", () => {
  beforeEach(() => {
    localStorage.clear();
    usePanelsStore.setState({ byServer: {} });
  });

  it("expands the sidebar by default", () => {
    expect(selectPanels(usePanelsStore.getState(), "srv_a")).toEqual({
      sidebarCollapsed: false,
    });
  });

  it("persists sidebar collapse state separately for each server", () => {
    usePanelsStore.getState().toggleSidebar("srv_a");
    expect(selectPanels(usePanelsStore.getState(), "srv_a").sidebarCollapsed).toBe(true);

    expect(selectPanels(usePanelsStore.getState(), "srv_b").sidebarCollapsed).toBe(false);

    const stored = loadPanelStates();
    expect(stored).toHaveLength(1);
    expect(stored[0]).toMatchObject({ serverId: "srv_a", sidebarCollapsed: true });
  });

  it("restores panel state from local storage", () => {
    savePanelStates([{ serverId: "srv_x", sidebarCollapsed: true }]);
    initPanels();
    expect(selectPanels(usePanelsStore.getState(), "srv_x")).toEqual({
      sidebarCollapsed: true,
    });
  });

  it("old inspectorCollapsed / terminalOpen: read ignore", () => {

    localStorage.setItem(
      "conductor.panels",
      JSON.stringify({
        version: 1,
        items: [{ serverId: "srv_old", sidebarCollapsed: true, inspectorCollapsed: true, terminalOpen: true }],
      }),
    );
    initPanels();

    expect(selectPanels(usePanelsStore.getState(), "srv_old")).toEqual({
      sidebarCollapsed: true,
    });

    usePanelsStore.getState().toggleSidebar("srv_old");
    const stored = loadPanelStates();
    expect(stored[0]).toMatchObject({ serverId: "srv_old", sidebarCollapsed: false });
    expect("inspectorCollapsed" in stored[0]).toBe(false);
    expect("terminalOpen" in stored[0]).toBe(false);
  });
});
