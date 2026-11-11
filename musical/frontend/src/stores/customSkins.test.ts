import { beforeEach, describe, expect, it, vi } from "vitest";

import type { CustomSkin } from "../lib/api/customSkins";
import type { ServerEntry } from "../lib/api/types";

import { reconcileCustomSkinSelection, useCustomSkinsStore } from "./customSkins";
import { useUiStore } from "./ui";

// 自定义皮肤选中核对的单元测试（musical Issue #123）：清单里有 → 保持（缓存
// 未命中的启动场景补一次应用）；清单里没有 → 回退 terminal + 清缓存。
// store 的 CRUD 动作直接调 fetch 层，由接口冒烟与视觉走查覆盖，这里只测
// 纯本地逻辑 reconcile（servers store 打桩为固定激活服务器）。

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

  it("选中值是内置皮肤名时核对直接跳过", () => {
    useUiStore.setState({ skin: "phantom" });
    reconcileCustomSkinSelection();
    expect(useUiStore.getState().skin).toBe("phantom");
  });

  it("选中的自定义皮肤在清单里且已应用：保持不动", () => {
    useUiStore.setState({ skin: CUSTOM_SKIN.id });
    document.documentElement.dataset.skin = CUSTOM_SKIN.id;
    useCustomSkinsStore.setState({ byServer: { srv_1: [CUSTOM_SKIN] } });
    reconcileCustomSkinSelection();
    expect(useUiStore.getState().skin).toBe(CUSTOM_SKIN.id);
    expect(document.documentElement.dataset.skin).toBe(CUSTOM_SKIN.id);
  });

  it("选中的自定义皮肤在清单里但 data-skin 未应用（启动缓存未命中）：补一次应用", () => {
    useUiStore.setState({ skin: CUSTOM_SKIN.id });
    document.documentElement.dataset.skin = "terminal";
    useCustomSkinsStore.setState({ byServer: { srv_1: [CUSTOM_SKIN] } });
    reconcileCustomSkinSelection();
    expect(useUiStore.getState().skin).toBe(CUSTOM_SKIN.id);
    expect(document.documentElement.dataset.skin).toBe(CUSTOM_SKIN.id);
    // 缓存已回写，下次启动直接命中
    const envelope = JSON.parse(localStorage.getItem("conductor.skin.custom") ?? "null") as {
      item: { id: string };
    } | null;
    expect(envelope?.item.id).toBe(CUSTOM_SKIN.id);
  });

  it("选中的自定义皮肤不在清单里（被删 / 换服务器）：回退 terminal 并清缓存", () => {
    useUiStore.setState({ skin: CUSTOM_SKIN.id });
    document.documentElement.dataset.skin = CUSTOM_SKIN.id;
    localStorage.setItem("conductor.skin.custom", JSON.stringify({ version: 1, item: CUSTOM_SKIN }));
    useCustomSkinsStore.setState({ byServer: { srv_1: [] } });
    reconcileCustomSkinSelection();
    expect(useUiStore.getState().skin).toBe("terminal");
    expect(document.documentElement.dataset.skin).toBe("terminal");
    expect(localStorage.getItem("conductor.skin.custom")).toBeNull();
  });

  it("无清单（激活服务器没有任何自定义皮肤）：选中的自定义皮肤回退 terminal", () => {
    useUiStore.setState({ skin: CUSTOM_SKIN.id });
    document.documentElement.dataset.skin = CUSTOM_SKIN.id;
    reconcileCustomSkinSelection();
    expect(useUiStore.getState().skin).toBe("terminal");
  });
});
