// 五段折线几何（设计：Wiki《模板画布连线形态与交互设计：折线五段模型（2026-11-09）》）。
// 逻辑结构五段：短1 → 折1 → 长(主干) → 折2 → 短2；d₁ + d₂ = 两连接点在法线轴上的
// 位置差（恒成立，d 带符号）。绘制时共线段合并，视觉段数随形态变化：
// 同轴对向 1 段（直线）、错开对向 5 段、法线与主干共线的布局合并为 3 段、
// 同向组合 Z 形 5 段（两锚点同高时合并为直线 / Π 形，2026-11-11 Issue #131
// 起主干默认走中间位，不再从外侧绕行）、垂直组合 L 形 2 段。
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

/** waypoint 路线的端腿（Issue #177）：锚点 → 首末折点的绘制段，side 标明挂在
 *  哪一端（按下插点时决定折点插在数组头还是尾）。 */
export interface WaypointLeg {
  segment: RouteSegment;
  side: "source" | "target";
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
  /** 端腿（仅 waypoint 路线有值）：锚点 → 首末折点的两端绘制段，按微段规则
   *  过滤后可能缺一侧或为空数组。canonical 路线无此字段。 */
  legs?: WaypointLeg[];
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
    trunkAxis = input.sourceNormal;
    // 目标锚点在源锚点行进的反侧（节点重叠 / 越位）：五段模型不成立（短桩
    // 收缩会算出负值、折线反折出方向反常的线段，Issue #139），改走 L 形——
    // 拐点 = 源锚点所在竖线 × 目标锚点所在横线，正交且不反折
    if ((input.target.x - input.source.x) * input.sourceNormal.x + (input.target.y - input.source.y) * input.sourceNormal.y <= 0) {
      trunkAxis = input.targetNormal;
      raw = cornerRoute(input, offset);
    } else {
      // 对向（两边相对）：短1 → 折1 → 长 → 折2 → 短2，主干沿源法线方向
      raw = facingRoute(input, offset, stub, trunkAxis);
    }
  } else if (dot >= 0.5) {
    // 同向（两边同侧）：回绕形，主干沿公共法线方向，从更近的一侧绕过
    trunkAxis = input.sourceNormal;
    raw = wrapRoute(input, offset, stub, trunkAxis);
  } else {
    // 垂直（两边互相垂直）：L 形，拐点取两条法线的交点；offset 沿可拖主干腿
    // 平移拐点（Issue #159：合并主干段 = 可拖主干，见 cornerRoute）。trunkAxis
    // 取合并主干腿（长腿）的行进方向——拖拽投影轴 = 腿的法向 = 拐点平移轴，
    // 光标提示与实际位移方向一致
    trunkAxis =
      Math.abs(input.target.x - input.source.x) >= Math.abs(input.target.y - input.source.y)
        ? { x: 1, y: 0 }
        : { x: 0, y: 1 };
    raw = cornerRoute(input, offset);
  }
  const points = mergeCollinear(raw);
  const segments: RouteSegment[] = [];
  for (let i = 1; i < points.length; i += 1) segments.push({ a: points[i - 1], b: points[i] });
  // 可拖段过滤微段（Issue #139）：近对齐节点在折1 / 折2 / 主干衔接处会留下
  // 亚像素级水平微段，肉眼不可见但会被判为横段，渲染出错向拖拽手柄
  // L 形（恰两段，#159）：按五段模型退化分解——一段是锚点短桩（不可拖），
  // 另一段是主干 + 对侧短桩的合并段（可拖，沿其法向拖 = 平移拐点）。
  // 判定：长腿 = 合并主干（拐点平移只改长腿的长度与拐点位置，短桩腿长度
  // 恒为 stub 且贴锚点——退化口径下长腿显著长于桩长）
  let dragSegments: RouteSegment[];
  if (segments.length === 2 && segments.some((segment) => segLength(segment) >= STUB_LENGTH * 2)) {
    const trunkSegment = segLength(segments[0]) >= segLength(segments[1]) ? segments[0] : segments[1];
    dragSegments = trunkSegment === segments[0] ? [segments[0]] : [segments[1]];
  } else {
    dragSegments = segments.length <= 1 ? segments : segments.slice(1, segments.length - 1).filter((segment) => segLength(segment) >= MIN_DRAG_SEGMENT_LENGTH);
  }
  let longest = segments[0];
  for (const segment of segments) {
    if (segLength(segment) > segLength(longest)) longest = segment;
  }
  const labelPoint = { x: (longest.a.x + longest.b.x) / 2, y: (longest.a.y + longest.b.y) / 2 };
  return { points, segments, dragSegments, labelPoint, trunkAxis };
}

/** 段级拖拽的磁吸容差（画布坐标像素，zoom 无关）。 */
export const SEGMENT_SNAP_TOLERANCE = 8;

/** 可拖段的最小长度（画布坐标像素）：更短的段不渲染拖拽手柄、不可抓取
 *  （Issue #139——近对齐节点产生的亚像素微段不可见，手柄方向还不对）。
 *  4px 以下的段在画布上不可感知，方向判定也不可靠；#139 实测杂音都在
 *  0.6px 以下。 */
export const MIN_DRAG_SEGMENT_LENGTH = 4;

/** 近对齐吸附阈值（画布坐标像素）：两锚点在垂直轴上的偏差小于该值时视为
 *  已对齐，路线取公共中线（存量数据常见亚像素错位，五段模型会为其渲染
 *  不可见的微段折角，Issue #139）。 */
const NEAR_ALIGN_EPSILON = 1;

/** 两锚点在垂直轴上的坐标；偏差小于近对齐阈值时收敛到公共中线。 */
function alignPerp(pa: number, pb: number): { pa: number; pb: number } {
  return Math.abs(pa - pb) < NEAR_ALIGN_EPSILON ? { pa: (pa + pb) / 2, pb: (pa + pb) / 2 } : { pa, pb };
}

/** 折点路线（Issue #116 段级拖拽）：P0=源锚点、P5=目标锚点固定，corners 为
 *  中间折点（画布绝对坐标，正交折线）。段级平移的语义由拖拽层保证：
 *  移动相邻折点对沿段法向滑动，正交性与连通性自动保持。 */
export function buildWaypointRoute(source: Pt, target: Pt, corners: Pt[]): Route {
  const raw = [source, ...corners, target];
  const points = mergeCollinear(raw);
  const segments: RouteSegment[] = [];
  for (let i = 1; i < points.length; i += 1) segments.push({ a: points[i - 1], b: points[i] });
  // 可拖段 = 相邻折点对（按传入下标记录）；微段过滤（Issue #139）：长度不足
  // MIN_DRAG_SEGMENT_LENGTH 的段不渲染手柄、不可抓取（近对齐节点 / 吸附合并
  // 会产生亚像素级折点对，肉眼不可见但会被判为横段、手柄方向错乱）
  const cornerPairs: Array<[number, number]> = [];
  for (let i = 0; i + 1 < corners.length; i += 1) {
    if (Math.hypot(corners[i + 1].x - corners[i].x, corners[i + 1].y - corners[i].y) >= MIN_DRAG_SEGMENT_LENGTH) {
      cornerPairs.push([i, i + 1]);
    }
  }
  const dragSegments = cornerPairs.map(([i, j]) => ({ a: corners[i], b: corners[j] }));
  // 端腿（Issue #177）：锚点 → 首末折点的两端绘制段。此前端腿不进 dragSegments
  // （cornerPairs 只认相邻折点对），端腿再长也无手柄、不可交互；现在按段级手柄
  // 同样的微段过滤规则暴露给交互层——渲染手柄、按下即插点转段级拖拽。两点退化
  // （折点全部共线合并成直线）时没有端腿。
  const legCandidates: WaypointLeg[] =
    segments.length >= 3
      ? [
          { segment: segments[0], side: "source" },
          { segment: segments[segments.length - 1], side: "target" },
        ]
      : segments.length === 2
        ? [
            { segment: segments[0], side: "source" },
            { segment: segments[1], side: "target" },
          ]
        : [];
  const legs = legCandidates.filter((leg) => segLength(leg.segment) >= MIN_DRAG_SEGMENT_LENGTH);
  let longest = segments[0];
  for (const segment of segments) {
    if (segLength(segment) > segLength(longest)) longest = segment;
  }
  const labelPoint = { x: (longest.a.x + longest.b.x) / 2, y: (longest.a.y + longest.b.y) / 2 };
  const length = Math.max(segLength(longest), 0.01);
  const trunkAxis = { x: (longest.b.x - longest.a.x) / length, y: (longest.b.y - longest.a.y) / length };
  return { points, segments, dragSegments, labelPoint, trunkAxis, cornerPairs, legs };
}

/** 按下端腿插点转段级（Issue #177）：端腿贴着锚点法线、不能整体平移（会破坏
 *  正交与连通），折弯语义要求插入**两个**折点——P1 固定在按下投影点（保持
 *  锚点 → P1 沿法线正交），P2 与 P1 同位插入、作为可拖折点；被抓折点对 =
 *  [P2, 原端侧折点]，拖动它们沿端腿法向平移时：锚点 → P1 竖直不变、P1 → P2
 *  水平段拉伸、P2 → 端侧折点保持竖直、后续段不受影响——全程正交，连线不出
 *  斜线（Issue #127 口径）。指针位置投影到端腿所在直线并夹在段内。corners 为
 *  空（退化存储）时以对侧锚点补位，保证返回的折点对下标恒有效。 */
export function expandWaypointLeg(
  corners: Pt[],
  side: "source" | "target",
  point: Pt,
  anchor: Pt,
  oppositeAnchor: Pt,
): { corners: Pt[]; pair: [number, number] } {
  const base = corners.length > 0 ? corners : [oppositeAnchor];
  const legEnd = side === "source" ? base[0] : base[base.length - 1];
  const dx = legEnd.x - anchor.x;
  const dy = legEnd.y - anchor.y;
  const lengthSquared = dx * dx + dy * dy;
  const t =
    lengthSquared === 0 ? 0 : Math.max(0, Math.min(1, ((point.x - anchor.x) * dx + (point.y - anchor.y) * dy) / lengthSquared));
  const inserted = { x: anchor.x + t * dx, y: anchor.y + t * dy };
  const next = side === "source" ? [inserted, { ...inserted }, ...base] : [...base, { ...inserted }, inserted];
  const pair: [number, number] = side === "source" ? [1, 2] : [next.length - 3, next.length - 2];
  return { corners: next, pair };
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
 *  法线轴差值为 0 且 t = 0 时全部共线合并成一条直线。两锚点在垂直轴上偏差
 *  小于 NEAR_ALIGN_EPSILON 时收敛到公共中线（不产生不可见微段，Issue #139）。 */
function facingRoute(input: RouteInput, offset: number, stub: number, axis: Vec): Pt[] {
  const perp: Vec = { x: -axis.y, y: axis.x };
  const a0 = dot(input.source, axis);
  const b0 = dot(input.target, axis);
  const { pa, pb } = alignPerp(dot(input.source, perp), dot(input.target, perp));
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

/** 同向：两短桩都沿公共法线伸出，主干默认走两锚点在垂直轴上的中间位置
 *  （两锚点同高时共线合并为直线 / Π 形，高度不齐时为 Z 形）；t 平移主干。
 *  主干位置 m 与 offset 严格线性：拖拽跟随指针连续变形，不设收敛（历史版本
 *  把 m 收敛回外侧，造成「拖动无反应区间 + 跨临界点整线瞬移」，Issue #113）。
 *  旧口径「主干从更近的外侧绕过」会让水平段越过目标线端所在竖线再折回，
 *  产出贴边 + 钩形折返的形态（Issue #131），改为中间位。两锚点在垂直轴上
 *  偏差小于 NEAR_ALIGN_EPSILON 时收敛到公共中线（不产生不可见微段，#139）。 */
function wrapRoute(input: RouteInput, offset: number, stub: number, axis: Vec): Pt[] {
  const perp: Vec = { x: -axis.y, y: axis.x };
  const a0 = dot(input.source, axis);
  const b0 = dot(input.target, axis);
  const { pa, pb } = alignPerp(dot(input.source, perp), dot(input.target, perp));
  const p1 = a0 + stub;
  const p2 = b0 + stub;
  const m = (pa + pb) / 2 + offset;
  return [input.source, at(axis, perp, p1, pa), at(axis, perp, p1, m), at(axis, perp, p2, m), at(axis, perp, p2, pb), input.target];
}

/** 垂直：L 形两段一弯，拐点取两条法线所在直线的交点。几何不顺（拐点落在行进
 *  反侧）时照常渲染，由用户换连接点自行调整（设计口径）。 */
function cornerRoute(input: RouteInput, offset: number): Pt[] {
  // L 形拐点按 offset 平移（Issue #159）：五段模型的退化态——一腿 = 锚点短桩，
  // 另一腿 = 主干 + 对侧短桩合并段；offset 沿可拖主干腿的法向移动拐点。
  // 两段正交 L 的拐点被两条锚点法线钉死，没有平移自由度——直接挪拐点会产出
  // 斜腿（连线不出斜线是硬口径，Issue #127）。offset ≠ 0 时展开为三段正交 Z：
  // 拐点位移由新插入的中间段吸收，锚点端与目标端的腿保持正交；offset = 0 时
  // 中间点共线合并退化回标准 L。
  if (input.sourceNormal.x !== 0) {
    const y = input.source.y + offset;
    return [input.source, { x: input.source.x, y }, { x: input.target.x, y }, input.target];
  }
  const x = input.source.x + offset;
  return [input.source, { x, y: input.source.y }, { x, y: input.target.y }, input.target];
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
