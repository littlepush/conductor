// HumanBanner 横幅测试（2026-11-04 用户反馈；2026-11-08 自由回答增补；
// Issue #102 增补：逐问 {choice, text}、多选、每问输入框、INTERRUPT）：
// - agent 提问（question）的应答 = 选项（必选其一）+ 选填补充说明：
//   点选项时输入框有内容一并带上（{choice, text}），空着就是纯 {choice}；
// - 自由回答（Issue #69）：提问类请求不选选项、输入文字直接发送（SUBMIT /
//   回车）提交 {text}，送达方式对前端透明；空输入禁用；授权类不提供；
// - 多问题（Issue #102）：每问一个 {choice, text}——选项或输入至少给一项，
//   multiSelect 问题可多选（choice 为数组），每问输入框即该问自由回答；
// - DECLINE 提交 {decline: true}（baton 合成"用推荐答案"文本应答）；
// - INTERRUPT 终止当前 turn（与输入区 STOP 同一 cancel 端点）；
// - 提交成功弹「answer sent」轻提示。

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
  // 单问题也带恰好 1 条 questions（Issue #102）：选项说明从这里取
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

describe("HumanBanner question 应答（选填补充说明）", () => {
  it("渲染选项（含说明两行呈现）+ 选填输入框；空输入点选项只提交 {choice}", async () => {
    renderBanner();
    expect(screen.getByText("请确认数据库类型")).toBeTruthy();
    // 选项说明随选项渲染（Issue #102）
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

  it("输入框有内容时点选项提交 {choice, text}", async () => {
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

  it("拒绝按钮提交 {decline: true}，不携带输入框内容", async () => {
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

  it("INTERRUPT 终止当前 turn：走 cancel 端点（与输入区 STOP 同一通路）", async () => {
    renderBanner();
    fireEvent.click(screen.getByRole("button", { name: "INTERRUPT" }));
    await vi.waitFor(() => {
      expect(cancelTurn).toHaveBeenCalledWith(server, "cs_1", "tn_1");
    });
    expect(submitHumanInput).not.toHaveBeenCalled();
  });

  it("模板声明的人工确认（verdict）不渲染拒绝与打断按钮", () => {
    renderBanner(verdictRequest, "declared");
    expect(screen.queryByRole("button", { name: "DECLINE" })).toBeNull();
    expect(screen.queryByRole("button", { name: "INTERRUPT" })).toBeNull();
  });

  it("声明等待（verdict）点选选项即提交 {verdict}（Issue #204 二选一协议，无文本输入）", async () => {
    renderBanner(verdictRequest, "declared");
    // 二选一协议下 enum 步骤没有文本输入框
    expect(screen.queryByPlaceholderText("Type the instruction…")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "通过" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        verdict: "通过",
      });
    });
  });
});

describe("HumanBanner 自由回答（不选选项直接发送，Issue #69）", () => {
  it("提问类：输入文字点 SUBMIT 提交 {text}（不带 choice 键）", async () => {
    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    );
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
    );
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

describe("HumanBanner 多问题应答（逐问 {choice, text}，Issue #102）", () => {
  it("逐问分组渲染：各问渲染自己的小标题、选项与输入框，不渲染拼接版 description", () => {
    renderBanner(multiQuestionRequest);
    expect(screen.getByText("卡住的轮次")).toBeTruthy();
    expect(screen.getByText("视觉基准")).toBeTruthy();
    // 各问的选项都在
    expect(screen.getByRole("button", { name: "帮我取消" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "只记偏差清单" })).toBeTruthy();
    // 每问一个输入框（Issue #102：每问都可主动输入）
    const inputs = screen.queryAllByPlaceholderText(
      "Type your own answer for this question…",
    );
    expect(inputs).toHaveLength(2);
    // 拼接版正文不重复渲染（内容与逐问正文重复）
    expect(screen.queryByText(multiQuestionRequest.description)).toBeNull();
  });

  it("没答完之前 SUBMIT 禁用；每问各选一项后提交逐问对象 {answers}", async () => {
    renderBanner(multiQuestionRequest);
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "帮我取消" }));
    expect(submit.disabled).toBe(true); // 第二问还没答
    fireEvent.click(screen.getByRole("button", { name: "只记偏差清单" }));
    expect(submit.disabled).toBe(false);
    fireEvent.click(submit);
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
        answers: [{ choice: "帮我取消" }, { choice: "只记偏差清单" }],
      });
    });
  });

  it("单选问题再点一次取消选中；逐问自由输入可单独作答（choice 缺省）", async () => {
    renderBanner(multiQuestionRequest);
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;
    // 第一问选中后再点一次取消（单选替换语义的另一半）
    fireEvent.click(screen.getByRole("button", { name: "帮我取消" }));
    fireEvent.click(screen.getByRole("button", { name: "帮我取消" }));
    expect(submit.disabled).toBe(true);
    // 第二问纯自由输入即可作答；第一问重新选上
    const inputs = screen.getAllByPlaceholderText(
      "Type your own answer for this question…",
    );
    fireEvent.change(inputs[1], { target: { value: "基准我自己重制，列出偏差即可" } });
    expect(submit.disabled).toBe(true); // 第一问还没答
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

  it("multiSelect 问题可多选：提交的 choice 是数组，小标题带「多选」注记", async () => {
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

  it("拒绝按钮提交 {decline: true}（多问题同样可拒绝）", async () => {
    renderBanner(multiQuestionRequest);
    fireEvent.click(screen.getByRole("button", { name: "DECLINE" }));
    await vi.waitFor(() => {
      expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", { decline: true });
    });
  });

  it("INTERRUPT 终止当前 turn（多问题形态同样提供）", async () => {
    renderBanner(multiQuestionRequest);
    fireEvent.click(screen.getByRole("button", { name: "INTERRUPT" }));
    await vi.waitFor(() => {
      expect(cancelTurn).toHaveBeenCalledWith(server, "cs_1", "tn_1");
    });
  });

  it("questions 变化时逐问状态整体重置（实例复用不与新一轮错位）", () => {
    // 场景：组件实例被复用而等待请求换了一轮（新 human_request 顶掉旧等待）
    const view = renderBanner(multiQuestionRequest);
    fireEvent.click(screen.getByRole("button", { name: "帮我取消" }));
    // 换成两问都不同的新请求（问题数也不同）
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
    // 旧选中不残留：新两问都没答，SUBMIT 禁用
    expect(submit.disabled).toBe(true);
    expect(screen.getByText("改哪些 · multi-select")).toBeTruthy();
  });
});

describe("HumanBanner 回车提交的 IME 组合期判定（Issue #108）", () => {
  it("组合期选词回车不提交（composing 引用 + isComposing 双信号）", () => {
    renderBanner();
    const input = screen.getByPlaceholderText(
      "Type a custom answer, or pick an option…",
    );
    fireEvent.compositionStart(input);
    fireEvent.change(input, { target: { value: "继续用 postgres" } });
    // 选词确认的回车：组合仍在进行（compositionend 未发生）
    fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    expect(submitHumanInput).not.toHaveBeenCalled();
    // 组合结束后，回车才是提交回车
    fireEvent.compositionEnd(input);
    fireEvent.keyDown(input, { key: "Enter" });
    expect(submitHumanInput).toHaveBeenCalledWith(server, "cs_1", "tn_1", {
      text: "继续用 postgres",
    });
  });

  it("Safari 组合中段形态（keydown 不带 isComposing）凭组件组合状态引用拦截", () => {
    // 回归口径同 ComposerInput（Issue #103）：Safari 组合中段的 keydown 不置
    // isComposing——只看事件标记会漏，组件内 compositionstart/end 维护的状态
    // 引用接管该形态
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

  it("组合已结束的回车按普通提交处理（Safari 提交键形态：compositionend 先于 keydown）", () => {
    // #103 结论：这些形态下组合实际已结束（compositionend 已到），不看
    // keyCode 229——按普通 Enter 处理，与主输入区口径一致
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

  it("声明等待（verdict）点选即提交后没有可拦截的组合期回车——输入框已随二选一协议移除（Issue #204）", () => {
    renderBanner(verdictRequest, "declared");
    expect(screen.queryByRole("textbox")).toBeNull();
  });
});

describe("HumanBanner declared · input 形态（Issue #204：只读信息条，提交入口在主输入区）", () => {
  it("默认步骤：不渲染任何输入控件，提示行指向下方输入区", () => {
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

  it("老服务端缺请求原文（request=null、wait_kind=declared）同样只读", () => {
    renderBanner(null, "declared");
    expect(screen.getByText("Submit your reply in the input area below")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "SUBMIT" })).toBeNull();
  });

  it("老服务端 agent_question 缺请求原文：纯文本自由回答壳保留（提交 {text}）", async () => {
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

// 两段式 human 步骤（Issue #219）：第二段复用 declared·input 只读形态（提交
// 走主输入区），头部 meta 行多一个 phase=input 标记；inputs 尾部多一块所选值。
describe("HumanBanner 两段式等待的第二段（Issue #219）", () => {
  it("declared·input 带 phase 时 meta 行显示 phase 标记，inputs 块含所选值", () => {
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
    // 只读信息条：提交入口在主输入区（本横幅无提交控件）
    expect(screen.getByText("Submit your reply in the input area below")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "SUBMIT" })).toBeNull();
  });

  it("单段 declared 等待无 phase 字段时 meta 行不带 phase 标记", () => {
    renderBanner({ ...verdictRequest }, "declared");
    expect(screen.getByText("wait_kind=declared")).toBeTruthy();
    expect(screen.queryByText(/phase=/)).toBeNull();
  });
});
