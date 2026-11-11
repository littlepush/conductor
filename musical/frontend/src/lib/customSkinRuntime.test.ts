import { afterEach, describe, expect, it } from "vitest";

import { SKIN_COLOR_KEYS, type CustomSkin } from "../lib/api/customSkins";
import { rebuildCustomSkinStyles } from "./customSkinRuntime";

// 运行时变量注入的单元测试（musical Issue #123）：注入点唯一、规则与
// tokens.css 同构（:root 与 .skin-def 双选择器）、全量替换语义。

function makeSkin(id: string, bgBase: string): CustomSkin {
  return {
    id,
    name: id,
    base_skin: null,
    colors: Object.fromEntries(SKIN_COLOR_KEYS.map((key) => [key, bgBase])) as CustomSkin["colors"],
    created_at: "2026-11-11T00:00:00.000Z",
    updated_at: "2026-11-11T00:00:00.000Z",
  };
}

describe("customSkinRuntime", () => {
  afterEach(() => {
    document.getElementById("conductor-custom-skins")?.remove();
  });

  it("重建后页面里只有一个注入点，规则带双选择器与 16 个变量", () => {
    rebuildCustomSkinStyles([makeSkin("skin_a", "#111111")]);
    rebuildCustomSkinStyles([makeSkin("skin_a", "#111111")]);
    const styles = document.querySelectorAll('style[id="conductor-custom-skins"]');
    expect(styles.length).toBe(1);
    const text = (styles[0] as HTMLStyleElement).textContent ?? "";
    expect(text).toContain(':root[data-skin="skin_a"]');
    expect(text).toContain('.skin-def[data-skin="skin_a"]');
    expect(text).toContain("--bg-base: #111111");
    for (const key of SKIN_COLOR_KEYS) {
      expect(text).toContain(`--${key}:`);
    }
  });

  it("全量替换：清单里消失的皮肤不再出现在规则集里", () => {
    rebuildCustomSkinStyles([makeSkin("skin_a", "#111111"), makeSkin("skin_b", "#222222")]);
    rebuildCustomSkinStyles([makeSkin("skin_a", "#111111")]);
    const text = (document.querySelector('style[id="conductor-custom-skins"]') as HTMLStyleElement)
      .textContent;
    expect(text).toContain('data-skin="skin_a"');
    expect(text).not.toContain('data-skin="skin_b"');
  });

  it("空清单清空注入内容（内置皮肤不受影响）", () => {
    rebuildCustomSkinStyles([makeSkin("skin_a", "#111111")]);
    rebuildCustomSkinStyles([]);
    const el = document.querySelector('style[id="conductor-custom-skins"]') as HTMLStyleElement;
    expect(el.textContent).toBe("");
  });
});
