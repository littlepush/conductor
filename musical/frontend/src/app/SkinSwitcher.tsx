import { useState } from "react";

// 皮肤机制的完整链路：切换组件写 localStorage 并应用 data-skin 属性，
// 启动时从 localStorage 恢复。这条链路能完整工作即证明三皮肤机制可用。
//
// 存储键 conductor.skin 取自 designs/web/design-spec.md 的皮肤构成规范。

export const SKIN_STORAGE_KEY = "conductor.skin";
export const SKINS = ["terminal", "phantom", "paper"] as const;
export type Skin = (typeof SKINS)[number];

function isSkin(value: string | null): value is Skin {
  return value !== null && (SKINS as readonly string[]).includes(value);
}

export function applySkin(skin: Skin): void {
  document.documentElement.dataset.skin = skin;
  localStorage.setItem(SKIN_STORAGE_KEY, skin);
}

/** 启动时调用：把本地存储的皮肤应用到 <html> 的 data-skin 属性上。 */
export function applyStoredSkin(): void {
  const stored = localStorage.getItem(SKIN_STORAGE_KEY);
  document.documentElement.dataset.skin = isSkin(stored) ? stored : "terminal";
}

/** 皮肤切换占位组件（设计稿里是顶栏调色板下拉，这里先用三个按钮占位）。 */
export function SkinSwitcher() {
  const [active, setActive] = useState<Skin>(() => {
    const stored = localStorage.getItem(SKIN_STORAGE_KEY);
    return isSkin(stored) ? stored : "terminal";
  });

  const handleSelect = (skin: Skin) => {
    setActive(skin);
    applySkin(skin);
  };

  return (
    <div className="skin-switcher" aria-label="Skin switcher">
      {SKINS.map((skin) => (
        <button
          key={skin}
          type="button"
          className={skin === active ? "active" : ""}
          aria-pressed={skin === active}
          onClick={() => handleSelect(skin)}
        >
          {skin.toUpperCase()}
        </button>
      ))}
    </div>
  );
}
