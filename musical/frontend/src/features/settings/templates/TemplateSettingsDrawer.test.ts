import { describe, expect, it } from "vitest";

import { parseOptionalInt, parseOptionalPositiveNumber } from "./TemplateSettingsDrawer";

describe("template numeric settings", () => {
  it("accepts a lossless positive decimal timeout", () => {
    expect(parseOptionalPositiveNumber("1.5")).toBe(1.5);
  });

  it("keeps imprecise integer text unchanged", () => {
    expect(parseOptionalInt("1.0000000000000001")).toBe("1.0000000000000001");
    expect(parseOptionalInt("9007199254740993")).toBe("9007199254740993");
  });
});
