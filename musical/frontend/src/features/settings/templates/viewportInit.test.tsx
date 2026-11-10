import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

import type { ServerEntry, Template } from "../../../lib/api/types";
import { TemplateEditor, type CanvasFixtureState, type CanvasSource } from "./TemplateEditor";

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
  body: { steps: {}, transitions: [] },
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
