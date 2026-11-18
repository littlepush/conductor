import { createElement } from "react";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { parseTemplateBody } from "./model";
import { parseOptionalInt, parseOptionalPositiveNumber, TemplateSettingsForm } from "./TemplateSettingsDrawer";

describe("template numeric settings", () => {
  it("accepts a lossless positive decimal timeout", () => {
    expect(parseOptionalPositiveNumber("1.5")).toBe(1.5);
  });

  it("keeps imprecise integer text unchanged", () => {
    expect(parseOptionalInt("1.0000000000000001")).toBe("1.0000000000000001");
    expect(parseOptionalInt("9007199254740993")).toBe("9007199254740993");
  });
});

describe("template settings form", () => {
  it("does not show the named inputs editor", () => {
    const draft = parseTemplateBody({ name: "Parent", entry: "work", inputs: ["task"], steps: {
      work: { provider: "codex", config: "Run the task." },
    } });

    render(createElement(TemplateSettingsForm, { draft, onPatch: vi.fn() }));

    expect(screen.queryByText("Inputs")).toBeNull();
    expect(screen.queryByRole("textbox", { name: "template inputs" })).toBeNull();
    expect(screen.getByText("Final reply · optional")).toBeTruthy();
  });
});
