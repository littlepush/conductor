import { create } from "zustand";

import type { CustomSkin } from "../lib/api/customSkins";
import { rebuildCustomSkinStyles } from "../lib/customSkinRuntime";
import { readJson, writeJson } from "../lib/storage/json";
import { INSPECTOR_COLLAPSED_KEY, SKIN_CUSTOM_KEY, STORAGE_SCHEMA_VERSION } from "../lib/storage/keys";




//







//



//





export const SKIN_STORAGE_KEY = "conductor.skin";




export const SKINS = [
  "terminal",
  "phantom",
  "paper",
  "ember",
  "orchid",
  "glacier",
  "dusk",
  "slate",
] as const;
export type Skin = (typeof SKINS)[number];


export const CUSTOM_SKIN_PREFIX = "skin_";

const DEFAULT_SKIN: Skin = "terminal";

const DEFAULT_INSPECTOR_COLLAPSED = false;


export function isBuiltInSkin(value: string): value is Skin {
  return (SKINS as readonly string[]).includes(value);
}


export function isCustomSkinId(value: string): boolean {
  return value.startsWith(CUSTOM_SKIN_PREFIX);
}


export function applySkin(skin: Skin): void {
  document.documentElement.dataset.skin = skin;
  localStorage.setItem(SKIN_STORAGE_KEY, skin);
}


function readCustomSkinCache(): CustomSkin | null {
  const envelope = readJson<{ version: number; item: CustomSkin | null }>(SKIN_CUSTOM_KEY, {
    version: 0,
    item: null,
  });
  const item = envelope?.item;
  if (
    item === null ||
    typeof item !== "object" ||
    typeof item.id !== "string" ||
    !isCustomSkinId(item.id) ||
    typeof item.colors !== "object" ||
    item.colors === null
  ) {
    return null;
  }
  return item;
}

function writeCustomSkinCache(skin: CustomSkin | null): void {
  if (skin === null) {
    localStorage.removeItem(SKIN_CUSTOM_KEY);
    return;
  }
  writeJson(SKIN_CUSTOM_KEY, { version: STORAGE_SCHEMA_VERSION, item: skin });
}


function applyInspectorCollapsed(collapsed: boolean): void {
  localStorage.setItem(INSPECTOR_COLLAPSED_KEY, collapsed ? "true" : "false");
}

interface UiState {

  skin: string;

  inspectorCollapsed: boolean;

  setBuiltInSkin: (skin: Skin) => void;

  setCustomSkin: (skin: CustomSkin) => void;

  fallbackToDefaultSkin: () => void;
  setInspectorCollapsed: (collapsed: boolean) => void;

  resetAppearance: () => void;
}

export const useUiStore = create<UiState>((set) => ({
  skin: DEFAULT_SKIN,
  inspectorCollapsed: DEFAULT_INSPECTOR_COLLAPSED,
  setBuiltInSkin: (skin) => {
    applySkin(skin);
    writeCustomSkinCache(null);
    set({ skin });
  },
  setCustomSkin: (skin) => {
    document.documentElement.dataset.skin = skin.id;
    localStorage.setItem(SKIN_STORAGE_KEY, skin.id);
    writeCustomSkinCache(skin);
    set({ skin: skin.id });
  },
  fallbackToDefaultSkin: () => {
    applySkin(DEFAULT_SKIN);
    writeCustomSkinCache(null);
    set({ skin: DEFAULT_SKIN });
  },
  setInspectorCollapsed: (collapsed) => {
    applyInspectorCollapsed(collapsed);
    set({ inspectorCollapsed: collapsed });
  },
  resetAppearance: () => {
    applySkin(DEFAULT_SKIN);
    writeCustomSkinCache(null);
    set({ skin: DEFAULT_SKIN });
  },
}));








export function initUiPrefs(): void {
  const stored = localStorage.getItem(SKIN_STORAGE_KEY);
  const inspectorCollapsed = localStorage.getItem(INSPECTOR_COLLAPSED_KEY) === "true";
  let restored: string = DEFAULT_SKIN;
  if (stored !== null && isBuiltInSkin(stored)) {
    applySkin(stored);
    restored = stored;
  } else if (stored !== null && isCustomSkinId(stored)) {
    const cached = readCustomSkinCache();
    if (cached !== null && cached.id === stored) {
      rebuildCustomSkinStyles([cached]);
      document.documentElement.dataset.skin = cached.id;
    } else {


      document.documentElement.dataset.skin = DEFAULT_SKIN;
    }
    restored = stored;
  } else {
    applySkin(DEFAULT_SKIN);
  }
  useUiStore.setState({ skin: restored, inspectorCollapsed });
}
