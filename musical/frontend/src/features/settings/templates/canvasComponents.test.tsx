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



describe("ListEditor", () => {
  it("⏎ submit new continue waiting under", () => {
    const onChange = vi.fn();
    render(<ListEditor values={["approve"]} onChange={onChange} />);
    fireEvent.click(screen.getByText("type + ⏎ to add…"));
    const input = screen.getByPlaceholderText("type + ⏎ to add…");
    fireEvent.change(input, { target: { value: "requires changes" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith(["approve", "requires changes"]);

    expect(screen.getByPlaceholderText("type + ⏎ to add…")).toBeTruthy();
  });

  it("duplicate name submit was decline: do not trigger onChange", () => {
    const onChange = vi.fn();
    render(<ListEditor values={["approve"]} onChange={onChange} />);
    fireEvent.click(screen.getByText("type + ⏎ to add…"));
    const input = screen.getByPlaceholderText("type + ⏎ to add…");
    fireEvent.change(input, { target: { value: "approve" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onChange).not.toHaveBeenCalled();
  });

  it("submits a new row with Enter and cancels with Escape", () => {
    const onChange = vi.fn();
    render(<ListEditor values={["approve", "requires changes"]} onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: "requires changes" }));
    const input = screen.getByDisplayValue("requires changes");
    fireEvent.change(input, { target: { value: "needs review" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith(["approve", "needs review"]);

    onChange.mockClear();
    fireEvent.click(screen.getByRole("button", { name: "approve" }));
    const input2 = screen.getByDisplayValue("approve");
    fireEvent.change(input2, { target: { value: "change" } });
    fireEvent.keyDown(input2, { key: "Escape" });
    expect(onChange).not.toHaveBeenCalled();
  });

  it("click × delete (without confirm)", () => {
    const onChange = vi.fn();
    render(<ListEditor values={["approve", "requires changes"]} onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: "remove requires changes" }));
    expect(onChange).toHaveBeenCalledWith(["approve"]);
  });

  it("reorderValues: after and before", () => {
    expect(reorderValues(["a", "b", "c"], 0, 2)).toEqual(["b", "c", "a"]);
    expect(reorderValues(["a", "b", "c"], 2, 0)).toEqual(["c", "a", "b"]);
    expect(reorderValues(["a", "b"], 1, 1)).toEqual(["a", "b"]);
  });
});

describe("StepNode", () => {
  it("agent step: / name / / and / ENTRY mark", () => {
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

  it("human step: and in: input badge", () => {
    render(<StepNode name="manual_review" stepType="human" target="type: human" inputs={["plan"]} />);
    expect(screen.getByText("manual_review")).toBeTruthy();
    expect(screen.getByText("type: human")).toBeTruthy();
    expect(screen.getByText("in: plan")).toBeTruthy();
    expect(screen.queryByText("ENTRY")).toBeNull();
  });
});


describe("buildCanvasEdges", () => {
  const colors = { edge: "#fff", accent: "#0f0" };

  const positions = { a: { x: 0, y: 0 }, b: { x: 0, y: 200 } };


  const forward: BranchDraft = { id: "t1", when: { kind: "true" }, to: { kind: "steps", ids: ["b"] } };
  const backward: BranchDraft = { id: "t2", when: { kind: "true" }, to: { kind: "steps", ids: ["a"] } };
  const draftBothDirections: TemplateDraft = {
    ...draftWithBranches([forward]),
    steps: [
      { id: "a", type: "agent", provider: "p", agent: null, thoughtLevel: null, workdir: undefined, timeoutSeconds: null, config: "x", extraInputs: [], extraInputTitles: {}, routing: [forward], outputs: [], extra: {} },
      { id: "b", type: "agent", provider: "p", agent: null, thoughtLevel: null, workdir: undefined, timeoutSeconds: null, config: "y", extraInputs: [], extraInputTitles: {}, routing: [backward], outputs: [], extra: {} },
    ],
  };

  const canvasOf = (edges: Record<string, { sourceHandle: string; targetHandle: string; offset: number }> = {}) => ({
    nodes: positions,
    edges,
    viewport: { x: 0, y: 0, zoom: 1 },
  });

  it("(model): default (Issue #99)", () => {
    const edges = buildCanvasEdges(draftBothDirections, canvasOf(), colors);
    expect(edges).toHaveLength(2);
    expect(edges[0].data).toMatchObject({ offset: 0 });
    expect(edges[1].data).toMatchObject({ offset: 0 });
    expect(edges[0].sourceHandle).toBe("out-bottom");
    expect(edges[1].sourceHandle).toBe("out-top");
  });

  it("uses opposing handles with no offset for a one-way transition", () => {
    const edges = buildCanvasEdges(draftWithBranches([forward]), canvasOf(), colors);
    expect(edges).toHaveLength(1);
    expect(edges[0].sourceHandle).toBe("out-bottom");
    expect(edges[0].targetHandle).toBe("in-top");
    expect(edges[0].data).toMatchObject({ offset: 0 });
  });

  it("and render only ()", () => {
    const canvas = canvasOf({ "a->b#0": { sourceHandle: "out-right", targetHandle: "in-right", offset: 0 } });
    const edges = buildCanvasEdges(draftWithBranches([forward]), canvas, colors);
    expect(edges[0].sourceHandle).toBe("out-right");
    expect(edges[0].targetHandle).toBe("in-right");
    const offsetCanvas = canvasOf({ "a->b#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 120 } });
    const offsetEdges = buildCanvasEdges(draftWithBranches([forward]), offsetCanvas, colors);
    expect(offsetEdges[0].data).toMatchObject({ offset: 120 });
  });

  it("/ / data", () => {
    const onOffsetReset = (edgeId: string) => void edgeId;
    const onPointDragStart = (edgeId: string, drag: SegmentDrag, startClient: Pt, gripIndices: number[]) => void [edgeId, drag, startClient, gripIndices];
    const onEndpointDragStart = (edgeId: string, which: "source" | "target", startClient: Pt) => void [edgeId, which, startClient];
    const edges = buildCanvasEdges(draftWithBranches([forward]), canvasOf(), colors, { onOffsetReset, onPointDragStart, onEndpointDragStart });
    expect((edges[0].data as { onOffsetReset?: unknown }).onOffsetReset).toBe(onOffsetReset);
    expect((edges[0].data as { onPointDragStart?: unknown }).onPointDragStart).toBe(onPointDragStart);
    expect((edges[0].data as { onEndpointDragStart?: unknown }).onEndpointDragStart).toBe(onEndpointDragStart);
  });

  it("(waypoints) data(Issue #116 input)", () => {
    const corners = [{ x: 200, y: -40 }, { x: 260, y: -40 }, { x: 260, y: 30 }, { x: 300, y: 30 }];
    const canvas = {
      nodes: { a: { x: 0, y: 0 }, b: { x: 0, y: 200 } },
      edges: { "a->b#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0, waypoints: corners } },
      viewport: { x: 0, y: 0, zoom: 1 },
    };
    const edges = buildCanvasEdges(draftWithBranches([forward]), canvas as unknown as CanvasDraft, colors);
    expect((edges[0].data as { waypoints?: Pt[] }).waypoints).toEqual(corners);
  });

  it("when (delete, rule preserve)", () => {
    const canvas = { nodes: { a: { x: 0, y: 0 } }, edges: {}, viewport: { x: 0, y: 0, zoom: 1 } };
    const toEnd: BranchDraft = { id: "t3", when: { kind: "true" }, to: { kind: "end" } };
    const edges = buildCanvasEdges(draftWithBranches([toEnd]), canvas, colors);
    expect(edges).toHaveLength(0);
  });

  it("keeps the selected step ID during selection interactions", () => {
    const edges = buildCanvasEdges(draftWithBranches([forward]), canvasOf(), colors, { selectedEdgeIds: new Set([edgesIdOf(forward.id, "b")]) });
    expect(edges[0].selected).toBe(true);
    const others = buildCanvasEdges(draftWithBranches([forward]), canvasOf(), colors, { selectedEdgeIds: new Set<string>() });
    expect(others[0].selected).toBe(false);
  });
});


function edgesIdOf(transitionId: string, target: string): string {
  return `${transitionId}::${target}`;
}

describe("canvas selection behavior (Issue #95)", () => {
  const draft = draftWithBranches([{ id: "t1", when: { kind: "true" }, to: { kind: "steps", ids: ["b"] } }]);
  const canvas: CanvasDraft = {
    nodes: { a: { x: 0, y: 0 }, b: { x: 0, y: 200 } },
    edges: { "a->b#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0 } },
    viewport: { x: 0, y: 0, zoom: 1 },
  };

  it("content new", () => {
    const first = buildCanvasNodes(draft, canvas, "a", null);
    const second = buildCanvasNodes(draft, canvas, "a", null, first);
    expect(second[0]).toBe(first[0]);
    expect(second[1]).toBe(first[1]);

    const dragged = buildCanvasNodes(draft, { ...canvas, nodes: { ...canvas.nodes, b: { x: 30, y: 230 } } }, "a", null, first);
    expect(dragged[0]).toBe(first[0]);
    expect(dragged[1]).not.toBe(first[1]);
  });

  it("(Issue #98): / select during change", () => {
    const first = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" });
    const second = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" }, undefined, first);
    expect(second[0]).toBe(first[0]);


    const dragged = buildCanvasEdges(
      draft,
      { ...canvas, nodes: { ...canvas.nodes, b: { x: 30, y: 230 } } },
      { edge: "#fff", accent: "#0f0" },
      undefined,
      first,
    );
    expect(dragged[0]).toBe(first[0]);

    const selected = buildCanvasEdges(
      draft,
      canvas,
      { edge: "#fff", accent: "#0f0" },
      { selectedEdgeIds: new Set(["t1::b"]) },
      first,
    );
    expect(selected[0]).not.toBe(first[0]);

    const offsetChanged = buildCanvasEdges(
      draft,
      { ...canvas, edges: { "a->b#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 80 } } },
      { edge: "#fff", accent: "#0f0" },
      undefined,
      first,
    );
    expect(offsetChanged[0]).not.toBe(first[0]);

    const recolored = buildCanvasEdges(draft, canvas, { edge: "#123456", accent: "#0f0" }, undefined, first);
    expect(recolored[0]).not.toBe(first[0]);
  });

  it("change must replace new keep (Issue #111: when before)", () => {
    const first = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" });

    const preview = {
      edgeId: "t1::b",
      endpoint: { which: "source" as const, handleId: "out-bottom", pos: { x: 95, y: 140 } as Pt, normal: { x: 0, y: 1 } as Vec },
    };
    const dragging = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" }, { edgeDragPreview: preview }, first);
    expect(dragging[0]).not.toBe(first[0]);
    expect((dragging[0].data as { dragPreview: unknown }).dragPreview).toBe(preview);

    const moved = { ...preview, endpoint: { ...preview.endpoint, pos: { x: 95, y: 150 } } };
    const draggingNext = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" }, { edgeDragPreview: moved }, dragging);
    expect(draggingNext[0]).not.toBe(dragging[0]);

    const released = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" }, { edgeDragPreview: null }, draggingNext);
    expect(released[0]).not.toBe(draggingNext[0]);

    const stable = buildCanvasEdges(draft, canvas, { edge: "#fff", accent: "#0f0" }, { edgeDragPreview: null }, first);
    expect(stable[0]).toBe(first[0]);
  });

  it("ensureEdgeSpecs: load when for without ()", () => {
    const bare = initialCanvasFromTemplate(draft);
    expect(Object.keys(bare.edges)).toHaveLength(0);
    const ensured = ensureEdgeSpecs(bare, draft);
    expect(Object.keys(ensured.edges)).toEqual(["a->b#0"]);

    expect(ensureEdgeSpecs(ensured, draft)).toBe(ensured);
  });
});

describe("templateLayout handles", () => {
  it("saveTemplateLayout position save when override", () => {
    localStorage.clear();
    saveTemplateLayout("srv", "tpl", { a: { x: 1, y: 2 } }, { x: 0, y: 0, zoom: 1 }, { "a->b": { sourceHandle: "out-bottom", targetHandle: "in-top" } });

    saveTemplateLayout("srv", "tpl", { a: { x: 3, y: 4 } }, { x: 0, y: 0, zoom: 1 });
    const kept = loadTemplateLayout("srv", "tpl");
    expect(kept?.handles?.["a->b"]).toEqual({ sourceHandle: "out-bottom", targetHandle: "in-top" });

    saveTemplateLayout("srv", "tpl", { a: { x: 3, y: 4 } }, undefined, { "a->b": { sourceHandle: "out-top", targetHandle: "in-bottom" } });
    expect(loadTemplateLayout("srv", "tpl")?.handles?.["a->b"]?.sourceHandle).toBe("out-top");
    localStorage.clear();
  });
});

describe("dragCursorFor(Issue #113: and)", () => {
  it("uses vertical offset for a horizontal trunk", () => {
    expect(dragCursorFor({ x: 1, y: 0 }, true)).toBe("ns-resize");
    expect(dragCursorFor({ x: -1, y: 0 }, true)).toBe("ns-resize");
  });

  it("uses horizontal offset for a vertical trunk", () => {
    expect(dragCursorFor({ x: 0, y: 1 }, true)).toBe("ew-resize");
    expect(dragCursorFor({ x: 0, y: -1 }, true)).toBe("ew-resize");
  });

  it("without (L shape)", () => {
    expect(dragCursorFor({ x: 1, y: 0 }, false)).toBe("default");
    expect(dragCursorFor({ x: 0, y: 1 }, false)).toBe("default");
  });
});

describe("buildCanvasNodes(Issue #130 / Issue #127)", () => {
  it("= width and step", () => {
    const draft = draftWithBranches([{ id: "t9", when: { kind: "true" }, to: { kind: "end" } }]);
    const canvas = initialCanvasFromTemplate(draft);
    const nodes = buildCanvasNodes(draft, canvas);
    const end = nodes.find((node) => node.id === END_NODE_ID);
    expect(end?.width).toBe(TERMINAL_SIZES[END_NODE_ID].width);
    expect(end?.width).toBeLessThan(190);
    expect(end?.measured?.width).toBe(TERMINAL_SIZES[END_NODE_ID].width);
  });

  it("node data (+ input)", () => {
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

    expect((nodes[1].data as StepNodeData).connectionPoints).toEqual([
      { side: "top", edgeId: "t1::b", which: "target", handleId: "in-top" },
    ]);
  });

  it("state input (Issue #145): and select during interaction data", () => {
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

    expect(a.nodeDragActive).toBe(true);
    expect(b.nodeDragActive).toBe(false);

    expect(a.lineEndSourceSide).toBe("bottom");
    expect(a.lineEndTargetSide).toBeNull();
    expect(b.lineEndSourceSide).toBeNull();
    expect(b.lineEndTargetSide).toBe("top");

    const plain = buildCanvasNodes(draft, canvas);
    expect((plain[0].data as StepNodeData).nodeDragActive).toBeFalsy();
    expect((plain[0].data as StepNodeData).lineEndSourceSide).toBeNull();
    expect((plain[1].data as StepNodeData).lineEndTargetSide).toBeNull();
  });
});



describe("stepTargetLine provider display", () => {
  const base = { id: "a", type: "agent" as const, config: "x", extraInputs: [], extraInputTitles: {}, routing: [], outputs: [], extra: {} };

  it("list show and list and old", () => {
    expect(
      stepTargetLine({ ...base, providers: [{ provider: "kimi" }, { provider: "codex" }] }),
    ).toBe("Agent · kimi ×2");
    expect(stepTargetLine({ ...base, providers: [{ provider: "kimi", agent: "plan" }] })).toBe("Agent · kimi · plan");
    expect(stepTargetLine({ ...base, provider: "kimi", agent: "plan" })).toBe("Agent · kimi · plan");
  });
});
