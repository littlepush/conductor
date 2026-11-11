import { beforeEach, describe, expect, it } from "vitest";

import { INSPECTOR_COLLAPSED_KEY, SKIN_CUSTOM_KEY } from "../lib/storage/keys";
import { applySkin, initUiPrefs, isBuiltInSkin, isCustomSkinId, SKIN_STORAGE_KEY, useUiStore } from "./ui";

// 皮肤与右栏折叠机制的单元测试：localStorage 读写、<html> data 属性、容错回退、
// 自定义皮肤选中值与本地缓存（musical Issue #123）。密度设置已于 2026-11-11
// 移除，相关用例一并删除。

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

  it("值域判定：内置名与 skin_ 前缀 id", () => {
    expect(isBuiltInSkin("terminal")).toBe(true);
    expect(isBuiltInSkin("skin_abc")).toBe(false);
    expect(isCustomSkinId("skin_abc")).toBe(true);
    expect(isCustomSkinId("terminal")).toBe(false);
  });

  it("默认皮肤 terminal + 右栏展开", () => {
    initUiPrefs();
    expect(document.documentElement.dataset.skin).toBe("terminal");
    expect(useUiStore.getState().skin).toBe("terminal");
    expect(useUiStore.getState().inspectorCollapsed).toBe(false);
  });

  it("setBuiltInSkin 写入 data-skin 与 localStorage，并清自定义皮肤缓存", () => {
    localStorage.setItem(SKIN_CUSTOM_KEY, JSON.stringify({ version: 1, item: CUSTOM_SKIN }));
    useUiStore.getState().setBuiltInSkin("phantom");
    expect(document.documentElement.dataset.skin).toBe("phantom");
    expect(localStorage.getItem(SKIN_STORAGE_KEY)).toBe("phantom");
    expect(localStorage.getItem(SKIN_CUSTOM_KEY)).toBeNull();
    expect(useUiStore.getState().skin).toBe("phantom");
  });

  it("setCustomSkin 写入 id 与本地缓存，data-skin 用皮肤 id", () => {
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

  it("fallbackToDefaultSkin 回退 terminal 并清缓存", () => {
    useUiStore.getState().setCustomSkin(CUSTOM_SKIN);
    useUiStore.getState().fallbackToDefaultSkin();
    expect(document.documentElement.dataset.skin).toBe("terminal");
    expect(localStorage.getItem(SKIN_STORAGE_KEY)).toBe("terminal");
    expect(localStorage.getItem(SKIN_CUSTOM_KEY)).toBeNull();
    expect(useUiStore.getState().skin).toBe("terminal");
  });

  it("setInspectorCollapsed 写入状态与 localStorage，收展双向可切", () => {
    useUiStore.getState().setInspectorCollapsed(true);
    expect(useUiStore.getState().inspectorCollapsed).toBe(true);
    expect(localStorage.getItem(INSPECTOR_COLLAPSED_KEY)).toBe("true");
    useUiStore.getState().setInspectorCollapsed(false);
    expect(useUiStore.getState().inspectorCollapsed).toBe(false);
    expect(localStorage.getItem(INSPECTOR_COLLAPSED_KEY)).toBe("false");
  });

  it("initUiPrefs 从 localStorage 恢复内置皮肤（含右栏收起）", () => {
    localStorage.setItem(SKIN_STORAGE_KEY, "paper");
    localStorage.setItem(INSPECTOR_COLLAPSED_KEY, "true");
    initUiPrefs();
    expect(useUiStore.getState().skin).toBe("paper");
    expect(useUiStore.getState().inspectorCollapsed).toBe(true);
  });

  it("initUiPrefs 恢复选中的自定义皮肤：缓存命中时同步注入（data-skin = 皮肤 id）", () => {
    localStorage.setItem(SKIN_STORAGE_KEY, CUSTOM_SKIN.id);
    localStorage.setItem(SKIN_CUSTOM_KEY, JSON.stringify({ version: 1, item: CUSTOM_SKIN }));
    initUiPrefs();
    expect(useUiStore.getState().skin).toBe(CUSTOM_SKIN.id);
    expect(document.documentElement.dataset.skin).toBe(CUSTOM_SKIN.id);
    // 运行时注入点已生成该皮肤的变量规则
    const style = document.getElementById("conductor-custom-skins");
    expect(style?.textContent).toContain(`[data-skin="${CUSTOM_SKIN.id}"]`);
    expect(style?.textContent).toContain("--bg-base: #111111");
  });

  it("initUiPrefs 自定义皮肤缓存未命中：按 terminal 渲染，选中值留在存储里待清单核对", () => {
    localStorage.setItem(SKIN_STORAGE_KEY, CUSTOM_SKIN.id);
    initUiPrefs();
    expect(useUiStore.getState().skin).toBe(CUSTOM_SKIN.id);
    expect(document.documentElement.dataset.skin).toBe("terminal");
  });

  it("initUiPrefs 本地存储是坏值时回退默认", () => {
    localStorage.setItem(SKIN_STORAGE_KEY, "not-a-skin");
    localStorage.setItem(INSPECTOR_COLLAPSED_KEY, "yes");
    initUiPrefs();
    expect(useUiStore.getState().skin).toBe("terminal");
    // 右栏折叠只认 "true"：其余一律展开
    expect(useUiStore.getState().inspectorCollapsed).toBe(false);
  });

  it("initUiPrefs 缓存里的 id 与选中值不一致：按 terminal 渲染", () => {
    localStorage.setItem(SKIN_STORAGE_KEY, "skin_other");
    localStorage.setItem(SKIN_CUSTOM_KEY, JSON.stringify({ version: 1, item: CUSTOM_SKIN }));
    initUiPrefs();
    expect(document.documentElement.dataset.skin).toBe("terminal");
    expect(useUiStore.getState().skin).toBe("skin_other");
  });

  it("applySkin 直接可用（首屏渲染前调用，接受内置皮肤名）", () => {
    applySkin("paper");
    expect(document.documentElement.dataset.skin).toBe("paper");
  });
});
