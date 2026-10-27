import { create } from "zustand";

// 客户端界面偏好：皮肤与密度。两者都是纯前端设置（design-spec.md §四、§五），
// 存浏览器本地存储键 conductor.skin / conductor.density，切换即时生效、刷新保持。
// 启动时在渲染前调用 initUiPrefs()，避免首屏闪烁。

export const SKIN_STORAGE_KEY = "conductor.skin";
export const DENSITY_STORAGE_KEY = "conductor.density";

export const SKINS = ["terminal", "phantom", "paper"] as const;
export type Skin = (typeof SKINS)[number];

export const DENSITIES = ["standard", "compact"] as const;
export type Density = (typeof DENSITIES)[number];

const DEFAULT_SKIN: Skin = "terminal";
const DEFAULT_DENSITY: Density = "standard";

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

interface UiState {
  skin: Skin;
  density: Density;
  setSkin: (skin: Skin) => void;
  setDensity: (density: Density) => void;
  /** 恢复默认外观（S3.5 Storage 页 Appearance prefs 行的 CLEAR）：terminal + standard。 */
  resetAppearance: () => void;
}

export const useUiStore = create<UiState>((set) => ({
  skin: DEFAULT_SKIN,
  density: DEFAULT_DENSITY,
  setSkin: (skin) => {
    applySkin(skin);
    set({ skin });
  },
  setDensity: (density) => {
    applyDensity(density);
    set({ density });
  },
  resetAppearance: () => {
    applySkin(DEFAULT_SKIN);
    applyDensity(DEFAULT_DENSITY);
    set({ skin: DEFAULT_SKIN, density: DEFAULT_DENSITY });
  },
}));

/** 启动时调用：从本地存储恢复皮肤与密度，缺省用 standard 密度 + terminal 皮肤。 */
export function initUiPrefs(): void {
  const skin = isSkin(localStorage.getItem(SKIN_STORAGE_KEY)) ? (localStorage.getItem(SKIN_STORAGE_KEY) as Skin) : DEFAULT_SKIN;
  const density = isDensity(localStorage.getItem(DENSITY_STORAGE_KEY))
    ? (localStorage.getItem(DENSITY_STORAGE_KEY) as Density)
    : DEFAULT_DENSITY;
  applySkin(skin);
  applyDensity(density);
  useUiStore.setState({ skin, density });
}
