import { create } from "zustand";

import { INSPECTOR_COLLAPSED_KEY } from "../lib/storage/keys";

// 客户端界面偏好：皮肤、密度与右栏折叠。三者都是纯前端设置（design-spec.md
// §四、§五），存浏览器本地存储键 conductor.skin / conductor.density /
// conductor.inspectorCollapsed，切换即时生效、刷新保持。
// 启动时在渲染前调用 initUiPrefs()，避免首屏闪烁。
//
// 右栏折叠为什么是全局唯一值（2026-11-04 用户反馈）：此前按会话实例记忆，
// 实例键一变（新建会话 / 切换会话 / 切换服务器）或实例被清理（关闭、上限
// 淘汰、刷新）折叠记忆就丢，右栏自己弹回展开；改为全局唯一值后只有手动
// 点击才会改变，收起后任何导航与刷新都保持。

export const SKIN_STORAGE_KEY = "conductor.skin";
export const DENSITY_STORAGE_KEY = "conductor.density";

export const SKINS = ["terminal", "phantom", "paper"] as const;
export type Skin = (typeof SKINS)[number];

export const DENSITIES = ["standard", "compact"] as const;
export type Density = (typeof DENSITIES)[number];

const DEFAULT_SKIN: Skin = "terminal";
const DEFAULT_DENSITY: Density = "standard";
/** 右栏缺省展开：折叠只在用户手动收起后出现。 */
const DEFAULT_INSPECTOR_COLLAPSED = false;

function isSkin(value: string | null): value is Skin {
  return value !== null && (SKINS as readonly string[]).includes(value);
}

function isDensity(value: string | null): value is Density {
  return value !== null && (DENSITIES as readonly string[]).includes(value);
}

/** 把皮肤应用到 <html> 的 data-skin 并持久化。 */
export function applySkin(skin: Skin): void {
  document.documentElement.dataset.skin = skin;
  localStorage.setItem(SKIN_STORAGE_KEY, skin);
}

/** 把密度应用到 <html> 的 data-density 并持久化。 */
export function applyDensity(density: Density): void {
  document.documentElement.dataset.density = density;
  localStorage.setItem(DENSITY_STORAGE_KEY, density);
}

/** 写入右栏折叠偏好（"true"/"false" 字符串，读取时严格比对）。 */
function applyInspectorCollapsed(collapsed: boolean): void {
  localStorage.setItem(INSPECTOR_COLLAPSED_KEY, collapsed ? "true" : "false");
}

interface UiState {
  skin: Skin;
  density: Density;
  /** 右栏 inspector 折叠；仅用户手动切换改变（ConsoleShell / Inspector 的收展按钮） */
  inspectorCollapsed: boolean;
  setSkin: (skin: Skin) => void;
  setDensity: (density: Density) => void;
  setInspectorCollapsed: (collapsed: boolean) => void;
  /** 恢复默认外观（S3.5 Storage 页 Appearance prefs 行的 CLEAR）：terminal + standard。 */
  resetAppearance: () => void;
}

export const useUiStore = create<UiState>((set) => ({
  skin: DEFAULT_SKIN,
  density: DEFAULT_DENSITY,
  inspectorCollapsed: DEFAULT_INSPECTOR_COLLAPSED,
  setSkin: (skin) => {
    applySkin(skin);
    set({ skin });
  },
  setDensity: (density) => {
    applyDensity(density);
    set({ density });
  },
  setInspectorCollapsed: (collapsed) => {
    applyInspectorCollapsed(collapsed);
    set({ inspectorCollapsed: collapsed });
  },
  resetAppearance: () => {
    applySkin(DEFAULT_SKIN);
    applyDensity(DEFAULT_DENSITY);
    set({ skin: DEFAULT_SKIN, density: DEFAULT_DENSITY });
  },
}));

/** 启动时调用：从本地存储恢复皮肤、密度与右栏折叠，缺省 standard 密度 + terminal 皮肤 + 右栏展开。 */
export function initUiPrefs(): void {
  const skin = isSkin(localStorage.getItem(SKIN_STORAGE_KEY)) ? (localStorage.getItem(SKIN_STORAGE_KEY) as Skin) : DEFAULT_SKIN;
  const density = isDensity(localStorage.getItem(DENSITY_STORAGE_KEY))
    ? (localStorage.getItem(DENSITY_STORAGE_KEY) as Density)
    : DEFAULT_DENSITY;
  const inspectorCollapsed = localStorage.getItem(INSPECTOR_COLLAPSED_KEY) === "true";
  applySkin(skin);
  applyDensity(density);
  useUiStore.setState({ skin, density, inspectorCollapsed });
}
