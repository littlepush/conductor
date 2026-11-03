// Drawer 拖拽调宽测试（2026-11-03 用户反馈：文件查看抽屉左右拖动放大可视区域）：
// - onWidthDrag 提供时渲染左缘把手；
// - 拖动（pointerdown → move）按 startX - clientX 增减宽度并收敛到 min/max；
// - 松手回调 onResizeEnd（持久化时机归调用方）；
// - 未提供 onWidthDrag 时不渲染把手（其他抽屉 / 弹窗不受影响）。

import { fireEvent, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Drawer } from "./Drawer";

describe("Drawer 拖拽调宽", () => {
  it("onWidthDrag 提供时渲染把手，拖动向左增宽、收敛到上限", () => {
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
        <div>内容</div>
      </Drawer>,
    );
    const handle = container.querySelector('[aria-label="Resize drawer"]');
    expect(handle).not.toBeNull();

    // 向左拖 200px：720 + 200 = 920 → 收敛到上限 800
    fireEvent.pointerDown(handle!, { clientX: 1000, pointerId: 1 });
    fireEvent.pointerMove(handle!, { clientX: 800, pointerId: 1 });
    expect(onWidthDrag).toHaveBeenLastCalledWith(800);
    // 向右拖回：850 → 收敛到 800 内
    fireEvent.pointerMove(handle!, { clientX: 850, pointerId: 1 });
    expect(onWidthDrag).toHaveBeenLastCalledWith(800);
    fireEvent.pointerUp(handle!, { pointerId: 1 });
    expect(onResizeEnd).toHaveBeenCalledTimes(1);
  });

  it("拖动向右缩窄，收敛到下限", () => {
    const onWidthDrag = vi.fn();
    const { container } = render(
      <Drawer open onClose={() => undefined} width={720} onWidthDrag={onWidthDrag} minWidth={480}>
        <div>内容</div>
      </Drawer>,
    );
    const handle = container.querySelector('[aria-label="Resize drawer"]')!;
    fireEvent.pointerDown(handle, { clientX: 800, pointerId: 1 });
    // 向右拖 500px：720 - 500 = 220 → 收敛到下限 480
    fireEvent.pointerMove(handle, { clientX: 1300, pointerId: 1 });
    expect(onWidthDrag).toHaveBeenLastCalledWith(480);
  });

  it("未提供 onWidthDrag 时不渲染把手", () => {
    const { container } = render(
      <Drawer open onClose={() => undefined}>
        <div>内容</div>
      </Drawer>,
    );
    expect(container.querySelector('[aria-label="Resize drawer"]')).toBeNull();
  });
});
