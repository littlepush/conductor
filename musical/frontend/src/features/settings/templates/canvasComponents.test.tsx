import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ListEditor, reorderValues } from "./ListEditor";
import { StepNode } from "./StepNode";
import { buildCanvasEdges, buildCanvasNodes, dragCursorFor, type StepNodeData } from "./canvasNodes";
import { stepTargetLine } from "./model";
import { ensureEdgeSpecs, initialCanvasFromTemplate, TERMINAL_SIZES, type CanvasDraft } from "./canvasModel";
import type { Pt, Vec } from "./edgeGeometry";
import type { SegmentDrag } from "./pointRoute";
import type { BranchDraft, TemplateDraft } from "./model";
import { END_NODE_ID } from "./model";
import { saveTemplateLayout, loadTemplateLayout } from "../../../lib/storage/templateLayout";

/** 最小可跑草稿：两个上下排列的 agent 步骤，a 的步骤规则表带一条规则（v4）。 */
function draftWithBranches(branches: BranchDraft[]): TemplateDraft {
  return {
    name: "t",
    entry: "a",
    timeoutSeconds: null,
    maxParallel: null,
    onAbnormalExit: "restart",
    maxResumeDepth: 3,
    formatter: null,
    finalResponse: { kind: "last_step" },
    extra: {},
    steps: [
      { id: "a", type: "agent", provider: "p", agent: null, thoughtLevel: null, workdir: undefined, timeoutSeconds: null, config: "x", extraInputs: [], extraInputTitles: {}, routing: branches, outputs: [], extra: {} },
      { id: "b", type: "agent", provider: "p", agent: null, thoughtLevel: null, workdir: undefined, timeoutSeconds: null, config: "y", extraInputs: [], extraInputTitles: {}, routing: [], outputs: [], extra: {} },
    ],
  };
}

// 画布组件行为测试：视觉状态以像素对比为准（S3.3.3 / C-Step_Node），这里只锁交互。

describe("ListEditor", () => {
  it("底部行 ⏎ 提交为新行并继续等待下一个", () => {
    const onChange = vi.fn();
    render(<ListEditor values={["通过"]} onChange={onChange} />);
    fireEvent.click(screen.getByText("type + ⏎ to add…"));
    const input = screen.getByPlaceholderText("type + ⏎ to add…");
    fireEvent.change(input, { target: { value: "需修改" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith(["通过", "需修改"]);
    // 提交后输入框还在（继续等待下一个）
    expect(screen.getByPlaceholderText("type + ⏎ to add…")).toBeTruthy();
  });

  it("重名提交被拒绝：不触发 onChange", () => {
    const onChange = vi.fn();
    render(<ListEditor values={["通过"]} onChange={onChange} />);
    fireEvent.click(screen.getByText("type + ⏎ to add…"));
    const input = screen.getByPlaceholderText("type + ⏎ to add…");
    fireEvent.change(input, { target: { value: "通过" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onChange).not.toHaveBeenCalled();
  });

  it("点击值进入编辑：⏎ 提交改动，esc 取消", () => {
    const onChange = vi.fn();
    render(<ListEditor values={["通过", "需修改"]} onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: "需修改" }));
    const input = screen.getByDisplayValue("需修改");
    fireEvent.change(input, { target: { value: "需复核" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith(["通过", "需复核"]);

    onChange.mockClear();
    fireEvent.click(screen.getByRole("button", { name: "通过" }));
    const input2 = screen.getByDisplayValue("通过");
    fireEvent.change(input2, { target: { value: "改" } });
    fireEvent.keyDown(input2, { key: "Escape" });
    expect(onChange).not.toHaveBeenCalled();
  });

  it("点击 × 立即删除该行（无确认）", () => {
    const onChange = vi.fn();
    render(<ListEditor values={["通过", "需修改"]} onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: "remove 需修改" }));
    expect(onChange).toHaveBeenCalledWith(["通过"]);
  });

  it("reorderValues：拖到后方与前方", () => {
    expect(reorderValues(["a", "b", "c"], 0, 2)).toEqual(["b", "c", "a"]);
    expect(reorderValues(["a", "b", "c"], 2, 0)).toEqual(["c", "a", "b"]);
    expect(reorderValues(["a", "b"], 1, 1)).toEqual(["a", "b"]);
  });
});

describe("StepNode", () => {
  it("agent 步骤：图标 / 名字 / 目标行 / 契约与产物徽章 / ENTRY 标记", () => {
    render(
      <StepNode
        name="clara_review"
        stepType="agent"
        entry
        target="opencode · clara"
        contract="verdict"
        artifact="review_verdict"
      />,
    );
    expect(screen.getByText("clara_review")).toBeTruthy();
    expect(screen.getByText("ENTRY")).toBeTruthy();
    expect(screen.getByText("opencode · clara")).toBeTruthy();
    expect(screen.getByText("✦ verdict")).toBeTruthy();
    expect(screen.getByText("review_verdict")).toBeTruthy();
  });

  it("human 步骤：手掌图标与 in: 输入徽章", () => {
    render(<StepNode name="manual_review" stepType="human" target="type: human" inputs={["plan"]} />);
    expect(screen.getByText("manual_review")).toBeTruthy();
    expect(screen.getByText("type: human")).toBeTruthy();
    expect(screen.getByText("in: plan")).toBeTruthy();
    expect(screen.queryByText("ENTRY")).toBeNull();
  });
});


describe("buildCanvasEdges", () => {
  const colors = { edge: "#fff", accent: "#0f0" };
  // a 在上（y=0）、b 在下（y=200）：垂直对齐
  const positions = { a: { x: 0, y: 0 }, b: { x: 0, y: 200 } };
  // v4：规则长在步骤内——backward（b → a）声明在步骤 b 上，draftWithBranches 只写 a 的表，
  // 这里改为直接构造双步骤草稿
  const forward: BranchDraft = { id: "t1", when: { kind: "true" }, to: { kind: "steps", ids: ["b"] } };
  const backward: BranchDraft = { id: "t2", when: { kind: "true" }, to: { kind: "steps", ids: ["a"] } };
  const draftBothDirections: TemplateDraft = {
    ...draftWithBranches([forward]),
    steps: [
      { id: "a", type: "agent", provider: "p", agent: null, thoughtLevel: null, workdir: undefined, timeoutSeconds: null, config: "x", extraInputs: [], extraInputTitles: {}, routing: [forward], outputs: [], extra: {} },
      { id: "b", type: "agent", provider: "p", agent: null, thoughtLevel: null, workdir: undefined, timeoutSeconds: null, config: "y", extraInputs: [], extraInputTitles: {}, routing: [backward], outputs: [], extra: {} },
    ],
  };
  // 画布草稿：查表渲染的输入（位置 + 连线形态记录）
  const canvasOf = (edges: Record<string, { sourceHandle: string; targetHandle: string; offset: number }> = {}) => ({
    nodes: positions,
    edges,
    viewport: { x: 0, y: 0, zoom: 1 },
  });

  it("双向转移（折线五段模型）：两条边走同一对节点边、零偏移，默认重叠为直线，分离交给拖拽（Issue #99 设计口径）", () => {
    const edges = buildCanvasEdges(draftBothDirections, canvasOf(), colors);
    expect(edges).toHaveLength(2);
    expect(edges[0].data).toMatchObject({ offset: 0 });
    expect(edges[1].data).toMatchObject({ offset: 0 });
    expect(edges[0].sourceHandle).toBe("out-bottom");
    expect(edges[1].sourceHandle).toBe("out-top");
  });

  it("单向转移走对向连接点、零偏移（默认最佳路线）", () => {
    const edges = buildCanvasEdges(draftWithBranches([forward]), canvasOf(), colors);
    expect(edges).toHaveLength(1);
    expect(edges[0].sourceHandle).toBe("out-bottom");
    expect(edges[0].targetHandle).toBe("in-top");
    expect(edges[0].data).toMatchObject({ offset: 0 });
  });

  it("画布记录的连接点与主干偏移优先于推导，渲染只查表（拖线形态不再被覆盖）", () => {
    const canvas = canvasOf({ "a->b#0": { sourceHandle: "out-right", targetHandle: "in-right", offset: 0 } });
    const edges = buildCanvasEdges(draftWithBranches([forward]), canvas, colors);
    expect(edges[0].sourceHandle).toBe("out-right");
    expect(edges[0].targetHandle).toBe("in-right");
    const offsetCanvas = canvasOf({ "a->b#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 120 } });
    const offsetEdges = buildCanvasEdges(draftWithBranches([forward]), offsetCanvas, colors);
    expect(offsetEdges[0].data).toMatchObject({ offset: 120 });
  });

  it("点拖动 / 复位 / 连接点拖动回调注入连线 data", () => {
    const onOffsetReset = (edgeId: string) => void edgeId;
    const onPointDragStart = (edgeId: string, drag: SegmentDrag, startClient: Pt, gripIndices: number[]) => void [edgeId, drag, startClient, gripIndices];
    const onEndpointDragStart = (edgeId: string, which: "source" | "target", startClient: Pt) => void [edgeId, which, startClient];
    const edges = buildCanvasEdges(draftWithBranches([forward]), canvasOf(), colors, { onOffsetReset, onPointDragStart, onEndpointDragStart });
    expect((edges[0].data as { onOffsetReset?: unknown }).onOffsetReset).toBe(onOffsetReset);
    expect((edges[0].data as { onPointDragStart?: unknown }).onPointDragStart).toBe(onPointDragStart);
    expect((edges[0].data as { onEndpointDragStart?: unknown }).onEndpointDragStart).toBe(onEndpointDragStart);
  });

  it("段级折点（waypoints）从画布记录透传进连线 data（Issue #116 段级渲染输入）", () => {
    const corners = [{ x: 200, y: -40 }, { x: 260, y: -40 }, { x: 260, y: 30 }, { x: 300, y: 30 }];
    const canvas = {
      nodes: { a: { x: 0, y: 0 }, b: { x: 0, y: 200 } },
      edges: { "a->b#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0, waypoints: corners } },
      viewport: { x: 0, y: 0, zoom: 1 },
    };
    const edges = buildCanvasEdges(draftWithBranches([forward]), canvas as unknown as CanvasDraft, colors);
    expect((edges[0].data as { waypoints?: Pt[] }).waypoints).toEqual(corners);
  });

  it("目标节点不在画布上时其连线不渲染（终态节点显式删除、规则保留）", () => {
    const canvas = { nodes: { a: { x: 0, y: 0 } }, edges: {}, viewport: { x: 0, y: 0, zoom: 1 } };
    const toEnd: BranchDraft = { id: "t3", when: { kind: "true" }, to: { kind: "end" } };
    const edges = buildCanvasEdges(draftWithBranches([toEnd]), canvas, colors);
    expect(edges).toHaveLength(0);
  });

  it("选中态显式受控：interaction 传入的选中连线 id 写进边 selected", () => {
    const edges = buildCanvasEdges(draftWithBranches([forward]), canvasOf(), colors, { selectedEdgeIds: new Set([edgesIdOf(forward.id, "b")]) });
    expect(edges[0].selected).toBe(true);
    const others = buildCanvasEdges(draftWithBranches([forward]), canvasOf(), colors, { selectedEdgeIds: new Set<string>() });
    expect(others[0].selected).toBe(false);
  });
});

/** 边 id = 分支本地 id :: 目标（buildCanvasEdges 的编号规则）。 */
function edgesIdOf(transitionId: string, target: string): string {
  return `${transitionId}::${target}`;
}

describe("上一帧引用复用（拖拽全屏重绘治理，Issue #95）", () => {
  const draft = draftWithBranches([{ id: "t1", when: { kind: "true" }, to: { kind: "steps", ids: ["b"] } }]);
  const canvas: CanvasDraft = {
    nodes: { a: { x: 0, y: 0 }, b: { x: 0, y: 200 } },
    edges: { "a->b#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0 } },
    viewport: { x: 0, y: 0, zoom: 1 },
  };

  it("内容未变的节点复用上一帧对象引用，被拖动的节点换新对象", () => {
    const first = buildCanvasNodes(draft, canvas, "a", null);
    const second = buildCanvasNodes(draft, canvas, "a", null, first);
    expect(second[0]).toBe(first[0]);
    expect(second[1]).toBe(first[1]);
    // 拖动 b：只有 b 换新对象
    const dragged = buildCanvasNodes(draft, { ...canvas, nodes: { ...canvas.nodes, b: { x: 30, y: 230 } } }, "a", null, first);
    expect(dragged[0]).toBe(first[0]);
    expect(dragged[1]).not.toBe(first[1]);
  });

  it("连线引用稳定化（Issue #98）：节点移动 / 选中变化不换连线对象；连接点、偏移、回调、换色才换", () => {
    const first = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" });
    const second = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" }, undefined, first);
    expect(second[0]).toBe(first[0]);
    // 节点移动不再换连线对象（几何由 TemplateEdge 按 RF 实时锚点现算，
    // 连线对象里已无位置派生字段——拖拽连线跟随且不重挂）
    const dragged = buildCanvasEdges(
      draft,
      { ...canvas, nodes: { ...canvas.nodes, b: { x: 30, y: 230 } } },
      { edge: "#fff", accent: "#0f0" },
      undefined,
      first,
    );
    expect(dragged[0]).toBe(first[0]);
    // 选中态变化换新对象（受控选中要落到 RF）
    const selected = buildCanvasEdges(
      draft,
      canvas,
      { edge: "#fff", accent: "#0f0" },
      { selectedEdgeIds: new Set(["t1::b"]) },
      first,
    );
    expect(selected[0]).not.toBe(first[0]);
    // 偏移变化换新对象
    const offsetChanged = buildCanvasEdges(
      draft,
      { ...canvas, edges: { "a->b#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 80 } } },
      { edge: "#fff", accent: "#0f0" },
      undefined,
      first,
    );
    expect(offsetChanged[0]).not.toBe(first[0]);
    // 皮肤换色换新对象（描边颜色要刷新）
    const recolored = buildCanvasEdges(draft, canvas, { edge: "#123456", accent: "#0f0" }, undefined, first);
    expect(recolored[0]).not.toBe(first[0]);
  });

  it("拖拽预览变化必须换新边对象，未被拖的边保持引用稳定（Issue #111：拖动实时重绘的前提）", () => {
    const first = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" });
    // 被拖边（t1::b）带上预览：换新对象，预览帧才能进重渲染
    const preview = {
      edgeId: "t1::b",
      endpoint: { which: "source" as const, handleId: "out-bottom", pos: { x: 95, y: 140 } as Pt, normal: { x: 0, y: 1 } as Vec },
    };
    const dragging = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" }, { edgeDragPreview: preview }, first);
    expect(dragging[0]).not.toBe(first[0]);
    expect((dragging[0].data as { dragPreview: unknown }).dragPreview).toBe(preview);
    // 预览逐帧更新（指针移动）：再次换新对象，路径跟随指针
    const moved = { ...preview, endpoint: { ...preview.endpoint, pos: { x: 95, y: 150 } } };
    const draggingNext = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" }, { edgeDragPreview: moved }, dragging);
    expect(draggingNext[0]).not.toBe(dragging[0]);
    // 松手清空预览：换新对象（提交值已经写进画布记录的 offset）
    const released = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" }, { edgeDragPreview: null }, draggingNext);
    expect(released[0]).not.toBe(draggingNext[0]);
    // 无预览的帧间构建：引用保持稳定（不产生额外重渲染）
    const stable = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" }, { edgeDragPreview: null }, first);
    expect(stable[0]).toBe(first[0]);
  });

  it("ensureEdgeSpecs：加载时对无记录连线首次定形（渲染期不再逐帧推导）", () => {
    const bare = initialCanvasFromTemplate(draft);
    expect(Object.keys(bare.edges)).toHaveLength(0);
    const ensured = ensureEdgeSpecs(bare, draft);
    expect(Object.keys(ensured.edges)).toEqual(["a->b#0"]);
    // 幂等：再次执行不产生变化
    expect(ensureEdgeSpecs(ensured, draft)).toBe(ensured);
  });
});

describe("templateLayout handles 记忆", () => {
  it("saveTemplateLayout 位置保存不清掉连接点记忆，显式传入时覆盖", () => {
    localStorage.clear();
    saveTemplateLayout("srv", "tpl", { a: { x: 1, y: 2 } }, { x: 0, y: 0, zoom: 1 }, { "a->b": { sourceHandle: "out-bottom", targetHandle: "in-top" } });
    // 只保存位置（拖节点触发）：连接点记忆保留
    saveTemplateLayout("srv", "tpl", { a: { x: 3, y: 4 } }, { x: 0, y: 0, zoom: 1 });
    const kept = loadTemplateLayout("srv", "tpl");
    expect(kept?.handles?.["a->b"]).toEqual({ sourceHandle: "out-bottom", targetHandle: "in-top" });
    // 显式传入：覆盖
    saveTemplateLayout("srv", "tpl", { a: { x: 3, y: 4 } }, undefined, { "a->b": { sourceHandle: "out-top", targetHandle: "in-bottom" } });
    expect(loadTemplateLayout("srv", "tpl")?.handles?.["a->b"]?.sourceHandle).toBe("out-top");
    localStorage.clear();
  });
});

describe("dragCursorFor（Issue #113：拖拽光标与位移轴一致）", () => {
  it("主干轴水平 → 偏移沿垂直方向（↕ ns-resize）", () => {
    expect(dragCursorFor({ x: 1, y: 0 }, true)).toBe("ns-resize");
    expect(dragCursorFor({ x: -1, y: 0 }, true)).toBe("ns-resize");
  });

  it("主干轴竖直 → 偏移沿水平方向（↔ ew-resize）", () => {
    expect(dragCursorFor({ x: 0, y: 1 }, true)).toBe("ew-resize");
    expect(dragCursorFor({ x: 0, y: -1 }, true)).toBe("ew-resize");
  });

  it("无主干可移（L 形）不提示可拖", () => {
    expect(dragCursorFor({ x: 1, y: 0 }, false)).toBe("default");
    expect(dragCursorFor({ x: 0, y: 1 }, false)).toBe("default");
  });
});

describe("buildCanvasNodes（Issue #130 终态盒宽 / Issue #127 连接点抓取信息）", () => {
  it("终态节点显式尺寸 = 药丸自然宽度常量，不再与步骤节点等宽", () => {
    const draft = draftWithBranches([{ id: "t9", when: { kind: "true" }, to: { kind: "end" } }]);
    const canvas = initialCanvasFromTemplate(draft);
    const nodes = buildCanvasNodes(draft, canvas);
    const end = nodes.find((node) => node.id === END_NODE_ID);
    expect(end?.width).toBe(TERMINAL_SIZES[END_NODE_ID].width);
    expect(end?.width).toBeLessThan(190);
    expect(end?.measured?.width).toBe(TERMINAL_SIZES[END_NODE_ID].width);
  });

  it("节点 data 携带附着线端的连接点抓取信息（四边常显 + 附着加亮的输入）", () => {
    const draft = draftWithBranches([{ id: "t1", when: { kind: "true" }, to: { kind: "steps", ids: ["b"] } }]);
    const canvas: CanvasDraft = {
      nodes: { a: { x: 0, y: 0 }, b: { x: 0, y: 200 } },
      edges: { "a->b#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0 } },
      viewport: { x: 0, y: 0, zoom: 1 },
    };
    const nodes = buildCanvasNodes(draft, canvas);
    expect((nodes[0].data as StepNodeData).connectionPoints).toEqual([
      { side: "bottom", edgeId: "t1::b", which: "source", handleId: "out-bottom" },
    ]);
    // 目标节点带 target 端抓取信息
    expect((nodes[1].data as StepNodeData).connectionPoints).toEqual([
      { side: "top", edgeId: "t1::b", which: "target", handleId: "in-top" },
    ]);
  });

  it("状态机输入（Issue #145）：拖动节点与选中线两端经 interaction 写进节点 data", () => {
    const draft = draftWithBranches([{ id: "t1", when: { kind: "true" }, to: { kind: "steps", ids: ["b"] } }]);
    const canvas: CanvasDraft = {
      nodes: { a: { x: 0, y: 0 }, b: { x: 0, y: 200 } },
      edges: { "a->b#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0 } },
      viewport: { x: 0, y: 0, zoom: 1 },
    };
    const nodes = buildCanvasNodes(draft, canvas, null, null, [], {
      edgeDragPreview: null,
      draggingNodeId: "a",
      lineEnds: { fromNodeId: "a", fromSide: "bottom", toNodeId: "b", toSide: "top" },
      onConnectionPointGrab: () => {},
    });
    const a = nodes[0].data as StepNodeData;
    const b = nodes[1].data as StepNodeData;
    // 被拖节点：状态 4（边框点全显、意图点隐藏）
    expect(a.nodeDragActive).toBe(true);
    expect(b.nodeDragActive).toBe(false);
    // 选中线两端：状态 3（a 承载 source 端 / b 承载 target 端，各在自身边框中点）
    expect(a.lineEndSourceSide).toBe("bottom");
    expect(a.lineEndTargetSide).toBeNull();
    expect(b.lineEndSourceSide).toBeNull();
    expect(b.lineEndTargetSide).toBe("top");
    // 无选中线 / 无拖动：全部为空
    const plain = buildCanvasNodes(draft, canvas);
    expect((plain[0].data as StepNodeData).nodeDragActive).toBeFalsy();
    expect((plain[0].data as StepNodeData).lineEndSourceSide).toBeNull();
    expect((plain[1].data as StepNodeData).lineEndTargetSide).toBeNull();
  });
});

// ---------- 多 provider 候选：节点执行者行（model.stepTargetLine） ----------

describe("stepTargetLine（画布节点目标行，providers 候选）", () => {
  const base = { id: "a", type: "agent" as const, config: "x", extraInputs: [], extraInputTitles: {}, routing: [], outputs: [], extra: {} };

  it("列表写法显示第一家与候选总数；单候选列表与旧格式不加标记", () => {
    expect(
      stepTargetLine({ ...base, providers: [{ provider: "kimi" }, { provider: "codex" }] }),
    ).toBe("Agent · kimi ×2");
    expect(stepTargetLine({ ...base, providers: [{ provider: "kimi", agent: "plan" }] })).toBe("Agent · kimi · plan");
    expect(stepTargetLine({ ...base, provider: "kimi", agent: "plan" })).toBe("Agent · kimi · plan");
  });
});
