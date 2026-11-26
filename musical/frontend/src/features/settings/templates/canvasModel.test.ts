import { describe, expect, it } from "vitest";

import {
  alignCanvasToDraft,
  alignWaypointEndCorners,
  canvasFromLegacy,
  deriveEdgeSpec,
  edgeKey,
  ensureEdgeSpecs,
  initialCanvasFromTemplate,
  isDefaultViewport,
  moveEdgesForNodes,
  NODE_ALIGNMENT_TOLERANCE,
  parseCanvas,
  parseEdgeKey,
  serializeCanvas,
  serializeCanvasForCompare,
  snapNodePosition,
  type CanvasDraft,
  type CanvasPoint,
} from "./canvasModel";
import { END_NODE_ID, type BranchDraft, type StepDraft, type TemplateDraft } from "./model";


function draftWith(branches: BranchDraft[], stepIds: string[] = ["a", "b"]): TemplateDraft {
  const base: StepDraft = { id: "a", type: "agent", provider: "p", agent: null, thoughtLevel: null, workdir: undefined, timeoutSeconds: null, config: "x", extraInputs: [], extraInputTitles: {}, routing: branches, outputs: [], extra: {} };
  const second: StepDraft = { ...base, id: "b", routing: [] };
  const byId = new Map([
    ["a", base],
    ["b", second],
  ]);
  return {
    name: "t",
    entry: stepIds[0] ?? "",
    timeoutSeconds: null,
    maxParallel: null,
    onAbnormalExit: "restart",
    maxResumeDepth: 3,
    formatter: null,
    finalResponse: { kind: "last_step" },
    extra: {},
    steps: stepIds.map((id) => byId.get(id)!),
  };
}

const stepToStep: BranchDraft = { id: "t1", when: { kind: "true" }, to: { kind: "steps", ids: ["b"] } };

describe("edgeKey / parseEdgeKey", () => {
  it("round-trips edge keys", () => {
    const key = edgeKey("a", "$end", 2);
    expect(key).toBe("a->$end#2");
    expect(parseEdgeKey(key)).toEqual({ from: "a", to: "$end", ordinal: 2 });
  });

  it("return null", () => {
    expect(parseEdgeKey("a-b#0")).toBeNull();
    expect(parseEdgeKey("a->b")).toBeNull();
    expect(parseEdgeKey("a->b#x")).toBeNull();
  });
});

describe("parseCanvas / serializeCanvas", () => {
  it("ignores persisted zoom and restores the supported default", () => {
    const canvas: CanvasDraft = {
      nodes: { a: { x: 1, y: 2 }, $end: { x: 3, y: 4 } },
      edges: { "a->b#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 12 } },
      viewport: { x: 5, y: 6, zoom: 1.25 },
    };

    const saved = serializeCanvas(canvas, { x: 5, y: 6, zoom: 1.25 });
    expect(saved.viewport).toEqual({ x: 5, y: 6, zoom: 1 });
    expect(saved.version).toBe(3);
    expect((saved.edges as Record<string, Record<string, unknown>>)["a->b#0"].turningPoints).toBeDefined();

    const parsed = parseCanvas(JSON.parse(JSON.stringify(saved)));
    expect(parsed?.nodes).toEqual(canvas.nodes);
    expect(parsed?.viewport).toEqual({ x: 5, y: 6, zoom: 1 });
    expect(parsed?.edges["a->b#0"]?.offset).toBe(0);
    expect(parsed?.edges["a->b#0"]?.waypoints).toEqual((saved.edges as Record<string, Record<string, unknown>>)["a->b#0"].turningPoints);
  });

  it("waypoints() when (Issue #116)", () => {
    const corners = [{ x: 200, y: -40 }, { x: 260, y: -40 }, { x: 260, y: 30 }];
    const canvas: CanvasDraft = {
      nodes: { a: { x: 1, y: 2 } },
      edges: { "a->b#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 0, waypoints: corners } },
      viewport: { x: 0, y: 0, zoom: 1 },
    };
    const parsed = parseCanvas(JSON.parse(JSON.stringify(serializeCanvas(canvas))));
    expect(parsed?.edges["a->b#0"]?.waypoints).toEqual(corners);

    const bad = parseCanvas({
      version: 2,
      nodes: { a: { x: 1, y: 2 } },
      edges: { "a->b#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 5, waypoints: [{ x: "x" }] } },
      viewport: { x: 0, y: 0, zoom: 1 },
    });
    expect(bad?.edges["a->b#0"]?.waypoints).toBeUndefined();
    expect(bad?.edges["a->b#0"]?.offset).toBe(5);
  });

  it("returns null for unsupported versions and preserves supported offsets", () => {

    expect(parseCanvas({ version: 1 })).toBeNull();
    expect(parseCanvas({ version: 4 })).toBeNull();
    expect(parseCanvas("nope")).toBeNull();
    const parsed = parseCanvas({
      version: 2,
      nodes: { a: { x: 1, y: 2 }, bad: { x: "x" } },
      edges: { "a->b#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 99999 }, bad: 1 },
    });
    expect(parsed?.nodes).toEqual({ a: { x: 1, y: 2 } });
    expect(parsed?.edges["a->b#0"]?.offset).toBe(99999);
    expect(parsed?.viewport).toEqual({ x: 0, y: 0, zoom: 1 });
  });

  it("version 2 empty empty draft ()", () => {
    const parsed = parseCanvas({ version: 2 });
    expect(parsed).toEqual({ nodes: {}, edges: {}, viewport: { x: 0, y: 0, zoom: 1 } });
  });

  it("version 3 save preserve empty", () => {
    // Orthogonal staircase that starts and ends on the anchor rows (out-right anchor
    // of a = (190,39), in-left anchor of b = (200,39)) so serialization round-trips it
    // untouched; serializeCanvas repairs non-orthogonal corner sets (Issue #215).
    const corners = [
      { x: 220, y: 39 }, { x: 220, y: 120 }, { x: 260, y: 120 }, { x: 260, y: 39 },
      { x: 300, y: 39 }, { x: 300, y: 120 }, { x: 340, y: 120 }, { x: 340, y: 39 },
    ];
    const canvas: CanvasDraft = {
      nodes: { a: { x: 0, y: 0 }, b: { x: 200, y: 0 } },
      edges: {
        "a->b#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 0, waypoints: corners },
        "a->b#1": { sourceHandle: "out-right", targetHandle: "in-left", offset: 0, waypoints: [] },
      },
      viewport: { x: 0, y: 0, zoom: 1 },
    };
    const parsed = parseCanvas(serializeCanvas(canvas));
    expect(parsed?.edges["a->b#0"]?.waypoints).toEqual(corners);
    expect(parsed?.edges["a->b#1"]?.waypoints).toEqual([]);
  });

  it("state difference", () => {
    const base: CanvasDraft = { nodes: { a: { x: 0, y: 0 } }, edges: {}, viewport: { x: 0, y: 0, zoom: 1 } };
    const panned: CanvasDraft = { ...base, viewport: { x: 99, y: 99, zoom: 0.5 } };
    expect(serializeCanvasForCompare(base)).toBe(serializeCanvasForCompare(panned));
  });
});

describe("moveEdgesForNodes", () => {
  it("updates a moved connection through turning points without diagonal segments", () => {
    const canvas: CanvasDraft = {
      nodes: { a: { x: 0, y: 0 }, b: { x: 300, y: 0 } },
      edges: { "a->b#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 0 } },
      viewport: { x: 0, y: 0, zoom: 1 },
    };
    const nodes = { ...canvas.nodes, a: { x: 0, y: 40 } };
    const moved = moveEdgesForNodes(canvas, nodes, new Set(["a"]));
    expect(moved["a->b#0"].waypoints).toHaveLength(2);
    expect(moved["a->b#0"].offset).toBe(0);
    const saved = serializeCanvas({ ...canvas, nodes, edges: moved });
    expect((saved.edges as Record<string, Record<string, unknown>>)["a->b#0"].turningPoints).toEqual(moved["a->b#0"].waypoints);
  });
});

describe("alignCanvasToDraft", () => {
  it("delete step of position and preserve", () => {
    const canvas: CanvasDraft = {
      nodes: { a: { x: 0, y: 0 }, b: { x: 1, y: 1 }, ghost: { x: 2, y: 2 }, [END_NODE_ID]: { x: 3, y: 3 } },
      edges: { "b->ghost#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 0 } },
      viewport: { x: 0, y: 0, zoom: 1 },
    };
    const aligned = alignCanvasToDraft(canvas, draftWith([stepToStep], ["a"]));
    expect(aligned.nodes).toEqual({ a: { x: 0, y: 0 }, [END_NODE_ID]: { x: 3, y: 3 } });
    expect(aligned.edges).toEqual({});
  });

  it("removes parallel edge indexes beyond the transition count", () => {
    const canvas: CanvasDraft = {
      nodes: { a: { x: 0, y: 0 }, b: { x: 1, y: 1 } },
      edges: {
        "a->b#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 0 },
        "a->b#1": { sourceHandle: "out-top", targetHandle: "in-top", offset: 0 },
      },
      viewport: { x: 0, y: 0, zoom: 1 },
    };
    const aligned = alignCanvasToDraft(canvas, draftWith([stepToStep]));
    expect(Object.keys(aligned.edges)).toEqual(["a->b#0"]);
  });
});

describe("deriveEdgeSpec / ensureEdgeSpecs", () => {
  it("under 0(default)", () => {
    const positions = { a: { x: 0, y: 0 }, b: { x: 0, y: 200 }, c: { x: 300, y: 10 } };
    expect(deriveEdgeSpec(positions, "a", "b")).toEqual({ sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0 });
    expect(deriveEdgeSpec(positions, "b", "a")).toEqual({ sourceHandle: "out-top", targetHandle: "in-bottom", offset: 0 });
    expect(deriveEdgeSpec(positions, "a", "c")).toEqual({ sourceHandle: "out-right", targetHandle: "in-left", offset: 0 });
    expect(deriveEdgeSpec(positions, "c", "a")).toEqual({ sourceHandle: "out-left", targetHandle: "in-right", offset: 0 });
  });

  it("(default user)", () => {
    const positions = { a: { x: 0, y: 0 }, b: { x: 0, y: 200 } };
    const forward = deriveEdgeSpec(positions, "a", "b");
    const backward = deriveEdgeSpec(positions, "b", "a");

    expect(forward).toEqual({ sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0 });
    expect(backward).toEqual({ sourceHandle: "out-top", targetHandle: "in-bottom", offset: 0 });
  });

  it("ensureEdgeSpecs only with", () => {
    const positions = { a: { x: 0, y: 0 }, b: { x: 0, y: 200 } };
    const canvas: CanvasDraft = {
      nodes: positions,
      edges: { "a->b#0": { sourceHandle: "out-right", targetHandle: "in-right", offset: 5 } },
      viewport: { x: 0, y: 0, zoom: 1 },
    };
    const ensured = ensureEdgeSpecs(canvas, draftWith([stepToStep]));
    expect(ensured.edges["a->b#0"]).toEqual({ sourceHandle: "out-right", targetHandle: "in-right", offset: 5 });
  });
});

describe("initialCanvasFromTemplate / canvasFromLegacy", () => {
  it("only when contain (exists model;v3 start only with END)", () => {
    const withEnd = draftWith([{ id: "t1", when: { kind: "true" }, to: { kind: "end" } }]);
    const canvas = initialCanvasFromTemplate(withEnd);
    expect(canvas.nodes[END_NODE_ID]).toBeDefined();
    const noRules = initialCanvasFromTemplate(draftWith([]));
    expect(noRules.nodes[END_NODE_ID]).toBeUndefined();
  });

  it("old new key", () => {
    const canvas = canvasFromLegacy(draftWith([stepToStep]), {
      positions: { a: { x: 10, y: 20 }, b: { x: 30, y: 40 } },
      viewport: { x: 1, y: 2, zoom: 0.8 },
      handles: { "a->b": { sourceHandle: "out-top", targetHandle: "in-bottom" } },
    });
    expect(canvas.nodes.a).toEqual({ x: 10, y: 20 });
    expect(canvas.viewport).toEqual({ x: 1, y: 2, zoom: 0.8 });
    expect(canvas.edges["a->b#0"]).toEqual({ sourceHandle: "out-top", targetHandle: "in-bottom", offset: 0 });
  });
});

describe("isDefaultViewport", () => {
  it("default 0,0,1 different", () => {
    expect(isDefaultViewport({ x: 0, y: 0, zoom: 1 })).toBe(true);
    expect(isDefaultViewport({ x: 12, y: 0, zoom: 1 })).toBe(false);
    expect(isDefaultViewport({ x: 0, y: -34, zoom: 1 })).toBe(false);
    expect(isDefaultViewport({ x: 0, y: 0, zoom: 0.82 })).toBe(false);
  });
});

describe("snapNodePosition(Issue #119 question 3:)", () => {
  const size = { width: 190, height: 78 };

  it("during during position", () => {
    const other = { position: { x: 400, y: 0 }, size };

    const result = snapNodePosition({ x: 406, y: 0 }, size, [other], NODE_ALIGNMENT_TOLERANCE);
    expect(result.position).toEqual({ x: 400, y: 0 });
    expect(result.guides.vertical).toBe(495);
    expect(result.guides.horizontal).toBe(39);
  });

  it("aligns nodes by their x coordinate while preserving order", () => {
    const other = { position: { x: 400, y: 300 }, size };
    const result = snapNodePosition({ x: 404, y: 300 }, size, [other], NODE_ALIGNMENT_TOLERANCE);
    expect(result.position.x).toBe(400);

    expect(result.guides.vertical).toBe(495);
  });

  it("x y show", () => {
    const other = { position: { x: 400, y: 0 }, size };
    const result = snapNodePosition({ x: 406 + 1, y: 0 }, size, [other], NODE_ALIGNMENT_TOLERANCE + 0.5);
    expect(result.position.x).toBe(407);
    expect(result.guides.vertical).toBeNull();

    expect(result.guides.horizontal).toBe(39);
  });

  it("(during and when when get during)", () => {
    const other = { position: { x: 400, y: 0 }, size };

    const result = snapNodePosition({ x: 403, y: 0 }, size, [other], NODE_ALIGNMENT_TOLERANCE);
    expect(result.position.x).toBe(400);
  });
});

describe("alignWaypointEndCorners(Issue #127 question 3: after and keep)", () => {

  const positions = { a: { x: 0, y: 0 }, b: { x: 400, y: 200 }, ["" + "$failed"]: { x: 100, y: 400 } };
  const edgeOf = (waypoints: CanvasPoint[]) => ({ sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0, waypoints });

  it("during line (restore)", () => {


    const edges = { "a->b#0": edgeOf([{ x: 95, y: 120 }, { x: 490, y: 120 }]) };
    const aligned = alignWaypointEndCorners(edges, new Set(["a"]), positions);
    expect(aligned["a->b#0"]?.waypoints).toEqual([{ x: 95, y: 120 }, { x: 495, y: 120 }]);
  });

  it("during line (restore)", () => {

    const edges = { "a->b#0": edgeOf([{ x: 90, y: 120 }, { x: 495, y: 120 }]) };
    const aligned = alignWaypointEndCorners(edges, new Set(["b"]), positions);
    expect(aligned["a->b#0"]?.waypoints).toEqual([{ x: 95, y: 120 }, { x: 495, y: 120 }]);
  });

  it("translates edges rigidly when both endpoints move", () => {
    const edges = { "a->b#0": edgeOf([{ x: 90, y: 120 }, { x: 490, y: 120 }]) };
    expect(alignWaypointEndCorners(edges, new Set(["a", "b"]), positions)).toBe(edges);
  });

  it("(and step)", () => {

    const edges = { "a->$end#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0, waypoints: [{ x: 95, y: 120 }, { x: 137, y: 320 }] } };
    const aligned = alignWaypointEndCorners(edges, new Set(["a"]), { ...positions, [END_NODE_ID]: { x: 100, y: 400 } });
    expect(aligned["a->$end#0"]?.waypoints).toEqual([{ x: 95, y: 120 }, { x: 141, y: 320 }]);
  });

  it("without () and 2", () => {
    const edges = {
      "a->b#0": edgeOf([{ x: 90, y: 120 }, { x: 490, y: 120 }]),
      "b->$failed#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0, waypoints: [{ x: 150, y: 320 }] },
    };
    expect(alignWaypointEndCorners(edges, new Set(["$failed"]), positions)).toBe(edges);
  });

  it("and () when", () => {



    const edges = {
      "review->design#0": {
        sourceHandle: "out-right",
        targetHandle: "in-right",
        offset: 0,
        waypoints: [{ x: 330.47, y: 277.42 }, { x: 330.47, y: -161 }, { x: 284, y: -161 }],
      },
    };
    const aligned = alignWaypointEndCorners(edges, new Set(["review"]), { design: { x: 30, y: -170 } });
    expect(aligned["review->design#0"]?.waypoints).toEqual([
      { x: 330.47, y: 277.42 },
      { x: 330.47, y: -131 },
      { x: 284, y: -131 },
    ]);
  });

  it("when new (reference keep stable)", () => {
    const edges = { "a->b#0": edgeOf([{ x: 95, y: 120 }, { x: 495, y: 120 }]) };
    expect(alignWaypointEndCorners(edges, new Set(["a"]), positions)).toBe(edges);
  });
});

describe("serializeCanvas heals non-orthogonal corners (Issue #215)", () => {
  // Node a at (100,100), node b at (100,400): out-bottom anchor = (195,178), in-top anchor = (195,400).
  const canvasWithCorners = (corners: CanvasPoint[] | undefined): CanvasDraft => ({
    nodes: { a: { x: 100, y: 100 }, b: { x: 100, y: 400 } },
    edges: { "a->b#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0, ...(corners ? { waypoints: corners } : {}) } },
    viewport: { x: 0, y: 0, zoom: 1 },
  });
  const turningPointsOf = (canvas: CanvasDraft): CanvasPoint[] =>
    (serializeCanvas(canvas).edges as Record<string, { turningPoints?: CanvasPoint[] }>)["a->b#0"].turningPoints!;

  it("projects sheared middle corners onto the closer axis and aligns ends to the anchors", () => {
    // The Issue #215 shape: vertical stubs, two slanted folds in the middle.
    const healed = turningPointsOf(canvasWithCorners([
      { x: 195, y: 230 }, { x: 300, y: 290 }, { x: 300, y: 420 }, { x: 195, y: 480 },
    ]));
    expect(healed).toEqual([
      { x: 195, y: 230 }, { x: 300, y: 230 }, { x: 300, y: 420 }, { x: 195, y: 420 },
    ]);
  });

  it("returns an orthogonal record bit-identical (no spurious dirty state)", () => {
    const good = [
      { x: 195, y: 230 }, { x: 300, y: 230 }, { x: 300, y: 420 }, { x: 195, y: 420 },
    ];
    expect(turningPointsOf(canvasWithCorners(good))).toEqual(good);
    // Deterministic: both sides of the dirty comparison heal the same way.
    expect(serializeCanvasForCompare(canvasWithCorners([{ x: 195, y: 230 }, { x: 300, y: 290 }])))
      .toBe(serializeCanvasForCompare(canvasWithCorners([{ x: 195, y: 230 }, { x: 300, y: 290 }])));
  });

  it("leaves corners untouched when either endpoint node is missing from the record", () => {
    const corners = [{ x: 195, y: 230 }, { x: 300, y: 290 }];
    const orphan: CanvasDraft = {
      nodes: { a: { x: 100, y: 100 } },
      edges: { "a->b#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0, waypoints: corners } },
      viewport: { x: 0, y: 0, zoom: 1 },
    };
    expect(turningPointsOf(orphan)).toEqual(corners);
  });
});
