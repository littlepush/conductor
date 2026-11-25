import { describe, expect, it } from "vitest";

import {
  applyTemplateProviderSelections,
  collectTemplateProviderRequirements,
  createTemplateFile,
  parseTemplateFile,
  readTemplateFile,
  templateFileName,
  templateFileText,
  type TemplateFile,
  type TemplateFileSource,
} from "./templateFile";

function source(): TemplateFileSource {
  return {
    body: {
      name: "review/provider: template",
      entry: "check",
      config_note: "Keep provider alpha in ordinary template text.",
      steps: {
        check: {
          provider: "alpha",
          agent: "reviewer",
          model: null,
          thought_level: "high",
          config: "Ask provider alpha to review this change.",
          routing: [{ when: true, to: "compare" }],
        },
        compare: {
          providers: [
            { provider: "beta", agent: null, model: "large" },
            { provider: "gamma", thought_level: null },
          ],
          config: "Compare the result.",
          routing: [{ when: true, to: "call_child" }],
        },
        call_child: {
          type: "sub_template",
          template_ref: "child-review",
          inputs: { request: "compare.step_response" },
          routing: [{ when: true, to: "end" }],
        },
      },
      formatter: { provider: "gamma", agent: null },
    },
    canvas: {
      version: 3,
      nodes: { check: { x: 40, y: 60 }, compare: { x: 280, y: 60 } },
      viewport: { x: 10, y: 20, zoom: 1.25 },
    },
  };
}

function documentedSource(): TemplateFileSource {
  return {
    body: {
      name: "review",
      entry: "check",
      steps: {
        check: {
          provider: "alpha",
          agent: "reviewer",
          model: null,
          thought_level: "high",
          config: "Review the proposed change.",
          routing: [{ when: true, to: "compare" }],
        },
        compare: {
          providers: [
            { provider: "beta", agent: null, model: "large" },
            { provider: "gamma", thought_level: null },
          ],
          config: "Compare the reviews.",
          routing: [{ when: true, to: "end" }],
        },
      },
      formatter: { provider: "gamma", agent: null },
    },
    canvas: null,
  };
}

function expectOk(text: string): TemplateFile {
  const parsed = parseTemplateFile(text);
  expect(parsed.kind).toBe("ok");
  if (parsed.kind !== "ok") throw new Error(parsed.error.message);
  return parsed.file;
}

describe("templateFile export", () => {
  it("matches the documented file examples for both export modes", () => {
    const included = createTemplateFile(documentedSource(), true);
    expect(included).toEqual({
      format_version: 1,
      include_provider_settings: true,
      body: documentedSource().body,
      canvas: null,
    });

    const excluded = createTemplateFile(documentedSource(), false);
    expect(excluded).toEqual({
      format_version: 1,
      include_provider_settings: false,
      body: {
        name: "review",
        entry: "check",
        steps: {
          check: {
            config: "Review the proposed change.",
            routing: [{ when: true, to: "compare" }],
          },
          compare: {
            providers: [{}, {}],
            config: "Compare the reviews.",
            routing: [{ when: true, to: "end" }],
          },
        },
        formatter: {},
      },
      canvas: null,
    });
  });

  it("keeps the complete body and canvas when provider settings are included", () => {
    const original = source();
    const file = createTemplateFile(original, true);

    expect(file.body).toEqual(original.body);
    expect(file.canvas).toEqual(original.canvas);
    expect(file.body).not.toBe(original.body);
    expect(file.canvas).not.toBe(original.canvas);
    expect(expectOk(templateFileText(file))).toEqual(file);
    expect(templateFileText(file)).toContain('\n  "format_version": 1,');
  });

  it("removes only provider settings while preserving candidate positions and other JSON", () => {
    const original = source();
    const file = createTemplateFile(original, false);
    const steps = file.body.steps as Record<string, Record<string, unknown>>;

    expect(steps.check).toEqual({
      config: "Ask provider alpha to review this change.",
      routing: [{ when: true, to: "compare" }],
    });
    expect(steps.compare.providers).toEqual([{}, {}]);
    expect(steps.compare.config).toBe("Compare the result.");
    expect(steps.call_child).toEqual(
      (original.body.steps as Record<string, unknown>).call_child,
    );
    expect(file.body.config_note).toBe(
      "Keep provider alpha in ordinary template text.",
    );
    expect(file.body.formatter).toEqual({});
    expect(file.canvas).toEqual(original.canvas);
    expect(expectOk(templateFileText(file))).toEqual(file);
  });

  it("treats providers null as an undeclared candidate list", () => {
    const original = source();
    const check = (
      original.body.steps as Record<string, Record<string, unknown>>
    ).check;
    check.providers = null;

    const included = createTemplateFile(original, true);
    expect(expectOk(templateFileText(included))).toEqual(included);
    expect(collectTemplateProviderRequirements(included)[0]).toMatchObject({
      kind: "step",
      step_id: "check",
      mode: "single",
      rows: [{ source_index: 0, provider: "alpha" }],
    });
    const applied = applyTemplateProviderSelections(included, [
      {
        kind: "step",
        step_id: "check",
        mode: "single",
        rows: [{ source_index: 0, provider: "alpha" }],
      },
      {
        kind: "step",
        step_id: "compare",
        mode: "candidates",
        rows: [
          { source_index: 0, provider: "beta" },
          { source_index: 1, provider: "gamma" },
        ],
      },
      { kind: "formatter", provider: "gamma" },
    ]);
    expect(applied).toEqual({
      kind: "ok",
      content: { body: original.body, canvas: original.canvas },
    });

    const excluded = createTemplateFile(original, false);
    const excludedCheck = (
      excluded.body.steps as Record<string, Record<string, unknown>>
    ).check;
    expect(excludedCheck.providers).toBeNull();
    expect(excludedCheck).not.toHaveProperty("provider");
    expect(expectOk(templateFileText(excluded))).toEqual(excluded);
    expect(collectTemplateProviderRequirements(excluded)[0]).toMatchObject({
      kind: "step",
      step_id: "check",
      mode: "single",
      rows: [{ source_index: 0, provider: null }],
    });
  });

  it("preserves formatter null as an unconfigured formatter", () => {
    const original = source();
    original.body.formatter = null;

    for (const includeProviderSettings of [true, false]) {
      const file = createTemplateFile(original, includeProviderSettings);
      expect(file.body.formatter).toBeNull();
      expect(expectOk(templateFileText(file))).toEqual(file);
      expect(
        collectTemplateProviderRequirements(file).some(
          (requirement) => requirement.kind === "formatter",
        ),
      ).toBe(false);
    }
  });

  it("creates safe suggested names without changing the template name", () => {
    expect(templateFileName("review/provider: template")).toBe(
      "review_provider_ template.template.json",
    );
    expect(templateFileName("bad\\name*\u0001. ")).toBe(
      "bad_name___.template.json",
    );
    expect(templateFileName("   ")).toBe("template.template.json");
  });
});

describe("templateFile provider conversion", () => {
  it("lists agent steps in declaration order and the formatter last", () => {
    const requirements = collectTemplateProviderRequirements(
      createTemplateFile(source(), true),
    );

    expect(requirements).toEqual([
      {
        kind: "step",
        step_id: "check",
        mode: "single",
        path: ["body", "steps", "check"],
        rows: [
          {
            source_index: 0,
            provider: "alpha",
            agent: "reviewer",
            model: null,
            thought_level: "high",
          },
        ],
      },
      {
        kind: "step",
        step_id: "compare",
        mode: "candidates",
        path: ["body", "steps", "compare"],
        rows: [
          { source_index: 0, provider: "beta", agent: null, model: "large" },
          { source_index: 1, provider: "gamma", thought_level: null },
        ],
      },
      {
        kind: "formatter",
        path: ["body", "formatter"],
        rows: [{ source_index: 0, provider: "gamma", agent: null }],
      },
    ]);
  });

  it("creates empty provider requests for files exported without settings", () => {
    const requirements = collectTemplateProviderRequirements(
      createTemplateFile(source(), false),
    );

    expect(
      requirements.map((requirement) =>
        requirement.rows.map((row) => row.provider),
      ),
    ).toEqual([[null], [null, null], [null]]);
  });

  it("retains overrides for unchanged providers and clears them for changed providers", () => {
    const file = createTemplateFile(source(), true);
    const result = applyTemplateProviderSelections(file, [
      {
        kind: "step",
        step_id: "check",
        mode: "single",
        rows: [{ source_index: 0, provider: "alpha" }],
      },
      {
        kind: "step",
        step_id: "compare",
        mode: "candidates",
        rows: [
          { source_index: 0, provider: "delta" },
          { source_index: 1, provider: "gamma" },
        ],
      },
      { kind: "formatter", provider: "gamma" },
    ]);

    expect(result.kind).toBe("ok");
    if (result.kind !== "ok") return;
    const steps = result.content.body.steps as Record<
      string,
      Record<string, unknown>
    >;
    expect(steps.check).toMatchObject({
      provider: "alpha",
      agent: "reviewer",
      model: null,
      thought_level: "high",
    });
    expect(steps.compare.providers).toEqual([
      { provider: "delta" },
      { provider: "gamma", thought_level: null },
    ]);
    expect(result.content.body.formatter).toEqual({
      provider: "gamma",
      agent: null,
    });
    expect(result.content.canvas).toEqual(source().canvas);
  });

  it("supports removing candidate rows and using the template formatter default", () => {
    const file = createTemplateFile(source(), false);
    const result = applyTemplateProviderSelections(file, [
      {
        kind: "step",
        step_id: "check",
        mode: "single",
        rows: [{ source_index: 0, provider: "local-a" }],
      },
      {
        kind: "step",
        step_id: "compare",
        mode: "candidates",
        rows: [{ source_index: 1, provider: "local-b" }],
      },
      { kind: "formatter", provider: null },
    ]);

    expect(result.kind).toBe("ok");
    if (result.kind !== "ok") return;
    const steps = result.content.body.steps as Record<
      string,
      Record<string, unknown>
    >;
    expect(steps.check.provider).toBe("local-a");
    expect(steps.compare.providers).toEqual([{ provider: "local-b" }]);
    expect(result.content.body).not.toHaveProperty("formatter");
  });

  it("rejects incomplete and duplicate choices without changing the file", () => {
    const file = createTemplateFile(source(), false);
    const before = structuredClone(file);
    const duplicate = applyTemplateProviderSelections(file, [
      {
        kind: "step",
        step_id: "check",
        mode: "single",
        rows: [{ source_index: 0, provider: "same" }],
      },
      {
        kind: "step",
        step_id: "compare",
        mode: "candidates",
        rows: [
          { source_index: 0, provider: "same" },
          { source_index: 1, provider: "same" },
        ],
      },
      { kind: "formatter", provider: null },
    ]);

    expect(duplicate).toMatchObject({
      kind: "error",
      error: { code: "provider_selection" },
    });
    expect(file).toEqual(before);
    expect(applyTemplateProviderSelections(file, [])).toMatchObject({
      kind: "error",
      error: { message: "Complete every provider selection before importing." },
    });
  });

  it("rejects candidate selections that change the original order", () => {
    const file = createTemplateFile(source(), false);
    const result = applyTemplateProviderSelections(file, [
      {
        kind: "step",
        step_id: "check",
        mode: "single",
        rows: [{ source_index: 0, provider: "local-a" }],
      },
      {
        kind: "step",
        step_id: "compare",
        mode: "candidates",
        rows: [
          { source_index: 1, provider: "local-b" },
          { source_index: 0, provider: "local-c" },
        ],
      },
      { kind: "formatter", provider: null },
    ]);

    expect(result).toEqual({
      kind: "error",
      error: {
        code: "provider_selection",
        message: "Retained provider candidates must keep their original order.",
        path: ["body", "steps", "compare"],
      },
    });
  });
});

describe("templateFile parsing", () => {
  it("checks the file extension case-insensitively and decodes strict UTF-8", async () => {
    const valid = templateFileText(createTemplateFile(source(), true));
    const ok = await readTemplateFile({
      name: "REVIEW.JSON",
      arrayBuffer: async () => new TextEncoder().encode(valid).buffer,
    });
    expect(ok.kind).toBe("ok");

    const extension = await readTemplateFile({
      name: "review.txt",
      arrayBuffer: async () => new TextEncoder().encode(valid).buffer,
    });
    expect(extension).toMatchObject({
      kind: "error",
      error: { code: "file_extension" },
    });

    const utf8 = await readTemplateFile({
      name: "review.json",
      arrayBuffer: async () => new Uint8Array([0xc3, 0x28]).buffer,
    });
    expect(utf8).toMatchObject({ kind: "error", error: { code: "utf8" } });
  });

  it("reports JSON syntax and exact top-level field errors", () => {
    expect(parseTemplateFile("{")).toMatchObject({
      kind: "error",
      error: { code: "json_syntax" },
    });
    const valid = createTemplateFile(source(), true) as TemplateFile & {
      extra?: boolean;
    };
    delete (valid as unknown as Record<string, unknown>).canvas;
    expect(parseTemplateFile(JSON.stringify(valid))).toMatchObject({
      kind: "error",
      error: { code: "file_shape", path: ["canvas"] },
    });
    valid.canvas = null;
    valid.extra = true;
    expect(parseTemplateFile(JSON.stringify(valid))).toMatchObject({
      kind: "error",
      error: { code: "file_shape", path: ["extra"] },
    });
  });

  it("reports unsupported versions and required body shapes", () => {
    const file = createTemplateFile(source(), true);
    expect(
      parseTemplateFile(JSON.stringify({ ...file, format_version: 2 })),
    ).toMatchObject({
      kind: "error",
      error: { code: "unsupported_version", path: ["format_version"] },
    });
    expect(
      parseTemplateFile(
        JSON.stringify({ ...file, body: { name: "x", entry: "", steps: {} } }),
      ),
    ).toMatchObject({
      kind: "error",
      error: { code: "file_shape", path: ["body", "steps"] },
    });
    expect(
      parseTemplateFile(JSON.stringify({ ...file, canvas: [] })),
    ).toMatchObject({
      kind: "error",
      error: { code: "file_shape", path: ["canvas"] },
    });
  });

  it("requires every agent step to declare provider settings in included mode", () => {
    const file = createTemplateFile(source(), true);
    const body = structuredClone(file.body);
    (body.steps as Record<string, unknown>).empty = { config: "No provider" };
    const result = parseTemplateFile(JSON.stringify({ ...file, body }));

    expect(result).toEqual({
      kind: "error",
      error: {
        code: "provider_config",
        message: "Expected provider or providers for this agent step.",
        path: ["body", "steps", "empty"],
      },
    });
  });

  it("rejects mixed settings, invalid candidates, and settings on non-agent steps", () => {
    const base = createTemplateFile(source(), true);
    const mixed = structuredClone(base);
    (
      mixed.body.steps as Record<string, Record<string, unknown>>
    ).check.providers = [{ provider: "beta" }];
    expect(parseTemplateFile(JSON.stringify(mixed))).toMatchObject({
      kind: "error",
      error: {
        code: "provider_config",
        path: ["body", "steps", "check", "provider"],
      },
    });

    const mixedNull = structuredClone(base);
    (
      mixedNull.body.steps as Record<string, Record<string, unknown>>
    ).compare.agent = null;
    expect(parseTemplateFile(JSON.stringify(mixedNull))).toMatchObject({
      kind: "error",
      error: {
        code: "provider_config",
        path: ["body", "steps", "compare", "agent"],
      },
    });

    const candidate = structuredClone(base);
    (
      candidate.body.steps as Record<string, Record<string, unknown>>
    ).compare.providers = [{ provider: "beta", extra: true }];
    expect(parseTemplateFile(JSON.stringify(candidate))).toMatchObject({
      kind: "error",
      error: {
        code: "provider_config",
        path: ["body", "steps", "compare", "providers", 0, "extra"],
      },
    });

    const nonAgent = structuredClone(base);
    (
      nonAgent.body.steps as Record<string, Record<string, unknown>>
    ).call_child.provider = "alpha";
    expect(parseTemplateFile(JSON.stringify(nonAgent))).toMatchObject({
      kind: "error",
      error: {
        code: "provider_config",
        path: ["body", "steps", "call_child", "provider"],
      },
    });
  });

  it("accepts only empty placeholders when provider settings are excluded", () => {
    const valid = createTemplateFile(source(), false);
    expect(parseTemplateFile(JSON.stringify(valid)).kind).toBe("ok");

    const singular = structuredClone(valid);
    (
      singular.body.steps as Record<string, Record<string, unknown>>
    ).check.provider = "alpha";
    expect(parseTemplateFile(JSON.stringify(singular))).toMatchObject({
      kind: "error",
      error: {
        code: "provider_config",
        path: ["body", "steps", "check", "provider"],
      },
    });

    const candidate = structuredClone(valid);
    (
      candidate.body.steps as Record<string, Record<string, unknown>>
    ).compare.providers = [{ provider: "beta" }];
    expect(parseTemplateFile(JSON.stringify(candidate))).toMatchObject({
      kind: "error",
      error: {
        code: "provider_config",
        path: ["body", "steps", "compare", "providers", 0],
      },
    });

    const formatter = structuredClone(valid);
    formatter.body.formatter = { provider: "gamma" };
    expect(parseTemplateFile(JSON.stringify(formatter))).toMatchObject({
      kind: "error",
      error: { code: "provider_config", path: ["body", "formatter"] },
    });
  });
});
