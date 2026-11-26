import { describe, expect, it } from "vitest";

import {
  buildRoute,
  buildWaypointRoute,
  clampOffset,
  CORNER_RADIUS,
  expandWaypointLeg,
  handleTravel,
  nearestEdgeOfRect,
  outwardNormal,
  pointToSegmentDistance,
  pruneCorners,
  roundedPath,
  segmentIsHorizontal,
  segmentMidpoint,
  snapValue,
  STUB_LENGTH,
  type Pt,
} from "./edgeGeometry";


function expectPt(actual: Pt, x: number, y: number) {
  expect(Math.abs(actual.x - x)).toBeLessThan(0.01);
  expect(Math.abs(actual.y - y)).toBeLessThan(0.01);
}

describe("outwardNormal / handleTravel", () => {
  it("only and in / out without", () => {
    expect(outwardNormal("out-right")).toEqual({ x: 1, y: 0 });
    expect(outwardNormal("in-right")).toEqual({ x: 1, y: 0 });
    expect(outwardNormal("out-top")).toEqual({ x: 0, y: -1 });
    expect(outwardNormal("in-bottom")).toEqual({ x: 0, y: 1 });
  });

  it("maps output and input handle IDs to their directions", () => {
    expect(handleTravel("out-right")).toEqual({ x: 1, y: 0 });
    expect(handleTravel("in-left")).toEqual({ x: 1, y: 0 });
    expect(handleTravel("in-bottom")).toEqual({ x: 0, y: -1 });
  });
});

describe("buildRoute for a horizontal A-to-B edge", () => {

  const input = {
    source: { x: 0, y: 0 } as Pt,
    sourceNormal: { x: 1, y: 0 },
    target: { x: 200, y: 30 } as Pt,
    targetNormal: { x: -1, y: 0 },
  };

  it("different Z shape, main branch default in during position (d₁ = d₂ = Δ/2)", () => {
    const route = buildRoute(input);
    expect(route.points).toHaveLength(6);
    expectPt(route.points[1], STUB_LENGTH, 0);
    expectPt(route.points[2], STUB_LENGTH, 15);
    expectPt(route.points[3], 200 - STUB_LENGTH, 15);
    expectPt(route.points[4], 200 - STUB_LENGTH, 30);
    expect(route.dragSegments).toHaveLength(3);
    expect(route.trunkAxis).toEqual({ x: 1, y: 0 });

    expectPt(route.labelPoint, 100, 15);
  });

  it("merges collinear opposing handles into one draggable segment", () => {
    const route = buildRoute({ ...input, target: { x: 200, y: 0 } });
    expect(route.points).toHaveLength(2);
    expectPt(route.points[0], 0, 0);
    expectPt(route.points[1], 200, 0);
    expect(route.dragSegments).toHaveLength(1);
    expectPt(route.labelPoint, 100, 0);
  });

  it("applies a 40px offset to the main branch while preserving endpoint stubs", () => {
    const route = buildRoute({ ...input, offset: 40 });
    expectPt(route.points[2], STUB_LENGTH, 55);
    expectPt(route.points[3], 200 - STUB_LENGTH, 55);
    expect(route.dragSegments).toHaveLength(3);
  });

  it("when (p1 ≤ p2)", () => {
    const route = buildRoute({ ...input, target: { x: 20, y: 30 } });
    const xs = route.points.map((p) => p.x);
    expect(xs[1]).toBeLessThanOrEqual(xs[xs.length - 2] + 0.01);
    expect(xs[1]).toBeLessThan(20);
  });
});

describe("buildRoute for a vertical A-to-C edge", () => {

  const input = {
    source: { x: 0, y: 100 } as Pt,
    sourceNormal: { x: 0, y: -1 },
    target: { x: 300, y: 0 } as Pt,
    targetNormal: { x: 0, y: 1 },
  };

  it("during (d₁ = d₂ = Δx/2)", () => {
    const route = buildRoute(input);
    expect(route.points).toHaveLength(6);
    expectPt(route.points[1], 0, 100 - STUB_LENGTH);
    expectPt(route.points[2], 150, 100 - STUB_LENGTH);
    expectPt(route.points[3], 150, STUB_LENGTH);
    expectPt(route.points[4], 300, STUB_LENGTH);
    expect(route.dragSegments).toHaveLength(3);
    expect(segmentIsHorizontal(route.segments[1])).toBe(true);
    expect(segmentIsHorizontal(route.segments[2])).toBe(false);
  });

  it("merges directly opposed handles into one vertical line", () => {
    const route = buildRoute({ ...input, target: { x: 0, y: 0 } });
    expect(route.points).toHaveLength(2);
    expect(route.dragSegments).toHaveLength(1);
  });
});

describe("buildRoute: (A → B)", () => {
  it("keeps an L-shaped route valid while applying an offset", () => {
    const base = {
      source: { x: 0, y: 0 } as Pt,
      sourceNormal: { x: 1, y: 0 },
      target: { x: 120, y: 200 } as Pt,
      targetNormal: { x: 0, y: -1 },
    };
    const route = buildRoute(base);
    expect(route.points).toHaveLength(3);
    expectPt(route.points[1], 120, 0);

    expect(route.dragSegments).toHaveLength(1);
    expectPt(route.dragSegments[0].a, 120, 0);
    expectPt(route.dragSegments[0].b, 120, 200);


    const withOffset = buildRoute({ ...base, offset: 50 });
    expect(withOffset.points).toHaveLength(4);
    expectPt(withOffset.points[0], 0, 0);
    expectPt(withOffset.points[1], 0, 50);
    expectPt(withOffset.points[2], 120, 50);
    expectPt(withOffset.points[3], 120, 200);

    expect(buildRoute({ ...base, offset: 0 }).points).toHaveLength(3);
  });
});

describe("buildRoute for equal-height A-to-B anchors", () => {
  const input = {
    source: { x: 0, y: 0 } as Pt,
    sourceNormal: { x: 1, y: 0 },
    target: { x: 200, y: 10 } as Pt,
    targetNormal: { x: 1, y: 0 },
  };

  it("Z shape 5 section, main branch default during (Issue #131:)", () => {
    const route = buildRoute(input);
    expect(route.points).toHaveLength(6);
    expectPt(route.points[1], STUB_LENGTH, 0);

    expectPt(route.points[2], STUB_LENGTH, 5);
    expectPt(route.points[3], 200 + STUB_LENGTH, 5);
    expectPt(route.points[4], 200 + STUB_LENGTH, 10);
    expect(route.dragSegments).toHaveLength(3);
  });

  it("merges equal-height anchors into one straight line", () => {
    const route = buildRoute({ ...input, target: { x: 200, y: 0 } });
    expect(route.points).toHaveLength(2);
    expectPt(route.points[0], 0, 0);
    expectPt(route.points[1], 200, 0);
    expect(route.dragSegments).toHaveLength(1);
  });

  it("updates the offset position without changing the route shape", () => {
    const route = buildRoute({ ...input, offset: 40 }); // 5 + 40 = 45
    expectPt(route.points[2], STUB_LENGTH, 45);
    expectPt(route.points[3], 200 + STUB_LENGTH, 45);
  });

  it("(right-right): (Issue #139)", () => {


    const stacked = {
      source: { x: 219.43, y: 307.42 } as Pt,
      sourceNormal: { x: 1, y: 0 } as Pt,
      target: { x: 220, y: -131 } as Pt,
      targetNormal: { x: 1, y: 0 } as Pt,
    };
    const route = buildRoute(stacked);
    expect(route.dragSegments).toHaveLength(2);
    for (const segment of route.dragSegments) {
      expect(segmentIsHorizontal(segment)).toBe(false);
    }
  });

  it("(bottom-top): during line, without (Issue #139)", () => {
    const stacked = {
      source: { x: 125, y: -92 } as Pt,
      sourceNormal: { x: 0, y: 1 } as Pt,
      target: { x: 124.43, y: 268.42 } as Pt,
      targetNormal: { x: 0, y: -1 } as Pt,
    };
    const route = buildRoute(stacked);
    expect(route.dragSegments.length).toBeGreaterThan(0);
    for (const segment of route.dragSegments) {
      expect(segmentIsHorizontal(segment)).toBe(false);
    }
  });

  it("():L (Issue #139)", () => {
    const overlapped = {
      source: { x: 0, y: 0 } as Pt,
      sourceNormal: { x: 0, y: 1 } as Pt,
      target: { x: 10, y: -50 } as Pt,
      targetNormal: { x: 0, y: -1 } as Pt,
    };
    const route = buildRoute(overlapped);

    expect(route.points).toHaveLength(3);
    expectPt(route.points[1], 0, -50);

    expect(route.dragSegments).toHaveLength(1);
  });

  it("keeps the route stable when the offset changes", () => {

    const wrapInput = (offset: number) => ({
      source: { x: 550, y: -208 } as Pt,
      sourceNormal: { x: 0, y: -1 } as Pt,
      target: { x: 125, y: -170 } as Pt,
      targetNormal: { x: 0, y: -1 } as Pt,
      offset,
    });
    const grid = [-1, -0.5, 0, 0.5, 1, 2, 4, 8, 16, 32, 64, 128, 256, 400, 499.5, 500];
    for (let i = 0; i < grid.length - 1; i += 1) {
      const a = buildRoute(wrapInput(grid[i]));
      const b = buildRoute(wrapInput(grid[i + 1]));
      const tol = grid[i + 1] - grid[i] + 2;
      for (const point of b.points) {
        const nearest = Math.min(...a.points.map((p) => Math.hypot(p.x - point.x, p.y - point.y)));
        expect(nearest).toBeLessThanOrEqual(tol);
      }
      for (const point of a.points) {
        const nearest = Math.min(...b.points.map((p) => Math.hypot(p.x - point.x, p.y - point.y)));
        expect(nearest).toBeLessThanOrEqual(tol);
      }
    }
  });
});

describe("roundedPath", () => {
  it("output M/L, without corner radius", () => {
    const d = roundedPath([{ x: 0, y: 0 }, { x: 100, y: 0 }]);
    expect(d).toBe("M 0 0 L 100 0");
  });

  it("L + Q, (only with)", () => {
    const d = roundedPath([{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 100 }]);
    expect(d).toContain("Q 100 0");
    expect(d).not.toContain("C ");
    expect(d).toContain(`L ${100 - CORNER_RADIUS} 0`);
  });

  it("limits a short segment radius to half its length", () => {
    const d = roundedPath([{ x: 0, y: 0 }, { x: 6, y: 0 }, { x: 6, y: 100 }]);
    expect(d).toContain("L 3 0");
  });
});

describe("clampOffset / segmentMidpoint / segmentIsHorizontal", () => {
  it("keeps finite offsets without a fixed cap", () => {
    expect(clampOffset(999)).toBe(999);
    expect(clampOffset(-999)).toBe(-999);
    expect(clampOffset(42)).toBe(42);
    expect(clampOffset(Number.POSITIVE_INFINITY)).toBe(0);
  });

  it("section during and", () => {
    expectPt(segmentMidpoint({ a: { x: 0, y: 0 }, b: { x: 10, y: 6 } }), 5, 3);
    expect(segmentIsHorizontal({ a: { x: 0, y: 0 }, b: { x: 10, y: 6 } })).toBe(true);
    expect(segmentIsHorizontal({ a: { x: 0, y: 0 }, b: { x: 2, y: 20 } })).toBe(false);
  });
});

describe("buildWaypointRoute / pruneCorners / snapValue(Issue #116)", () => {

  const source = { x: 550, y: -208 };
  const target = { x: 125, y: -170 };

  it("preserves both endpoint anchors when building the rounded path", () => {
    const corners = [
      { x: 550, y: -232 },
      { x: 119.39, y: -232 },
      { x: 119.39, y: -194 },
      { x: 125, y: -194 },
    ];
    const route = buildWaypointRoute(source, target, corners);
    expectPt(route.points[0], 550, -208);
    expectPt(route.points[route.points.length - 1], 125, -170);

    expect(route.dragSegments).toHaveLength(3);
    expect(route.cornerPairs).toEqual([
      [0, 1],
      [1, 2],
      [2, 3],
    ]);
  });

  it("(Issue #139): insufficient 4px ()", () => {
    const corners = [
      { x: 550, y: -232 },
      { x: 119.39, y: -232 },
      { x: 119.39, y: -194 },
      { x: 121, y: -194 },
    ];
    const route = buildWaypointRoute(source, target, corners);
    expect(route.cornerPairs).toEqual([
      [0, 1],
      [1, 2],
    ]);
    expect(route.dragSegments).toHaveLength(2);
  });

  it("removes a degenerate bend after snapping the trunk to an anchor", () => {

    const merged = pruneCorners([
      { x: 550, y: -232 },
      { x: 125, y: -232 },
      { x: 125, y: -194 },
      { x: 125, y: -194 },
    ]);
    expect(merged).toEqual([
      { x: 550, y: -232 },
      { x: 125, y: -232 },
      { x: 125, y: -194 },
    ]);
    const route = buildWaypointRoute(source, target, merged);
    expect(route.dragSegments).toHaveLength(2);

    const reopened = buildWaypointRoute(source, target, [
      { x: 550, y: -232 },
      { x: 119.39, y: -232 },
      { x: 119.39, y: -194 },
    ]);
    expect(reopened.dragSegments).toHaveLength(2);
    expect(route.dragSegments).toHaveLength(2);
  });

  it("(Issue #177): anchor → legs", () => {

    const zRoute = buildWaypointRoute({ x: 0, y: 0 }, { x: 400, y: 200 }, [
      { x: 0, y: 100 },
      { x: 400, y: 100 },
    ]);
    expect(zRoute.segments).toHaveLength(3);
    expect(zRoute.legs).toEqual([
      { segment: { a: { x: 0, y: 0 }, b: { x: 0, y: 100 } }, side: "source" },
      { segment: { a: { x: 400, y: 100 }, b: { x: 400, y: 200 } }, side: "target" },
    ]);
    expect(zRoute.dragSegments).toEqual([{ a: { x: 0, y: 100 }, b: { x: 400, y: 100 } }]);
  });

  it("(Issue #177): L empty", () => {
    const lRoute = buildWaypointRoute({ x: 0, y: 0 }, { x: 400, y: 200 }, [{ x: 400, y: 0 }]);
    expect(lRoute.segments).toHaveLength(2);
    expect(lRoute.dragSegments).toEqual([]);
    expect(lRoute.legs).toEqual([
      { segment: { a: { x: 0, y: 0 }, b: { x: 400, y: 0 } }, side: "source" },
      { segment: { a: { x: 400, y: 0 }, b: { x: 400, y: 200 } }, side: "target" },
    ]);
  });

  it("(Issue #177): when with insufficient 4px", () => {
    const straight = buildWaypointRoute({ x: 0, y: 0 }, { x: 0, y: 200 }, [
      { x: 0, y: 100 },
      { x: 0, y: 150 },
    ]);
    expect(straight.segments).toHaveLength(1);
    expect(straight.legs).toEqual([]);


    const microSource = buildWaypointRoute({ x: 0, y: 0 }, { x: 400, y: 200 }, [
      { x: 3, y: 0 },
      { x: 3, y: 200 },
    ]);
    expect(microSource.legs).toEqual([{ segment: { a: { x: 3, y: 200 }, b: { x: 400, y: 200 } }, side: "target" }]);
  });

  it("expands the waypoint leg before the target segment", () => {
    const corners = [
      { x: 0, y: 100 },
      { x: 400, y: 100 },
    ];
    const expanded = expandWaypointLeg(corners, "source", { x: 0, y: 40 }, { x: 0, y: 0 }, { x: 400, y: 200 });
    expect(expanded.corners).toEqual([
      { x: 0, y: 40 },
      { x: 0, y: 40 },
      { x: 0, y: 100 },
      { x: 400, y: 100 },
    ]);

    expect(expanded.pair).toEqual([1, 2]);

    expect(expandWaypointLeg(corners, "source", { x: 0, y: -50 }, { x: 0, y: 0 }, { x: 400, y: 200 }).corners[0]).toEqual({ x: 0, y: 0 });
    expect(expandWaypointLeg(corners, "source", { x: 0, y: 150 }, { x: 0, y: 0 }, { x: 400, y: 200 }).corners[0]).toEqual({ x: 0, y: 100 });
  });

  it("expands the waypoint leg after the source segment", () => {
    const corners = [
      { x: 0, y: 100 },
      { x: 400, y: 100 },
    ];
    const expanded = expandWaypointLeg(corners, "target", { x: 420, y: 180 }, { x: 400, y: 200 }, { x: 0, y: 0 });
    expect(expanded.corners).toEqual([
      { x: 0, y: 100 },
      { x: 400, y: 100 },
      { x: 400, y: 180 },
      { x: 400, y: 180 },
    ]);
    expect(expanded.pair).toEqual([1, 2]);
  });

  it("expandWaypointLeg(Issue #177):corners empty under with", () => {
    const expanded = expandWaypointLeg([], "source", { x: 100, y: 50 }, { x: 0, y: 0 }, { x: 400, y: 200 });
    expect(expanded.corners).toEqual([
      { x: 100, y: 50 },
      { x: 100, y: 50 },
      { x: 400, y: 200 },
    ]);
    expect(expanded.pair).toEqual([1, 2]);
  });

  it("pruneCorners: and during preserve", () => {
    expect(pruneCorners([{ x: 0, y: 0 }, { x: 0, y: 0 }, { x: 100, y: 0 }])).toEqual([{ x: 0, y: 0 }, { x: 100, y: 0 }]);
    expect(pruneCorners([{ x: 0, y: 0 }, { x: 50, y: 0 }, { x: 100, y: 0 }])).toEqual([{ x: 0, y: 0 }, { x: 100, y: 0 }]);
    const cornered = pruneCorners([{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 80 }]);
    expect(cornered).toEqual([{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 80 }]);
  });

  it("snapValue: reference, return", () => {
    expect(snapValue(122, [125, 200], 8)).toBe(125);
    expect(snapValue(116, [125, 200], 8)).toBe(116);
    expect(snapValue(198.5, [200, 125], 8)).toBe(200);
  });

  it("pointToSegmentDistance: during test", () => {
    expect(pointToSegmentDistance({ x: 50, y: 6 }, { a: { x: 0, y: 0 }, b: { x: 100, y: 0 } })).toBe(6);
    expect(pointToSegmentDistance({ x: 130, y: 0 }, { a: { x: 0, y: 0 }, b: { x: 100, y: 0 } })).toBe(30);
  });

  it("roundedPath (NaN)", () => {
    const d = roundedPath([{ x: 0, y: 0 }, { x: 0, y: 0 }, { x: 100, y: 0 }]);
    expect(d).not.toContain("NaN");
    expect(d).toContain("L 100 0");
  });
});

describe("nearestEdgeOfRect(Issue #119 question 1:)", () => {
  const rect = { left: 100, top: 0, right: 300, bottom: 60 };

  it("chooses the nearest edge for a pointer inside the rectangle", () => {
    expect(nearestEdgeOfRect(rect, { x: 110, y: 30 })).toBe("left");
    expect(nearestEdgeOfRect(rect, { x: 290, y: 30 })).toBe("right");
    expect(nearestEdgeOfRect(rect, { x: 200, y: 5 })).toBe("top");
    expect(nearestEdgeOfRect(rect, { x: 200, y: 55 })).toBe("bottom");
  });

  it("chooses the nearest boundary for a pointer outside the rectangle", () => {
    expect(nearestEdgeOfRect(rect, { x: 320, y: 30 })).toBe("right");
    expect(nearestEdgeOfRect(rect, { x: 200, y: -20 })).toBe("top");
  });
});
