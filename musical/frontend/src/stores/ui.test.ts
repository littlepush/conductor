import { beforeEach, describe, expect, it } from "vitest";

import { applyDensity, applySkin, DENSITY_STORAGE_KEY, initUiPrefs, SKIN_STORAGE_KEY, useUiStore } from "./ui";

// 皮肤与密度机制的单元测试：localStorage 读写、<html> data 属性、容错回退。

describe("ui store", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.removeAttribute("data-skin");
    document.documentElement.removeAttribute("data-density");
    useUiStore.setState({ skin: "terminal", density: "standard" });
  });

  it("默认皮肤 terminal + 密度 standard", () => {
    initUiPrefs();
    expect(document.documentElement.dataset.skin).toBe("terminal");
    expect(document.documentElement.dataset.density).toBe("standard");
    expect(useUiStore.getState().skin).toBe("terminal");
    expect(useUiStore.getState().density).toBe("standard");
  });

  it("setSkin 写入 data-skin 与 localStorage", () => {
    useUiStore.getState().setSkin("phantom");
    expect(document.documentElement.dataset.skin).toBe("phantom");
    expect(localStorage.getItem(SKIN_STORAGE_KEY)).toBe("phantom");
    expect(useUiStore.getState().skin).toBe("phantom");
  });

  it("setDensity 写入 data-density 与 localStorage", () => {
    useUiStore.getState().setDensity("compact");
    expect(document.documentElement.dataset.density).toBe("compact");
    expect(localStorage.getItem(DENSITY_STORAGE_KEY)).toBe("compact");
    expect(useUiStore.getState().density).toBe("compact");
  });

  it("initUiPrefs 从 localStorage 恢复", () => {
    localStorage.setItem(SKIN_STORAGE_KEY, "paper");
    localStorage.setItem(DENSITY_STORAGE_KEY, "compact");
    initUiPrefs();
    expect(useUiStore.getState().skin).toBe("paper");
    expect(useUiStore.getState().density).toBe("compact");
  });

  it("本地存储是坏值时回退默认", () => {
    localStorage.setItem(SKIN_STORAGE_KEY, "not-a-skin");
    localStorage.setItem(DENSITY_STORAGE_KEY, "huge");
    initUiPrefs();
    expect(useUiStore.getState().skin).toBe("terminal");
    expect(useUiStore.getState().density).toBe("standard");
  });

  it("applySkin / applyDensity 直接可用（首屏渲染前调用）", () => {
    applySkin("paper");
    applyDensity("compact");
    expect(document.documentElement.dataset.skin).toBe("paper");
    expect(document.documentElement.dataset.density).toBe("compact");
  });
});
