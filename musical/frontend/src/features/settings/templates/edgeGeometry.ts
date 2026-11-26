









export interface Pt {
  x: number;
  y: number;
}


export type Vec = Pt;


export const STUB_LENGTH = 24;


export const CORNER_RADIUS = 8;



export function outwardNormal(handleId: string): Vec {
  if (handleId.endsWith("left")) return { x: -1, y: 0 };
  if (handleId.endsWith("right")) return { x: 1, y: 0 };
  if (handleId.endsWith("top")) return { x: 0, y: -1 };
  return { x: 0, y: 1 };
}



export function handleTravel(handleId: string): Vec {
  const outward = outwardNormal(handleId);
  return handleId.startsWith("out-") ? outward : { x: -outward.x || 0, y: -outward.y || 0 };
}

export interface RouteInput {
  source: Pt;

  sourceNormal: Vec;
  target: Pt;

  targetNormal: Vec;

  offset?: number;

  stub?: number;
}

export interface RouteSegment {
  a: Pt;
  b: Pt;
}



export interface WaypointLeg {
  segment: RouteSegment;
  side: "source" | "target";
}

export interface Route {

  points: Pt[];

  segments: RouteSegment[];

  dragSegments: RouteSegment[];

  labelPoint: Pt;

  trunkAxis: Vec;


  cornerPairs?: Array<[number, number]>;


  legs?: WaypointLeg[];
}




export function buildRoute(input: RouteInput): Route {
  const offset = clampOffset(input.offset ?? 0);
  const stub = input.stub ?? STUB_LENGTH;
  const dot = input.sourceNormal.x * input.targetNormal.x + input.sourceNormal.y * input.targetNormal.y;
  let raw: Pt[];
  let trunkAxis: Vec;
  if (dot <= -0.5) {
    trunkAxis = input.sourceNormal;



    if ((input.target.x - input.source.x) * input.sourceNormal.x + (input.target.y - input.source.y) * input.sourceNormal.y <= 0) {
      trunkAxis = input.targetNormal;
      raw = cornerRoute(input, offset);
    } else {

      raw = facingRoute(input, offset, stub, trunkAxis);
    }
  } else if (dot >= 0.5) {

    trunkAxis = input.sourceNormal;
    raw = wrapRoute(input, offset, stub, trunkAxis);
  } else {




    trunkAxis =
      Math.abs(input.target.x - input.source.x) >= Math.abs(input.target.y - input.source.y)
        ? { x: 1, y: 0 }
        : { x: 0, y: 1 };
    raw = cornerRoute(input, offset);
  }
  const points = mergeCollinear(raw);
  const segments: RouteSegment[] = [];
  for (let i = 1; i < points.length; i += 1) segments.push({ a: points[i - 1], b: points[i] });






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


export const SEGMENT_SNAP_TOLERANCE = 8;





export const MIN_DRAG_SEGMENT_LENGTH = 4;




const NEAR_ALIGN_EPSILON = 1;


function alignPerp(pa: number, pb: number): { pa: number; pb: number } {
  return Math.abs(pa - pb) < NEAR_ALIGN_EPSILON ? { pa: (pa + pb) / 2, pb: (pa + pb) / 2 } : { pa, pb };
}




export function buildWaypointRoute(source: Pt, target: Pt, corners: Pt[]): Route {
  const raw = [source, ...corners, target];
  const points = mergeCollinear(raw);
  const segments: RouteSegment[] = [];
  for (let i = 1; i < points.length; i += 1) segments.push({ a: points[i - 1], b: points[i] });



  const cornerPairs: Array<[number, number]> = [];
  for (let i = 0; i + 1 < corners.length; i += 1) {
    if (Math.hypot(corners[i + 1].x - corners[i].x, corners[i + 1].y - corners[i].y) >= MIN_DRAG_SEGMENT_LENGTH) {
      cornerPairs.push([i, i + 1]);
    }
  }
  const dragSegments = cornerPairs.map(([i, j]) => ({ a: corners[i], b: corners[j] }));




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


export function pointToSegmentDistance(point: Pt, segment: RouteSegment): number {
  const dx = segment.b.x - segment.a.x;
  const dy = segment.b.y - segment.a.y;
  const lengthSquared = dx * dx + dy * dy;
  if (lengthSquared === 0) return Math.hypot(point.x - segment.a.x, point.y - segment.a.y);
  const t = Math.max(0, Math.min(1, ((point.x - segment.a.x) * dx + (point.y - segment.a.y) * dy) / lengthSquared));
  return Math.hypot(point.x - (segment.a.x + t * dx), point.y - (segment.a.y + t * dy));
}





function facingRoute(input: RouteInput, offset: number, stub: number, axis: Vec): Pt[] {
  const perp: Vec = { x: -axis.y, y: axis.x };
  const a0 = dot(input.source, axis);
  const b0 = dot(input.target, axis);
  const { pa, pb } = alignPerp(dot(input.source, perp), dot(input.target, perp));
  const axisDistance = Math.abs(b0 - a0);
  const s = Math.min(stub, axisDistance * 0.3);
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



function cornerRoute(input: RouteInput, offset: number): Pt[] {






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

/** Keep the route offset finite; storage does not impose a fixed magnitude cap. */
export function clampOffset(offset: number): number {
  return Number.isFinite(offset) ? offset : 0;
}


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
      if (Math.abs(cross) < 0.01) continue;
    }
    merged.push(current);
  }
  return merged.length >= 2 ? merged : [points[0], points[points.length - 1]];
}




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


export function segmentMidpoint(segment: RouteSegment): Pt {
  return { x: (segment.a.x + segment.b.x) / 2, y: (segment.a.y + segment.b.y) / 2 };
}


export function segmentIsHorizontal(segment: RouteSegment): boolean {
  return Math.abs(segment.b.x - segment.a.x) >= Math.abs(segment.b.y - segment.a.y);
}
