import { describe, expect, it } from "vitest";

import { trajectoryPoint, usageRows } from "./model";

describe("Visual mode model", () => {
  it("uses the approved low ballistic arc", () => {
    const radius = 100;
    expect(trajectoryPoint(radius, 0)).toEqual({ x: 0, y: 0 });
    expect(trajectoryPoint(radius, 0.5)).toEqual({ x: 50, y: 60 });
    const end = trajectoryPoint(radius, 1);
    expect(end.x).toBe(100);
    expect(end.y).toBeCloseTo(0, 10);
  });

  it("keeps missing token categories explicit", () => {
    expect(usageRows({ input_tokens: 120, output_tokens: 40 })).toEqual([
      { label: "INPUT", value: 120 },
      { label: "OUTPUT", value: 40 },
      { label: "CACHE READ", value: null },
      { label: "CACHE WRITE", value: null },
      { label: "REASONING", value: null },
    ]);
  });
});
