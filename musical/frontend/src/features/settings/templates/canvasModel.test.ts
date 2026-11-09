import { describe, expect, it } from "vitest";

import {
  alignCanvasToDraft,
  CANVAS_OFFSET_LIMIT,
  canvasFromLegacy,
  deriveEdgeSpec,
  edgeKey,
  ensureEdgeSpecs,
  initialCanvasFromTemplate,
  isDefaultViewport,
  parseCanvas,
  parseEdgeKey,
  serializeCanvas,
  serializeCanvasForCompare,
  type CanvasDraft,
} from "./canvasModel";
import { END_NODE_ID, FAILED_NODE_ID, type TemplateDraft } from "./model";

/** 最小草稿：a → b 两条步骤 + 可选转移。 */
function draftWith(transitions: TemplateDraft["transitions"], stepIds: string[] = ["a", "b"]): TemplateDraft {
  return {
    name: "t",
    entry: stepIds[0] ?? "",
    timeoutSeconds: null,
    maxParallel: null,
    onAbnormalExit: "restart",
    maxResumeDepth: 3,
    formatter: null,
    deliverables: [],
    finalResponse: { kind: "last_step" },
    extra: {},
    steps: stepIds.map((id) => ({ id, type: "agent" as const, provider: "p", agent: null, thoughtLevel: null, workdir: undefined, timeoutSeconds: null, config: "x", extraInputs: [], outputs: [], extra: {} })),
    transitions,
  };
}

const stepToStep = { id: "t1", from: "a", when: { kind: "conditions" as const, conditions: [] }, to: { kind: "steps" as const, ids: ["b"] }, extra: {} } as TemplateDraft["transitions"][number];

describe("edgeKey / parseEdgeKey", () => {
  it("键生成与反解往返", () => {
    const key = edgeKey("a", "$end", 2);
    expect(key).toBe("a->$end#2");
    expect(parseEdgeKey(key)).toEqual({ from: "a", to: "$end", ordinal: 2 });
  });

  it("坏键返回 null", () => {
    expect(parseEdgeKey("a-b#0")).toBeNull();
    expect(parseEdgeKey("a->b")).toBeNull();
    expect(parseEdgeKey("a->b#x")).toBeNull();
  });
});

describe("parseCanvas / serializeCanvas", () => {
  it("往返一致", () => {
    const canvas: CanvasDraft = {
      nodes: { a: { x: 1, y: 2 }, $end: { x: 3, y: 4 } },
      edges: { "a->b#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 12 } },
      viewport: { x: 5, y: 6, zoom: 1.25 },
    };
    const parsed = parseCanvas(JSON.parse(JSON.stringify(serializeCanvas(canvas))));
    expect(parsed).toEqual(canvas);
  });

  it("坏数据容错：version 不符返回 null，坏条目丢弃，offset 超限收敛", () => {
    expect(parseCanvas({ version: 2 })).toBeNull();
    expect(parseCanvas("nope")).toBeNull();
    const parsed = parseCanvas({
      version: 1,
      nodes: { a: { x: 1, y: 2 }, bad: { x: "x" } },
      edges: { "a->b#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 99999 }, bad: 1 },
    });
    expect(parsed?.nodes).toEqual({ a: { x: 1, y: 2 } });
    expect(parsed?.edges["a->b#0"]?.offset).toBe(CANVAS_OFFSET_LIMIT);
    expect(parsed?.viewport).toEqual({ x: 0, y: 0, zoom: 1 });
  });

  it("脏状态对比不含视口：平移画布不产生差异", () => {
    const base: CanvasDraft = { nodes: { a: { x: 0, y: 0 } }, edges: {}, viewport: { x: 0, y: 0, zoom: 1 } };
    const panned: CanvasDraft = { ...base, viewport: { x: 99, y: 99, zoom: 0.5 } };
    expect(serializeCanvasForCompare(base)).toBe(serializeCanvasForCompare(panned));
  });
});

describe("alignCanvasToDraft", () => {
  it("丢弃已删除步骤的位置与连线，保留终态键", () => {
    const canvas: CanvasDraft = {
      nodes: { a: { x: 0, y: 0 }, b: { x: 1, y: 1 }, ghost: { x: 2, y: 2 }, [END_NODE_ID]: { x: 3, y: 3 } },
      edges: { "b->ghost#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 0 } },
      viewport: { x: 0, y: 0, zoom: 1 },
    };
    const aligned = alignCanvasToDraft(canvas, draftWith([stepToStep], ["a"]));
    expect(aligned.nodes).toEqual({ a: { x: 0, y: 0 }, [END_NODE_ID]: { x: 3, y: 3 } });
    expect(aligned.edges).toEqual({});
  });

  it("超出转移条数的平行序号视为孤儿清掉", () => {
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
  const positions = { a: { x: 0, y: 0 }, b: { x: 0, y: 200 } };

  it("垂直双向转移推导出符号相反的偏移（两线天然分开）", () => {
    const forward = deriveEdgeSpec(positions, "a", "b", true);
    const backward = deriveEdgeSpec(positions, "b", "a", true);
    expect(forward.offset).toBeGreaterThan(0);
    expect(backward.offset).toBeLessThan(0);
  });

  it("无反向边的垂直转移走上下缘连接点、零偏移", () => {
    const spec = deriveEdgeSpec(positions, "a", "b", false);
    expect(spec).toEqual({ sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0 });
  });

  it("ensureEdgeSpecs 只补缺失的连线记录，已有的不动", () => {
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
  it("终态键只在规则指向时包含（显式存在模型，与旧显示行为一致）", () => {
    const withEnd = draftWith([{ id: "t1", from: "a", when: { kind: "conditions" as const, conditions: [] }, to: { kind: "end" as const }, extra: {} }]);
    const canvas = initialCanvasFromTemplate(withEnd);
    expect(canvas.nodes[END_NODE_ID]).toBeDefined();
    expect(canvas.nodes[FAILED_NODE_ID]).toBeUndefined();
    const noRules = initialCanvasFromTemplate(draftWith([]));
    expect(noRules.nodes[END_NODE_ID]).toBeUndefined();
  });

  it("旧记忆迁移：连接点记忆转新键，视口照搬", () => {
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
  it("缺省 0,0,1 判真，任一分量不同判假", () => {
    expect(isDefaultViewport({ x: 0, y: 0, zoom: 1 })).toBe(true);
    expect(isDefaultViewport({ x: 12, y: 0, zoom: 1 })).toBe(false);
    expect(isDefaultViewport({ x: 0, y: -34, zoom: 1 })).toBe(false);
    expect(isDefaultViewport({ x: 0, y: 0, zoom: 0.82 })).toBe(false);
  });
});
