import { describe, expect, it } from "vitest";

import {
  buildRoute,
  clampOffset,
  CORNER_RADIUS,
  handleTravel,
  outwardNormal,
  roundedPath,
  segmentIsHorizontal,
  segmentMidpoint,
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
  it("L 形两段一弯，拐点在两条法线的交点，无手柄，offset 忽略", () => {
    const base = {
      source: { x: 0, y: 0 } as Pt,
      sourceNormal: { x: 1, y: 0 },
      target: { x: 120, y: 200 } as Pt,
      targetNormal: { x: 0, y: -1 },
    };
    const route = buildRoute(base);
    expect(route.points).toHaveLength(3);
    expectPt(route.points[1], 120, 0); // 拐点 = (target.x, source.y)
    expect(route.dragSegments).toHaveLength(0);
    const withOffset = buildRoute({ ...base, offset: 50 });
    expect(withOffset.points).toEqual(route.points);
  });
});

describe("buildRoute：同向组合（两连接点同侧，A 右缘出 → B 右缘进）", () => {
  const input = {
    source: { x: 0, y: 0 } as Pt,
    sourceNormal: { x: 1, y: 0 },
    target: { x: 200, y: 10 } as Pt,
    targetNormal: { x: 1, y: 0 },
  };

  it("回绕形 5 段，主干从更近的外侧（上方）绕过", () => {
    const route = buildRoute(input);
    expect(route.points).toHaveLength(6);
    expectPt(route.points[1], STUB_LENGTH, 0);
    // 两侧等距（-24 与 34），取更小坐标一侧 low = -24
    expectPt(route.points[2], STUB_LENGTH, -24);
    expectPt(route.points[3], 200 + STUB_LENGTH, -24);
    expectPt(route.points[4], 200 + STUB_LENGTH, 10);
    expect(route.dragSegments).toHaveLength(3);
  });

  it("offset 连续平移主干位置，无收敛（m 与 offset 严格线性，Issue #113）", () => {
    const route = buildRoute({ ...input, offset: 40 }); // -24 + 40 = 16，阶梯形穿过两锚点区间
    expectPt(route.points[2], STUB_LENGTH, 16);
    expectPt(route.points[3], 200 + STUB_LENGTH, 16);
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
  it("offset 收敛到 ±500", () => {
    expect(clampOffset(999)).toBe(500);
    expect(clampOffset(-999)).toBe(-500);
    expect(clampOffset(42)).toBe(42);
  });

  it("段中点与横向判定", () => {
    expectPt(segmentMidpoint({ a: { x: 0, y: 0 }, b: { x: 10, y: 6 } }), 5, 3);
    expect(segmentIsHorizontal({ a: { x: 0, y: 0 }, b: { x: 10, y: 6 } })).toBe(true);
    expect(segmentIsHorizontal({ a: { x: 0, y: 0 }, b: { x: 2, y: 20 } })).toBe(false);
  });
});
