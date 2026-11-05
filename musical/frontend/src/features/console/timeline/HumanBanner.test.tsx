// HumanBanner 横幅测试（2026-11-04 用户反馈）：
// - agent 提问（question）的应答 = 选项（必选其一）+ 选填补充说明：
//   点选项时输入框有内容一并带上（{choice, text}），空着就是纯 {choice}；
// - 提交成功弹「answer sent」轻提示。

import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const submitHumanInput = vi.fn().mockResolvedValue(undefined);

vi.mock("../../../lib/api/turns", () => ({
  submitHumanInput: (server: unknown, sessionId: string, turnId: string, body: Record<string, unknown>) =>
    submitHumanInput(server, sessionId, turnId, body),
}));

import type { ServerEntry, WaitingRequest } from "../../../lib/api/types";
import { HumanBanner } from "./HumanBanner";

vi.mock("../../../components/toastStore", () => ({
  showToast: vi.fn(),
}));

const server: ServerEntry = {
  id: "srv_1",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-11-04T10:00:00",
};

const questionRequest: WaitingRequest = {
  kind: "question",
  title: "请确认数据库类型",
  description: "PostgreSQL 还是 MySQL",
  options: ["PostgreSQL", "MySQL"],
};

const verdictRequest: WaitingRequest = {
  kind: "verdict",
  title: "请陈述意见",
  description: "",
  options: ["通过", "驳回"],
};

function renderBanner(
  request: WaitingRequest | null = questionRequest,
  waitKind: string | null = "agent_question",
) {
  return render(
    <HumanBanner
      server={server}
      sessionId="cs_1"
      turnId="tn_1"
      request={request}
      requestId="hr_1"
      waitKind={waitKind}
      stepLabel="review"
      onSubmitted={() => undefined}
      onError={() => undefined}
    />,
  );
}

beforeEach(() => {
  submitHumanInput.mockClear();
});

describe("HumanBanner question 应答（选填补充说明）", () => {
  it("渲染选项 + 选填输入框；空输入点选项只提交 {choice}", async () => {
    renderBanner();
    expect(screen.getByText("请确认数据库类型")).toBeTruthy();
    const input = screen.getByPlaceholderText("Add a note (optional)…") as HTMLInputElement;
    expect(input).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "PostgreSQL" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", { choice: "PostgreSQL" });
    });
  });

  it("输入框有内容时点选项提交 {choice, text}", async () => {
    renderBanner();
    const input = screen.getByPlaceholderText("Add a note (optional)…") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "选 PG，主键方案用 UUID" } });
    fireEvent.click(screen.getByRole("button", { name: "MySQL" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        choice: "MySQL",
        text: "选 PG，主键方案用 UUID",
      });
    });
  });

  it("拒绝按钮提交 {decline: true}，不携带输入框内容", async () => {
    renderBanner();
    const input = screen.getByPlaceholderText("Add a note (optional)…") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "这条备注不随拒绝发送" } });
    fireEvent.click(screen.getByRole("button", { name: "DECLINE" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", { decline: true });
    });
  });

  it("模板声明的人工确认（verdict）不渲染拒绝按钮", () => {
    renderBanner(verdictRequest, "declared");
    expect(screen.queryByRole("button", { name: "DECLINE" })).toBeNull();
  });
});
