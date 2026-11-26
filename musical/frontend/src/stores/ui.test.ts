import { beforeEach, describe, expect, it } from "vitest";

import { INSPECTOR_COLLAPSED_KEY, SKIN_CUSTOM_KEY } from "../lib/storage/keys";
import { applySkin, initUiPrefs, isBuiltInSkin, isCustomSkinId, SKIN_STORAGE_KEY, useUiStore } from "./ui";





const CUSTOM_SKIN = {
  id: "skin_test_1",
  name: "Test Skin",
  base_skin: "terminal",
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

describe("ui store", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.removeAttribute("data-skin");
    document.getElementById("conductor-custom-skins")?.remove();
    useUiStore.setState({ skin: "terminal", inspectorCollapsed: false });
  });

  it("and skin_ before id", () => {
    expect(isBuiltInSkin("terminal")).toBe(true);
    expect(isBuiltInSkin("skin_abc")).toBe(false);
    expect(isCustomSkinId("skin_abc")).toBe(true);
    expect(isCustomSkinId("terminal")).toBe(false);
  });

  it("default terminal +", () => {
    initUiPrefs();
    expect(document.documentElement.dataset.skin).toBe("terminal");
    expect(useUiStore.getState().skin).toBe("terminal");
    expect(useUiStore.getState().inspectorCollapsed).toBe(false);
  });

  it("setBuiltInSkin write data-skin and localStorage", () => {
    localStorage.setItem(SKIN_CUSTOM_KEY, JSON.stringify({ version: 1, item: CUSTOM_SKIN }));
    useUiStore.getState().setBuiltInSkin("phantom");
    expect(document.documentElement.dataset.skin).toBe("phantom");
    expect(localStorage.getItem(SKIN_STORAGE_KEY)).toBe("phantom");
    expect(localStorage.getItem(SKIN_CUSTOM_KEY)).toBeNull();
    expect(useUiStore.getState().skin).toBe("phantom");
  });

  it("setCustomSkin stores the custom skin ID and applies it to data-skin", () => {
    useUiStore.getState().setCustomSkin(CUSTOM_SKIN);
    expect(document.documentElement.dataset.skin).toBe(CUSTOM_SKIN.id);
    expect(localStorage.getItem(SKIN_STORAGE_KEY)).toBe(CUSTOM_SKIN.id);
    const envelope = JSON.parse(localStorage.getItem(SKIN_CUSTOM_KEY) ?? "null") as {
      version: number;
      item: { id: string };
    } | null;
    expect(envelope?.version).toBe(1);
    expect(envelope?.item.id).toBe(CUSTOM_SKIN.id);
    expect(useUiStore.getState().skin).toBe(CUSTOM_SKIN.id);
  });

  it("fallbackToDefaultSkin fall back terminal", () => {
    useUiStore.getState().setCustomSkin(CUSTOM_SKIN);
    useUiStore.getState().fallbackToDefaultSkin();
    expect(document.documentElement.dataset.skin).toBe("terminal");
    expect(localStorage.getItem(SKIN_STORAGE_KEY)).toBe("terminal");
    expect(localStorage.getItem(SKIN_CUSTOM_KEY)).toBeNull();
    expect(useUiStore.getState().skin).toBe("terminal");
  });

  it("setInspectorCollapsed write state and localStorage", () => {
    useUiStore.getState().setInspectorCollapsed(true);
    expect(useUiStore.getState().inspectorCollapsed).toBe(true);
    expect(localStorage.getItem(INSPECTOR_COLLAPSED_KEY)).toBe("true");
    useUiStore.getState().setInspectorCollapsed(false);
    expect(useUiStore.getState().inspectorCollapsed).toBe(false);
    expect(localStorage.getItem(INSPECTOR_COLLAPSED_KEY)).toBe("false");
  });

  it("initUiPrefs from localStorage restore ()", () => {
    localStorage.setItem(SKIN_STORAGE_KEY, "paper");
    localStorage.setItem(INSPECTOR_COLLAPSED_KEY, "true");
    initUiPrefs();
    expect(useUiStore.getState().skin).toBe("paper");
    expect(useUiStore.getState().inspectorCollapsed).toBe(true);
  });

  it("initUiPrefs restore select during during when (data-skin = id)", () => {
    localStorage.setItem(SKIN_STORAGE_KEY, CUSTOM_SKIN.id);
    localStorage.setItem(SKIN_CUSTOM_KEY, JSON.stringify({ version: 1, item: CUSTOM_SKIN }));
    initUiPrefs();
    expect(useUiStore.getState().skin).toBe(CUSTOM_SKIN.id);
    expect(document.documentElement.dataset.skin).toBe(CUSTOM_SKIN.id);

    const style = document.getElementById("conductor-custom-skins");
    expect(style?.textContent).toContain(`[data-skin="${CUSTOM_SKIN.id}"]`);
    expect(style?.textContent).toContain("--bg-base: #111111");
  });

  it("initUiPrefs during: follow terminal render, select during", () => {
    localStorage.setItem(SKIN_STORAGE_KEY, CUSTOM_SKIN.id);
    initUiPrefs();
    expect(useUiStore.getState().skin).toBe(CUSTOM_SKIN.id);
    expect(document.documentElement.dataset.skin).toBe("terminal");
  });

  it("initUiPrefs when fall back default", () => {
    localStorage.setItem(SKIN_STORAGE_KEY, "not-a-skin");
    localStorage.setItem(INSPECTOR_COLLAPSED_KEY, "yes");
    initUiPrefs();
    expect(useUiStore.getState().skin).toBe("terminal");

    expect(useUiStore.getState().inspectorCollapsed).toBe(false);
  });

  it("initUiPrefs id and select during follow terminal render", () => {
    localStorage.setItem(SKIN_STORAGE_KEY, "skin_other");
    localStorage.setItem(SKIN_CUSTOM_KEY, JSON.stringify({ version: 1, item: CUSTOM_SKIN }));
    initUiPrefs();
    expect(document.documentElement.dataset.skin).toBe("terminal");
    expect(useUiStore.getState().skin).toBe("skin_other");
  });

  it("applySkin directly (before call,)", () => {
    applySkin("paper");
    expect(document.documentElement.dataset.skin).toBe("paper");
  });
});
