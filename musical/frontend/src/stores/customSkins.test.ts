import { beforeEach, describe, expect, it, vi } from "vitest";

import type { CustomSkin } from "../lib/api/customSkins";
import type { ServerEntry } from "../lib/api/types";

import { reconcileCustomSkinSelection, useCustomSkinsStore } from "./customSkins";
import { useUiStore } from "./ui";






vi.mock("./servers", () => {
  const server: ServerEntry = {
    id: "srv_1",
    name: "LOCAL",
    baseUrl: "http://127.0.0.1:4099",
    auth: { type: "none" },
    createdAt: "2026-11-11T00:00:00.000Z",
  };
  return {
    selectActiveServer: () => server,
    useServersStore: {
      getState: () => ({ servers: [server], activeServerId: server.id }),
      subscribe: () => () => undefined,
    },
  };
});

const CUSTOM_SKIN: CustomSkin = {
  id: "skin_test_1",
  name: "Test Skin",
  base_skin: null,
  colors: {
    "bg-base": "#111111",
    "bg-panel": "#222222",
    "bg-elevated": "#333333",
    "bg-inset": "#0a0a0a",
    "border-subtle": "#444444",
    "border-strong": "#555555",
    "text-primary": "#eeeeee",
    "text-secondary": "#999999",
    "text-dim": "#666666",
    accent: "#61afef",
    "accent-soft": "#26344a",
    ok: "#98c379",
    warn: "#e5c07b",
    err: "#e06c75",
    "err-soft": "#e06c751f",
    info: "#c678dd",
  },
  created_at: "2026-11-11T00:00:00.000Z",
  updated_at: "2026-11-11T00:00:00.000Z",
};

describe("reconcileCustomSkinSelection", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.removeAttribute("data-skin");
    document.getElementById("conductor-custom-skins")?.remove();
    useCustomSkinsStore.setState({ byServer: {} });
    useUiStore.setState({ skin: "terminal", inspectorCollapsed: false });
  });

  it("select during when directly", () => {
    useUiStore.setState({ skin: "phantom" });
    reconcileCustomSkinSelection();
    expect(useUiStore.getState().skin).toBe("phantom");
  });

  it("select during keep leave unchanged", () => {
    useUiStore.setState({ skin: CUSTOM_SKIN.id });
    document.documentElement.dataset.skin = CUSTOM_SKIN.id;
    useCustomSkinsStore.setState({ byServer: { srv_1: [CUSTOM_SKIN] } });
    reconcileCustomSkinSelection();
    expect(useUiStore.getState().skin).toBe(CUSTOM_SKIN.id);
    expect(document.documentElement.dataset.skin).toBe(CUSTOM_SKIN.id);
  });

  it("select during data-skin (during)", () => {
    useUiStore.setState({ skin: CUSTOM_SKIN.id });
    document.documentElement.dataset.skin = "terminal";
    useCustomSkinsStore.setState({ byServer: { srv_1: [CUSTOM_SKIN] } });
    reconcileCustomSkinSelection();
    expect(useUiStore.getState().skin).toBe(CUSTOM_SKIN.id);
    expect(document.documentElement.dataset.skin).toBe(CUSTOM_SKIN.id);

    const envelope = JSON.parse(localStorage.getItem("conductor.skin.custom") ?? "null") as {
      item: { id: string };
    } | null;
    expect(envelope?.item.id).toBe(CUSTOM_SKIN.id);
  });

  it("select during (/ replace server): fall back terminal", () => {
    useUiStore.setState({ skin: CUSTOM_SKIN.id });
    document.documentElement.dataset.skin = CUSTOM_SKIN.id;
    localStorage.setItem("conductor.skin.custom", JSON.stringify({ version: 1, item: CUSTOM_SKIN }));
    useCustomSkinsStore.setState({ byServer: { srv_1: [] } });
    reconcileCustomSkinSelection();
    expect(useUiStore.getState().skin).toBe("terminal");
    expect(document.documentElement.dataset.skin).toBe("terminal");
    expect(localStorage.getItem("conductor.skin.custom")).toBeNull();
  });

  it("without list (server with): select during terminal", () => {
    useUiStore.setState({ skin: CUSTOM_SKIN.id });
    document.documentElement.dataset.skin = CUSTOM_SKIN.id;
    reconcileCustomSkinSelection();
    expect(useUiStore.getState().skin).toBe("terminal");
  });
});
