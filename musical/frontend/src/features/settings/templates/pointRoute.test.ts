import { describe, expect, it } from "vitest";

import { collapsedSegmentIndices, moveConnectionPoint, moveSegment, nearestSegment, prepareSegmentDrag, segmentSnapTargets, snapSegmentPosition, visiblePoints } from "./pointRoute";

describe("point route editing", () => {
  it("drags a straight edge by adding four turning points without moving its connections", () => {
    const start = [{ x: 0, y: 0 }, { x: 120, y: 0 }];
    const drag = prepareSegmentDrag(start, 0, { x: 60, y: 0 });
    expect(drag).not.toBeNull();
    const moved = moveSegment(drag!, 40);
    expect(moved).toHaveLength(6);
    expect(moved[0]).toEqual(start[0]);
    expect(moved[5]).toEqual(start[1]);
    expect(moved[1].y).toBe(0);
    expect(moved[2].y).toBe(40);
    expect(moved[3].y).toBe(40);
    expect(moved[4].y).toBe(0);
    expect(visiblePoints(moveSegment(drag!, 0))).toEqual(start);
  });

  it("splits only the fixed end of an L leg, then moves the grabbed section", () => {
    const start = [{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 100 }];
    const drag = prepareSegmentDrag(start, 0, { x: 40, y: 0 });
    const moved = moveSegment(drag!, 25);
    expect(moved).toEqual([
      { x: 0, y: 0 }, { x: 40, y: 0 }, { x: 40, y: 25 }, { x: 100, y: 25 }, { x: 100, y: 100 },
    ]);
  });

  it("keeps the grabbed segment index after short segments are filtered from visible grips", () => {
    const points = [
      { x: 0, y: 0 }, { x: 24, y: 0 }, { x: 24, y: 3 },
      { x: 200, y: 3 }, { x: 200, y: 6 }, { x: 224, y: 6 },
    ];
    const index = nearestSegment(points, { x: 100, y: 3 });
    expect(index).toBe(2);
    expect(prepareSegmentDrag(points, index, { x: 100, y: 3 })?.pair).toEqual([2, 3]);
  });

  it("snaps the nearest parallel segment to zero, shows one line, and restores on reversal", () => {
    const points = [
      { x: 0, y: 0 }, { x: 0, y: 40 }, { x: 50, y: 40 }, { x: 50, y: 100 },
    ];
    const drag = prepareSegmentDrag(points, 0, { x: 0, y: 20 });
    const targets = segmentSnapTargets(drag!);
    expect(targets).toContain(50);
    const snapped = snapSegmentPosition(44, targets, 1, null, 0, true);
    expect(snapped).toEqual({ position: 50, active: 50 });
    const moved = moveSegment(drag!, 50);
    expect(collapsedSegmentIndices(moved)).toEqual(new Set([2, 3, 4]));
    expect(visiblePoints(moved)).toEqual([{ x: 0, y: 0 }, { x: 0, y: 20 }, { x: 50, y: 20 }, { x: 50, y: 100 }]);
    expect(snapSegmentPosition(65, targets, 1, 50, 0, true).active).toBeNull();
  });

  it("propagates a moved connection through only the necessary turns", () => {
    const points = [
      { x: 0, y: 0 }, { x: 40, y: 0 }, { x: 40, y: 100 }, { x: 100, y: 100 },
    ];
    expect(moveConnectionPoint(points, "source", { x: 0, y: 25 }, "right")).toEqual([
      { x: 0, y: 25 }, { x: 40, y: 25 }, { x: 40, y: 100 }, { x: 100, y: 100 },
    ]);
    const changedSide = moveConnectionPoint(points, "source", { x: 0, y: 25 }, "bottom");
    expect(changedSide[0]).toEqual({ x: 0, y: 25 });
    expect(changedSide[1]).toEqual({ x: 0, y: 26 });
    expect(changedSide[changedSide.length - 1]).toEqual(points[points.length - 1]);
    expect(changedSide[2].x).toBe(0);
  });

  it("keeps every preview segment orthogonal while either connection changes sides", () => {
    const routes = [
      [{ x: 0, y: 0 }, { x: 100, y: 0 }],
      [{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 100 }],
      [{ x: 0, y: 0 }, { x: 25, y: 0 }, { x: 25, y: 50 }, { x: 75, y: 50 }, { x: 75, y: 100 }, { x: 100, y: 100 }],
    ];
    for (const route of routes) {
      for (const which of ["source", "target"] as const) {
        for (const side of ["left", "right", "top", "bottom"] as const) {
          const moved = visiblePoints(moveConnectionPoint(route, which, { x: -20, y: 35 }, side));
          for (let index = 0; index < moved.length - 1; index += 1) {
            const a = moved[index];
            const b = moved[index + 1];
            expect(Math.abs(a.x - b.x) < 0.01 || Math.abs(a.y - b.y) < 0.01).toBe(true);
          }
        }
      }
    }
  });

  it("keeps a connection's first segment on the selected outer side", () => {
    const points = [{ x: 0, y: 0 }, { x: 100, y: 0 }];
    const moved = moveConnectionPoint(points, "source", { x: 120, y: 0 }, "right");
    expect(moved[1].x).toBeGreaterThan(moved[0].x);
    expect(visiblePoints(moved)).toEqual(moved.slice(0, 2).concat(points[1]));
    const nextFrame = moveConnectionPoint(visiblePoints(moved), "source", { x: 125, y: 0 }, "right");
    expect(visiblePoints(nextFrame)).toHaveLength(3);
    expect(nextFrame[1].x).toBeGreaterThan(nextFrame[0].x);
  });

  it("does not remove a visible reversal when a zero segment has parallel neighbors", () => {
    const points = [{ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 10, y: 0 }, { x: 5, y: 0 }];
    expect(collapsedSegmentIndices(points).size).toBe(0);
    expect(visiblePoints(points)).toEqual([{ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 5, y: 0 }]);
  });

  it("combines three interior segments after snapping without changing the outer segments", () => {
    const points = [
      { x: 0, y: 0 }, { x: 20, y: 0 }, { x: 20, y: 40 },
      { x: 50, y: 40 }, { x: 50, y: 100 }, { x: 100, y: 100 },
    ];
    const drag = prepareSegmentDrag(points, 1, { x: 20, y: 20 })!;
    const moved = moveSegment(drag, 50);
    expect(collapsedSegmentIndices(moved)).toEqual(new Set([1, 2, 3]));
    expect(visiblePoints(moved)).toEqual([
      { x: 0, y: 0 }, { x: 50, y: 0 }, { x: 50, y: 100 }, { x: 100, y: 100 },
    ]);
    expect(visiblePoints(moveSegment(drag, 65))).toHaveLength(6);
  });
});
