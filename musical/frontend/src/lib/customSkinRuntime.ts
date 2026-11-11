// 自定义皮肤的运行时变量注入：内置皮肤的颜色变量由 tokens.css 的静态属性
// 选择器提供，自定义皮肤（api.md §4.8，id 为 skin_ 前缀）无法预先写成静态
// 选择器——这里维护页面里唯一的 <style> 元素，为每一条自定义皮肤生成一条
// `:root[data-skin=…]` + `.skin-def[data-skin=…]` 双选择器规则（与 tokens.css
// 同构），皮肤清单变化时整块重建。SkinPreview、语法高亮等只消费 CSS 变量
// 的组件因此对自定义皮肤零改动自动生效。
//
// 安全边界：颜色值在进入本模块前必须已经通过 6/8 位 hex 校验（服务端
// skin_invalid 与前端同一规则）——这里拼接进 CSS 自定义属性的字符串只允许
// 是十六进制颜色字面量，借颜色字段注入 CSS 的路径被挡在校验层。

import { SKIN_COLOR_KEYS, type CustomSkin } from "./api/customSkins";

const STYLE_ELEMENT_ID = "conductor-custom-skins";

/** 取页面里唯一的注入点 <style> 元素（没有则创建，append 到 head 末尾保证覆盖优先级不高于行内样式）。 */
function styleElement(): HTMLStyleElement {
  let el = document.getElementById(STYLE_ELEMENT_ID);
  if (el === null) {
    el = document.createElement("style");
    el.id = STYLE_ELEMENT_ID;
    document.head.appendChild(el);
  }
  return el as HTMLStyleElement;
}

/** 一条自定义皮肤 -> 一段与 tokens.css 同构的规则文本。 */
function skinRule(skin: CustomSkin): string {
  const declarations = SKIN_COLOR_KEYS.map((key) => `  --${key}: ${skin.colors[key]};`).join("\n");
  return `:root[data-skin="${skin.id}"],\n.skin-def[data-skin="${skin.id}"] {\n${declarations}\n}`;
}

/**
 * 用给定的自定义皮肤清单整体重建注入的规则集（全量替换语义：传入的清单
 * 就是当前应该生效的全部自定义皮肤）。供启动缓存注入与清单刷新共用。
 */
export function rebuildCustomSkinStyles(skins: readonly CustomSkin[]): void {
  styleElement().textContent = skins.map(skinRule).join("\n\n");
}
