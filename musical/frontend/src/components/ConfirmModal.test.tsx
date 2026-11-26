





import { fireEvent, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ConfirmModal } from "./ConfirmModal";

describe("ConfirmModal confirm modal", () => {
  it("open when render title, body and two button, confirm first onConfirm after onClose", () => {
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

  it("confirm button confirmLabel override", () => {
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

  it("Cancel only close, do not trigger onConfirm", () => {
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

  it("Esc close onConfirm(Modal)", () => {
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

  it("open=false when do not render", () => {
    const { queryByText } = render(
      <ConfirmModal open={false} onClose={() => undefined} title="DELETE STEP" onConfirm={() => undefined}>
        body
      </ConfirmModal>,
    );
    expect(queryByText("DELETE STEP")).toBeNull();
  });
});
