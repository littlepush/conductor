








import { buildRoute, outwardNormal } from "./edgeGeometry";
import { autoLayout, END_NODE_ID, type NodeLayout, type TemplateDraft } from "./model";
import { moveConnectionPoint, visiblePoints } from "./pointRoute";


export interface CanvasPoint {
  x: number;
  y: number;
}


export interface CanvasViewport {
  x: number;
  y: number;
  zoom: number;
}



export interface CanvasEdgeSpec {
  sourceHandle: string;
  targetHandle: string;
  offset: number;
  waypoints?: CanvasPoint[];
}


export const NODE_ALIGNMENT_TOLERANCE = 6;

export interface NodeAlignmentGuides {

  vertical: number | null;

  horizontal: number | null;
}

export interface NodeSnapResult {
  position: CanvasPoint;
  guides: NodeAlignmentGuides;
}




export function snapNodePosition(
  position: CanvasPoint,
  size: { width: number; height: number },
  others: Array<{ position: CanvasPoint; size: { width: number; height: number } }>,
  tolerance: number,
): NodeSnapResult {
  let x = position.x;
  let y = position.y;
  let bestXDistance = tolerance;
  let bestYDistance = tolerance;
  let guideVertical: number | null = null;
  let guideHorizontal: number | null = null;
  const centerX = position.x + size.width / 2;
  const centerY = position.y + size.height / 2;
  for (const other of others) {
    const otherCenterX = other.position.x + other.size.width / 2;
    const otherCenterY = other.position.y + other.size.height / 2;


    const candidatesX: Array<[number, number, number]> = [
      [otherCenterX - size.width / 2, otherCenterX, Math.abs(centerX - otherCenterX)],
      [other.position.x, other.position.x, Math.abs(position.x - other.position.x)],
      [other.position.x + other.size.width - size.width, other.position.x + other.size.width, Math.abs(position.x + size.width - (other.position.x + other.size.width))],
    ];
    for (const [candidateX, guideLine, distance] of candidatesX) {

      if (distance < bestXDistance || (distance === bestXDistance && guideVertical === null)) {
        bestXDistance = distance;
        x = candidateX;
        guideVertical = guideLine;
      }
    }
    const candidatesY: Array<[number, number, number]> = [
      [otherCenterY - size.height / 2, otherCenterY, Math.abs(centerY - otherCenterY)],
      [other.position.y, other.position.y, Math.abs(position.y - other.position.y)],
      [other.position.y + other.size.height - size.height, other.position.y + other.size.height, Math.abs(position.y + size.height - (other.position.y + other.size.height))],
    ];
    for (const [candidateY, guideLine, distance] of candidatesY) {
      if (distance < bestYDistance || (distance === bestYDistance && guideHorizontal === null)) {
        bestYDistance = distance;
        y = candidateY;
        guideHorizontal = guideLine;
      }
    }
  }
  return { position: { x, y }, guides: { vertical: guideVertical, horizontal: guideHorizontal } };
}


export interface CanvasDraft {
  nodes: Record<string, CanvasPoint>;
  edges: Record<string, CanvasEdgeSpec>;
  viewport: CanvasViewport;
}

/** The point on a node border selected by an edge connection. */
export function canvasAnchor(nodes: Record<string, CanvasPoint>, nodeId: string, handleId: string): CanvasPoint {
  const position = nodes[nodeId] ?? { x: 0, y: 0 };
  const size = isTerminalId(nodeId) ? (TERMINAL_SIZES[nodeId] ?? TERMINAL_SIZES[END_NODE_ID]) : { width: STEP_NODE_WIDTH, height: STEP_NODE_HEIGHT };
  const side = handleSide(handleId);
  if (side === "left") return { x: position.x, y: position.y + size.height / 2 };
  if (side === "right") return { x: position.x + size.width, y: position.y + size.height / 2 };
  if (side === "top") return { x: position.x + size.width / 2, y: position.y };
  return { x: position.x + size.width / 2, y: position.y + size.height };
}

/** Update only the turns required by moved connections, using the same path for preview and save. */
export function moveEdgesForNodes(canvas: CanvasDraft, nextNodes: Record<string, CanvasPoint>, movedIds: ReadonlySet<string>): Record<string, CanvasEdgeSpec> {
  const edges: Record<string, CanvasEdgeSpec> = { ...canvas.edges };
  for (const [key, spec] of Object.entries(canvas.edges)) {
    const parsed = parseEdgeKey(key);
    if (!parsed || (!movedIds.has(parsed.from) && !movedIds.has(parsed.to))) continue;
    const source = canvasAnchor(canvas.nodes, parsed.from, spec.sourceHandle);
    const target = canvasAnchor(canvas.nodes, parsed.to, spec.targetHandle);
    let points = spec.waypoints
      ? [source, ...spec.waypoints, target]
      : buildRoute({ source, target, sourceNormal: outwardNormal(spec.sourceHandle), targetNormal: outwardNormal(spec.targetHandle), offset: spec.offset }).points;
    if (movedIds.has(parsed.from)) {
      points = moveConnectionPoint(points, "source", canvasAnchor(nextNodes, parsed.from, spec.sourceHandle), handleSide(spec.sourceHandle));
    }
    if (movedIds.has(parsed.to)) {
      points = moveConnectionPoint(points, "target", canvasAnchor(nextNodes, parsed.to, spec.targetHandle), handleSide(spec.targetHandle));
    }
    edges[key] = { ...spec, offset: 0, waypoints: visiblePoints(points).slice(1, -1) };
  }
  return edges;
}

export const DEFAULT_VIEWPORT: CanvasViewport = { x: 0, y: 0, zoom: 1 };



export function isDefaultViewport(viewport: CanvasViewport): boolean {
  return viewport.x === DEFAULT_VIEWPORT.x && viewport.y === DEFAULT_VIEWPORT.y && viewport.zoom === DEFAULT_VIEWPORT.zoom;
}


export const CANVAS_DSL_VERSION = 3;




export function edgeKey(from: string, to: string, ordinal: number): string {
  return `${from}->${to}#${ordinal}`;
}


export function parseEdgeKey(key: string): { from: string; to: string; ordinal: number } | null {
  const arrow = key.indexOf("->");
  if (arrow < 0) return null;
  const hash = key.indexOf("#", arrow);
  if (hash < 0) return null;
  const from = key.slice(0, arrow);
  const to = key.slice(arrow + 2, hash);
  const ordinal = Number(key.slice(hash + 1));
  if (!from || !to || !Number.isInteger(ordinal) || ordinal < 0) return null;
  return { from, to, ordinal };
}



function asRecord(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function isNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function asPoint(value: unknown): CanvasPoint | null {
  const record = asRecord(value);
  return isNumber(record.x) && isNumber(record.y) ? { x: record.x, y: record.y } : null;
}

function asSpec(value: unknown, version: number): CanvasEdgeSpec | null {
  const record = asRecord(value);
  if (typeof record.sourceHandle !== "string" || typeof record.targetHandle !== "string") return null;
  if (version === 3) {
    const spec: CanvasEdgeSpec = { sourceHandle: record.sourceHandle, targetHandle: record.targetHandle, offset: 0 };
    if (record.turningPoints !== undefined) {
      if (!Array.isArray(record.turningPoints)) return null;
      const corners = record.turningPoints.map(asPoint);
      if (corners.some((point) => point === null)) return null;
      spec.waypoints = corners as CanvasPoint[];
    }
    return spec;
  }
  const offset = record.offset;
  const number = isNumber(offset) ? offset : 0;
  const spec: CanvasEdgeSpec = {
    sourceHandle: record.sourceHandle,
    targetHandle: record.targetHandle,
    offset: number,
  };
  const waypoints = record.waypoints;
  if (Array.isArray(waypoints) && waypoints.length > 0) {
    const corners: CanvasPoint[] = [];
    for (const entry of waypoints) {
      const point = asPoint(entry);
      if (!point) {
        corners.length = 0;
        break;
      }
      corners.push(point);
    }
    if (corners.length > 0) spec.waypoints = corners;
  }
  return spec;
}


export function parseCanvas(raw: unknown): CanvasDraft | null {
  const record = asRecord(raw);
  if (record.version !== 2 && record.version !== CANVAS_DSL_VERSION) return null;
  const nodes: Record<string, CanvasPoint> = {};
  for (const [id, value] of Object.entries(asRecord(record.nodes))) {
    const point = asPoint(value);
    if (point) nodes[id] = point;
  }
  const edges: Record<string, CanvasEdgeSpec> = {};
  for (const [key, value] of Object.entries(asRecord(record.edges))) {
    const spec = asSpec(value, record.version);
    if (spec) edges[key] = spec;
  }
  const viewportRecord = asRecord(record.viewport);

  const viewport: CanvasViewport = {
    x: isNumber(viewportRecord.x) ? viewportRecord.x : DEFAULT_VIEWPORT.x,
    y: isNumber(viewportRecord.y) ? viewportRecord.y : DEFAULT_VIEWPORT.y,
    zoom: DEFAULT_VIEWPORT.zoom,
  };
  return { nodes, edges, viewport };
}

/** Repair turning points that are not orthogonal (Issue #215, legacy records): when two
 *  adjacent points share neither x nor y, project away the smaller delta so the pair
 *  shares that axis; the outermost corners are first aligned to their anchor row/column
 *  according to the handle side. Runs at serialization (the write entry) only — orthogonal
 *  input comes back bit-identical, and read / render paths never modify stored data. */
function healTurningPoints(
  source: CanvasPoint,
  sourceHandle: string,
  target: CanvasPoint,
  targetHandle: string,
  corners: CanvasPoint[],
): CanvasPoint[] {
  if (corners.length === 0) return corners;
  const healed = corners.map((point) => ({ ...point }));
  const sharesAxis = (a: CanvasPoint, b: CanvasPoint) => a.x === b.x || a.y === b.y;
  const project = (fixed: CanvasPoint, moving: CanvasPoint) => {
    // Zero the smaller delta so the pair shares that axis with the least distortion.
    if (Math.abs(moving.x - fixed.x) <= Math.abs(moving.y - fixed.y)) moving.x = fixed.x;
    else moving.y = fixed.y;
  };
  const verticalEntry = (handleId: string) => handleSide(handleId) === "top" || handleSide(handleId) === "bottom";
  if (verticalEntry(sourceHandle)) healed[0].x = source.x;
  else healed[0].y = source.y;
  const lastCorner = healed[healed.length - 1];
  if (verticalEntry(targetHandle)) lastCorner.x = target.x;
  else lastCorner.y = target.y;
  let previous: CanvasPoint = source;
  for (const corner of healed) {
    if (!sharesAxis(previous, corner)) project(previous, corner);
    previous = corner;
  }
  let following: CanvasPoint = target;
  for (let index = healed.length - 1; index >= 0; index -= 1) {
    const corner = healed[index];
    if (!sharesAxis(corner, following)) project(following, corner);
    following = corner;
  }
  return healed;
}





export function serializeCanvas(draft: CanvasDraft, viewportOverride?: CanvasViewport): Record<string, unknown> {
  const viewport = viewportOverride ?? draft.viewport;
  const edges = Object.fromEntries(Object.entries(draft.edges).map(([key, spec]) => {
    let corners = spec.waypoints;
    const parsed = parseEdgeKey(key);
    const healable =
      parsed !== null &&
      Object.prototype.hasOwnProperty.call(draft.nodes, parsed.from) &&
      Object.prototype.hasOwnProperty.call(draft.nodes, parsed.to);
    if (!corners && spec.offset !== 0) {
      if (parsed) {
        const source = canvasAnchor(draft.nodes, parsed.from, spec.sourceHandle);
        const target = canvasAnchor(draft.nodes, parsed.to, spec.targetHandle);
        corners = buildRoute({ source, target, sourceNormal: outwardNormal(spec.sourceHandle), targetNormal: outwardNormal(spec.targetHandle), offset: spec.offset }).points.slice(1, -1);
      }
    }
    if (corners && corners.length > 0 && healable) {
      corners = healTurningPoints(
        canvasAnchor(draft.nodes, parsed!.from, spec.sourceHandle),
        spec.sourceHandle,
        canvasAnchor(draft.nodes, parsed!.to, spec.targetHandle),
        spec.targetHandle,
        corners,
      );
    }
    return [key, {
      sourceHandle: spec.sourceHandle,
      targetHandle: spec.targetHandle,
      ...(corners !== undefined ? { turningPoints: corners.map((point) => ({ ...point })) } : {}),
    }];
  }));
  return {
    version: CANVAS_DSL_VERSION,
    nodes: Object.fromEntries(Object.entries(draft.nodes).map(([id, point]) => [id, { ...point }])),
    edges,
    viewport: { x: viewport.x, y: viewport.y, zoom: 1 },
  };
}


export function serializeCanvasForCompare(draft: CanvasDraft): string {
  const { viewport: _viewport, ...content } = serializeCanvas(draft);
  void _viewport;
  return JSON.stringify(content);
}




function targetsOf(draft: TemplateDraft): Array<{ from: string; to: string }> {
  const pairs: Array<{ from: string; to: string }> = [];
  for (const step of draft.steps) {
    for (const branch of step.routing) {
      if (branch.to.kind === "end") pairs.push({ from: step.id, to: END_NODE_ID });
      else for (const id of branch.to.ids) pairs.push({ from: step.id, to: id });
    }
  }
  return pairs;
}

function isTerminalId(id: string): boolean {

  return id === END_NODE_ID || id === "$failed";
}






export function alignCanvasToDraft(canvas: CanvasDraft, draft: TemplateDraft): CanvasDraft {
  const declared = new Set(draft.steps.map((step) => step.id));
  const nodes: Record<string, CanvasPoint> = {};
  for (const [id, point] of Object.entries(canvas.nodes)) {
    if (isTerminalId(id) || declared.has(id)) nodes[id] = point;
  }
  const pairCount = new Map<string, number>();
  for (const pair of targetsOf(draft)) {
    const key = `${pair.from}->${pair.to}`;
    pairCount.set(key, (pairCount.get(key) ?? 0) + 1);
  }
  const edges: Record<string, CanvasEdgeSpec> = {};
  for (const [key, spec] of Object.entries(canvas.edges)) {
    const parsed = parseEdgeKey(key);
    if (!parsed) continue;
    if (!declared.has(parsed.from)) continue;
    if (!isTerminalId(parsed.to) && !declared.has(parsed.to)) continue;
    const count = pairCount.get(`${parsed.from}->${parsed.to}`) ?? 0;
    if (parsed.ordinal >= count) continue;
    edges[key] = spec;
  }
  return { nodes, edges, viewport: canvas.viewport };
}




export const STEP_NODE_WIDTH = 190;
export const STEP_NODE_HEIGHT = 78;





export const TERMINAL_NODE_HEIGHT = 36;
export const TERMINAL_END_WIDTH = 82;

export const TERMINAL_SIZES: Record<string, { width: number; height: number }> = {
  [END_NODE_ID]: { width: TERMINAL_END_WIDTH, height: TERMINAL_NODE_HEIGHT },
};


export function handleSide(handleId: string): "left" | "right" | "top" | "bottom" {
  if (handleId.endsWith("left")) return "left";
  if (handleId.endsWith("right")) return "right";
  if (handleId.endsWith("top")) return "top";
  return "bottom";
}






export function deriveEdgeSpec(
  positions: Record<string, CanvasPoint>,
  from: string,
  to: string,
): CanvasEdgeSpec {
  const fromPoint = positions[from] ?? { x: 0, y: 0 };
  const toPoint = positions[to] ?? { x: 0, y: 0 };
  const dx = toPoint.x - fromPoint.x;
  const dy = toPoint.y - fromPoint.y;
  if (Math.abs(dy) > Math.abs(dx)) {
    return dy > 0
      ? { sourceHandle: "out-bottom", targetHandle: "in-top", offset: 0 }
      : { sourceHandle: "out-top", targetHandle: "in-bottom", offset: 0 };
  }
  return dx >= 0
    ? { sourceHandle: "out-right", targetHandle: "in-left", offset: 0 }
    : { sourceHandle: "out-left", targetHandle: "in-right", offset: 0 };
}


export function ensureEdgeSpecs(canvas: CanvasDraft, draft: TemplateDraft): CanvasDraft {
  const pairs = targetsOf(draft);
  const seen = new Map<string, number>();
  const edges = { ...canvas.edges };
  let changed = false;
  for (const pair of pairs) {
    const plain = `${pair.from}->${pair.to}`;
    const ordinal = seen.get(plain) ?? 0;
    seen.set(plain, ordinal + 1);
    const key = edgeKey(pair.from, pair.to, ordinal);
    if (edges[key]) continue;
    edges[key] = deriveEdgeSpec(canvas.nodes, pair.from, pair.to);
    changed = true;
  }
  return changed ? { ...canvas, edges } : canvas;
}



export function translateWaypointsForNode(
  edges: Record<string, CanvasEdgeSpec>,
  nodeId: string,
  dx: number,
  dy: number,
): Record<string, CanvasEdgeSpec> {
  let changed = false;
  const next: Record<string, CanvasEdgeSpec> = {};
  for (const [key, spec] of Object.entries(edges)) {
    const parsed = parseEdgeKey(key);
    const attached = parsed !== null && (parsed.from === nodeId || parsed.to === nodeId);
    if (attached && spec.waypoints && spec.waypoints.length > 0) {
      next[key] = { ...spec, waypoints: spec.waypoints.map((point) => ({ x: point.x + dx, y: point.y + dy })) };
      changed = true;
    } else {
      next[key] = spec;
    }
  }
  return changed ? next : edges;
}















export function alignWaypointEndCorners(
  edges: Record<string, CanvasEdgeSpec>,
  movedNodeIds: ReadonlySet<string>,
  positions: Record<string, CanvasPoint>,
): Record<string, CanvasEdgeSpec> {
  let changed = false;
  const next: Record<string, CanvasEdgeSpec> = {};
  for (const [key, spec] of Object.entries(edges)) {
    const parsed = parseEdgeKey(key);
    const attached = parsed !== null && (movedNodeIds.has(parsed.from) || movedNodeIds.has(parsed.to));
    if (!attached || !spec.waypoints || spec.waypoints.length < 2) {
      next[key] = spec;
      continue;
    }
    const corners = spec.waypoints.map((point) => ({ ...point }));
    let touched = false;
    if (parsed.from !== parsed.to) {

      if (!movedNodeIds.has(parsed.from)) {
        touched = projectFixedEnd(corners, 0, 1, parsed.from, spec.sourceHandle, positions) || touched;
      }
      if (!movedNodeIds.has(parsed.to)) {
        touched = projectFixedEnd(corners, corners.length - 1, -1, parsed.to, spec.targetHandle, positions) || touched;
      }
    }
    if (touched) {
      next[key] = { ...spec, waypoints: corners };
      changed = true;
    } else {
      next[key] = spec;
    }
  }
  return changed ? next : edges;
}





function projectFixedEnd(
  corners: CanvasPoint[],
  endIndex: number,
  inwardStep: number,
  nodeId: string,
  handleId: string,
  positions: Record<string, CanvasPoint>,
): boolean {
  const position = positions[nodeId];
  if (!position) return false;
  const size = isTerminalId(nodeId)
    ? (TERMINAL_SIZES[nodeId] ?? TERMINAL_SIZES[END_NODE_ID])
    : { width: STEP_NODE_WIDTH, height: STEP_NODE_HEIGHT };
  const side = handleSide(handleId);
  const vertical = side === "top" || side === "bottom";
  const anchorX = side === "left" ? position.x : side === "right" ? position.x + size.width : position.x + size.width / 2;
  const anchorY = side === "top" ? position.y : side === "bottom" ? position.y + size.height : position.y + size.height / 2;
  const neighborIndex = endIndex + inwardStep;
  const corner = corners[endIndex];
  const neighbor = neighborIndex >= 0 && neighborIndex < corners.length ? corners[neighborIndex] : null;

  const sameAxis = neighbor !== null && (vertical ? corner.x === neighbor.x : corner.y === neighbor.y);
  let touched = false;
  const alignedCorner = vertical ? { x: anchorX, y: corner.y } : { x: corner.x, y: anchorY };
  if (alignedCorner.x !== corner.x || alignedCorner.y !== corner.y) {
    corners[endIndex] = alignedCorner;
    touched = true;
  }
  if (neighbor && sameAxis) {
    const alignedNeighbor = vertical ? { x: anchorX, y: neighbor.y } : { x: neighbor.x, y: anchorY };
    if (alignedNeighbor.x !== neighbor.x || alignedNeighbor.y !== neighbor.y) {
      corners[neighborIndex] = alignedNeighbor;
      touched = true;
    }
  }
  return touched;
}







export function initialCanvasFromTemplate(draft: TemplateDraft, layout?: NodeLayout): CanvasDraft {
  const base = layout ?? autoLayout(draft);
  const nodes: Record<string, CanvasPoint> = {};
  for (const step of draft.steps) {
    nodes[step.id] = base[step.id] ?? { x: 56, y: 56 };
  }
  const hasEndBranch = draft.steps.some((step) =>
    step.routing.some((branch) => branch.to.kind === "end"),
  );
  if (hasEndBranch) {
    nodes[END_NODE_ID] = base[END_NODE_ID] ?? { x: 56, y: 56 };
  }
  return { nodes, edges: {}, viewport: DEFAULT_VIEWPORT };
}






export function canvasFromLegacy(
  draft: TemplateDraft,
  entry: { positions: NodeLayout; viewport?: CanvasViewport; handles?: Record<string, { sourceHandle: string; targetHandle: string }> },
): CanvasDraft {
  const canvas = initialCanvasFromTemplate(draft, entry.positions);
  const edges: Record<string, CanvasEdgeSpec> = {};
  for (const [key, value] of Object.entries(entry.handles ?? {})) {
    const arrow = key.indexOf("->");
    if (arrow < 0) continue;
    edges[edgeKey(key.slice(0, arrow), key.slice(arrow + 2), 0)] = { ...value, offset: 0 };
  }
  return { ...canvas, edges, viewport: entry.viewport ?? canvas.viewport };
}
