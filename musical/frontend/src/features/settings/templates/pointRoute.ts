import { pointToSegmentDistance, type Pt, type RouteSegment } from "./edgeGeometry";

export type Axis = "x" | "y";

export interface SegmentDrag {
  points: Pt[];
  /** Contiguous index range of the points that move together (the grabbed segment plus any parallel band absorbed into it). */
  pair: [number, number];
  normal: Axis;
  start: number;
  segmentIndex: number;
  handleAlong: number;
  /** True when two split points were inserted right after index 0 (anchor-side split); grip indices past 0 shift by 2. */
  splitAtStart: boolean;
}

const SAME_POINT = 0.01;

function equal(a: number, b: number): boolean {
  return Math.abs(a - b) < SAME_POINT;
}

function copy(points: Pt[]): Pt[] {
  return points.map((point) => ({ ...point }));
}

function between(a: Pt, b: Pt, t: number): Pt {
  return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t };
}

function canCollapse(left: Pt, a: Pt, b: Pt, right: Pt): boolean {
  if (!equal(a.x, b.x) || !equal(a.y, b.y)) return false;
  if (!equal(left.x, right.x) && !equal(left.y, right.y)) return false;
  return (a.x - left.x) * (right.x - a.x) + (a.y - left.y) * (right.y - a.y) >= 0;
}

/** Match a pointer to the actual segment index, including segments without a visible grip. */
export function nearestSegment(points: Pt[], pointer: Pt): number {
  let best = -1;
  let distance = Number.POSITIVE_INFINITY;
  for (let index = 0; index < points.length - 1; index += 1) {
    const segment = { a: points[index], b: points[index + 1] };
    if (equal(segment.a.x, segment.b.x) && equal(segment.a.y, segment.b.y)) continue;
    const next = pointToSegmentDistance(pointer, segment);
    if (next < distance) {
      distance = next;
      best = index;
    }
  }
  return best;
}

/** Insert two coincident turning points for each fixed endpoint of the grabbed segment,
 *  and grow the moving range over parallel neighbor segments (Issue #215). A snapped drag
 *  can leave a same-line reversal (the path goes right, then back left on the same row);
 *  moving only the grabbed segment's endpoints there would shear the parallel neighbor
 *  into a diagonal. Points on the same parallel band move together, and when the band
 *  reaches a fixed endpoint (anchor), a split pair is inserted so the band bends near the
 *  anchor instead of tearing away from it. */
export function prepareSegmentDrag(points: Pt[], segmentIndex: number, pointer: Pt): SegmentDrag | null {
  if (segmentIndex < 0 || segmentIndex >= points.length - 1) return null;
  const a = points[segmentIndex];
  const b = points[segmentIndex + 1];
  if (equal(a.x, b.x) && equal(a.y, b.y)) return null;
  const horizontal = equal(a.y, b.y);
  if (!horizontal && !equal(a.x, b.x)) return null;
  const normal: Axis = horizontal ? "y" : "x";
  const along: Axis = horizontal ? "x" : "y";
  const last = points.length - 1;
  const next = copy(points);
  let pair: [number, number];
  let splitAtStart = false;
  if (points.length === 2) {
    const length = horizontal ? b.x - a.x : b.y - a.y;
    const position = horizontal ? pointer.x - a.x : pointer.y - a.y;
    const t = Math.max(0, Math.min(1, position / length));
    const first = between(a, b, Math.max(0.1, Math.min(0.45, t - 0.15)));
    const second = between(a, b, Math.min(0.9, Math.max(0.55, t + 0.15)));
    next.splice(1, 0, first, { ...first }, second, { ...second });
    pair = [2, 3];
    splitAtStart = true;
  } else {
    // Segment i runs on the grabbed segment's axis when its endpoints share the normal coordinate.
    const parallel = (i: number) => equal(points[i][normal], points[i + 1][normal]);
    // Index 0 and index last are fixed anchors and never move.
    let lo = segmentIndex === 0 ? 1 : segmentIndex;
    let hi = segmentIndex === last - 1 ? last - 1 : segmentIndex + 1;
    while (lo - 1 >= 1 && parallel(lo - 1)) lo -= 1;
    while (hi + 1 <= last - 1 && parallel(hi)) hi += 1;
    const splitStart = lo === 1 && parallel(0);
    const splitEnd = hi === last - 1 && parallel(last - 1);
    if (splitEnd) {
      const endA = points[last - 1];
      const endB = points[last];
      const length = horizontal ? endB.x - endA.x : endB.y - endA.y;
      const position = horizontal ? pointer.x - endA.x : pointer.y - endA.y;
      const split = between(endA, endB, Math.max(0.2, Math.min(0.8, position / length)));
      next.splice(last, 0, split, { ...split });
    }
    if (splitStart) {
      const startA = points[0];
      const startB = points[1];
      const length = horizontal ? startB.x - startA.x : startB.y - startA.y;
      const position = horizontal ? pointer.x - startA.x : pointer.y - startA.y;
      const split = between(startA, startB, Math.max(0.2, Math.min(0.8, position / length)));
      next.splice(1, 0, split, { ...split });
      splitAtStart = true;
    }
    const shift = splitAtStart ? 2 : 0;
    pair = [splitStart ? 2 : lo + shift, (splitEnd ? last : hi) + shift];
  }
  let lower = Number.POSITIVE_INFINITY;
  let upper = Number.NEGATIVE_INFINITY;
  for (let index = pair[0]; index <= pair[1]; index += 1) {
    lower = Math.min(lower, next[index][along]);
    upper = Math.max(upper, next[index][along]);
  }
  return { points: next, pair, normal, start: next[pair[0]][normal], segmentIndex: pair[0], handleAlong: Math.max(lower, Math.min(upper, pointer[along])), splitAtStart };
}

/** Move the contiguous turning-point range that bounds the grabbed segment (plus its parallel band). */
export function moveSegment(drag: SegmentDrag, position: number): Pt[] {
  return drag.points.map((point, index) =>
    index >= drag.pair[0] && index <= drag.pair[1]
      ? { ...point, [drag.normal]: position }
      : { ...point },
  );
}

/** Nearby axes on this route are the only candidates for a segment snap. */
export function segmentSnapTargets(drag: SegmentDrag): number[] {
  const targets = new Set<number>();
  const { points, pair, normal } = drag;
  for (const index of [pair[0] - 2, pair[1] + 1]) {
    if (index >= 0 && index < points.length) targets.add(points[index][normal]);
  }
  targets.add(points[0][normal]);
  targets.add(points[points.length - 1][normal]);
  return [...targets].sort((a, b) =>
    collapsedSegmentIndices(moveSegment(drag, b)).size - collapsedSegmentIndices(moveSegment(drag, a)).size,
  );
}

/** Snap by screen distance; retain the chosen target until the pointer moves beyond the exit distance. */
export function snapSegmentPosition(
  raw: number,
  targets: number[],
  zoom: number,
  active: number | null,
  start: number,
  movedAway: boolean,
): { position: number; active: number | null } {
  const scale = zoom || 1;
  if (active !== null && Math.abs(raw - active) * scale <= 12) return { position: active, active };
  const candidates = targets
    .filter((target) => movedAway || !equal(target, start))
    .map((target) => ({ target, distance: Math.abs(raw - target) * scale }))
    .sort((a, b) => a.distance - b.distance);
  if (candidates[0] && candidates[0].distance <= 8) {
    return { position: candidates[0].target, active: candidates[0].target };
  }
  return { position: raw, active: null };
}

/** A zero middle segment joins its two outer segments; keep all points until pointer release. */
export function collapsedSegmentIndices(points: Pt[]): Set<number> {
  const hidden = new Set<number>();
  for (let index = 1; index < points.length - 2; index += 1) {
    const left = points[index - 1];
    const a = points[index];
    const b = points[index + 1];
    const right = points[index + 2];
    if (!canCollapse(left, a, b, right)) continue;
    hidden.add(index - 1);
    hidden.add(index);
    hidden.add(index + 1);
  }
  return hidden;
}

/** Remove zero segments and monotone collinear points without changing the visible path. */
export function simplifyPoints(points: Pt[]): Pt[] {
  const result = copy(points);
  let changed = true;
  while (changed && result.length > 2) {
    changed = false;
    for (let index = 1; index < result.length - 1; index += 1) {
      const prev = result[index - 1];
      const current = result[index];
      const next = result[index + 1];
      if (equal(prev.x, current.x) && equal(prev.y, current.y)) {
        result.splice(index, 1);
      } else if (equal(current.x, next.x) && equal(current.y, next.y)) {
        result.splice(index + 1, 1);
      } else {
        const sameLine = (equal(prev.x, current.x) && equal(current.x, next.x)) || (equal(prev.y, current.y) && equal(current.y, next.y));
        const betweenNeighbors = (current.x - prev.x) * (next.x - current.x) + (current.y - prev.y) * (next.y - current.y) >= 0;
        if (!sameLine || !betweenNeighbors) continue;
        result.splice(index, 1);
      }
      changed = true;
      break;
    }
  }
  return result;
}

/** Preview and saved points use the same visible geometry. */
export function visiblePoints(points: Pt[]): Pt[] {
  const result = copy(points);
  let index = 1;
  while (index < result.length - 2) {
    const a = result[index];
    const b = result[index + 1];
    if (canCollapse(result[index - 1], a, b, result[index + 2])) {
      result.splice(index, 2);
      index = Math.max(1, index - 1);
    } else {
      index += 1;
    }
  }
  return simplifyPoints(result);
}

/** Adjust points from a moved endpoint until the next segment remains orthogonal. */
export function moveConnectionPoint(points: Pt[], which: "source" | "target", anchor: Pt, side: "left" | "right" | "top" | "bottom"): Pt[] {
  const original = which === "source" ? copy(points) : copy(points).reverse();
  if (original.length < 2) return original;
  const firstHorizontal = side === "left" || side === "right";
  const along: Axis = firstHorizontal ? "x" : "y";
  const across: Axis = firstHorizontal ? "y" : "x";
  const outward = side === "right" || side === "bottom" ? 1 : -1;
  const reverseFirstSegment = (original[1][along] - anchor[along]) * outward <= 0;
  if (original.length === 2 && reverseFirstSegment) {
    const stub = { ...anchor, [along]: anchor[along] + outward };
    const bridge = { ...stub, [across]: original[1][across] };
    const result = [{ ...anchor }, stub, bridge, ...original.slice(1)];
    return which === "source" ? result : result.reverse();
  }
  const next = copy(original);
  next[0] = { ...anchor };
  if (reverseFirstSegment) next[1][along] = anchor[along] + outward;
  const axes: Axis[] = original.slice(0, -1).map((point, index) =>
    index === 0 ? (firstHorizontal ? "y" : "x") : equal(point.y, original[index + 1].y) ? "y" : "x",
  );
  for (let index = 0; index < axes.length; index += 1) {
    const normal = axes[index];
    const needed = next[index][normal];
    if (equal(next[index + 1][normal], needed)) continue;
    if (index + 1 === next.length - 1) {
      const fixed = next[index + 1];
      const mid = between(next[index], fixed, 0.5);
      const near = { ...mid, [normal]: needed };
      const far = { ...mid, [normal]: fixed[normal] };
      next.splice(index + 1, 0, near, far);
      break;
    }
    next[index + 1] = { ...next[index + 1], [normal]: needed };
  }
  return which === "source" ? next : next.reverse();
}

export function segmentsOf(points: Pt[]): RouteSegment[] {
  return points.slice(0, -1).map((point, index) => ({ a: point, b: points[index + 1] }));
}
