import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ServerEntry } from "../../../lib/api/types";
import { firstIssue, useTemplateValidation } from "./useTemplateValidation";

// 校验数据源 hook 的行为测试（模板校验单点化）：接口调用打桩，验证防抖、
// 过期结果丢弃、服务不可达降级与强制刷新。防抖 500ms 走真实定时器（假定时器
// 与 waitFor 的轮询机制冲突）。

const validateMock = vi.fn();
vi.mock("../../../lib/api/templates", () => ({
  validateTemplateBody: (...args: unknown[]) => validateMock(...args),
}));

const server: ServerEntry = {
  id: "srv_test",
  name: "test",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-01-01T00:00:00Z",
};

const BODY_A = { name: "a", steps: { x: { config: "1" } } };
const BODY_B = { name: "b", steps: { y: { config: "2" } } };

beforeEach(() => {
  validateMock.mockReset();
  validateMock.mockResolvedValue({ errors: [], warnings: [] });
});

describe("useTemplateValidation", () => {
  it("草稿变更后防抖调用接口并记录结果对应的草稿", async () => {
    const { rerender } = renderHook(({ body }) => useTemplateValidation(server, body, true), {
      initialProps: { body: BODY_A as Record<string, unknown> | null },
    });
    // 防抖窗口内不发请求
    expect(validateMock).not.toHaveBeenCalled();
    await waitFor(() => expect(validateMock).toHaveBeenCalledTimes(1), { timeout: 2000 });
    rerender({ body: BODY_B });
    await waitFor(() => expect(validateMock).toHaveBeenCalledTimes(2), { timeout: 2000 });
    // 最后一次调用携带的是新草稿
    expect(validateMock.mock.calls[1][1]).toEqual(BODY_B);
  });

  it("慢响应的过期结果不落状态：切草稿后只认最新一次", async () => {
    // 第一份草稿的响应拖到 900ms 后才回来
    validateMock.mockImplementationOnce(
      () => new Promise((resolve) => setTimeout(() => resolve({ errors: ["旧"], warnings: [] }), 900)),
    );
    const { rerender, result } = renderHook(({ body }) => useTemplateValidation(server, body, true), {
      initialProps: { body: BODY_A as Record<string, unknown> | null },
    });
    // 等第一份的防抖窗口走完（请求已发出）再切草稿，第二份立即返回
    await new Promise((resolve) => setTimeout(resolve, 700));
    validateMock.mockImplementationOnce(async () => ({ errors: [], warnings: [] }));
    rerender({ body: BODY_B });
    await waitFor(() => expect(result.current.report).toEqual({ errors: [], warnings: [] }), { timeout: 2000 });
    // 旧请求随后才回来：不得覆盖新结果
    await new Promise((resolve) => setTimeout(resolve, 700));
    expect(result.current.report).toEqual({ errors: [], warnings: [] });
    expect(result.current.reportBody).toBe(JSON.stringify(BODY_B));
  });

  it("接口失败置 unavailable 且 report 保持 null；恢复后可刷新", async () => {
    validateMock.mockRejectedValue(new TypeError("network down"));
    const { result } = renderHook(() => useTemplateValidation(server, BODY_A, true));
    await waitFor(() => expect(result.current.unavailable).toBe(true));
    expect(result.current.report).toBeNull();
    // 恢复：手动刷新拿到结果
    validateMock.mockResolvedValue({ errors: ["步骤 a: config 必填"], warnings: [] });
    await act(async () => {
      const refreshed = await result.current.refresh();
      expect(refreshed?.errors).toEqual(["步骤 a: config 必填"]);
    });
    expect(result.current.unavailable).toBe(false);
    expect(result.current.report).not.toBeNull();
  });

  it("enabled=false（fixture 离线场景）不发任何请求", async () => {
    renderHook(() => useTemplateValidation(server, BODY_A, false));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(validateMock).not.toHaveBeenCalled();
  });

  it("firstIssue：error 优先，其次 warning，空为 null", () => {
    expect(firstIssue({ errors: ["e1"], warnings: ["w1"] })).toBe("e1");
    expect(firstIssue({ errors: [], warnings: ["w1"] })).toBe("w1");
    expect(firstIssue({ errors: [], warnings: [] })).toBeNull();
    expect(firstIssue(null)).toBeNull();
  });
});
