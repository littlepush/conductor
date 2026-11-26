import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ServerEntry } from "../../../lib/api/types";
import { firstIssue, useTemplateValidation } from "./useTemplateValidation";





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
  it("after result", async () => {
    const { rerender } = renderHook(({ body }) => useTemplateValidation(server, body, true), {
      initialProps: { body: BODY_A as Record<string, unknown> | null },
    });

    expect(validateMock).not.toHaveBeenCalled();
    await waitFor(() => expect(validateMock).toHaveBeenCalledTimes(1), { timeout: 2000 });
    rerender({ body: BODY_B });
    await waitFor(() => expect(validateMock).toHaveBeenCalledTimes(2), { timeout: 2000 });

    expect(validateMock.mock.calls[1][1]).toEqual(BODY_B);
  });

  it("response result state: after only new", async () => {

    validateMock.mockImplementationOnce(
      () => new Promise((resolve) => setTimeout(() => resolve({ errors: ["old"], warnings: [] }), 900)),
    );
    const { rerender, result } = renderHook(({ body }) => useTemplateValidation(server, body, true), {
      initialProps: { body: BODY_A as Record<string, unknown> | null },
    });

    await new Promise((resolve) => setTimeout(resolve, 700));
    validateMock.mockImplementationOnce(async () => ({ errors: [], warnings: [] }));
    rerender({ body: BODY_B });
    await waitFor(() => expect(result.current.report).toEqual({ errors: [], warnings: [] }), { timeout: 2000 });

    await new Promise((resolve) => setTimeout(resolve, 700));
    expect(result.current.report).toEqual({ errors: [], warnings: [] });
    expect(result.current.reportBody).toBe(JSON.stringify(BODY_B));
  });

  it("failure set unavailable report keep null; restore after new", async () => {
    validateMock.mockRejectedValue(new TypeError("network down"));
    const { result } = renderHook(() => useTemplateValidation(server, BODY_A, true));
    await waitFor(() => expect(result.current.unavailable).toBe(true));
    expect(result.current.report).toBeNull();

    validateMock.mockResolvedValue({ errors: ["step a: config required"], warnings: [] });
    await act(async () => {
      const refreshed = await result.current.refresh();
      expect(refreshed?.errors).toEqual(["step a: config required"]);
    });
    expect(result.current.unavailable).toBe(false);
    expect(result.current.report).not.toBeNull();
  });

  it("enabled=false(fixture) request", async () => {
    renderHook(() => useTemplateValidation(server, BODY_A, false));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(validateMock).not.toHaveBeenCalled();
  });

  it("firstIssue:error warning, empty null", () => {
    expect(firstIssue({ errors: ["e1"], warnings: ["w1"] })).toBe("e1");
    expect(firstIssue({ errors: [], warnings: ["w1"] })).toBe("w1");
    expect(firstIssue({ errors: [], warnings: [] })).toBeNull();
    expect(firstIssue(null)).toBeNull();
  });
});
