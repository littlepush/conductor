import { afterEach, describe, expect, it } from "vitest";

import { SKIN_COLOR_KEYS, type CustomSkin } from "../lib/api/customSkins";
import { rebuildCustomSkinStyles } from "./customSkinRuntime";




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

describe("documented behavior", () => {
  afterEach(() => {
    document.getElementById("conductor-custom-skins")?.remove();
  });

  it("rebuild after only with select and 16 variable", () => {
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

  it("full replace", () => {
    rebuildCustomSkinStyles([makeSkin("skin_a", "#111111"), makeSkin("skin_b", "#222222")]);
    rebuildCustomSkinStyles([makeSkin("skin_a", "#111111")]);
    const text = (document.querySelector('style[id="conductor-custom-skins"]') as HTMLStyleElement)
      .textContent;
    expect(text).toContain('data-skin="skin_a"');
    expect(text).not.toContain('data-skin="skin_b"');
  });

  it("empty list clear inject content ()", () => {
    rebuildCustomSkinStyles([makeSkin("skin_a", "#111111")]);
    rebuildCustomSkinStyles([]);
    const el = document.querySelector('style[id="conductor-custom-skins"]') as HTMLStyleElement;
    expect(el.textContent).toBe("");
  });
});
