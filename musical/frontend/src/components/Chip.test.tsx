import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Chip } from "./Chip";


describe("Chip removal control", () => {
  it("selected onRemove when render ×; click only trigger onRemove", () => {
    const onRemove = vi.fn();
    const onClick = vi.fn();
    render(<Chip label="review-opinion" selected onClick={onClick} onRemove={onRemove} />);
    fireEvent.click(screen.getByTitle("remove"));
    expect(onRemove).toHaveBeenCalledTimes(1);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("during / not provided onRemove when do not render ×; onClick", () => {
    const onClick = vi.fn();
    const { rerender } = render(<Chip label="design" selected onClick={onClick} />);
    expect(screen.queryByTitle("remove")).toBeNull();
    fireEvent.click(screen.getByText("design"));
    expect(onClick).toHaveBeenCalledTimes(1);
    rerender(<Chip label="design" onClick={onClick} onRemove={vi.fn()} />);
    expect(screen.queryByTitle("remove")).toBeNull();
  });
});
