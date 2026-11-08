// MermaidDiagram 渲染宿主回归测试（2026-11-09「流式输出 mermaid 图整页疯狂
// 抖动」缺陷，Issue #86）：
// - mermaid.render 不传容器时会把装着整张图的临时 div 挂进 document.body 参与
//   文档流，渲染期间把页面顶出原生滚动条，流式输出随渲染反复出现 / 消失 → 整
//   页横抖；断言组件必须把挂在 body 上的视口外宿主（fixed、0×0、overflow
//   hidden）作为容器传给 mermaid.render；
// - 宿主是模块级单例：多实例复用同一份，组件卸载后宿主保留在 body 上；
// - 流式增量（code 连续变化）被 200ms 收尾去抖合并，只渲染最后一个值。

import { render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const renderMock = vi.fn();

// mermaid 在 jsdom 里渲染不了（无布局），mock 成立即成功，聚焦容器参数本身
vi.mock("mermaid", () => ({
  default: {
    initialize: vi.fn(),
    render: (...args: unknown[]) => renderMock(...args),
  },
}));

// jsdom 缺 ResizeObserver：组件依赖链里的滚动容器挂载时需要，桩成空实现
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  },
);

import { MermaidDiagram } from "./MermaidDiagram";

describe("MermaidDiagram 渲染宿主", () => {
  afterEach(() => {
    renderMock.mockReset();
  });

  it("render 收到挂在 body 上的视口外宿主容器（fixed、0×0、overflow hidden）", async () => {
    renderMock.mockResolvedValue({ svg: "<svg />", bindFunctions: undefined });
    const { container } = render(<MermaidDiagram code={"flowchart TD\n  A --> B"} />);
    await vi.waitFor(() => expect(renderMock).toHaveBeenCalled());
    const [id, code, host] = renderMock.mock.calls[0] as [string, string, HTMLElement];
    expect(id).toMatch(/^mermaid/);
    expect(code).toContain("A --> B");
    // 宿主挂在 body 上（不在组件树里——隐藏实例子树无布局，getBBox 量不准）
    expect(host.parentElement).toBe(document.body);
    // 视口外规格：fixed 不参与文档滚动溢出；0×0 + overflow hidden 零占位零绘制
    expect(host.style.position).toBe("fixed");
    expect(host.style.width).toBe("0px");
    expect(host.style.height).toBe("0px");
    expect(host.style.overflow).toBe("hidden");
    expect(host.getAttribute("aria-hidden")).toBe("true");
    // 渲染成功落进 ok 态
    await vi.waitFor(() => expect(container.querySelector("svg")).not.toBeNull());
  });

  it("宿主是模块级单例：多实例复用同一份，组件卸载后保留", async () => {
    renderMock.mockResolvedValue({ svg: "<svg />", bindFunctions: undefined });
    const first = render(<MermaidDiagram code={"flowchart TD\n  A --> B"} />);
    await vi.waitFor(() => expect(renderMock).toHaveBeenCalled());
    const host = renderMock.mock.calls[0][2] as HTMLElement;
    first.unmount();
    // 卸载后宿主保留（不随实例生命周期）
    expect(host.isConnected).toBe(true);
    // 第二个实例复用同一宿主（mermaid 串行排队，共用安全）
    render(<MermaidDiagram code={"flowchart TD\n  B --> C"} />);
    await vi.waitFor(() => expect(renderMock.mock.calls.length).toBeGreaterThanOrEqual(2));
    expect(renderMock.mock.calls[1][2]).toBe(host);
  });

  it("流式增量连续变化 code 只触发收尾一次渲染（去抖合并到最后值）", async () => {
    renderMock.mockResolvedValue({ svg: "<svg />", bindFunctions: undefined });
    const view = render(<MermaidDiagram code="A" />);
    await vi.waitFor(() => expect(renderMock).toHaveBeenCalledTimes(1));
    // 200ms 去抖窗口内连续两个增量：同步断言时不应有新渲染发起
    view.rerender(<MermaidDiagram code={"A\nB"} />);
    view.rerender(<MermaidDiagram code={"A\nB\nC"} />);
    expect(renderMock).toHaveBeenCalledTimes(1);
    // 窗口过后只渲染一次，且是最后一个值
    await vi.waitFor(() => expect(renderMock).toHaveBeenCalledTimes(2));
    expect(renderMock.mock.calls[1][1]).toBe("A\nB\nC");
  });
});
