// ToolCall Row 点击口径测试（Issue #50）：行头整体点击展开，
// 只有文件路径文字本身可点开文件（不触发展开）。
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ToolCall } from "../../../lib/api/types";

const openFile = vi.fn();
const listToolCalls = vi.fn().mockResolvedValue({ items: [] });

vi.mock("../../../stores/fileViewer", () => ({
  useFileViewerStore: (selector: (s: { open: typeof openFile }) => unknown) =>
    selector({ open: openFile }),
}));

vi.mock("../../../lib/api/turns", () => ({
  listToolCalls: (...args: unknown[]) => listToolCalls(...args),
}));

vi.mock("./store", () => ({
  useTimelineStore: (selector: (s: unknown) => unknown) =>
    selector({ uiHints: { expandedTools: [] } }),
}));

import { ToolCallRow } from "./rows";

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
});
