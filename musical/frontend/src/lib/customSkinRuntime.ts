





//




import { SKIN_COLOR_KEYS, type CustomSkin } from "./api/customSkins";

const STYLE_ELEMENT_ID = "conductor-custom-skins";


function styleElement(): HTMLStyleElement {
  let el = document.getElementById(STYLE_ELEMENT_ID);
  if (el === null) {
    el = document.createElement("style");
    el.id = STYLE_ELEMENT_ID;
    document.head.appendChild(el);
  }
  return el as HTMLStyleElement;
}


function skinRule(skin: CustomSkin): string {
  const declarations = SKIN_COLOR_KEYS.map((key) => `  --${key}: ${skin.colors[key]};`).join("\n");
  return `:root[data-skin="${skin.id}"],\n.skin-def[data-skin="${skin.id}"] {\n${declarations}\n}`;
}





export function rebuildCustomSkinStyles(skins: readonly CustomSkin[]): void {
  styleElement().textContent = skins.map(skinRule).join("\n\n");
}
