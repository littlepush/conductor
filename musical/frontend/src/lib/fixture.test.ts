import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { activeFixture, useFixture } from "./fixture";

// fixture 门控的回归测试：URL ?fixture=<名> 是唯一激活条件，
// 显式传 name 的页面只在 URL 名字匹配时激活（曾经实现忽略 URL、
// DEV 下任何页面恒为 fixture 态，导致真实数据被固定数据覆盖）。

function setUrl(fixture: string | null): void {
  // 相对路径替换（jsdom 默认 origin 下跨端口 replaceState 会抛 SecurityError）
  window.history.replaceState(null, "", fixture ? `/?fixture=${fixture}` : "/");
}

describe("activeFixture", () => {
  afterEach(() => setUrl(null));

  it("URL 带合法名字时返回该名字", () => {
    setUrl("providers");
    expect(activeFixture()).toBe("providers");
  });

  it("无参数或名字不合法时返回 null", () => {
    setUrl(null);
    expect(activeFixture()).toBeNull();
    setUrl("nope");
    expect(activeFixture()).toBeNull();
  });
});

describe("useFixture 门控", () => {
  beforeEach(() => setUrl(null));
  afterEach(() => setUrl(null));

  it("URL 名字匹配时激活并返回 fixture 数据", async () => {
    setUrl("providers");
    const { result } = renderHook(() => useFixture("providers"));
    await waitFor(() => expect(result.current.kind).toBe("on"));
    expect((result.current as { kind: "on"; data: { health: object } }).data.health).toBeTruthy();
  });

  it("URL 名字不匹配时恒为 off（真实数据路径）", () => {
    setUrl("about");
    const { result } = renderHook(() => useFixture("providers"));
    expect(result.current.kind).toBe("off");
  });

  it("无 fixture 参数时恒为 off", () => {
    const { result } = renderHook(() => useFixture("storage"));
    expect(result.current.kind).toBe("off");
  });

  it("外壳（不传 name）跟随 URL 任意 fixture", async () => {
    setUrl("storage");
    const { result } = renderHook(() => useFixture());
    await waitFor(() => expect(result.current.kind).toBe("on"));
  });
});
