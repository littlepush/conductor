// HumanBanner 横幅测试（2026-11-04 用户反馈；2026-11-08 自由回答增补）：
// - agent 提问（question）的应答 = 选项（必选其一）+ 选填补充说明：
//   点选项时输入框有内容一并带上（{choice, text}），空着就是纯 {choice}；
// - 自由回答（Issue #69）：提问类请求不选选项、输入文字直接发送（SUBMIT /
//   回车）提交 {text}，送达方式对前端透明；空输入禁用；授权类不提供；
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

const multiQuestionRequest: WaitingRequest = {
  kind: "question",
  title: "Tool AskUserQuestion requires user interaction",
  description: "卡住的那一轮怎么处理？\n\n视觉对比基准怎么更新？",
  options: ["帮我取消", "我自己在界面点停止", "渲染结果重制基准", "只记偏差清单"],
  questions: [
    {
      header: "卡住的轮次",
      question: "卡住的那一轮怎么处理？",
      options: ["帮我取消", "我自己在界面点停止"],
    },
    {
      header: "视觉基准",
      question: "视觉对比基准怎么更新？",
      options: ["渲染结果重制基准", "只记偏差清单"],
    },
  ],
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
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    ) as HTMLInputElement;
    expect(input).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "PostgreSQL" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", { choice: "PostgreSQL" });
    });
  });

  it("输入框有内容时点选项提交 {choice, text}", async () => {
    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    ) as HTMLInputElement;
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
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    ) as HTMLInputElement;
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


describe("HumanBanner 自由回答（不选选项直接发送，Issue #69）", () => {
  it("提问类：输入文字点 SUBMIT 提交 {text}（不带 choice 键）", async () => {
    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    ) as HTMLInputElement;
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true); // 空输入禁用
    fireEvent.change(input, { target: { value: "不用选项，直接按我说的做" } });
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        text: "不用选项，直接按我说的做",
      });
    });
  });

  it("提问类：回车与 SUBMIT 等价（空输入回车不提交）", async () => {
    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    ) as HTMLInputElement;
    fireEvent.keyDown(input, { key: "Enter" }); // 空输入：不提交
    expect(submitHumanInput).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: "回车发送的自由回答" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        text: "回车发送的自由回答",
      });
    });
  });

  it("授权类请求不提供自由回答：维持补充说明输入框、无 SUBMIT 按钮", () => {
    renderBanner({ ...questionRequest, kind: "permission" });
    expect(
      screen.getByPlaceholderText("Add a note (optional)…"),
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: "SUBMIT" })).toBeNull();
  });
});

describe("HumanBanner 多问题应答（questions 分组）", () => {
  it("逐问分组渲染：各问渲染自己的小标题与选项，不渲染拼接版 description", () => {
    renderBanner(multiQuestionRequest);
    expect(screen.getByText("卡住的轮次")).toBeTruthy();
    expect(screen.getByText("视觉基准")).toBeTruthy();
    // 各问的选项都在
    expect(screen.getByRole("button", { name: "帮我取消" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "只记偏差清单" })).toBeTruthy();
    // 拼接版正文不重复渲染（内容与逐问正文重复）
    expect(screen.queryByText(multiQuestionRequest.description)).toBeNull();
  });

  it("没答完之前 SUBMIT 禁用；每问各选一项后提交 {answers}", async () => {
    renderBanner(multiQuestionRequest);
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "帮我取消" }));
    expect(submit.disabled).toBe(true); // 第二问还没选
    fireEvent.click(screen.getByRole("button", { name: "只记偏差清单" }));
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        answers: ["帮我取消", "只记偏差清单"],
      });
    });
  });

  it("多问题形态没有逐问自由输入（整体 text 与 answers 互斥，服务端 400 兜底）", () => {
    renderBanner(multiQuestionRequest);
    expect(screen.queryByPlaceholderText("Add a note (optional)…")).toBeNull();
  });

  it("拒绝按钮提交 {decline: true}（多问题同样可拒绝）", async () => {
    renderBanner(multiQuestionRequest);
    fireEvent.click(screen.getByRole("button", { name: "DECLINE" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", { decline: true });
    });
  });
});
