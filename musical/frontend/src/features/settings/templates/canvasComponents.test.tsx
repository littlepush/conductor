import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ListEditor, reorderValues } from "./ListEditor";
import { StepNode } from "./StepNode";

// 画布组件行为测试：视觉状态以像素对比为准（S3.3.3 / C-Step_Node），这里只锁交互。

describe("ListEditor", () => {
  it("底部行 ⏎ 提交为新行并继续等待下一个", () => {
    const onChange = vi.fn();
    render(<ListEditor values={["通过"]} onChange={onChange} />);
    fireEvent.click(screen.getByText("+ type + ⏎ to add…"));
    const input = screen.getByPlaceholderText("+ type + ⏎ to add…");
    fireEvent.change(input, { target: { value: "需修改" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith(["通过", "需修改"]);
    // 提交后输入框还在（继续等待下一个）
    expect(screen.getByPlaceholderText("+ type + ⏎ to add…")).toBeTruthy();
  });

  it("重名提交被拒绝：不触发 onChange", () => {
    const onChange = vi.fn();
    render(<ListEditor values={["通过"]} onChange={onChange} />);
    fireEvent.click(screen.getByText("+ type + ⏎ to add…"));
    const input = screen.getByPlaceholderText("+ type + ⏎ to add…");
    fireEvent.change(input, { target: { value: "通过" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onChange).not.toHaveBeenCalled();
  });

  it("点击值进入编辑：⏎ 提交改动，esc 取消", () => {
    const onChange = vi.fn();
    render(<ListEditor values={["通过", "需修改"]} onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: "需修改" }));
    const input = screen.getByDisplayValue("需修改");
    fireEvent.change(input, { target: { value: "需复核" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith(["通过", "需复核"]);

    onChange.mockClear();
    fireEvent.click(screen.getByRole("button", { name: "通过" }));
    const input2 = screen.getByDisplayValue("通过");
    fireEvent.change(input2, { target: { value: "改" } });
    fireEvent.keyDown(input2, { key: "Escape" });
    expect(onChange).not.toHaveBeenCalled();
  });

  it("点击 × 立即删除该行（无确认）", () => {
    const onChange = vi.fn();
    render(<ListEditor values={["通过", "需修改"]} onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: "remove 需修改" }));
    expect(onChange).toHaveBeenCalledWith(["通过"]);
  });

  it("reorderValues：拖到后方与前方", () => {
    expect(reorderValues(["a", "b", "c"], 0, 2)).toEqual(["b", "c", "a"]);
    expect(reorderValues(["a", "b", "c"], 2, 0)).toEqual(["c", "a", "b"]);
    expect(reorderValues(["a", "b"], 1, 1)).toEqual(["a", "b"]);
  });
});

describe("StepNode", () => {
  it("agent 步骤：图标 / 名字 / 目标行 / 契约与产物徽章 / ENTRY 标记", () => {
    render(
      <StepNode
        name="clara_review"
        stepType="agent"
        entry
        target="opencode · clara"
        contract="verdict"
        artifact="review_verdict"
      />,
    );
    expect(screen.getByText("clara_review")).toBeTruthy();
    expect(screen.getByText("ENTRY")).toBeTruthy();
    expect(screen.getByText("opencode · clara")).toBeTruthy();
    expect(screen.getByText("✦ verdict")).toBeTruthy();
    expect(screen.getByText("artifact: review_verdict")).toBeTruthy();
  });

  it("human 步骤：手掌图标与 in: 输入徽章", () => {
    render(<StepNode name="manual_review" stepType="human" target="type: human" inputs={["plan"]} />);
    expect(screen.getByText("manual_review")).toBeTruthy();
    expect(screen.getByText("type: human")).toBeTruthy();
    expect(screen.getByText("in: plan")).toBeTruthy();
    expect(screen.queryByText("ENTRY")).toBeNull();
  });
});
