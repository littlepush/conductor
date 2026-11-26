import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ServerEntry, Template } from "../../../lib/api/types";
import { queryKeys } from "../../../lib/query";
import { TemplateCanvasPage } from "../../../pages/settings/TemplateCanvasPage";
import { useServersStore } from "../../../stores/servers";
import { TemplateEditor, type CanvasFixtureState, type CanvasSource } from "./TemplateEditor";



const apiMocks = vi.hoisted(() => ({
  validateTemplateBody: vi.fn(),
  saveTemplate: vi.fn(),
  deleteTemplate: vi.fn(),
  getTemplate: vi.fn(),
  getTemplateCanvas: vi.fn(),
  listTemplates: vi.fn(),
}));
vi.mock("../../../lib/api/templates", () => apiMocks);


const healthMocks = vi.hoisted(() => ({ useServersHealth: vi.fn() }));
vi.mock("../hooks", () => healthMocks);




const reactFlowSpy = vi.hoisted(() => ({
  setViewport: vi.fn(async () => true),
  fitView: vi.fn(async () => true),
  getViewport: vi.fn(() => ({ x: 0, y: 0, zoom: 1 })),
  zoomIn: vi.fn(async () => undefined),
  zoomOut: vi.fn(async () => undefined),
}));

vi.mock("@xyflow/react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@xyflow/react")>();
  return { ...actual, useReactFlow: vi.fn(() => reactFlowSpy) };
});

const server: ServerEntry = {
  id: "srv_test",
  name: "test",
  baseUrl: "http://127.0.0.1:1",
  auth: { type: "none" },
  createdAt: "2026-01-01T00:00:00Z",
};

const template: Template = {
  name: "viewport-init",
  body: { steps: {} },
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  warnings: [],
};

function fixtureWith(overrides: Partial<CanvasFixtureState>): CanvasFixtureState {
  return {
    template,
    positions: { a: { x: 100, y: 100 } },
    selectedStep: null,
    tab: "basic",
    dirty: false,
    ...overrides,
  };
}

function renderEditor(fixture: CanvasFixtureState) {
  const source: CanvasSource = { kind: "template", template, canvas: null };
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[`/settings/templates/${template.name}`]}>
        <TemplateEditor server={server} routeName={template.name} source={source} metadata={null} fixture={fixture} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("(Issue #96: / follow content during)", () => {
  it("with actual value (save position): mount after setViewport unchanged skip fitView", async () => {
    reactFlowSpy.setViewport.mockClear();
    reactFlowSpy.fitView.mockClear();
    renderEditor(fixtureWith({ viewport: { x: 12, y: 34, zoom: 0.82 } }));
    await waitFor(() => expect(reactFlowSpy.setViewport).toHaveBeenCalledWith({ x: 12, y: 34, zoom: 0.82 }));
    expect(reactFlowSpy.fitView).not.toHaveBeenCalled();
  });

  it("0,0,1(without record / new create): mount after fitView follow content during", async () => {
    reactFlowSpy.setViewport.mockClear();
    reactFlowSpy.fitView.mockClear();
    renderEditor(fixtureWith({}));
    await waitFor(() => expect(reactFlowSpy.fitView).toHaveBeenCalledWith({ padding: 0.15, maxZoom: 1 }));
    expect(reactFlowSpy.setViewport).not.toHaveBeenCalled();
  });
});

describe("new (Issue #113: save after 200%)", () => {

  const canvasRecord = (viewport: { x: number; y: number; zoom: number }) => ({
    version: 2,
    nodes: { a: { x: 100, y: 100 } },
    edges: {},
    viewport,
  });

  function editorUi(canvas: Record<string, unknown> | null, updatedAt: string) {
    const source: CanvasSource = { kind: "template", template: { ...template, updated_at: updatedAt }, canvas };
    return (
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={[`/settings/templates/${template.name}`]}>
          <TemplateEditor server={server} routeName={template.name} source={source} metadata={null} fixture={fixtureWith({ viewport: { x: 12, y: 34, zoom: 0.82 } })} />
        </MemoryRouter>
      </QueryClientProvider>
    );
  }

  it("save after new (updated_at change,): again", async () => {
    reactFlowSpy.setViewport.mockClear();
    reactFlowSpy.fitView.mockClear();
    const view = render(editorUi(canvasRecord({ x: 12, y: 34, zoom: 0.82 }), "2026-01-01T00:00:00Z"));
    await waitFor(() => expect(reactFlowSpy.setViewport).toHaveBeenCalledTimes(1));
    view.rerender(editorUi(canvasRecord({ x: 12, y: 34, zoom: 0.82 }), "2026-01-02T00:00:00Z"));


    expect(reactFlowSpy.setViewport).toHaveBeenCalledTimes(1);
    expect(reactFlowSpy.fitView).not.toHaveBeenCalled();
    view.unmount();
  });

  it("content change (different): preserve current", async () => {
    reactFlowSpy.setViewport.mockClear();
    reactFlowSpy.fitView.mockClear();
    const view = render(editorUi(canvasRecord({ x: 12, y: 34, zoom: 0.82 }), "2026-01-01T00:00:00Z"));
    await waitFor(() => expect(reactFlowSpy.setViewport).toHaveBeenCalledTimes(1));
    view.rerender(editorUi(canvasRecord({ x: 99, y: 99, zoom: 2 }), "2026-01-02T00:00:00Z"));
    expect(reactFlowSpy.setViewport).toHaveBeenCalledTimes(1);
    expect(reactFlowSpy.setViewport).not.toHaveBeenCalledWith({ x: 99, y: 99, zoom: 2 });
    expect(reactFlowSpy.fitView).not.toHaveBeenCalled();
    view.unmount();
  });
});

describe("rename save (Issue #202: save again)", () => {

  const canvasRecord = (viewport: { x: number; y: number; zoom: number }) => ({
    version: 2,
    nodes: { a: { x: 100, y: 100 } },
    edges: {},
    viewport,
  });


  const created: Template = {
    name: "renamed",
    body: { steps: {} },
    created_at: "2026-01-02T00:00:00Z",
    updated_at: "2026-01-02T00:00:00Z",
    warnings: [],
    canvas: canvasRecord({ x: 12, y: 34, zoom: 1 }),
  };

  beforeEach(() => {
    apiMocks.validateTemplateBody.mockReset();
    apiMocks.saveTemplate.mockReset();
    apiMocks.deleteTemplate.mockReset();
    apiMocks.getTemplate.mockReset();
    apiMocks.getTemplateCanvas.mockReset();
    apiMocks.listTemplates.mockReset();
    apiMocks.validateTemplateBody.mockResolvedValue({ errors: [], warnings: [] });
    apiMocks.saveTemplate.mockResolvedValue(created);
    apiMocks.deleteTemplate.mockResolvedValue({ deleted: template.name });

    apiMocks.getTemplate.mockImplementation((_server: ServerEntry, name: string) =>
      Promise.resolve(name === created.name ? created : { ...template, canvas: canvasRecord({ x: 12, y: 34, zoom: 2 }) }),
    );
    apiMocks.getTemplateCanvas.mockImplementation((_server: ServerEntry, name: string) =>
      Promise.resolve({
        name,
        canvas: canvasRecord({ x: 12, y: 34, zoom: 2 }),
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      }),
    );
    healthMocks.useServersHealth.mockReturnValue([{ kind: "ok", info: null, latencyMs: 0 }] as never);
    useServersStore.setState({ servers: [server], activeServerId: server.id });
  });

  it("rename save after preserve——spring again", async () => {
    reactFlowSpy.setViewport.mockClear();
    reactFlowSpy.fitView.mockClear();
    const queryClient = new QueryClient();



    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[`/settings/templates/${template.name}?server=${server.id}`]}>
          <Routes>
            <Route path="/settings/templates/:name" element={<TemplateCanvasPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );


    const nameInput = await screen.findByPlaceholderText("template name");
    await waitFor(() => expect(reactFlowSpy.setViewport).toHaveBeenCalledTimes(1));


    fireEvent.change(nameInput, { target: { value: created.name } });
    await waitFor(() => expect(screen.getByTitle("template settings").textContent).toContain(created.name));


    const saveButton = screen.getAllByRole("button").find((button) => button.textContent?.includes("SAVE"));
    expect(saveButton).toBeTruthy();
    fireEvent.click(saveButton!);
    await waitFor(() => expect(apiMocks.saveTemplate).toHaveBeenCalledTimes(1));



    await waitFor(() => expect(queryClient.getQueryData(queryKeys.template(server.id, created.name))).toEqual(created));
    expect(queryClient.getQueryData(queryKeys.templateCanvas(server.id, created.name))).not.toBeNull();


    await waitFor(() => expect(screen.getByTitle("template settings").textContent).toContain(created.name));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 150));
    });



    expect(screen.getByTitle("template settings").textContent).toContain(created.name);
    expect(reactFlowSpy.setViewport).toHaveBeenCalledTimes(1);
    expect(reactFlowSpy.fitView).not.toHaveBeenCalled();
  });
});


describe("validation issue navigation", () => {
  it("shows a prompt title error on the matching input after Locate", async () => {
    const message = "Prompt title must be a non-empty single line.";
    apiMocks.validateTemplateBody.mockResolvedValue({
      errors: [message],
      warnings: [],
      issues: [{
        severity: "error",
        message,
        step_id: "a",
        field: "extra_input_titles",
        path: ["steps", "a", "extra_input_titles", "a.step_response"],
      }],
    });
    const current = { ...template, body: { name: template.name, entry: "a", steps: {
      a: {
        provider: "fake",
        config: "Read",
        extra_inputs: ["a.step_response"],
        extra_input_titles: { "a.step_response": "two\nlines" },
        routing: [{ when: true, to: "end" }],
      },
    } } };
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter>
      <TemplateEditor server={server} routeName={template.name} source={{ kind: "template", template: current, canvas: null }} metadata={null} fixture={null} />
    </MemoryRouter></QueryClientProvider>);

    fireEvent.click(await screen.findByRole("button", { name: "Locate" }));
    const input = screen.getByRole("textbox", { name: "Prompt title for a.step_response" });
    expect(input.getAttribute("aria-invalid")).toBe("true");
    expect(screen.getByRole("alert").textContent).toContain(message);
  });

  it("locates inputs, cycles to a routing error, and selects the affected rule", async () => {
    const errors = ["step a: extra_inputs missing writer", "step a routing[0]: missing target"];
    apiMocks.validateTemplateBody.mockResolvedValue({ errors, warnings: [], issues: [
      { message: errors[0], step_id: "a", field: "extra_inputs" },
      { message: errors[1], step_id: "a", field: "routing", rule_index: 0 },
    ] });
    const current = { ...template, body: { name: template.name, entry: "a", steps: {
      a: { provider: "fake", config: "Read", extra_inputs: ["missing.step_response"], routing: [{ when: true, to: "end" }] },
    } } };
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter>
      <TemplateEditor server={server} routeName={template.name} source={{ kind: "template", template: current, canvas: null }} metadata={null} fixture={null} />
    </MemoryRouter></QueryClientProvider>);
    fireEvent.click(await screen.findByRole("button", { name: "Locate" }));
    expect(screen.getByText("Additional inputs")).toBeTruthy();
    expect(reactFlowSpy.fitView).toHaveBeenCalledWith({ nodes: [{ id: "a" }], maxZoom: 1, duration: 200 });
    fireEvent.click(screen.getByRole("button", { name: "Next →" }));
    expect(screen.getByText("Transition")).toBeTruthy();
    expect(screen.getByTitle(errors[1]).textContent).toContain("2 / 2");
  });

  it("keeps warnings out of the error count and hides Locate for global warnings", async () => {
    apiMocks.validateTemplateBody.mockResolvedValue({
      errors: [],
      warnings: ["First warning", "Second warning"],
      issues: [
        { severity: "warning", message: "First warning", path: [] },
        { severity: "warning", message: "Second warning", path: [] },
      ],
    });
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter>
      <TemplateEditor server={server} routeName={template.name} source={{ kind: "template", template, canvas: null }} metadata={null} fixture={null} />
    </MemoryRouter></QueryClientProvider>);
    expect((await screen.findByTitle("First warning")).textContent).toContain("1 / 2");
    expect(screen.queryByRole("button", { name: "Locate" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Next →" }));
    expect(screen.getByTitle("Second warning").textContent).toContain("2 / 2");
  });

  it("does not offer Locate for template inputs errors", async () => {
    const message = "inputs must be a list of unique non-empty strings";
    apiMocks.validateTemplateBody.mockResolvedValue({
      errors: [message],
      warnings: [],
      issues: [{ severity: "error", message, field: "inputs", path: ["inputs"] }],
    });
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter>
      <TemplateEditor server={server} routeName={template.name} source={{ kind: "template", template, canvas: null }} metadata={null} fixture={null} />
    </MemoryRouter></QueryClientProvider>);

    expect((await screen.findByTitle(message)).textContent).toContain("1 / 1");
    expect(screen.queryByRole("button", { name: "Locate" })).toBeNull();
  });

  it("focuses the same template after each Locate click", async () => {
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
      configurable: true,
      value: vi.fn(),
    });
    const message = "timeout_seconds must be a positive finite number or null";
    apiMocks.validateTemplateBody.mockResolvedValue({
      errors: [message],
      warnings: [],
      issues: [{ severity: "error", message, field: "timeout_seconds", path: ["timeout_seconds"] }],
    });
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter>
      <TemplateEditor server={server} routeName={template.name} source={{ kind: "template", template, canvas: null }} metadata={null} fixture={null} />
    </MemoryRouter></QueryClientProvider>);
    const locate = await screen.findByRole("button", { name: "Locate" });
    fireEvent.click(locate);
    const input = screen.getByRole("textbox", { name: "turn timeout seconds" });
    await waitFor(() => expect(document.activeElement).toBe(input));
    input.blur();

    fireEvent.click(locate);

    await waitFor(() => expect(document.activeElement).toBe(input));
  });

  it("shows only errors when a report also contains warnings", async () => {
    apiMocks.validateTemplateBody.mockResolvedValue({
      errors: ["Broken routing"],
      warnings: ["Optional warning"],
      issues: [
        { severity: "error", message: "Broken routing", step_id: "a", field: "routing", rule_index: 0 },
        { severity: "warning", message: "Optional warning", path: [] },
      ],
    });
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter>
      <TemplateEditor server={server} routeName={template.name} source={{ kind: "template", template, canvas: null }} metadata={null} fixture={null} />
    </MemoryRouter></QueryClientProvider>);
    expect((await screen.findByTitle("Broken routing")).textContent).toContain("1 / 1");
    expect(screen.queryByText("Optional warning")).toBeNull();
  });
});
