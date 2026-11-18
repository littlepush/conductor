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

/** 近似相等断言（浮点投影换算会带极小误差）。 */
function expectPt(actual: Pt, x: number, y: number) {
  expect(Math.abs(actual.x - x)).toBeLessThan(0.01);
  expect(Math.abs(actual.y - y)).toBeLessThan(0.01);
}

describe("outwardNormal / handleTravel", () => {
  it("向外法线只由所在边决定，与 in / out 无关", () => {
    expect(outwardNormal("out-right")).toEqual({ x: 1, y: 0 });
    expect(outwardNormal("in-right")).toEqual({ x: 1, y: 0 });
    expect(outwardNormal("out-top")).toEqual({ x: 0, y: -1 });
    expect(outwardNormal("in-bottom")).toEqual({ x: 0, y: 1 });
  });

  it("行进方向：out-* 沿法线离开，in-* 反向进入", () => {
    expect(handleTravel("out-right")).toEqual({ x: 1, y: 0 });
    expect(handleTravel("in-left")).toEqual({ x: 1, y: 0 });
    expect(handleTravel("in-bottom")).toEqual({ x: 0, y: -1 });
  });
});

describe("buildRoute：对向组合（水平对向，A 右缘 → B 左缘）", () => {
  // A 锚点 (0,0) 右缘出，B 锚点 (200,30) 左缘进 → 对向不同轴，法线轴差值 Δy = 30
  const input = {
    source: { x: 0, y: 0 } as Pt,
    sourceNormal: { x: 1, y: 0 },
    target: { x: 200, y: 30 } as Pt,
    targetNormal: { x: -1, y: 0 },
  };

  it("对向不同轴：五段 Z 形，主干默认在中位（d₁ = d₂ = Δ/2）", () => {
    const route = buildRoute(input);
    expect(route.points).toHaveLength(6); // 短1/折1/长/折2/短2 的 6 个折点
    expectPt(route.points[1], STUB_LENGTH, 0); // 短1 末端
    expectPt(route.points[2], STUB_LENGTH, 15); // 折1 → 主干起点，主干 y = 中位 15
    expectPt(route.points[3], 200 - STUB_LENGTH, 15); // 主干终点
    expectPt(route.points[4], 200 - STUB_LENGTH, 30); // 折2
    expect(route.dragSegments).toHaveLength(3); // 折1 / 长 / 折2 可拖
    expect(route.trunkAxis).toEqual({ x: 1, y: 0 });
    // 标签 = 最长段（主干）中点
    expectPt(route.labelPoint, 100, 15);
  });

  it("对向同轴（差值为 0）：共线合并成一条直线，单段即整线可拖", () => {
    const route = buildRoute({ ...input, target: { x: 200, y: 0 } });
    expect(route.points).toHaveLength(2);
    expectPt(route.points[0], 0, 0);
    expectPt(route.points[1], 200, 0);
    expect(route.dragSegments).toHaveLength(1);
    expectPt(route.labelPoint, 100, 0);
  });

  it("拖拽偏移 t 平移主干：offset 40 → 主干 y = 55，d₁+d₂ 仍等于差值 30", () => {
    const route = buildRoute({ ...input, offset: 40 });
    expectPt(route.points[2], STUB_LENGTH, 55);
    expectPt(route.points[3], 200 - STUB_LENGTH, 55);
    expect(route.dragSegments).toHaveLength(3);
  });

  it("间距小于两倍短桩时短桩收缩，不出现负长度（p1 ≤ p2）", () => {
    const route = buildRoute({ ...input, target: { x: 20, y: 30 } });
    const xs = route.points.map((p) => p.x);
    expect(xs[1]).toBeLessThanOrEqual(xs[xs.length - 2] + 0.01);
    expect(xs[1]).toBeLessThan(20); // 短桩 = min(24, 20*0.3) = 6
  });
});

describe("buildRoute：垂直对向（A 顶缘出 → C 底缘进，C 在右上方）", () => {
  // 飞书参考图 7 的布局：两行进方向都向上，法线相对，差值在水平轴
  const input = {
    source: { x: 0, y: 100 } as Pt,
    sourceNormal: { x: 0, y: -1 },
    target: { x: 300, y: 0 } as Pt,
    targetNormal: { x: 0, y: 1 },
  };

  it("五段形态：主干竖直居中（d₁ = d₂ = Δx/2），三条可拖段", () => {
    const route = buildRoute(input);
    expect(route.points).toHaveLength(6);
    expectPt(route.points[1], 0, 100 - STUB_LENGTH); // 短1 向上
    expectPt(route.points[2], 150, 100 - STUB_LENGTH); // 折1 水平位移 Δx/2 = 150
    expectPt(route.points[3], 150, STUB_LENGTH); // 主干竖直段
    expectPt(route.points[4], 300, STUB_LENGTH); // 折2 回到 C 的 x
    expect(route.dragSegments).toHaveLength(3);
    expect(segmentIsHorizontal(route.segments[1])).toBe(true); // 折1 横
    expect(segmentIsHorizontal(route.segments[2])).toBe(false); // 主干竖
  });

  it("正对（水平差值 0）：合并为一条竖直线", () => {
    const route = buildRoute({ ...input, target: { x: 0, y: 0 } });
    expect(route.points).toHaveLength(2);
    expect(route.dragSegments).toHaveLength(1);
  });
});

describe("buildRoute：垂直组合（A 右缘出 → B 顶缘进）", () => {
  it("L 形两段一弯，拐点在两条法线的交点；合并主干段可拖，offset 平移拐点（Issue #159）", () => {
    const base = {
      source: { x: 0, y: 0 } as Pt,
      sourceNormal: { x: 1, y: 0 },
      target: { x: 120, y: 200 } as Pt,
      targetNormal: { x: 0, y: -1 },
    };
    const route = buildRoute(base);
    expect(route.points).toHaveLength(3);
    expectPt(route.points[1], 120, 0); // 拐点 = (target.x, source.y)
    // 合并主干段 = 竖腿（长腿），纳入可拖段；短桩腿（横腿）不可拖
    expect(route.dragSegments).toHaveLength(1);
    expectPt(route.dragSegments[0].a, 120, 0);
    expectPt(route.dragSegments[0].b, 120, 200);
    // offset 沿可拖主干腿平移拐点：两段正交 L 的拐点没有平移自由度，
    // offset ≠ 0 展开为三段正交 Z（拐点位移由中间段吸收，不出斜线，Issue #127 口径）
    const withOffset = buildRoute({ ...base, offset: 50 });
    expect(withOffset.points).toHaveLength(4);
    expectPt(withOffset.points[0], 0, 0);
    expectPt(withOffset.points[1], 0, 50);
    expectPt(withOffset.points[2], 120, 50);
    expectPt(withOffset.points[3], 120, 200);
    // offset = 0 共线合并退化回标准 L
    expect(buildRoute({ ...base, offset: 0 }).points).toHaveLength(3);
  });
});

describe("buildRoute：同向组合（两连接点同侧，A 右缘出 → B 右缘进）", () => {
  const input = {
    source: { x: 0, y: 0 } as Pt,
    sourceNormal: { x: 1, y: 0 },
    target: { x: 200, y: 10 } as Pt,
    targetNormal: { x: 1, y: 0 },
  };

  it("Z 形 5 段，主干默认走两锚点中间位（Issue #131：不再从外侧绕行出钩形）", () => {
    const route = buildRoute(input);
    expect(route.points).toHaveLength(6);
    expectPt(route.points[1], STUB_LENGTH, 0);
    // pa = 0、pb = 10，主干中位 m = 5：两锚点到主干各 5，无一侧越过另一端
    expectPt(route.points[2], STUB_LENGTH, 5);
    expectPt(route.points[3], 200 + STUB_LENGTH, 5);
    expectPt(route.points[4], 200 + STUB_LENGTH, 10);
    expect(route.dragSegments).toHaveLength(3);
  });

  it("两锚点同高：共线合并为一条直线（短桩伸出后沿同轴直进再收回）", () => {
    const route = buildRoute({ ...input, target: { x: 200, y: 0 } });
    expect(route.points).toHaveLength(2);
    expectPt(route.points[0], 0, 0);
    expectPt(route.points[1], 200, 0);
    expect(route.dragSegments).toHaveLength(1);
  });

  it("offset 连续平移主干位置，无收敛（m 与 offset 严格线性，Issue #113）", () => {
    const route = buildRoute({ ...input, offset: 40 }); // 5 + 40 = 45
    expectPt(route.points[2], STUB_LENGTH, 45);
    expectPt(route.points[3], 200 + STUB_LENGTH, 45);
  });

  it("堆叠节点亚像素错位（right-right）：主干衔接微段不出现在可拖段里（Issue #139）", () => {
    // 复刻存量数据：review (29.432, 268.424) 与 design (30, -170) 上下堆叠，
    // out-right → in-right，x 相差 0.568px → 主干中段有 0.57px 水平微段
    const stacked = {
      source: { x: 219.43, y: 307.42 } as Pt,
      sourceNormal: { x: 1, y: 0 } as Pt,
      target: { x: 220, y: -131 } as Pt,
      targetNormal: { x: 1, y: 0 } as Pt,
    };
    const route = buildRoute(stacked);
    expect(route.dragSegments).toHaveLength(2);
    for (const segment of route.dragSegments) {
      expect(segmentIsHorizontal(segment)).toBe(false); // 全是竖段，不出横杠手柄
    }
  });

  it("对向组合亚像素错位（bottom-top 堆叠）：折段近对齐吸附到公共中线，无横段可拖（Issue #139）", () => {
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

  it("对向组合节点重叠（目标在源行进反侧）：L 形正交穿过，不产生反向折线（Issue #139）", () => {
    const overlapped = {
      source: { x: 0, y: 0 } as Pt,
      sourceNormal: { x: 0, y: 1 } as Pt,
      target: { x: 10, y: -50 } as Pt,
      targetNormal: { x: 0, y: -1 } as Pt,
    };
    const route = buildRoute(overlapped);
    // 拐点 = (source.x, target.y)：竖直上行后水平进入，方向不反折
    expect(route.points).toHaveLength(3);
    expectPt(route.points[1], 0, -50);
    // L 形合并主干段可拖（Issue #159）：竖腿 = 主干 + 目标短桩合并段
    expect(route.dragSegments).toHaveLength(1);
  });

  it("拖拽映射连续：offset 相邻小步变化时折点集连续变形（旧收敛规则在临界点整线瞬移约 473px，Issue #113）", () => {
    // 复刻 Archetector human_confirm->design#0：out-top→in-top 回绕，真实记录 offset=18.39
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
  it("两点直线输出 M/L，无圆角", () => {
    const d = roundedPath([{ x: 0, y: 0 }, { x: 100, y: 0 }]);
    expect(d).toBe("M 0 0 L 100 0");
  });

  it("拐角削圆：直段 L + 拐角 Q，不产生三次贝塞尔（只有折线）", () => {
    const d = roundedPath([{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 100 }]);
    expect(d).toContain("Q 100 0");
    expect(d).not.toContain("C ");
    expect(d).toContain(`L ${100 - CORNER_RADIUS} 0`);
  });

  it("极短段的圆角收缩到段长一半", () => {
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

  it("段中点与横向判定", () => {
    expectPt(segmentMidpoint({ a: { x: 0, y: 0 }, b: { x: 10, y: 6 } }), 5, 3);
    expect(segmentIsHorizontal({ a: { x: 0, y: 0 }, b: { x: 10, y: 6 } })).toBe(true);
    expect(segmentIsHorizontal({ a: { x: 0, y: 0 }, b: { x: 2, y: 20 } })).toBe(false);
  });
});

describe("buildWaypointRoute / pruneCorners / snapValue（Issue #116 段级拖拽）", () => {
  // 回绕线（同 Issue #113 用例锚点）：吸附合并后 4 折点退化、段数减少
  const source = { x: 550, y: -208 };
  const target = { x: 125, y: -170 };

  it("折点路线：P0/锚点 + 折点 + P5/锚点，可拖段 = 相邻折点对", () => {
    const corners = [
      { x: 550, y: -232 },
      { x: 119.39, y: -232 },
      { x: 119.39, y: -194 },
      { x: 125, y: -194 },
    ];
    const route = buildWaypointRoute(source, target, corners);
    expectPt(route.points[0], 550, -208);
    expectPt(route.points[route.points.length - 1], 125, -170);
    // 末对折点距离 5.61px ≥ MIN_DRAG_SEGMENT_LENGTH(4)：真实段保持可拖
    expect(route.dragSegments).toHaveLength(3);
    expect(route.cornerPairs).toEqual([
      [0, 1],
      [1, 2],
      [2, 3],
    ]);
  });

  it("微段过滤（Issue #139）：不足 4px 的折点对不进可拖段（亚像素段不可见、方向判定不可靠）", () => {
    const corners = [
      { x: 550, y: -232 },
      { x: 119.39, y: -232 },
      { x: 119.39, y: -194 },
      { x: 121, y: -194 }, // 末对 1.61px < 4：不可见微段
    ];
    const route = buildWaypointRoute(source, target, corners);
    expect(route.cornerPairs).toEqual([
      [0, 1],
      [1, 2],
    ]);
    expect(route.dragSegments).toHaveLength(2);
  });

  it("吸附合并（主干拖到锚点短桩轴上）：折点退化剪除后少一段", () => {
    // 主干 x 从 119.39 吸附到 125：P3 与 P4 重合 → 剪除后 3 个折点、可拖段 2 条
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
    // 再拉开：拖合并主干（pair [1,2]）水平移回 119.39 → 段重新生成，无残留折点
    const reopened = buildWaypointRoute(source, target, [
      { x: 550, y: -232 },
      { x: 119.39, y: -232 },
      { x: 119.39, y: -194 },
    ]);
    expect(reopened.dragSegments).toHaveLength(2);
    expect(route.dragSegments).toHaveLength(2);
  });

  it("端腿（Issue #177）：锚点 → 首末折点的两端绘制段进 legs，按微段规则过滤", () => {
    // waypoint Z：三段绘制，首末段是两端端腿，中段是折点对可拖段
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

  it("端腿（Issue #177）：单折点 L 形两段全是端腿，折点对可拖段为空", () => {
    const lRoute = buildWaypointRoute({ x: 0, y: 0 }, { x: 400, y: 200 }, [{ x: 400, y: 0 }]);
    expect(lRoute.segments).toHaveLength(2);
    expect(lRoute.dragSegments).toEqual([]);
    expect(lRoute.legs).toEqual([
      { segment: { a: { x: 0, y: 0 }, b: { x: 400, y: 0 } }, side: "source" },
      { segment: { a: { x: 400, y: 0 }, b: { x: 400, y: 200 } }, side: "target" },
    ]);
  });

  it("端腿（Issue #177）：折点全部共线退化成直线时没有端腿；不足 4px 的微段端腿被过滤", () => {
    const straight = buildWaypointRoute({ x: 0, y: 0 }, { x: 0, y: 200 }, [
      { x: 0, y: 100 },
      { x: 0, y: 150 },
    ]);
    expect(straight.segments).toHaveLength(1);
    expect(straight.legs).toEqual([]);

    // 源端腿 3px（< MIN_DRAG_SEGMENT_LENGTH）被过滤，只剩目标端腿
    const microSource = buildWaypointRoute({ x: 0, y: 0 }, { x: 400, y: 200 }, [
      { x: 3, y: 0 },
      { x: 3, y: 200 },
    ]);
    expect(microSource.legs).toEqual([{ segment: { a: { x: 3, y: 200 }, b: { x: 400, y: 200 } }, side: "target" }]);
  });

  it("expandWaypointLeg（Issue #177）：源端腿按下插点——固定短桩折点 P1 + 可拖折点 P2，被抓对 [P2, 原端折点]；指针出界夹到段内", () => {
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
    // 被抓对 = [P2, 原端侧折点]：拖动时 P1 不动，锚点 → P1 保持沿法线正交
    expect(expanded.pair).toEqual([1, 2]);
    // 指针越过两端时夹在段内：负向夹到锚点、越过端侧折点夹到折点
    expect(expandWaypointLeg(corners, "source", { x: 0, y: -50 }, { x: 0, y: 0 }, { x: 400, y: 200 }).corners[0]).toEqual({ x: 0, y: 0 });
    expect(expandWaypointLeg(corners, "source", { x: 0, y: 150 }, { x: 0, y: 0 }, { x: 400, y: 200 }).corners[0]).toEqual({ x: 0, y: 100 });
  });

  it("expandWaypointLeg（Issue #177）：目标端腿按下插点——P1 贴目标锚点侧，被抓对 [原端折点, P2]", () => {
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

  it("expandWaypointLeg（Issue #177）：corners 为空的退化存储以对侧锚点补位，折点对下标恒有效", () => {
    const expanded = expandWaypointLeg([], "source", { x: 100, y: 50 }, { x: 0, y: 0 }, { x: 400, y: 200 });
    expect(expanded.corners).toEqual([
      { x: 100, y: 50 },
      { x: 100, y: 50 },
      { x: 400, y: 200 },
    ]);
    expect(expanded.pair).toEqual([1, 2]);
  });

  it("pruneCorners：重复点与共线中间点剪除，拐点保留", () => {
    expect(pruneCorners([{ x: 0, y: 0 }, { x: 0, y: 0 }, { x: 100, y: 0 }])).toEqual([{ x: 0, y: 0 }, { x: 100, y: 0 }]);
    expect(pruneCorners([{ x: 0, y: 0 }, { x: 50, y: 0 }, { x: 100, y: 0 }])).toEqual([{ x: 0, y: 0 }, { x: 100, y: 0 }]);
    const cornered = pruneCorners([{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 80 }]);
    expect(cornered).toEqual([{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 80 }]);
  });

  it("snapValue：容差带内吸附到最近基准，带外原值返回", () => {
    expect(snapValue(122, [125, 200], 8)).toBe(125);
    expect(snapValue(116, [125, 200], 8)).toBe(116);
    expect(snapValue(198.5, [200, 125], 8)).toBe(200);
  });

  it("pointToSegmentDistance：命中测试最近可拖段", () => {
    expect(pointToSegmentDistance({ x: 50, y: 6 }, { a: { x: 0, y: 0 }, b: { x: 100, y: 0 } })).toBe(6);
    expect(pointToSegmentDistance({ x: 130, y: 0 }, { a: { x: 0, y: 0 }, b: { x: 100, y: 0 } })).toBe(30);
  });

  it("roundedPath 容忍零长段（吸附重合折点不产生 NaN）", () => {
    const d = roundedPath([{ x: 0, y: 0 }, { x: 0, y: 0 }, { x: 100, y: 0 }]);
    expect(d).not.toContain("NaN");
    expect(d).toContain("L 100 0");
  });
});

describe("nearestEdgeOfRect（Issue #119 问题 1：端点拖拽就近边吸附）", () => {
  const rect = { left: 100, top: 0, right: 300, bottom: 60 };

  it("指针在矩形内：取四条边界中最近的一条", () => {
    expect(nearestEdgeOfRect(rect, { x: 110, y: 30 })).toBe("left");
    expect(nearestEdgeOfRect(rect, { x: 290, y: 30 })).toBe("right");
    expect(nearestEdgeOfRect(rect, { x: 200, y: 5 })).toBe("top");
    expect(nearestEdgeOfRect(rect, { x: 200, y: 55 })).toBe("bottom");
  });

  it("指针在矩形外：按到边界的距离取就近边", () => {
    expect(nearestEdgeOfRect(rect, { x: 320, y: 30 })).toBe("right");
    expect(nearestEdgeOfRect(rect, { x: 200, y: -20 })).toBe("top");
  });
});
