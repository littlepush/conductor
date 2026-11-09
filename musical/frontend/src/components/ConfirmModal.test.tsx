// ConfirmModal 危险确认弹窗测试（Issue #87：行内确认条改弹窗）：
// - open 时渲染标题、正文、Cancel 与确认按钮；
// - 点确认先回调 onConfirm 再关闭（onClose）；
// - 点 Cancel / Esc 只关闭不触发 onConfirm；
// - open=false 不渲染任何东西。

import { fireEvent, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ConfirmModal } from "./ConfirmModal";

describe("ConfirmModal 危险确认弹窗", () => {
  it("open 时渲染标题、正文与两个按钮，点确认先 onConfirm 后 onClose", () => {
    const onConfirm = vi.fn();
    const onClose = vi.fn();
    const { getByText } = render(
      <ConfirmModal open onClose={onClose} title="DELETE STEP" onConfirm={onConfirm}>
        Remove step "compile"?
      </ConfirmModal>,
    );
    expect(getByText("DELETE STEP")).not.toBeNull();
    expect(getByText('Remove step "compile"?')).not.toBeNull();
    fireEvent.click(getByText("Delete"));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("确认按钮文字可用 confirmLabel 覆盖", () => {
    const onConfirm = vi.fn();
    const { getByText } = render(
      <ConfirmModal open onClose={() => undefined} title="DELETE SERVER" confirmLabel="Remove" onConfirm={onConfirm}>
        body
      </ConfirmModal>,
    );
    expect(getByText("Cancel")).not.toBeNull();
    fireEvent.click(getByText("Remove"));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("点 Cancel 只关闭，不触发 onConfirm", () => {
    const onConfirm = vi.fn();
    const onClose = vi.fn();
    const { getByText } = render(
      <ConfirmModal open onClose={onClose} title="DELETE TEMPLATE" onConfirm={onConfirm}>
        body
      </ConfirmModal>,
    );
    fireEvent.click(getByText("Cancel"));
    expect(onConfirm).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("Esc 关闭弹窗且不触发 onConfirm（Modal 统一处理）", () => {
    const onConfirm = vi.fn();
    const onClose = vi.fn();
    render(
      <ConfirmModal open onClose={onClose} title="DELETE STEP" onConfirm={onConfirm}>
        body
      </ConfirmModal>,
    );
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("open=false 时不渲染", () => {
    const { queryByText } = render(
      <ConfirmModal open={false} onClose={() => undefined} title="DELETE STEP" onConfirm={() => undefined}>
        body
      </ConfirmModal>,
    );
    expect(queryByText("DELETE STEP")).toBeNull();
  });
});
