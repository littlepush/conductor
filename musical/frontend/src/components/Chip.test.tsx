import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Chip } from "./Chip";

// Issue #121 第 5 条：chip 增加可选 × 移除标识——点 × 只移除，不触发主体切换。
describe("Chip 移除标识", () => {
  it("selected 且传入 onRemove 时渲染 ×；点击只触发 onRemove", () => {
    const onRemove = vi.fn();
    const onClick = vi.fn();
    render(<Chip label="review-opinion" selected onClick={onClick} onRemove={onRemove} />);
    fireEvent.click(screen.getByTitle("remove"));
    expect(onRemove).toHaveBeenCalledTimes(1);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("未选中 / 未传 onRemove 时不渲染 ×；主体点击仍触发 onClick", () => {
    const onClick = vi.fn();
    const { rerender } = render(<Chip label="design" selected onClick={onClick} />);
    expect(screen.queryByTitle("remove")).toBeNull();
    fireEvent.click(screen.getByText("design"));
    expect(onClick).toHaveBeenCalledTimes(1);
    rerender(<Chip label="design" onClick={onClick} onRemove={vi.fn()} />);
    expect(screen.queryByTitle("remove")).toBeNull();
  });
});
