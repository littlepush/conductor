import { SKINS, useUiStore, type Skin } from "../stores/ui";

// 皮肤切换占位组件（设计稿里皮肤切换在 S2 顶栏调色板下拉与 S3 外观页，
// U3 会移除这个占位），这里复用 ui store 的完整链路：
// 写 localStorage → 应用 data-skin → 全站即时生效。

export function SkinSwitcher() {
  const active = useUiStore((s) => s.skin);
  const setSkin = useUiStore((s) => s.setSkin);

  const handleSelect = (skin: Skin) => {
    setSkin(skin);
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
