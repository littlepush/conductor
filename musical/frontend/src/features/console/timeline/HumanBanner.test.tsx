











import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const submitHumanInput = vi.fn().mockResolvedValue(undefined);
const cancelTurn = vi.fn().mockResolvedValue({ turn_id: "tn_1", cancel_via: "command" });

vi.mock("../../../lib/api/turns", () => ({
  submitHumanInput: (
    server: unknown,
    sessionId: string,
    turnId: string,
    body: Record<string, unknown>,
  ) => submitHumanInput(server, sessionId, turnId, body),
  cancelTurn: (server: unknown, sessionId: string, turnId: string) =>
    cancelTurn(server, sessionId, turnId),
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
  createdAt: "2026-11-04T10:00:00Z",
};

const questionRequest: WaitingRequest = {
  kind: "question",
  title: "请确认数据库类型",
  description: "PostgreSQL 还是 MySQL",
  options: ["PostgreSQL", "MySQL"],

  questions: [
    {
      header: "数据库",
      question: "PostgreSQL 还是 MySQL",
      options: ["PostgreSQL", "MySQL"],
      optionDetails: [{ label: "PostgreSQL", description: "对账一致性要求高时优先" }],
    },
  ],
};

const multiQuestionRequest: WaitingRequest = {
  kind: "question",
  title: "两问确认",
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

const multiselectRequest: WaitingRequest = {
  kind: "question",
  title: "多选确认",
  description: "改哪些文件？\n\n要不要顺带跑测试？",
  options: ["a.py", "b.py", "跑", "不跑"],
  questions: [
    {
      header: "改哪些",
      question: "改哪些文件？",
      options: ["a.py", "b.py"],
      multiSelect: true,
    },
    {
      header: "测试",
      question: "要不要顺带跑测试？",
      options: ["跑", "不跑"],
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
  detailsPending = false,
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
      detailsPending={detailsPending}
      onSubmitted={() => undefined}
      onError={() => undefined}
    />,
  );
}

beforeEach(() => {
  submitHumanInput.mockClear();
  cancelTurn.mockClear();
});

it("shows a non-interactive wait target while request details load", () => {
  renderBanner(null, null, true);

  expect(screen.getByText("WAITING FOR DETAILS")).toBeTruthy();
  expect(screen.getByText("The request details are still loading")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "SUBMIT" })).toBeNull();
});

describe("HumanBanner question response (description)", () => {
  it("render option (contain description)+ input empty input option only submit {choice}", async () => {
    renderBanner();
    expect(screen.getByText("请确认数据库类型")).toBeTruthy();

    expect(screen.getByText("对账一致性要求高时优先")).toBeTruthy();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    ) as HTMLInputElement;
    expect(input).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /PostgreSQL/ }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        choice: "PostgreSQL",
      });
    });
  });

  it("input with content when option submit {choice, text}", async () => {
    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    );
    fireEvent.change(input, { target: { value: "选 PG，主键方案用 UUID" } });
    fireEvent.click(screen.getByRole("button", { name: "MySQL" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        choice: "MySQL",
        text: "选 PG，主键方案用 UUID",
      });
    });
  });

  it("decline button submit {decline: true}, input content", async () => {
    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    );
    fireEvent.change(input, { target: { value: "这条备注不随拒绝发送" } });
    fireEvent.click(screen.getByRole("button", { name: "DECLINE" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", { decline: true });
    });
  });

  it("INTERRUPT current turn: run cancel endpoint (and input area STOP)", async () => {
    renderBanner();
    fireEvent.click(screen.getByRole("button", { name: "INTERRUPT" }));
    await vi.waitFor(() => {
      expect(cancelTurn).toHaveBeenCalledWith(server, "cs_1", "tn_1");
    });
    expect(submitHumanInput).not.toHaveBeenCalled();
  });

  it("template human confirm (verdict) do not render decline and button", () => {
    renderBanner(verdictRequest, "declared");
    expect(screen.queryByRole("button", { name: "DECLINE" })).toBeNull();
    expect(screen.queryByRole("button", { name: "INTERRUPT" })).toBeNull();
  });

  it("declare waiting (verdict) option immediately submit {verdict}(Issue #204 without text input)", async () => {
    renderBanner(verdictRequest, "declared");

    expect(screen.queryByPlaceholderText("Type the instruction…")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "通过" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        verdict: "通过",
      });
    });
  });
});

describe("HumanBanner free-form answer (option directly send,Issue #69)", () => {
  it("input SUBMIT submit {text}(without choice key)", async () => {
    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    );
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    fireEvent.change(input, { target: { value: "不用选项，直接按我说的做" } });
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        text: "不用选项，直接按我说的做",
      });
    });
  });

  it("and SUBMIT (empty input submit)", async () => {
    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    );
    fireEvent.keyDown(input, { key: "Enter" });
    expect(submitHumanInput).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: "回车发送的自由回答" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        text: "回车发送的自由回答",
      });
    });
  });

  it("request description input without SUBMIT button", () => {
    renderBanner({ ...questionRequest, kind: "permission" });
    expect(
      screen.getByPlaceholderText("Add a note (optional)…"),
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: "SUBMIT" })).toBeNull();
  });
});

describe("HumanBanner ({choice, text},Issue #102)", () => {
  it("title, option and input description", () => {
    renderBanner(multiQuestionRequest);
    expect(screen.getByText("卡住的轮次")).toBeTruthy();
    expect(screen.getByText("视觉基准")).toBeTruthy();

    expect(screen.getByRole("button", { name: "帮我取消" })).toBeTruthy();
    expect(
      screen.getByRole("button", {
        name: "只记偏差清单",
      }),
    ).toBeTruthy();

    const inputs = screen.queryAllByPlaceholderText(
      "Type your own answer for this question…",
    );
    expect(inputs).toHaveLength(2);

    expect(screen.queryByText(multiQuestionRequest.description)).toBeNull();
  });

  it("before SUBMIT disable; after submit {answers}", async () => {
    renderBanner(multiQuestionRequest);
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "帮我取消" }));
    expect(submit.disabled).toBe(true);
    fireEvent.click(
      screen.getByRole("button", {
        name: "只记偏差清单",
      }),
    );
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        answers: [
          { choice: "帮我取消" },
          { choice: "只记偏差清单" },
        ],
      });
    });
  });

  it("cancel select during; input (choice default)", async () => {
    renderBanner(multiQuestionRequest);
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;

    fireEvent.click(screen.getByRole("button", { name: "帮我取消" }));
    fireEvent.click(screen.getByRole("button", { name: "帮我取消" }));
    expect(submit.disabled).toBe(true);

    const inputs = screen.getAllByPlaceholderText(
      "Type your own answer for this question…",
    );
    fireEvent.change(inputs[1], { target: { value: "基准我自己重制，列出偏差即可" } });
    expect(submit.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "我自己在界面点停止" }));
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        answers: [
          { choice: "我自己在界面点停止" },
          { text: "基准我自己重制，列出偏差即可" },
        ],
      });
    });
  });

  it("submits all choices for a multi-select request", async () => {
    renderBanner(multiselectRequest);
    expect(screen.getByText("改哪些 · multi-select")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "a.py" }));
    fireEvent.click(screen.getByRole("button", { name: "b.py" }));
    fireEvent.click(screen.getByRole("button", { name: "跑" }));
    fireEvent.click(screen.getByRole("button", { name: "SUBMIT" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        answers: [{ choice: ["a.py", "b.py"] }, { choice: "跑" }],
      });
    });
  });

  it("decline button submit {decline: true}(also decline)", async () => {
    renderBanner(multiQuestionRequest);
    fireEvent.click(screen.getByRole("button", { name: "DECLINE" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", { decline: true });
    });
  });

  it("INTERRUPT current turn(also provide)", async () => {
    renderBanner(multiQuestionRequest);
    fireEvent.click(screen.getByRole("button", { name: "INTERRUPT" }));
    await vi.waitFor(() => {
      expect(cancelTurn).toHaveBeenCalledWith(server, "cs_1", "tn_1");
    });
  });

  it("questions change when state (and new)", () => {

    const view = renderBanner(multiQuestionRequest);
    fireEvent.click(screen.getByRole("button", { name: "帮我取消" }));

    view.rerender(
      <HumanBanner
        server={server}
        sessionId="cs_1"
        turnId="tn_1"
        request={multiselectRequest}
        requestId="hr_2"
        waitKind="agent_question"
        stepLabel="review"
        onSubmitted={() => undefined}
        onError={() => undefined}
      />,
    );
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;

    expect(submit.disabled).toBe(true);
    expect(screen.getByText("改哪些 · multi-select")).toBeTruthy();
  });
});

describe("HumanBanner submit of IME (Issue #108)", () => {
  it("submit (composing reference + isComposing)", () => {
    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    );
    fireEvent.compositionStart(input);
    fireEvent.change(input, { target: { value: "继续用 postgres" } });

    fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    expect(submitHumanInput).not.toHaveBeenCalled();

    fireEvent.compositionEnd(input);
    fireEvent.keyDown(input, { key: "Enter" });
    expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
      text: "继续用 postgres",
    });
  });

  it("Safari during (keydown without isComposing) state", () => {



    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    );
    fireEvent.compositionStart(input);
    fireEvent.change(input, { target: { value: "已经在k8s" } });
    fireEvent.keyDown(input, { key: "Enter", isComposing: false });
    expect(submitHumanInput).not.toHaveBeenCalled();
    fireEvent.compositionEnd(input);
    fireEvent.keyDown(input, { key: "Enter", isComposing: false });
    expect(submitHumanInput).toHaveBeenCalledTimes(1);
  });

  it("submits through the form handler used after Safari composition events", () => {


    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    );
    fireEvent.change(input, { target: { value: "选 PG" } });
    fireEvent.compositionEnd(input);
    fireEvent.keyDown(input, { key: "Enter", keyCode: 229, isComposing: false });
    expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
      text: "选 PG",
    });
  });

  it("clears the declared verdict response after submission", () => {
    renderBanner(verdictRequest, "declared");
    expect(screen.queryByRole("textbox")).toBeNull();
  });
});

describe("HumanBanner declared · input state (Issue #204: only submit input area)", () => {
  it("default step: input under input area", () => {
    renderBanner(
      { kind: "input", title: "请写下下一步指示", description: "", options: [] },
      "declared",
    );
    expect(screen.getByText("请写下下一步指示")).toBeTruthy();
    expect(screen.getByText("Submit your reply in the input area below")).toBeTruthy();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("button", { name: "SUBMIT" })).toBeNull();
    expect(screen.queryByRole("button", { name: "DECLINE" })).toBeNull();
    expect(screen.queryByRole("button", { name: "INTERRUPT" })).toBeNull();
  });

  it("old server missing request original text (request=null,wait_kind=declared) also only read", () => {
    renderBanner(null, "declared");
    expect(screen.getByText("Submit your reply in the input area below")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "SUBMIT" })).toBeNull();
  });

  it("old server agent_question missing request original text: plain text preserve (submit {text})", async () => {
    renderBanner(null, "agent_question");
    const input = screen.getByPlaceholderText("Type your answer…");
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    fireEvent.change(input, { target: { value: "直接按我说的做" } });
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        text: "直接按我说的做",
      });
    });
  });
});



describe("HumanBanner waiting (Issue #219)", () => {
  it("declared·input with phase when meta show phase mark,inputs", () => {
    renderBanner(
      {
        kind: "input",
        title: "请补充驳回意见",
        description: "",
        options: [],
        phase: "input",
        inputs: [{ name: "verdict", content: "驳回", prompt_title: "Review decision" }],
      },
      "declared",
    );
    expect(screen.getByText("wait_kind=declared · phase=input")).toBeTruthy();
    expect(screen.getByText("请补充驳回意见")).toBeTruthy();
    expect(screen.getByText("Review decision")).toBeTruthy();
    expect(screen.queryByText("verdict")).toBeNull();
    expect(screen.getByText("驳回")).toBeTruthy();

    expect(screen.getByText("Submit your reply in the input area below")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "SUBMIT" })).toBeNull();
  });

  it("declared waiting without phase when meta phase mark", () => {
    renderBanner({ ...verdictRequest }, "declared");
    expect(screen.getByText("wait_kind=declared")).toBeTruthy();
    expect(screen.queryByText(/phase=/)).toBeNull();
  });
});
