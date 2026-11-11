import { create } from "zustand";

import type { CustomSkin } from "../lib/api/customSkins";
import { rebuildCustomSkinStyles } from "../lib/customSkinRuntime";
import { readJson, writeJson } from "../lib/storage/json";
import { INSPECTOR_COLLAPSED_KEY, SKIN_CUSTOM_KEY, STORAGE_SCHEMA_VERSION } from "../lib/storage/keys";

// 客户端界面偏好：皮肤与右栏折叠。皮肤选中值存浏览器本地存储 conductor.skin
// （内置皮肤名或自定义皮肤 id），右栏折叠存 conductor.inspectorCollapsed，
// 切换即时生效、刷新保持。启动时在渲染前调用 initUiPrefs()，避免首屏闪烁。
//
// 皮肤值域（design-spec.md §四，musical Issue #123）：八套内置皮肤名，或
// 自定义皮肤 id（skin_ 前缀，api.md §4.8）。自定义皮肤本体跟服务端走
// （stores/customSkins），选中值仍在本浏览器：启动恢复时若选中自定义 id，
// 先用本地缓存（conductor.skin.custom）同步注入做到无闪烁；缓存未命中时先
// 按 terminal 渲染，皮肤清单拉取成功后由 stores/customSkins 的选中核对补
// 一次应用；选中值失效（被删 / 换服务器）统一回退 terminal，绝不出现半套
// 配色。
//
// 密度设置已于 2026-11-11 整体移除（musical Issue #123：密度只有行高 / 控件
// 内边距 / 正文字号三处取值且用户无可感知价值），历史遗留的 conductor.density
// 本地存储键不再读取、不做清理。
//
// 右栏折叠为什么是全局唯一值（2026-11-04 用户反馈）：此前按会话实例记忆，
// 实例键一变（新建会话 / 切换会话 / 切换服务器）或实例被清理（关闭、上限
// 淘汰、刷新）折叠记忆就丢，右栏自己弹回展开；改为全局唯一值后只有手动
// 点击才会改变，收起后任何导航与刷新都保持。

export const SKIN_STORAGE_KEY = "conductor.skin";

// 八套内置皮肤（2026-11-11 从三套扩展，design-tokens.md §一.1）：terminal /
// phantom / paper 为首批，ember / orchid / glacier / dusk / slate 参考 VSCode
// 生态经典配色（Monokai / Dracula / Nord / Tokyo Night / One Dark Pro）。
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

/** 自定义皮肤 id 前缀（podium ids.py 的 new_custom_skin_id，api.md §4.8）。 */
export const CUSTOM_SKIN_PREFIX = "skin_";

const DEFAULT_SKIN: Skin = "terminal";
/** 右栏缺省展开：折叠只在用户手动收起后出现。 */
const DEFAULT_INSPECTOR_COLLAPSED = false;

/** 是否内置皮肤名。 */
export function isBuiltInSkin(value: string): value is Skin {
  return (SKINS as readonly string[]).includes(value);
}

/** 是否自定义皮肤 id（podium 生成，skin_ 前缀；存在性由皮肤清单核对）。 */
export function isCustomSkinId(value: string): boolean {
  return value.startsWith(CUSTOM_SKIN_PREFIX);
}

/** 把皮肤应用到 <html> 的 data-skin 并持久化（内置皮肤用）。 */
export function applySkin(skin: Skin): void {
  document.documentElement.dataset.skin = skin;
  localStorage.setItem(SKIN_STORAGE_KEY, skin);
}

/** 选中自定义皮肤的本地缓存（conductor.skin.custom）：{"version":1,"item":皮肤对象}。 */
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

/** 写入右栏折叠偏好（"true"/"false" 字符串，读取时严格比对）。 */
function applyInspectorCollapsed(collapsed: boolean): void {
  localStorage.setItem(INSPECTOR_COLLAPSED_KEY, collapsed ? "true" : "false");
}

interface UiState {
  /** 皮肤选中值：内置皮肤名或自定义皮肤 id（存在性由 stores/customSkins 核对）。 */
  skin: string;
  /** 右栏 inspector 折叠；仅用户手动切换改变（ConsoleShell / Inspector 的收展按钮） */
  inspectorCollapsed: boolean;
  /** 选中内置皮肤（顺带清自定义皮肤缓存）。 */
  setBuiltInSkin: (skin: Skin) => void;
  /** 选中自定义皮肤（需要皮肤对象以更新本地缓存，外观页与编辑器手头都有）。 */
  setCustomSkin: (skin: CustomSkin) => void;
  /** 选中核对失败（被删 / 换服务器）时的回退：terminal + 清缓存。 */
  fallbackToDefaultSkin: () => void;
  setInspectorCollapsed: (collapsed: boolean) => void;
  /** 恢复默认外观（S3.5 Storage 页 Appearance prefs 行的 CLEAR）：terminal + 清自定义皮肤缓存。 */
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

/** 启动时调用（渲染前，全程同步）：恢复皮肤与右栏折叠，缺省 terminal + 右栏展开。

皮肤恢复规则：值是内置名 → 直接应用；值是自定义 id → 读本地缓存，命中则同步
注入该皮肤变量并应用（首屏无闪烁）；缓存未命中（换浏览器 / 清过存储）→ 先按
terminal 渲染，选中值留在存储里——皮肤清单拉取成功后，stores/customSkins 的
选中核对发现该 id 在激活服务器清单里会补一次应用（一次性切换），不在则回退
terminal。 */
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
      // 缓存未命中：本次启动先按 terminal 渲染（只设属性不持久化）。选中值
      // 保留在存储与状态里——皮肤清单拉取后由选中核对补一次应用或回退清理
      document.documentElement.dataset.skin = DEFAULT_SKIN;
    }
    restored = stored;
  } else {
    applySkin(DEFAULT_SKIN);
  }
  useUiStore.setState({ skin: restored, inspectorCollapsed });
}
