// shortenPath：抽屉标题 chip 的长路径缩短显示（Issue #40）。

import { describe, expect, it } from "vitest";

import { shortenPath } from "./paths";

describe("shortenPath", () => {
  it("超过两节的绝对路径只保留最后两节，前面用 …/ 省略", () => {
    expect(shortenPath("/Users/littlepush/projects/conductor")).toBe("…/projects/conductor");
  });

  it("两节以内的路径原样显示", () => {
    expect(shortenPath("/repo")).toBe("/repo");
    expect(shortenPath("src/app")).toBe("src/app");
  });
});
