





import { fireEvent, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Drawer } from "./Drawer";

describe("Drawer width resizing", () => {
  it("onWidthDrag provide when", () => {
    const onWidthDrag = vi.fn();
    const onResizeEnd = vi.fn();
    const { container } = render(
      <Drawer
        open
        onClose={() => undefined}
        width={720}
        onWidthDrag={onWidthDrag}
        onResizeEnd={onResizeEnd}
        minWidth={480}
        maxWidth={800}
      >
        <div>content</div>
      </Drawer>,
    );
    const handle = container.querySelector('[aria-label="Resize drawer"]');
    expect(handle).not.toBeNull();


    fireEvent.pointerDown(handle!, { clientX: 1000, pointerId: 1 });
    fireEvent.pointerMove(handle!, { clientX: 800, pointerId: 1 });
    expect(onWidthDrag).toHaveBeenLastCalledWith(800);

    fireEvent.pointerMove(handle!, { clientX: 850, pointerId: 1 });
    expect(onWidthDrag).toHaveBeenLastCalledWith(800);
    fireEvent.pointerUp(handle!, { pointerId: 1 });
    expect(onResizeEnd).toHaveBeenCalledTimes(1);
  });

  it("narrows the drawer to its minimum width", () => {
    const onWidthDrag = vi.fn();
    const { container } = render(
      <Drawer open onClose={() => undefined} width={720} onWidthDrag={onWidthDrag} minWidth={480}>
        <div>content</div>
      </Drawer>,
    );
    const handle = container.querySelector('[aria-label="Resize drawer"]')!;
    fireEvent.pointerDown(handle, { clientX: 800, pointerId: 1 });

    fireEvent.pointerMove(handle, { clientX: 1300, pointerId: 1 });
    expect(onWidthDrag).toHaveBeenLastCalledWith(480);
  });

  it("onWidthDrag when", () => {
    const { container } = render(
      <Drawer open onClose={() => undefined}>
        <div>content</div>
      </Drawer>,
    );
    expect(container.querySelector('[aria-label="Resize drawer"]')).toBeNull();
  });
});
