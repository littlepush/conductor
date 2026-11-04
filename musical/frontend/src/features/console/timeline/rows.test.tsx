// ToolCall Row 点击口径测试（Issue #50）：行头整体点击展开，
// 只有文件路径文字本身可点开文件（不触发展开）。
// ThinkingBlock 默认态测试（2026-11-03 用户反馈）：推理正文默认收起，
// 点行头展开 / 再点收起；测试数据经 defaultOpen 固定展开（对齐定稿图演示块）。
import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ToolCall } from "../../../lib/api/types";

const openFile = vi.fn();

vi.mock("../../../stores/fileViewer", () => ({
  useFileViewerStore: (selector: (s: { open: typeof openFile }) => unknown) =>
    selector({ open: openFile }),
}));

vi.mock("./store", () => ({
  useTimelineStore: (selector: (s: unknown) => unknown) =>
    selector({
      uiHints: { expandedTools: [] },
      // ToolCallRowInner 会读所属 turn 的 usage 数组（tooltip 的 tokens 行数据源）
      sessions: { "srv_1/s1": { turns: { t1: { usage: [] } } } },
    }),
}));

import { ThinkingBlock, ToolCallRow } from "./rows";

const server = {
  id: "srv_1",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" } as const,
  createdAt: "2026-01-01T00:00:00Z",
};

function readFileTool(): ToolCall {
  return {
    turn_id: "t1",
    tool_call_id: "tc1",
    subagent: null,
    session_id: "s1",
    title: "src/a/b.ts",
    name: "read_file",
    kind: "read",
    action: "read_file",
    targets: ["/home/u/proj/src/a/b.ts"],
    status: "completed",
    background: false,
    content: "line1\nline2",
    locations: null,
    started_at: "2026-01-01T00:00:00Z",
    ended_at: "2026-01-01T00:00:01Z",
  };
}

function renderRow(tool: ToolCall) {
  return render(
    <ToolCallRow server={server} sessionId="s1" turnId="t1" tool={tool} workdir="/home/u/proj" />,
  );
}

describe("ToolCallRow 点击区域", () => {
  it("点文件路径只打开文件，不展开行", () => {
    const { container } = renderRow(readFileTool());
    expect(container.querySelector('[class*="toolDetail"]')).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "src/a/b.ts" }));
    expect(openFile).toHaveBeenCalledTimes(1);
    expect(container.querySelector('[class*="toolDetail"]')).toBeNull();
  });

  it("点行头其他区域（占位空白）展开行", () => {
    const { container } = renderRow(readFileTool());
    const spacer = container.querySelector('[class*="toolRowSpacer"]')!;
    expect(spacer).not.toBeNull();

    fireEvent.click(spacer);
    expect(openFile).not.toHaveBeenCalled();
    expect(container.querySelector('[class*="toolDetail"]')).not.toBeNull();
  });

  it("点路径展开过行后，点路径仍只打开文件不折叠", () => {
    const { container } = renderRow(readFileTool());
    fireEvent.click(container.querySelector('[class*="toolRowSpacer"]')!);
    expect(container.querySelector('[class*="toolDetail"]')).not.toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "src/a/b.ts" }));
    expect(openFile).toHaveBeenCalledTimes(1);
    expect(container.querySelector('[class*="toolDetail"]')).not.toBeNull();
  });

  it("展开预览：超长单行内容截断到 600 字符 + 省略号（换行展示兜底）", () => {
    const longLine = "x".repeat(1000);
    const tool: ToolCall = { ...readFileTool(), action: "write_file", content: longLine };
    const { container } = renderRow(tool);
    fireEvent.click(container.querySelector('[class*="toolRowSpacer"]')!);
    const preview = container.querySelector('[class*="toolCode"]');
    expect(preview).not.toBeNull();
    expect((preview?.textContent?.length ?? 0)).toBeLessThanOrEqual(601);
    expect(preview?.textContent?.endsWith("…")).toBe(true);
  });
});

describe("ToolCallRow 悬停提示（2026-11-04 用户反馈：id / start / duration 做成 tooltip）", () => {
  it("悬停满 1.5s 才出现提示，内容含 id / started / duration，移开消失", () => {
    vi.useFakeTimers();
    const { container } = renderRow(readFileTool());
    const trigger = container.querySelector('[class*="toolRow"]')!.parentElement!;
    // 未悬停不出现
    expect(container.querySelector('[role="tooltip"]')).toBeNull();
    // React 的 onMouseEnter 由 mouseover 合成，测试里派发 mouseOver；
    // 假时钟推进后 act flush 状态更新
    fireEvent.mouseOver(trigger);
    act(() => {
      vi.advanceTimersByTime(1400);
    });
    // 1.4s 还不出现（延迟 1.5s）
    expect(container.querySelector('[role="tooltip"]')).toBeNull();
    act(() => {
      vi.advanceTimersByTime(200);
    });
    const tip = container.querySelector('[role="tooltip"]')!;
    expect(tip.textContent).toContain("tc1");
    expect(tip.textContent).toContain("2026-01-01 00:00:00");
    expect(tip.textContent).toContain("1.0s");
    // 移开即消失
    fireEvent.mouseOut(trigger);
    expect(container.querySelector('[role="tooltip"]')).toBeNull();
    vi.useRealTimers();
  });

  it("在途工具（无 ended_at）duration 行显示 running…", () => {
    vi.useFakeTimers();
    const tool: ToolCall = { ...readFileTool(), status: "in_progress", ended_at: null };
    const { container } = renderRow(tool);
    const trigger = container.querySelector('[class*="toolRow"]')!.parentElement!;
    fireEvent.mouseOver(trigger);
    act(() => {
      vi.advanceTimersByTime(1600);
    });
    expect(container.querySelector('[role="tooltip"]')?.textContent).toContain("running…");
    vi.useRealTimers();
  });
});

describe("ThinkingBlock 默认态", () => {
  it("默认收起：不渲染正文，提示 collapsed · click to expand", () => {
    const { container } = render(<ThinkingBlock text="推理正文" durationSec={4.1} live={false} />);
    expect(container.querySelector('[class*="thinkingBody"]')).toBeNull();
    expect(screen.getByText("collapsed · click to expand")).toBeTruthy();
  });

  it("点行头展开正文，再点收起", () => {
    const { container } = render(<ThinkingBlock text="推理正文" durationSec={4.1} live={false} />);
    const row = container.querySelector('[class*="thinkingRow"]')!;
    fireEvent.click(row);
    expect(container.querySelector('[class*="thinkingBody"]')).not.toBeNull();
    expect(screen.getByText(/推理正文/)).toBeTruthy();
    fireEvent.click(row);
    expect(container.querySelector('[class*="thinkingBody"]')).toBeNull();
  });

  it("defaultOpen = true 默认展开（fixture 定稿图演示块入口）", () => {
    const { container } = render(
      <ThinkingBlock text="推理正文" durationSec={6.8} live={false} defaultOpen />,
    );
    expect(container.querySelector('[class*="thinkingBody"]')).not.toBeNull();
    expect(screen.getByText("click to collapse")).toBeTruthy();
  });

  it("persistKey 相同的重建挂载保留用户点下的开关状态（流式闭合换键重建场景）", () => {
    // 流式中：默认收起，用户点行头展开
    const first = render(
      <ThinkingBlock text="推理正文" durationSec={null} live persistKey={"m_x\u0000reasoning\u0000"} />,
    );
    expect(first.container.querySelector('[class*="thinkingBody"]')).toBeNull();
    fireEvent.click(first.container.querySelector('[class*="thinkingRow"]')!);
    expect(first.container.querySelector('[class*="thinkingBody"]')).not.toBeNull();
    first.unmount();
    // 闭合：节点换键重建挂载（persistKey 三元组不变），展开状态保留不重置
    const second = render(
      <ThinkingBlock text="推理正文" durationSec={6.8} live={false} persistKey={"m_x\u0000reasoning\u0000"} />,
    );
    expect(second.container.querySelector('[class*="thinkingBody"]')).not.toBeNull();
    second.unmount();
    // 其他块 / 无 persistKey 的块不受影响：仍按 defaultOpen 初始化
    const third = render(<ThinkingBlock text="另一块" durationSec={6.8} live={false} />);
    expect(third.container.querySelector('[class*="thinkingBody"]')).toBeNull();
  });
});
