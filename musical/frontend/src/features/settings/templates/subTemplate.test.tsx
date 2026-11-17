import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { ApiError } from "../../../lib/api/request";
import type { ServerEntry, Template } from "../../../lib/api/types";
import { getTemplate, listTemplates } from "../../../lib/api/templates";
import { parseTemplateBody, patchStepDraft, renameTemplateStep, serializeTemplateDraft, templateArtifactOptions } from "./model";
import { StepInspector } from "./StepInspector";
import { SubTemplateFields } from "./SubTemplateFields";

vi.mock("../../../lib/api/templates", () => ({ getTemplate: vi.fn(), listTemplates: vi.fn() }));
const child: Template = { name: "CodeReview", body: { inputs: ["task"] }, created_at: "", updated_at: "", warnings: [] };
const body = { name: "Parent", inputs: ["request"], entry: "work", steps: {
  work: { type: "sub_template", template_ref: "CodeReview", inputs: { task: "request" }, step_response: { consume: "once" }, join: "any", mode: "parallel", routing: [{ when: true, to: "end" }], extension: "keep" },
} };
const server: ServerEntry = { id: "test", name: "Test", baseUrl: "http://localhost", createdAt: "", auth: { type: "none" } };
beforeEach(() => vi.clearAllMocks());

describe("sub-template editing", () => {
  it("preserves a saved call, edits mappings and never introduces agent fields", () => {
    const draft = parseTemplateBody(body);
    expect(draft.steps[0].type).toBe("sub_template");
    expect(serializeTemplateDraft(draft)).toEqual(body);
    draft.steps[0] = patchStepDraft(draft.steps[0], { inputBindings: { task: "each.item" }, stepResponseConsume: "always" });
    const result = serializeTemplateDraft(draft).steps as Record<string, Record<string, unknown>>;
    expect(result.work).toEqual({ ...body.steps.work, inputs: { task: "each.item" }, step_response: undefined });
    expect(result.work).not.toHaveProperty("config");
  });
  it("omits empty declarations and mappings and exposes inherited inputs", () => {
    const draft = parseTemplateBody({ name: "Zero", entry: "work", steps: { work: { type: "sub_template", template_ref: "ZeroInputs" } } });
    draft.inputs = [];
    draft.steps[0] = patchStepDraft(draft.steps[0], { inputBindings: {} });
    expect(serializeTemplateDraft(draft)).not.toHaveProperty("inputs");
    expect((serializeTemplateDraft(draft).steps as Record<string, object>).work).not.toHaveProperty("inputs");
    expect(templateArtifactOptions(parseTemplateBody(body)).map((x) => x.value)).toContain("request");
  });
  it("round-trips selected call inputs and shows them before input mapping", () => {
    const source = { ...body, steps: {
      prepare: { provider: "p", config: "Prepare" },
      work: { ...body.steps.work, extra_inputs: ["prepare.step_response"] },
    } };
    const draft = parseTemplateBody(source);
    expect(serializeTemplateDraft(draft)).toEqual(source);
    const patch = vi.fn();
    render(<StepInspector draft={draft} step={draft.steps[1]} templates={[child]} metadata={null} tab="io" onTabChange={vi.fn()} onPatchStep={patch} onRemoveStep={vi.fn()} />);
    const inputs = screen.getByText("Inputs");
    const mapping = screen.getByText("Input mapping");
    expect(inputs.compareDocumentPosition(mapping) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole("button", { name: /prepare\.step_response/ })).toBeTruthy();
  });
  it("removes incompatible source fields on explicit type changes", () => {
    const draft = parseTemplateBody({ name: "A", entry: "a", steps: { a: { provider: "p", config: "Do work", outputs: [{ name: "x", format: { type: "string" } }], workdir: "/work", extra_inputs: ["old"], timeout_seconds: 20 } } });
    draft.steps[0] = patchStepDraft(draft.steps[0], { type: "sub_template", templateRef: "CodeReview", inputBindings: { task: "request" } });
    expect((serializeTemplateDraft(draft).steps as Record<string, object>).a).toEqual({ type: "sub_template", template_ref: "CodeReview", inputs: { task: "request" }, extra_inputs: ["old"], outputs: [{ name: "x", format: { type: "string" } }] });
    draft.steps[0] = patchStepDraft(draft.steps[0], { type: "agent", provider: "p", config: "New" });
    expect((serializeTemplateDraft(draft).steps as Record<string, object>).a).toEqual({ provider: "p", config: "New", extra_inputs: ["old"], outputs: [{ name: "x", format: { type: "string" } }] });
  });
  it("renames builtin mapping sources with their writer", () => {
    const draft = parseTemplateBody({ ...body, steps: { each: { type: "for_each", items: "tasks" }, work: { ...body.steps.work, inputs: { task: "each.item" } } } });
    expect(templateArtifactOptions(draft).map((option) => option.value)).toContain("each.has_item");
    expect(renameTemplateStep(draft, "each", "next").steps[1].inputBindings).toEqual({ task: "next.item" });
  });
  it("renders only supported fields and can cancel a type change", () => {
    const draft = parseTemplateBody(body); const patch = vi.fn();
    render(<StepInspector draft={draft} step={draft.steps[0]} templates={[child]} metadata={null} tab="basic" onTabChange={vi.fn()} onPatchStep={patch} onRemoveStep={vi.fn()} />);
    expect(screen.queryByText("Instruction")).toBeNull();
    expect(screen.queryByText("Provider")).toBeNull();
    fireEvent.click(screen.getAllByRole("combobox")[0]);
    fireEvent.click(screen.getByRole("option", { name: "agent" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(patch).not.toHaveBeenCalled();
  });
  it("keeps mappings when the reference is missing", () => {
    const draft = parseTemplateBody(body); const patch = vi.fn();
    render(<SubTemplateFields mapping draft={draft} step={draft.steps[0]} templates={[]} onPatchStep={patch} />);
    expect(screen.getByText("Template not found.")).toBeTruthy();
    expect(screen.getByText("task")).toBeTruthy();
    expect(patch).not.toHaveBeenCalled();
  });
  it("requires confirmation before discarding an input mapping", () => {
    const draft = parseTemplateBody(body); const patch = vi.fn();
    render(<SubTemplateFields draft={draft} step={draft.steps[0]} templates={[child, { ...child, name: "Other", body: {} }]} onPatchStep={patch} />);
    fireEvent.click(screen.getByRole("combobox"));
    fireEvent.click(screen.getByRole("option", { name: "Other" }));
    expect(patch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Change template" }));
    expect(patch).toHaveBeenCalledWith({ templateRef: "Other", inputBindings: {} });
  });
  it("loads all pages and distinguishes network failure from missing reference", async () => {
    vi.mocked(listTemplates).mockResolvedValueOnce({ items: Array.from({ length: 100 }, (_, index) => ({ ...child, name: `Template${index}` })), total: 101 })
      .mockResolvedValueOnce({ items: [child], total: 101 });
    vi.mocked(getTemplate).mockRejectedValueOnce(new ApiError(503, "offline", "Offline"));
    const draft = parseTemplateBody(body);
    render(<SubTemplateFields draft={draft} step={draft.steps[0]} server={server} onPatchStep={vi.fn()} />);
    await waitFor(() => expect(screen.getByText(/Could not load templates/)).toBeTruthy());
    expect(listTemplates).toHaveBeenLastCalledWith(server, { limit: 100, offset: 100 });
    expect(screen.queryByText("Template not found.")).toBeNull();
  });
  it("ignores a late response after changing the reference", async () => {
    const draft = parseTemplateBody(body);
    let finish!: (template: Template) => void;
    vi.mocked(listTemplates).mockResolvedValue({ items: [child], total: 1 });
    vi.mocked(getTemplate).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }))
      .mockResolvedValueOnce({ ...child, name: "Other", body: { inputs: ["new_input"] } });
    const { rerender } = render(<SubTemplateFields mapping draft={draft} step={draft.steps[0]} server={server} onPatchStep={vi.fn()} />);
    await waitFor(() => expect(getTemplate).toHaveBeenCalledTimes(1));
    rerender(<SubTemplateFields mapping draft={draft} step={{ ...draft.steps[0], templateRef: "Other", inputBindings: {} }} server={server} onPatchStep={vi.fn()} />);
    await screen.findByText("new_input");
    await act(async () => finish(child));
    expect(screen.getByText("new_input")).toBeTruthy();
    expect(screen.queryByText("task")).toBeNull();
  });
  it("treats a selected reference returning 404 as missing even with a stale list", async () => {
    vi.mocked(listTemplates).mockResolvedValue({ items: [child], total: 1 });
    vi.mocked(getTemplate).mockRejectedValue(new ApiError(404, "not_found", "Missing"));
    const draft = parseTemplateBody(body);
    render(<SubTemplateFields draft={draft} step={draft.steps[0]} server={server} onPatchStep={vi.fn()} />);
    await screen.findByText("Template not found.");
    expect(screen.getByRole("button", { name: "Edit template" })).toHaveProperty("disabled", true);
  });

});

describe("sub-template outputs and transition history", () => {
  it("serializes formats, retries and typed conditions without agent fields", () => {
    const source = { name: "Parent", entry: "work", steps: {
      work: { type: "sub_template", template_ref: "Child", outputs: [{ name: "passed", format: { type: "boolean" } }], format_retries: 2,
        routing: [{ when: [{ output: "passed", op: "match", value: true }], to: "work", conversation: "reuse" }] },
    } };
    const draft = parseTemplateBody(source);
    expect(serializeTemplateDraft(draft)).toEqual(source);
    draft.steps[0].routing[0].conversation = "new";
    expect((serializeTemplateDraft(draft).steps as Record<string, object>).work).toEqual({ ...source.steps.work, routing: [{ ...source.steps.work.routing[0], conversation: "new" }] });
  });
  it("exposes the same output editor and retries as ordinary steps", () => {
    const draft = parseTemplateBody(body); const patch = vi.fn();
    const props = { draft, step: draft.steps[0], templates: [child], metadata: null, onTabChange: vi.fn(), onPatchStep: patch, onRemoveStep: vi.fn() };
    const { rerender } = render(<StepInspector {...props} tab="io" />);
    fireEvent.click(screen.getByRole("button", { name: "Add output" }));
    expect(patch).toHaveBeenCalledWith({ outputs: [{ name: "", format: { type: "enum", values: [] }, updateMode: "overwrite" }] });
    rerender(<StepInspector {...props} tab="advanced" />);
    fireEvent.change(screen.getByRole("textbox", { name: "format retries" }), { target: { value: "2" } });
    expect(patch).toHaveBeenCalledWith({ formatRetries: 2 });
    expect(screen.queryByText("On human request")).toBeNull();
  });
});
