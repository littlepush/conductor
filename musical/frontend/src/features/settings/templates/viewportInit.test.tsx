import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ServerEntry, Template } from "../../../lib/api/types";
import { queryKeys } from "../../../lib/query";
import { TemplateCanvasPage } from "../../../pages/settings/TemplateCanvasPage";
import { useServersStore } from "../../../stores/servers";
import { TemplateEditor, type CanvasFixtureState, type CanvasSource } from "./TemplateEditor";

// 模板 API 打桩（Issue #202 用例驱动真实 save 流程：改名 → SAVE）。
// 既有用例是 fixture 态（不发请求、不保存），不受此 mock 影响。
const apiMocks = vi.hoisted(() => ({
  validateTemplateBody: vi.fn(),
  saveTemplate: vi.fn(),
  deleteTemplate: vi.fn(),
  getTemplate: vi.fn(),
  getTemplateCanvas: vi.fn(),
  listTemplates: vi.fn(),
}));
vi.mock("../../../lib/api/templates", () => apiMocks);

// 探活打桩（Issue #202 用例走 TemplateCanvasPage 页面级渲染：jsdom 不发真探活）
const healthMocks = vi.hoisted(() => ({ useServersHealth: vi.fn() }));
vi.mock("../hooks", () => healthMocks);

// useReactFlow 打桩：视口初始化 effect 只经该 hook 拿实例。jsdom 里 d3 zoom
// 通道（panZoom / 尺寸测量）不可用，直接断言初始化调用；真实还原与居中表现
// 由浏览器走查覆盖。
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

describe("画布视口初始化（Issue #96：重开画布还原视口 / 按内容居中）", () => {
  it("视口有实际值（保存过的位置）：挂载后 setViewport 原样还原，不走 fitView", async () => {
    reactFlowSpy.setViewport.mockClear();
    reactFlowSpy.fitView.mockClear();
    renderEditor(fixtureWith({ viewport: { x: 12, y: 34, zoom: 0.82 } }));
    await waitFor(() => expect(reactFlowSpy.setViewport).toHaveBeenCalledWith({ x: 12, y: 34, zoom: 0.82 }));
    expect(reactFlowSpy.fitView).not.toHaveBeenCalled();
  });

  it("视口是缺省 0,0,1（无记录 / 新建）：挂载后 fitView 按内容计算中心区域", async () => {
    reactFlowSpy.setViewport.mockClear();
    reactFlowSpy.fitView.mockClear();
    renderEditor(fixtureWith({}));
    await waitFor(() => expect(reactFlowSpy.fitView).toHaveBeenCalledWith({ padding: 0.15, maxZoom: 1 }));
    expect(reactFlowSpy.setViewport).not.toHaveBeenCalled();
  });
});

describe("同路由来源刷新不重置视口（Issue #113：保存后视口跳 200%）", () => {
  // 画布形态记录（GET /api/templates/{name}/canvas 的内层 canvas）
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

  it("保存后的同源刷新（updated_at 变化、同路由）：视口不重新应用", async () => {
    reactFlowSpy.setViewport.mockClear();
    reactFlowSpy.fitView.mockClear();
    const view = render(editorUi(canvasRecord({ x: 12, y: 34, zoom: 0.82 }), "2026-01-01T00:00:00Z"));
    await waitFor(() => expect(reactFlowSpy.setViewport).toHaveBeenCalledTimes(1));
    view.rerender(editorUi(canvasRecord({ x: 12, y: 34, zoom: 0.82 }), "2026-01-02T00:00:00Z"));
    // 来源键变化的帧不再回套草稿视口（草稿 viewport 不跟随实时缩放，
    // 回套会把挂载时的旧缩放套回来——200% 跳变的根因）
    expect(reactFlowSpy.setViewport).toHaveBeenCalledTimes(1);
    expect(reactFlowSpy.fitView).not.toHaveBeenCalled();
    view.unmount();
  });

  it("同路由内容变化（记录视口不同）：保留当前视口，不回套记录值", async () => {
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

describe("改名保存不重置视口（Issue #202：改个字段点保存不是重新进入）", () => {
  // 画布形态记录（GET /api/templates/{name}/canvas 的内层 canvas）
  const canvasRecord = (viewport: { x: number; y: number; zoom: number }) => ({
    version: 2,
    nodes: { a: { x: 100, y: 100 } },
    edges: {},
    viewport,
  });

  // 改名保存后 createTemplate 的响应（新名字的模板详情，进缓存预写）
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
    // 读取按名字分派：旧名 → 初始模板；新名 → 保存后的响应（缓存失效重取用）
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

  it("页面级：改名保存后编辑器原地保留——不重置草稿、不重新应用视口", async () => {
    reactFlowSpy.setViewport.mockClear();
    reactFlowSpy.fitView.mockClear();
    const queryClient = new QueryClient();

    // 真实路由壳：save() 里的 navigate 改 URL 参数，页面按新名字重建查询——
    // 种子缓存有数据就不渲染「载入中」，编辑器不卸载（与生产路径一致）
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[`/settings/templates/${template.name}?server=${server.id}`]}>
          <Routes>
            <Route path="/settings/templates/:name" element={<TemplateCanvasPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    // 编辑器挂载（有画布记录 → 视口还原一次）
    const nameInput = await screen.findByPlaceholderText("template name");
    await waitFor(() => expect(reactFlowSpy.setViewport).toHaveBeenCalledTimes(1));

    // 右栏模板面板把名字改成新名（body.name 变化 → 草稿变脏）
    fireEvent.change(nameInput, { target: { value: created.name } });
    await waitFor(() => expect(screen.getByTitle("template settings").textContent).toContain(created.name));

    // 点 SAVE：走改名分支（POST 新名 + DELETE 旧名 + PUT 画布 + navigate）
    const saveButton = screen.getAllByRole("button").find((button) => button.textContent?.includes("SAVE"));
    expect(saveButton).toBeTruthy();
    fireEvent.click(saveButton!);
    await waitFor(() => expect(apiMocks.saveTemplate).toHaveBeenCalledTimes(1));

    // 修复 a：新名字的模板详情缓存已预写——navigate 后详情查询立即有数据，
    // 页面不会先渲染「载入中」把编辑器卸掉再重挂（页面跳动的来源）
    await waitFor(() => expect(queryClient.getQueryData(queryKeys.template(server.id, created.name))).toEqual(created));
    expect(queryClient.getQueryData(queryKeys.templateCanvas(server.id, created.name))).not.toBeNull();

    // navigate 已生效：路由到新名字。等失效重取与视口 effect（双 rAF）跑完
    await waitFor(() => expect(screen.getByTitle("template settings").textContent).toContain(created.name));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 150));
    });

    // 修复 b：保存引起的路由切换不重新应用视口（按记录恢复会把恒写 1 的
    // zoom 套回来，缩放被重置 100%——Issue #202 的根因）；草稿也原地保留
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

  it("focuses the same template field after each Locate click", async () => {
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
