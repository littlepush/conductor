// 画布形态（画布 DSL）的编辑模型：与 podium 画布资源（api.md §11.5）之间的
// 解析 / 序列化 / 键生成 / 缺失补齐 / 旧数据迁移。画布是纯视觉信息（节点位置、
// 视口、连线连接点与转折点），与模板规则体分开存储、互相独立更新：
// - 规则体零改动，画布记录允许引用模板体之外的条目（读取时忽略）；
// - 终态节点（$end / $failed）是否显示由画布 nodes 键的有无决定，规则体里
//   没有「终态节点存在」的概念（指向终态的转移照旧用 to null / to "failed"）。
// 保存时使用 version 3，转折点按起点到终点的顺序存入 turningPoints。
// version 2 的 offset / waypoints 仍可读取；version 1 的曲线记录不再读取。

import { buildRoute, outwardNormal } from "./edgeGeometry";
import { autoLayout, END_NODE_ID, type NodeLayout, type TemplateDraft } from "./model";
import { moveConnectionPoint, visiblePoints } from "./pointRoute";

/** 画布坐标点（节点左上角）。 */
export interface CanvasPoint {
  x: number;
  y: number;
}

/** 画布视口（React Flow viewport：平移 + 缩放）。 */
export interface CanvasViewport {
  x: number;
  y: number;
  zoom: number;
}

/** 旧版连线偏移的幅值上限，与服务端 version 2 校验一致。 */
export const CANVAS_OFFSET_LIMIT = 500;

/** 连线的连接点和转折点。内部保留 offset 字段以读取旧画布记录；
 *  waypoints 是内部转折点数组，保存为 version 3 的 turningPoints。 */
export interface CanvasEdgeSpec {
  sourceHandle: string;
  targetHandle: string;
  offset: number;
  waypoints?: CanvasPoint[];
}

/** 仅用于读取 version 2 记录的旧数量限制；version 3 不限制转折点数量。 */
export const MAX_EDGE_WAYPOINTS = 6;

/** 节点拖动的对齐吸附容差（画布坐标像素；Issue #119 问题 3）。 */
export const NODE_ALIGNMENT_TOLERANCE = 6;

export interface NodeAlignmentGuides {
  /** 垂直对齐辅助线（画布 x 坐标；null = 该轴无对齐）。 */
  vertical: number | null;
  /** 水平对齐辅助线（画布 y 坐标；null = 该轴无对齐）。 */
  horizontal: number | null;
}

export interface NodeSnapResult {
  position: CanvasPoint;
  guides: NodeAlignmentGuides;
}

/** 节点拖动对齐吸附（Issue #119 问题 3）：与画布上其他节点做中心线 / 左右缘 /
 *  上下缘对齐判定（两轴独立，各自取最近基准），进入容差带即吸附并返回辅助线
 *  坐标；无对齐时原位置返回、辅助线为 null。 */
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
    // 每轴三类基准：中心线对齐、左（上）缘对齐、右（下）缘对齐——各自给出
    // 吸附后的节点坐标、对齐辅助线坐标与到指针位移的距离，取最近者
    const candidatesX: Array<[number, number, number]> = [
      [otherCenterX - size.width / 2, otherCenterX, Math.abs(centerX - otherCenterX)],
      [other.position.x, other.position.x, Math.abs(position.x - other.position.x)],
      [other.position.x + other.size.width - size.width, other.position.x + other.size.width, Math.abs(position.x + size.width - (other.position.x + other.size.width))],
    ];
    for (const [candidateX, guideLine, distance] of candidatesX) {
      // 容差边界纳入（≤），同距平局取首个候选（中心线优先），不互相覆盖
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

/** 画布形态草稿：编辑器对画布内容的唯一内存表示。 */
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

/** 视口是否等于缺省值（0,0,1）：缺省视口没有「上次位置」可还原，打开画布时
 *  按内容自适应居中；有实际值（用户平移 / 缩放后保存过的）才原样还原（Issue #96）。 */
export function isDefaultViewport(viewport: CanvasViewport): boolean {
  return viewport.x === DEFAULT_VIEWPORT.x && viewport.y === DEFAULT_VIEWPORT.y && viewport.zoom === DEFAULT_VIEWPORT.zoom;
}

/** 画布结构版本。version 3 保存转折点数组；version 2 仍可读取。 */
export const CANVAS_DSL_VERSION = 3;

// ---------- 键生成与解析 ----------

/** 连线键：`{源步骤id}->{目标id}#{平行序号}`，目标 id 含终态虚拟节点。 */
export function edgeKey(from: string, to: string, ordinal: number): string {
  return `${from}->${to}#${ordinal}`;
}

/** 从连线键反解（坏键返回 null）。 */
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

// ---------- 解析（服务端 JSON → 草稿，坏数据按缺省容错） ----------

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
    offset: Math.max(-CANVAS_OFFSET_LIMIT, Math.min(CANVAS_OFFSET_LIMIT, number)),
  };
  const waypoints = record.waypoints;
  if (Array.isArray(waypoints) && waypoints.length > 0 && waypoints.length <= MAX_EDGE_WAYPOINTS) {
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

/** 服务端画布 JSON → 草稿；无法识别的结构版本返回 null。 */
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
  // zoom 不读（Issue #161）：存量记录里的 zoom 忽略，恒按 100% 起步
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

/** 草稿 → 请求体（PUT /api/templates/{name}/canvas）。viewportOverride 用于
 *  保存时写入当下视口（平移画布不算编辑，脏状态不含视口，但保存落盘要最新值）。
 *  zoom 恒写 1（Issue #161 用户定稿）：缩放是一次性浏览状态，不持久化——每次
 *  打开还原 100%；布局、连线方式等画布内容（含视口平移 x/y）照旧持久化。 */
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

/** 脏状态对比用的序列化（不含视口：平移 / 缩放画布不算变更内容）。 */
export function serializeCanvasForCompare(draft: CanvasDraft): string {
  const { viewport: _viewport, ...content } = serializeCanvas(draft);
  void _viewport;
  return JSON.stringify(content);
}

// ---------- 与模板体对齐（孤儿条目清理） ----------

/** 路由规则的目标展开（v4 单表）：end 映射终态虚拟节点 id，其余为目标步骤清单。 */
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
  // v3 起只有 $end；遗留记录里的 $failed 键读取时容忍（不再渲染、不再产生）
  return id === END_NODE_ID || id === "$failed";
}

/**
 * 画布条目与模板体对齐：丢弃模板体已不存在的步骤位置、连线键与超出转移条数
 * 的平行序号（孤儿清理，防止记录无限增长）。终态键保留（显式存在模型：是否
 * 显示只由用户的添加 / 删除操作决定，与规则无关）。
 */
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

// ---------- 缺失补齐 ----------

/** 节点尺寸（画布组件同口径）。 */
export const STEP_NODE_WIDTH = 190;
export const STEP_NODE_HEIGHT = 78;

/** 终态节点的显式尺寸：盒宽按药丸内容的自然宽度取整并留 2px 余量（END≈80、
 *  FAILED≈106，2026-11-11 实测），高度不变。药丸 CSS width:100% 撑满盒子，
 *  连接点与连线锚点严格贴药丸可见边缘——不再套 190px 等宽外壳（Issue #130：
 *  等宽外壳把左右连接点推到药丸边缘外半个药丸宽处，视觉悬空）。 */
export const TERMINAL_NODE_HEIGHT = 36;
export const TERMINAL_END_WIDTH = 82;
// v3 起只有 $end 终态节点（FAILED 随失败终止目标删除）
export const TERMINAL_SIZES: Record<string, { width: number; height: number }> = {
  [END_NODE_ID]: { width: TERMINAL_END_WIDTH, height: TERMINAL_NODE_HEIGHT },
};

/** 连接点 id → 所在边（out-left / in-left → left 等，与 in / out 无关）。 */
export function handleSide(handleId: string): "left" | "right" | "top" | "bottom" {
  if (handleId.endsWith("left")) return "left";
  if (handleId.endsWith("right")) return "right";
  if (handleId.endsWith("top")) return "top";
  return "bottom";
}

/** 连接点对推导（连线无记录时的首次定形）：按节点相对方位选一对对向连接点
 *  （水平占优走左右缘、垂直占优走上下缘），偏移恒为 0 = 默认最佳路线。
 *  折线五段模型下路线形态由渲染几何按锚点位置与偏移现算，这里只定连接点对；
 *  双向转移推导出相同的连接点对（两条线默认重叠为直线），分离交给用户拖拽
 *  手柄（设计口径：系统不做通道分配）。 */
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

/** 补齐画布记录里缺失的连线形态（按方位推导一次；已记录的连线不动）。 */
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

/** 节点拖动时平移挂在该节点上的自定义折点（Issue #116 段级形态跟随节点，
 *  连线不脱节；折点是画布绝对坐标，必须随节点位移平移才保持相对形态）。 */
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

/**
 * 节点移动后修正自定义折点的端角（Issue #127 问题 3）：折点是画布绝对坐标，
 * 刚体平移后，靠近「未移动端」的端角与该端锚点不再对齐，端段出现斜线。这里
 * 把挂在被移动节点上的连线里、未移动端的端角（首折点对源锚点、末折点对目标
 * 锚点）投影回该端所在边的中线上——端段恢复水平 / 垂直；两端都在移动集合里
 * 的连线（含自环）整体平移后天然对齐，不投影。只处理挂在被移动节点上的连线，
 * 不碰无关连线的已存形态。
 *
 * 投影只改端段方向上的那个坐标；当端角与相邻折点同轴（端角相对锚点是冗余
 * 折点，存量形态里存在，如端段与相邻段同为横段）时，相邻折点一并投影，否则
 * 相邻段会变成斜线。相邻段再往内的段轴向必然正交（提交时共线折点已被剪除），
 * 级联深度不超过这一层。折点不足 2 个的记录不处理（提交通道保证存盘形态
 * 至少 2 个折点）。
 */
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
      // 自环两端同一节点：同时移动或同时不动，不存在「一端动一端不动」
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

/** 把固定端的端角投影到锚点节点所在边的中线上：left / right 边 → 端角 y 对齐
 *  锚点 y（端段水平进入）；top / bottom 边 → 端角 x 对齐锚点 x（端段竖直进入）。
 *  端角与相邻折点同轴时（端段与相邻段同轴，端角相对锚点冗余），相邻折点一并
 *  投影，保持相邻段水平 / 垂直。返回是否有改动。 */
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
  // 平移不改变同轴关系：端角与相邻折点在端段轴向坐标相等 = 相邻段与端段同轴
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

// ---------- 初始画布（无服务端记录时） ----------

/**
 * 从模板体生成初始画布：位置基线取确定性分层布局（可传入旧记忆的位置覆盖），
 * 终态键只在规则里有指向该终态的转移时才包含（与改造前的显示行为一致）。
 */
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

/**
 * 旧版 localStorage 画布记忆 → 画布草稿（一次性迁移）：位置 / 视口照搬，
 * 连接点记忆按「源->目标」键转成新键（平行序号 0，旧格式无平行区分），
 * 终态键可见性同 initialCanvasFromTemplate 规则。
 */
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
