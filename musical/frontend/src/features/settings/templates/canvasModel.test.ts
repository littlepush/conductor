import { describe, expect, it } from "vitest";

import {
  alignCanvasToDraft,
  alignWaypointEndCorners,
  CANVAS_OFFSET_LIMIT,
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

/** 最小草稿：a → b 两条步骤，a 的步骤规则表带一条规则（可选改目标）。 */
function draftWith(branches: BranchDraft[], stepIds: string[] = ["a", "b"]): TemplateDraft {
  const base: StepDraft = { id: "a", type: "agent", provider: "p", agent: null, thoughtLevel: null, workdir: undefined, timeoutSeconds: null, config: "x", extraInputs: [], routing: branches, outputs: [], extra: {} };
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
  it("往返一致（zoom 不持久化，Issue #161：保存写 1 / 读取忽略）", () => {
    const canvas: CanvasDraft = {
      nodes: { a: { x: 1, y: 2 }, $end: { x: 3, y: 4 } },
      edges: { "a->b#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 12 } },
      viewport: { x: 5, y: 6, zoom: 1.25 },
    };
    // 保存时 zoom 恒写 1（平移 x/y 照旧持久化）
    const saved = serializeCanvas(canvas, { x: 5, y: 6, zoom: 1.25 });
    expect(saved.viewport).toEqual({ x: 5, y: 6, zoom: 1 });
    expect(saved.version).toBe(3);
    expect((saved.edges as Record<string, Record<string, unknown>>)["a->b#0"].turningPoints).toBeDefined();
    // 读取忽略已存 zoom（存量兼容），恒按 100% 起步
    const parsed = parseCanvas(JSON.parse(JSON.stringify(saved)));
    expect(parsed?.nodes).toEqual(canvas.nodes);
    expect(parsed?.viewport).toEqual({ x: 5, y: 6, zoom: 1 });
    expect(parsed?.edges["a->b#0"]?.offset).toBe(0);
    expect(parsed?.edges["a->b#0"]?.waypoints).toEqual((saved.edges as Record<string, Record<string, unknown>>)["a->b#0"].turningPoints);
  });

  it("waypoints（段级折点）往返一致，坐标非法时丢弃该字段（Issue #116）", () => {
    const corners = [{ x: 200, y: -40 }, { x: 260, y: -40 }, { x: 260, y: 30 }];
    const canvas: CanvasDraft = {
      nodes: { a: { x: 1, y: 2 } },
      edges: { "a->b#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 0, waypoints: corners } },
      viewport: { x: 0, y: 0, zoom: 1 },
    };
    const parsed = parseCanvas(JSON.parse(JSON.stringify(serializeCanvas(canvas))));
    expect(parsed?.edges["a->b#0"]?.waypoints).toEqual(corners);
    // 折点坐标不是数值：整组丢弃，回到 offset 语义
    const bad = parseCanvas({
      version: 2,
      nodes: { a: { x: 1, y: 2 } },
      edges: { "a->b#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 5, waypoints: [{ x: "x" }] } },
      viewport: { x: 0, y: 0, zoom: 1 },
    });
    expect(bad?.edges["a->b#0"]?.waypoints).toBeUndefined();
    expect(bad?.edges["a->b#0"]?.offset).toBe(5);
  });

  it("坏数据容错：version 不符返回 null，坏条目丢弃，offset 超限收敛", () => {
    // version 2 起为折线五段模型；v1（曲率弧线语义）整体视为无记录返回 null
    expect(parseCanvas({ version: 1 })).toBeNull();
    expect(parseCanvas({ version: 4 })).toBeNull();
    expect(parseCanvas("nope")).toBeNull();
    const parsed = parseCanvas({
      version: 2,
      nodes: { a: { x: 1, y: 2 }, bad: { x: "x" } },
      edges: { "a->b#0": { sourceHandle: "out-right", targetHandle: "in-left", offset: 99999 }, bad: 1 },
    });
    expect(parsed?.nodes).toEqual({ a: { x: 1, y: 2 } });
    expect(parsed?.edges["a->b#0"]?.offset).toBe(CANVAS_OFFSET_LIMIT);
    expect(parsed?.viewport).toEqual({ x: 0, y: 0, zoom: 1 });
  });

  it("version 2 空记录解析为全空草稿（缺省视口）", () => {
    const parsed = parseCanvas({ version: 2 });
    expect(parsed).toEqual({ nodes: {}, edges: {}, viewport: { x: 0, y: 0, zoom: 1 } });
  });

  it("version 3 保存超过六个转折点并保留空数组所表达的直线", () => {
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

  it("脏状态对比不含视口：平移画布不产生差异", () => {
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
  it("垂直占优走上下缘对向连接点，水平占优走左右缘，偏移恒为 0（默认最佳路线）", () => {
    const positions = { a: { x: 0, y: 0 }, b: { x: 0, y: 200 }, c: { x: 300, y: 10 } };
    expect(deriveEdgeSpec(positions, "a", "b")).toEqual({ sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0 });
    expect(deriveEdgeSpec(positions, "b", "a")).toEqual({ sourceHandle: "out-top", targetHandle: "in-bottom", offset: 0 });
    expect(deriveEdgeSpec(positions, "a", "c")).toEqual({ sourceHandle: "out-right", targetHandle: "in-left", offset: 0 });
    expect(deriveEdgeSpec(positions, "c", "a")).toEqual({ sourceHandle: "out-left", targetHandle: "in-right", offset: 0 });
  });

  it("双向转移使用同一对节点边（默认重叠为直线，分离交给用户拖拽）", () => {
    const positions = { a: { x: 0, y: 0 }, b: { x: 0, y: 200 } };
    const forward = deriveEdgeSpec(positions, "a", "b");
    const backward = deriveEdgeSpec(positions, "b", "a");
    // a→b 用 a 下缘 + b 上缘；b→a 用 b 上缘 + a 下缘：同一对节点边，零偏移
    expect(forward).toEqual({ sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0 });
    expect(backward).toEqual({ sourceHandle: "out-top", targetHandle: "in-bottom", offset: 0 });
  });

  it("ensureEdgeSpecs 只补缺失的连线记录，已有的不动", () => {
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
  it("终态键只在分支指向时包含（显式存在模型；v3 起只有 END）", () => {
    const withEnd = draftWith([{ id: "t1", when: { kind: "true" }, to: { kind: "end" } }]);
    const canvas = initialCanvasFromTemplate(withEnd);
    expect(canvas.nodes[END_NODE_ID]).toBeDefined();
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

describe("snapNodePosition（Issue #119 问题 3：节点对齐吸附）", () => {
  const size = { width: 190, height: 78 };

  it("中心线对齐：进入容差带吸附到中心对齐位置，并给出辅助线坐标", () => {
    const other = { position: { x: 400, y: 0 }, size };
    // 指针落位 x=406（中心 x 差 6 ≤ 容差）：吸附到中心对齐 x = 400
    const result = snapNodePosition({ x: 406, y: 0 }, size, [other], NODE_ALIGNMENT_TOLERANCE);
    expect(result.position).toEqual({ x: 400, y: 0 });
    expect(result.guides.vertical).toBe(495);
    expect(result.guides.horizontal).toBe(39);
  });

  it("左缘对齐：x 差在容差带内吸附到同左缘（与中心对齐重合时辅助线取中心线）", () => {
    const other = { position: { x: 400, y: 300 }, size };
    const result = snapNodePosition({ x: 404, y: 300 }, size, [other], NODE_ALIGNMENT_TOLERANCE);
    expect(result.position.x).toBe(400);
    // x=404 时中心差与左缘差同为 4：吸附位置相同，辅助线取首个候选（中心线 495）
    expect(result.guides.vertical).toBe(495);
  });

  it("x 超出容差不吸附；已对齐的 y 轴辅助线如实显示", () => {
    const other = { position: { x: 400, y: 0 }, size };
    const result = snapNodePosition({ x: 406 + 1, y: 0 }, size, [other], NODE_ALIGNMENT_TOLERANCE + 0.5);
    expect(result.position.x).toBe(407);
    expect(result.guides.vertical).toBeNull();
    // y 轴本就对齐（差 0 ≤ 容差）：辅助线如实显示对齐线
    expect(result.guides.horizontal).toBe(39);
  });

  it("多候选取最近者（中心与左缘同时可达时取中心）", () => {
    const other = { position: { x: 400, y: 0 }, size };
    // x=403：中心差 3（吸附 400）、左缘差 3（吸附 400）——同为 400，断言不回退
    const result = snapNodePosition({ x: 403, y: 0 }, size, [other], NODE_ALIGNMENT_TOLERANCE);
    expect(result.position.x).toBe(400);
  });
});

describe("alignWaypointEndCorners（Issue #127 问题 3：拖动后端角与固定端锚点保持对齐）", () => {
  // a (0,0)、b (400,200)，尺寸 190×78：a 底缘锚点 (95,78)、b 顶缘锚点 (495,200)
  const positions = { a: { x: 0, y: 0 }, b: { x: 400, y: 200 }, ["" + "$failed"]: { x: 100, y: 400 } };
  const edgeOf = (waypoints: CanvasPoint[]) => ({ sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0, waypoints });

  it("移动源节点：末折点投影回固定目标端锚点中线（端段恢复竖直）", () => {
    // 折点刚体平移后末折点 x=490，b 顶缘中线 x=495 → 投影回 495；首折点随 a
    // 平移（moved 集合含 a），不投影
    const edges = { "a->b#0": edgeOf([{ x: 95, y: 120 }, { x: 490, y: 120 }]) };
    const aligned = alignWaypointEndCorners(edges, new Set(["a"]), positions);
    expect(aligned["a->b#0"]?.waypoints).toEqual([{ x: 95, y: 120 }, { x: 495, y: 120 }]);
  });

  it("移动目标节点：首折点投影回固定源端锚点中线（端段恢复竖直）", () => {
    // 首折点 x=90，a 底缘中线 x=95 → 投影回 95；末折点随 b 平移，不投影
    const edges = { "a->b#0": edgeOf([{ x: 90, y: 120 }, { x: 495, y: 120 }]) };
    const aligned = alignWaypointEndCorners(edges, new Set(["b"]), positions);
    expect(aligned["a->b#0"]?.waypoints).toEqual([{ x: 95, y: 120 }, { x: 495, y: 120 }]);
  });

  it("两端都在移动集合（含自环）：刚体平移后天然对齐，不投影", () => {
    const edges = { "a->b#0": edgeOf([{ x: 90, y: 120 }, { x: 490, y: 120 }]) };
    expect(alignWaypointEndCorners(edges, new Set(["a", "b"]), positions)).toBe(edges);
  });

  it("目标为终态节点：锚点半宽取终态尺寸（盒宽不再与步骤节点等宽）", () => {
    // a→$end（in-top）：$end 在 (100,400)，宽 82 → 顶缘中线 x = 100 + 41 = 141
    const edges = { "a->$end#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0, waypoints: [{ x: 95, y: 120 }, { x: 137, y: 320 }] } };
    const aligned = alignWaypointEndCorners(edges, new Set(["a"]), { ...positions, [END_NODE_ID]: { x: 100, y: 400 } });
    expect(aligned["a->$end#0"]?.waypoints).toEqual([{ x: 95, y: 120 }, { x: 141, y: 320 }]);
  });

  it("无关连线（两端都没动）与折点不足 2 个的记录不处理", () => {
    const edges = {
      "a->b#0": edgeOf([{ x: 90, y: 120 }, { x: 490, y: 120 }]),
      "b->$failed#0": { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0, waypoints: [{ x: 150, y: 320 }] },
    };
    expect(alignWaypointEndCorners(edges, new Set(["$failed"]), positions)).toBe(edges);
  });

  it("端角与相邻折点同轴（端角相对锚点冗余）时一并投影", () => {
    // 复刻 review→design 存量形态（out-right → in-right，端段与相邻段都是
    // 横段）：review 平移 (40,-30) 后折点刚体平移，固定端 design 锚点 y=-131
    // → 末折点与其相邻折点的 y 一并投影回 -131，相邻段保持水平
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

  it("已对齐时不换新对象（引用保持稳定）", () => {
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
