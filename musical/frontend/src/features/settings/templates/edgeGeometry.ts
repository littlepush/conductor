// 五段折线几何（设计：Wiki《模板画布连线形态与交互设计：折线五段模型（2026-11-09）》）。
// 逻辑结构五段：短1 → 折1 → 长(主干) → 折2 → 短2；d₁ + d₂ = 两连接点在法线轴上的
// 位置差（恒成立，d 带符号）。绘制时共线段合并，视觉段数随形态变化：
// 同轴对向 1 段（直线）、错开对向 5 段、法线与主干共线的布局合并为 3 段、
// 同向组合回绕 5 段、垂直组合 L 形 2 段。
// 默认路线 = 点到点最佳路线（弯数最少的正交路径，最多 5 段 4 弯），d₁ = d₂ = 差值/2
// 对称分摊；不做避让、不做通道分配——重叠与穿越由用户拖拽手柄 / 换连接点自行调整。

/** 画布坐标点。 */
export interface Pt {
  x: number;
  y: number;
}

/** 单位方向向量。 */
export type Vec = Pt;

/** 短桩默认长度（画布像素；同轴间距不足时按比例收缩）。 */
export const STUB_LENGTH = 24;

/** 拐角圆角半径（画布像素，与旧 smoothstep 的 borderRadius 同值）。 */
export const CORNER_RADIUS = 8;

/** 主干偏移的幅值上限（与画布记录 offset 的 ±500 口径一致）。 */
export const ROUTE_OFFSET_LIMIT = 500;

/** 连接点所在边的向外法线（与 in / out 无关，只由在哪条边决定）：
 *  左缘 → (-1,0)、右缘 → (1,0)、顶缘 → (0,-1)、底缘 → (0,1)。 */
export function outwardNormal(handleId: string): Vec {
  if (handleId.endsWith("left")) return { x: -1, y: 0 };
  if (handleId.endsWith("right")) return { x: 1, y: 0 };
  if (handleId.endsWith("top")) return { x: 0, y: -1 };
  return { x: 0, y: 1 };
}

/** 连接点的行进方向：out-* 沿向外法线离开；in-* 沿向外法线的反方向进入。
 *  取反会把 0 变成 -0，用 `|| 0` 归一（严格相等比较时 -0 !== 0）。 */
export function handleTravel(handleId: string): Vec {
  const outward = outwardNormal(handleId);
  return handleId.startsWith("out-") ? outward : { x: -outward.x || 0, y: -outward.y || 0 };
}

export interface RouteInput {
  source: Pt;
  /** 源连接点的向外法线。 */
  sourceNormal: Vec;
  target: Pt;
  /** 目标连接点的向外法线。 */
  targetNormal: Vec;
  /** 主干相对默认位置的偏移 t（画布像素；0 = 默认最佳路线）。 */
  offset?: number;
  /** 短桩长度（默认 24；同轴间距不足时构建时按比例收缩，保证不出负长度）。 */
  stub?: number;
}

export interface RouteSegment {
  a: Pt;
  b: Pt;
}

export interface Route {
  /** 绘制折点（共线合并后，≥2 个）。 */
  points: Pt[];
  /** 绘制段（points 相邻连线）。 */
  segments: RouteSegment[];
  /** 可拖段 = 除首末桩段外的全部段；单段路线（直线）时即该段本身；L 形为空。 */
  dragSegments: RouteSegment[];
  /** 标签落点 = 最长绘制段的中点。 */
  labelPoint: Pt;
  /** 主干的行进轴（拖拽手柄的位移投影轴 = 与之垂直的方向）。 */
  trunkAxis: Vec;
  /** 段级拖拽的折点对（仅 waypoint 路线有值）：可拖段两端在调用方折点数组里
   *  的下标对，按数组顺序排列（跳过零长度退化段）。canonical 路线无此字段。 */
  cornerPairs?: Array<[number, number]>;
}

/** 计算折线路线。输入的两端坐标是「边框上的锚点」（悬浮连接点的位置已由
 *  调用方拉回边框），法线是连接点所在边的向外方向；输出绘制折点 / 可拖段 /
 *  标签点 / 主干轴。 */
export function buildRoute(input: RouteInput): Route {
  const offset = clampOffset(input.offset ?? 0);
  const stub = input.stub ?? STUB_LENGTH;
  const dot = input.sourceNormal.x * input.targetNormal.x + input.sourceNormal.y * input.targetNormal.y;
  let raw: Pt[];
  let trunkAxis: Vec;
  if (dot <= -0.5) {
    // 对向（两边相对）：短1 → 折1 → 长 → 折2 → 短2，主干沿源法线方向
    trunkAxis = input.sourceNormal;
    raw = facingRoute(input, offset, stub, trunkAxis);
  } else if (dot >= 0.5) {
    // 同向（两边同侧）：回绕形，主干沿公共法线方向，从更近的一侧绕过
    trunkAxis = input.sourceNormal;
    raw = wrapRoute(input, offset, stub, trunkAxis);
  } else {
    // 垂直（两边互相垂直）：L 形，拐点取两条法线的交点；offset 无主干可移，忽略
    trunkAxis = input.targetNormal;
    raw = cornerRoute(input);
  }
  const points = mergeCollinear(raw);
  const segments: RouteSegment[] = [];
  for (let i = 1; i < points.length; i += 1) segments.push({ a: points[i - 1], b: points[i] });
  const dragSegments = segments.length <= 1 ? segments : segments.slice(1, segments.length - 1);
  let longest = segments[0];
  for (const segment of segments) {
    if (segLength(segment) > segLength(longest)) longest = segment;
  }
  const labelPoint = { x: (longest.a.x + longest.b.x) / 2, y: (longest.a.y + longest.b.y) / 2 };
  return { points, segments, dragSegments, labelPoint, trunkAxis };
}

/** 段级拖拽的磁吸容差（画布坐标像素，zoom 无关）。 */
export const SEGMENT_SNAP_TOLERANCE = 8;

/** 折点路线（Issue #116 段级拖拽）：P0=源锚点、P5=目标锚点固定，corners 为
 *  中间折点（画布绝对坐标，正交折线）。段级平移的语义由拖拽层保证：
 *  移动相邻折点对沿段法向滑动，正交性与连通性自动保持。 */
export function buildWaypointRoute(source: Pt, target: Pt, corners: Pt[]): Route {
  const raw = [source, ...corners, target];
  const points = mergeCollinear(raw);
  const segments: RouteSegment[] = [];
  for (let i = 1; i < points.length; i += 1) segments.push({ a: points[i - 1], b: points[i] });
  // 可拖段 = 相邻折点对（按传入下标记录，退化段——两端重合——不出现）；
  // 折点与锚点重合时该段并入锚点短桩（渲染合并、暂不可拖，再拖相邻段可拉出）
  const cornerPairs: Array<[number, number]> = [];
  for (let i = 0; i + 1 < corners.length; i += 1) {
    if (Math.hypot(corners[i + 1].x - corners[i].x, corners[i + 1].y - corners[i].y) > 0.5) {
      cornerPairs.push([i, i + 1]);
    }
  }
  const dragSegments = cornerPairs.map(([i, j]) => ({ a: corners[i], b: corners[j] }));
  let longest = segments[0];
  for (const segment of segments) {
    if (segLength(segment) > segLength(longest)) longest = segment;
  }
  const labelPoint = { x: (longest.a.x + longest.b.x) / 2, y: (longest.a.y + longest.b.y) / 2 };
  const length = Math.max(segLength(longest), 0.01);
  const trunkAxis = { x: (longest.b.x - longest.a.x) / length, y: (longest.b.y - longest.a.y) / length };
  return { points, segments, dragSegments, labelPoint, trunkAxis, cornerPairs };
}

/** 提交前剪除退化折点：相邻重复点、共线中间点（叉积相对段长归一后近似为 0）。
 *  段级拖拽吸附合并后存储最小形态；全部退化（共线为一条直线）时返回少于
 *  2 个折点，调用方据此回退默认路线。 */
export function pruneCorners(corners: Pt[]): Pt[] {
  let list: Pt[] = [];
  for (const point of corners) {
    const last = list[list.length - 1];
    if (!last || Math.hypot(point.x - last.x, point.y - last.y) > 0.5) list.push(point);
  }
  let changed = true;
  while (changed && list.length > 2) {
    changed = false;
    for (let i = 1; i < list.length - 1; i += 1) {
      const p0 = list[i - 1];
      const p1 = list[i];
      const p2 = list[i + 1];
      const cross = (p1.x - p0.x) * (p2.y - p1.y) - (p1.y - p0.y) * (p2.x - p1.x);
      const scale = Math.hypot(p1.x - p0.x, p1.y - p0.y) * Math.hypot(p2.x - p1.x, p2.y - p1.y);
      if (scale > 0 && Math.abs(cross) / scale < 0.02) {
        list = list.slice(0, i).concat(list.slice(i + 1));
        changed = true;
        break;
      }
    }
  }
  return list;
}

/** 磁吸：value 落进任一基准的容差带时吸附到该基准，否则原值返回。 */
export function snapValue(value: number, targets: number[], tolerance: number): number {
  let best = value;
  let bestDistance = tolerance;
  for (const target of targets) {
    const distance = Math.abs(target - value);
    if (distance <= bestDistance) {
      best = target;
      bestDistance = distance;
    }
  }
  return best;
}

/** 指针相对矩形的就近边（端点拖拽松手落点，Issue #119 问题 1：就近边吸附
 *  替换主轴方向推断，落点可预期）。 */
export function nearestEdgeOfRect(
  rect: { left: number; top: number; right: number; bottom: number },
  point: Pt,
): "left" | "right" | "top" | "bottom" {
  const candidates: Array<["left" | "right" | "top" | "bottom", number]> = [
    ["left", Math.abs(point.x - rect.left)],
    ["right", Math.abs(rect.right - point.x)],
    ["top", Math.abs(point.y - rect.top)],
    ["bottom", Math.abs(rect.bottom - point.y)],
  ];
  candidates.sort((a, b) => a[1] - b[1]);
  return candidates[0][0];
}

/** 点到线段的最近距离（命中测试：线体按下解析最近的可拖段）。 */
export function pointToSegmentDistance(point: Pt, segment: RouteSegment): number {
  const dx = segment.b.x - segment.a.x;
  const dy = segment.b.y - segment.a.y;
  const lengthSquared = dx * dx + dy * dy;
  if (lengthSquared === 0) return Math.hypot(point.x - segment.a.x, point.y - segment.a.y);
  const t = Math.max(0, Math.min(1, ((point.x - segment.a.x) * dx + (point.y - segment.a.y) * dy) / lengthSquared));
  return Math.hypot(point.x - (segment.a.x + t * dx), point.y - (segment.a.y + t * dy));
}

/** 对向：短1 沿源法线，折1 垂直位移 d₁，长沿法线轴，折2 位移 d₂，短2 沿目标法线
 *  反向进入。默认 d₁ = d₂ = 法线轴差值 / 2（对称中位）；t 平移主干。
 *  法线轴差值为 0 且 t = 0 时全部共线合并成一条直线。 */
function facingRoute(input: RouteInput, offset: number, stub: number, axis: Vec): Pt[] {
  const perp: Vec = { x: -axis.y, y: axis.x };
  const a0 = dot(input.source, axis);
  const b0 = dot(input.target, axis);
  const pa = dot(input.source, perp);
  const pb = dot(input.target, perp);
  const axisDistance = Math.abs(b0 - a0);
  const s = Math.min(stub, axisDistance * 0.3); // 间距不足时收缩短桩，p1 恒 ≤ p2
  const p1 = a0 + s;
  const p2 = b0 - s;
  const m = (pa + pb) / 2 + offset;
  return [
    input.source,
    at(axis, perp, p1, pa),
    at(axis, perp, p1, m),
    at(axis, perp, p2, m),
    at(axis, perp, p2, pb),
    input.target,
  ];
}

/** 同向：回绕形。短1 与短2 都沿公共法线伸出，主干从两锚点更近的外侧绕过
 *  （等距取坐标更小的一侧）；t 平移主干。主干位置 m 与 offset 严格线性：
 *  拖拽跟随指针连续变形，不设收敛（历史版本把 m 收敛回外侧，造成
 *  「拖动无反应区间 + 跨临界点整线瞬移」，Issue #113）。 */
function wrapRoute(input: RouteInput, offset: number, stub: number, axis: Vec): Pt[] {
  const perp: Vec = { x: -axis.y, y: axis.x };
  const a0 = dot(input.source, axis);
  const b0 = dot(input.target, axis);
  const pa = dot(input.source, perp);
  const pb = dot(input.target, perp);
  const p1 = a0 + stub;
  const p2 = b0 + stub;
  const low = Math.min(pa, pb) - stub;
  const high = Math.max(pa, pb) + stub;
  const mDefault = Math.abs(pa - low) + Math.abs(pb - low) <= Math.abs(pa - high) + Math.abs(pb - high) ? low : high;
  const m = mDefault + offset;
  return [input.source, at(axis, perp, p1, pa), at(axis, perp, p1, m), at(axis, perp, p2, m), at(axis, perp, p2, pb), input.target];
}

/** 垂直：L 形两段一弯，拐点取两条法线所在直线的交点。几何不顺（拐点落在行进
 *  反侧）时照常渲染，由用户换连接点自行调整（设计口径）。 */
function cornerRoute(input: RouteInput): Pt[] {
  const corner =
    input.sourceNormal.x !== 0 ? { x: input.target.x, y: input.source.y } : { x: input.source.x, y: input.target.y };
  return [input.source, corner, input.target];
}

function dot(p: Pt, v: Vec): number {
  return p.x * v.x + p.y * v.y;
}

function at(axis: Vec, perp: Vec, along: number, perpCoord: number): Pt {
  return { x: axis.x * along + perp.x * perpCoord, y: axis.y * along + perp.y * perpCoord };
}

function segLength(segment: RouteSegment): number {
  return Math.hypot(segment.b.x - segment.a.x, segment.b.y - segment.a.y);
}

/** 收敛 offset 到 ±500（与画布记录 / 服务端校验同口径）。 */
export function clampOffset(offset: number): number {
  return Math.max(-ROUTE_OFFSET_LIMIT, Math.min(ROUTE_OFFSET_LIMIT, offset));
}

/** 去重与共线合并：移除重复点与方向不变的中间折点（叉积为零）。 */
function mergeCollinear(points: Pt[]): Pt[] {
  const cleaned: Pt[] = [];
  for (const point of points) {
    const last = cleaned[cleaned.length - 1];
    if (last && Math.abs(last.x - point.x) < 0.01 && Math.abs(last.y - point.y) < 0.01) continue;
    cleaned.push(point);
  }
  const merged: Pt[] = [];
  for (let i = 0; i < cleaned.length; i += 1) {
    const prev = merged[merged.length - 1];
    const next = cleaned[i + 1];
    const current = cleaned[i];
    if (prev && next) {
      const cross = (current.x - prev.x) * (next.y - current.y) - (current.y - prev.y) * (next.x - current.x);
      if (Math.abs(cross) < 0.01) continue; // 共线，合并
    }
    merged.push(current);
  }
  return merged.length >= 2 ? merged : [points[0], points[points.length - 1]];
}

/** 折点序列 → 带圆角的 SVG path（直段用 L，拐角用二次贝塞尔 Q 削圆）。
 *  圆角半径自动收缩：不超过相邻两段长度的一半。输出只含 M / L / Q，
 *  不产生三次贝塞尔（C），维持「只有折线」的形态约束。 */
export function roundedPath(points: Pt[], radius: number = CORNER_RADIUS): string {
  const fmt = (n: number) => `${Math.round(n * 100) / 100}`;
  if (points.length < 2) return "";
  let d = `M ${fmt(points[0].x)} ${fmt(points[0].y)}`;
  for (let i = 1; i < points.length - 1; i += 1) {
    const prev = points[i - 1];
    const vertex = points[i];
    const next = points[i + 1];
    const inLen = Math.hypot(vertex.x - prev.x, vertex.y - prev.y);
    const outLen = Math.hypot(next.x - vertex.x, next.y - vertex.y);
    if (inLen === 0 || outLen === 0) {
      // 零长段（段级拖拽吸附 / 折点重合）：跳过削角，直段渲染由相邻折点完成
      d += ` L ${fmt(vertex.x)} ${fmt(vertex.y)}`;
      continue;
    }
    const r = Math.min(radius, inLen / 2, outLen / 2);
    const vin = { x: (vertex.x - prev.x) / inLen, y: (vertex.y - prev.y) / inLen };
    const vout = { x: (next.x - vertex.x) / outLen, y: (next.y - vertex.y) / outLen };
    d += ` L ${fmt(vertex.x - vin.x * r)} ${fmt(vertex.y - vin.y * r)}`;
    d += ` Q ${fmt(vertex.x)} ${fmt(vertex.y)} ${fmt(vertex.x + vout.x * r)} ${fmt(vertex.y + vout.y * r)}`;
  }
  const last = points[points.length - 1];
  d += ` L ${fmt(last.x)} ${fmt(last.y)}`;
  return d;
}

/** 段中点（拖拽手柄的摆放位置）。 */
export function segmentMidpoint(segment: RouteSegment): Pt {
  return { x: (segment.a.x + segment.b.x) / 2, y: (segment.a.y + segment.b.y) / 2 };
}

/** 段是否横向（决定拖拽手柄用横条还是竖条表达）。 */
export function segmentIsHorizontal(segment: RouteSegment): boolean {
  return Math.abs(segment.b.x - segment.a.x) >= Math.abs(segment.b.y - segment.a.y);
}
