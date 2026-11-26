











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
  title: "please confirm database type",
  description: "PostgreSQL or MySQL",
  options: ["PostgreSQL", "MySQL"],

  questions: [
    {
      header: "database",
      question: "PostgreSQL or MySQL",
      options: ["PostgreSQL", "MySQL"],
      optionDetails: [{ label: "PostgreSQL", description: "Prefer when strong consistency is required" }],
    },
  ],
};

const multiQuestionRequest: WaitingRequest = {
  kind: "question",
  title: "Confirm two decisions",
  description: "How should the blocked turn be handled?\n\nHow should the visual reference be updated?",
  options: ["Cancel it for me", "I will stop it in the interface", "Rebuild it from the rendered result", "Record only the approved deviation"],
  questions: [
    {
      header: "Blocked turn",
      question: "How should the blocked turn be handled?",
      options: ["Cancel it for me", "I will stop it in the interface"],
    },
    {
      header: "visual reference",
      question: "How should the visual reference be updated?",
      options: ["Rebuild it from the rendered result", "Record only the approved deviation"],
    },
  ],
};

const multiselectRequest: WaitingRequest = {
  kind: "question",
  title: "multiple choice confirm",
  description: "Which files should change?\n\nShould the tests run as well?",
  options: ["a.py", "b.py", "Run tests", "Skip tests"],
  questions: [
    {
      header: "what to change",
      question: "what to change file?",
      options: ["a.py", "b.py"],
      multiSelect: true,
    },
    {
      header: "test",
      question: "Should the tests run as well?",
      options: ["Run tests", "Skip tests"],
    },
  ],
};

const verdictRequest: WaitingRequest = {
  kind: "verdict",
  title: "Please state your decision",
  description: "",
  options: ["approve", "reject"],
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
    expect(screen.getByText("please confirm database type")).toBeTruthy();

    expect(screen.getByText("Prefer when strong consistency is required")).toBeTruthy();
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
    fireEvent.change(input, { target: { value: "Choose PostgreSQL and use a UUID primary key" } });
    fireEvent.click(screen.getByRole("button", { name: "MySQL" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        choice: "MySQL",
        text: "Choose PostgreSQL and use a UUID primary key",
      });
    });
  });

  it("decline button submit {decline: true}, input content", async () => {
    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    );
    fireEvent.change(input, { target: { value: "Ignore this note when declining" } });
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
    fireEvent.click(screen.getByRole("button", { name: "approve" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        verdict: "approve",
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
    fireEvent.change(input, { target: { value: "Use a custom answer without selecting an option" } });
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        text: "Use a custom answer without selecting an option",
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
    fireEvent.change(input, { target: { value: "Submit this custom answer with Enter" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        text: "Submit this custom answer with Enter",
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
    expect(screen.getByText("Blocked turn")).toBeTruthy();
    expect(screen.getByText("visual reference")).toBeTruthy();

    expect(screen.getByRole("button", { name: "Cancel it for me" })).toBeTruthy();
    expect(
      screen.getByRole("button", {
        name: "Record only the approved deviation",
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
    fireEvent.click(screen.getByRole("button", { name: "Cancel it for me" }));
    expect(submit.disabled).toBe(true);
    fireEvent.click(
      screen.getByRole("button", {
        name: "Record only the approved deviation",
      }),
    );
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        answers: [
          { choice: "Cancel it for me" },
          { choice: "Record only the approved deviation" },
        ],
      });
    });
  });

  it("cancel select during; input (choice default)", async () => {
    renderBanner(multiQuestionRequest);
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;

    fireEvent.click(screen.getByRole("button", { name: "Cancel it for me" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel it for me" }));
    expect(submit.disabled).toBe(true);

    const inputs = screen.getAllByPlaceholderText(
      "Type your own answer for this question…",
    );
    fireEvent.change(inputs[1], { target: { value: "Keep the existing reference and document the approved difference" } });
    expect(submit.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "I will stop it in the interface" }));
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        answers: [
          { choice: "I will stop it in the interface" },
          { text: "Keep the existing reference and document the approved difference" },
        ],
      });
    });
  });

  it("submits all choices for a multi-select request", async () => {
    renderBanner(multiselectRequest);
    expect(screen.getByText("what to change · multi-select")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "a.py" }));
    fireEvent.click(screen.getByRole("button", { name: "b.py" }));
    fireEvent.click(screen.getByRole("button", { name: "Run tests" }));
    fireEvent.click(screen.getByRole("button", { name: "SUBMIT" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        answers: [{ choice: ["a.py", "b.py"] }, { choice: "Run tests" }],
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
    fireEvent.click(screen.getByRole("button", { name: "Cancel it for me" }));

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
    expect(screen.getByText("what to change · multi-select")).toBeTruthy();
  });
});

describe("HumanBanner submit of IME (Issue #108)", () => {
  it("submit (composing reference + isComposing)", () => {
    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    );
    fireEvent.compositionStart(input);
    fireEvent.change(input, { target: { value: "continue use postgres" } });

    fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    expect(submitHumanInput).not.toHaveBeenCalled();

    fireEvent.compositionEnd(input);
    fireEvent.keyDown(input, { key: "Enter" });
    expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
      text: "continue use postgres",
    });
  });

  it("Safari during (keydown without isComposing) state", () => {



    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    );
    fireEvent.compositionStart(input);
    fireEvent.change(input, { target: { value: "already ink8s" } });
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
    fireEvent.change(input, { target: { value: "select PG" } });
    fireEvent.compositionEnd(input);
    fireEvent.keyDown(input, { key: "Enter", keyCode: 229, isComposing: false });
    expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
      text: "select PG",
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
      { kind: "input", title: "Please provide the deployment notes", description: "", options: [] },
      "declared",
    );
    expect(screen.getByText("Please provide the deployment notes")).toBeTruthy();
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
    fireEvent.change(input, { target: { value: "Submit this answer directly" } });
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        text: "Submit this answer directly",
      });
    });
  });
});



describe("HumanBanner waiting (Issue #219)", () => {
  it("declared·input with phase when meta show phase mark,inputs", () => {
    renderBanner(
      {
        kind: "input",
        title: "please additional reject feedback",
        description: "",
        options: [],
        phase: "input",
        inputs: [{ name: "verdict", content: "reject", prompt_title: "Review decision" }],
      },
      "declared",
    );
    expect(screen.getByText("wait_kind=declared · phase=input")).toBeTruthy();
    expect(screen.getByText("please additional reject feedback")).toBeTruthy();
    expect(screen.getByText("Review decision")).toBeTruthy();
    expect(screen.queryByText("verdict")).toBeNull();
    expect(screen.getByText("reject")).toBeTruthy();

    expect(screen.getByText("Submit your reply in the input area below")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "SUBMIT" })).toBeNull();
  });

  it("declared waiting without phase when meta phase mark", () => {
    renderBanner({ ...verdictRequest }, "declared");
    expect(screen.getByText("wait_kind=declared")).toBeTruthy();
    expect(screen.queryByText(/phase=/)).toBeNull();
  });
});
