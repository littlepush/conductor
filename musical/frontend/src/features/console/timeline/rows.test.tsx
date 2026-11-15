// ToolCall Row 点击口径测试（Issue #50）：行头整体点击展开，
// 只有文件路径文字本身可点开文件（不触发展开）。
// ThinkingBlock 默认态测试（2026-11-03 用户反馈）：推理正文默认收起，
// 点行头展开 / 再点收起；测试数据经 defaultOpen 固定展开（对齐定稿图演示块）。
import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ToolCall } from "../../../lib/api/types";

const openFile = vi.fn();

vi.mock("../../../stores/fileViewer", async (importOriginal) => {
  // makePathTarget 保持真实实现（Issue #232 打开目标的统一拆分），只桩 store
  const actual = await importOriginal<typeof import("../../../stores/fileViewer")>();
  return {
    ...actual,
    useFileViewerStore: (selector: (s: { open: typeof openFile }) => unknown) =>
      selector({ open: openFile }),
  };
});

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

describe("ToolCallRow name/title 渲染（2026-11-06 用户反馈：kimi 两行逐字相同，重复显示）", () => {
  function otherTool(overrides: Partial<ToolCall> = {}): ToolCall {
    return {
      ...readFileTool(),
      action: "other",
      targets: [],
      raw: null,
      ...overrides,
    };
  }

  it("name 与 title 逐字相同时标题置空，只留名字（flex 占位仍把耗时/箭头推到右缘）", () => {
    const { container } = renderRow(
      otherTool({ name: "Invoke skill glab-cli", title: "Invoke skill glab-cli" }),
    );
    expect(container.querySelector('[class*="toolName"]')?.textContent).toBe("Invoke skill glab-cli");
    // 占位元素仍在（布局职责），但不重复渲染文本
    expect(container.querySelector('[class*="toolTitle"]')).not.toBeNull();
    expect(container.querySelector('[class*="toolTitle"]')?.textContent).toBe("");
  });

  it("name 与 title 不同时两者都渲染", () => {
    const { container } = renderRow(otherTool({ name: "Bash", title: "ls -la" }));
    expect(container.querySelector('[class*="toolName"]')?.textContent).toBe("Bash");
    expect(container.querySelector('[class*="toolTitle"]')?.textContent).toBe("ls -la");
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
    // started_at 是 UTC Z 字符串，显示须是本地时区时钟（2026-11-07 时区修复），
    // 期望值用本地 getter 现算，测试不依赖运行机器的时区
    const started = new Date("2026-01-01T00:00:00Z");
    const p2 = (n: number) => String(n).padStart(2, "0");
    const startedText = `${started.getFullYear()}-${p2(started.getMonth() + 1)}-${p2(started.getDate())} ${p2(started.getHours())}:${p2(started.getMinutes())}:${p2(started.getSeconds())}`;
    expect(tip.textContent).toContain(startedText);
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

describe("ToolCallRow Bash 命令摘要（2026-11-04 用户反馈：bash 展示具体命令）", () => {
  function bashTool(overrides: Partial<ToolCall> = {}): ToolCall {
    return {
      ...readFileTool(),
      title: "Bash",
      name: null,
      kind: "execute",
      action: "execute",
      targets: [],
      raw: { rawInput: { command: "grep -rn \"def main\" src/ --include=\"*.py\"" } },
      ...overrides,
    };
  }

  it("无可点文件目标时，行头展示命令首行而不是裸 title", () => {
    const { container } = renderRow(bashTool());
    const title = container.querySelector('[class*="toolTitle"]')!;
    expect(title.textContent).toContain('grep -rn "def main" src/');
    // 行内不放原生 title（2026-11-06 用户反馈：原生 title 与 1.5s 行级
    // tooltip 同时弹出会叠在一起），悬停信息只走自定义 tooltip
    expect(title.getAttribute("title")).toBeNull();
  });

  it("多行命令只取首行（heredoc / python -c 的后续行不进摘要）", () => {
    const tool = bashTool({
      raw: { rawInput: { command: "python3 - <<'PY'\nimport json\ndata = json.load(open('x'))\nPY" } },
    });
    const { container } = renderRow(tool);
    const title = container.querySelector('[class*="toolTitle"]')!;
    expect(title.textContent).toContain("python3 - <<'PY'");
    expect(title.textContent).not.toContain("json.load");
  });

  it("raw 无命令串时回退 tool.title；title 与 name（缺省回退值）相同时不重复渲染", () => {
    const { container } = renderRow(bashTool({ raw: null, title: "Bash" }));
    // name 缺省回退到 title，两行逐字相同 → 只渲染名字一次（2026-11-06 去重）
    expect(container.querySelector('[class*="toolName"]')!.textContent).toBe("Bash");
    expect(container.querySelector('[class*="toolTitle"]')!.textContent).toBe("");
  });

  it("有可点文件目标的行不受影响（write_file 仍渲染文件链接）", () => {
    const tool = bashTool({
      action: "write_file",
      targets: ["/home/u/proj/out.txt"],
      raw: { rawInput: { command: "cat a.md > out.txt" } },
    });
    const { container } = renderRow(tool);
    expect(container.querySelector('[class*="toolFileLink"]')!.textContent).toContain("out.txt");
    expect(container.querySelector('[class*="toolTitle"]')).toBeNull();
  });

  it("历史垃圾 targets（2>/dev/null 等）不渲染成链接，回退命令摘要", () => {
    const tool = bashTool({
      action: "write_file",
      targets: ["/home/u/proj/2>/dev/null"],
      raw: { rawInput: { command: "ls ~/.conductor/podium/ 2>/dev/null | head" } },
    });
    const { container } = renderRow(tool);
    expect(container.querySelector('[class*="toolFileLink"]')).toBeNull();
    expect(container.querySelector('[class*="toolTitle"]')!.textContent).toContain(
      "ls ~/.conductor/podium/",
    );
  });
});

describe("isPlausibleFilePath 展示过滤（历史垃圾 targets）", () => {
  it("含 shell 元字符 / URL / 纯数字 / /dev/null 的 targets 一律不是文件路径", async () => {
    const { isPlausibleFilePath } = await import("./model");
    // 真实历史垃圾样本（取自 podium 数据库中的历史事件）
    expect(isPlausibleFilePath("/ws/2>/dev/null")).toBe(false);
    expect(isPlausibleFilePath("/ws/2>/dev/null;")).toBe(false);
    expect(isPlausibleFilePath("/ws/1.5;")).toBe(false);
    expect(isPlausibleFilePath("/ws/0.5")).toBe(false);
    expect(isPlausibleFilePath("http:/localhost:5173/web")).toBe(false);
    expect(isPlausibleFilePath("/ws/http:/127.0.0.1:4099/api/health")).toBe(false);
    expect(isPlausibleFilePath("/ws/.playwright-cli/page-*.yml")).toBe(false);
    expect(isPlausibleFilePath("/ws/.playwright-cli/$(ls")).toBe(false);
    expect(isPlausibleFilePath("/ws/getByRole('button', { name: 'Files' })")).toBe(false);
    expect(isPlausibleFilePath("/dev/null")).toBe(false);
    expect(isPlausibleFilePath("~/.conductor/podium")).toBe(false);
    expect(isPlausibleFilePath("/ws/~/.conductor/podium/podium.db")).toBe(false);
    // 真实路径不误伤（含中文文件名）
    expect(isPlausibleFilePath("/ws/src/a/b.ts")).toBe(true);
    expect(isPlausibleFilePath("musical/frontend/rows.test.tsx")).toBe(true);
    expect(isPlausibleFilePath("/ws/前端/组件.tsx")).toBe(true);
    expect(isPlausibleFilePath("out.json")).toBe(true);
  });
});

describe("ThinkingBlock 默认态", () => {
  it("默认收起：不渲染正文，箭头右指、行悬停有去向提示", () => {
    const { container } = render(<ThinkingBlock text="推理正文" durationSec={4.1} live={false} />);
    expect(container.querySelector('[class*="thinkingBody"]')).toBeNull();
    // 提示文字已删（2026-11-05 用户决定）：去向 = 箭头 ▸ + 整行可点 + 悬停 tooltip
    const row = container.querySelector('[class*="thinkingRow"]') as HTMLElement;
    expect(row.title).toBe("Click to expand");
    expect(row.querySelector('[class*="thinkingSpacer"]')).not.toBeNull();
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
    expect((container.querySelector('[class*="thinkingRow"]') as HTMLElement).title).toBe("Click to collapse");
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

// ---------- 根外目标可点（Issue #232，api.md §13.4 新口径） ----------

describe("ToolCallRow 根外目标", () => {
  it("根外目标渲染为可点链接，点击以所在目录为浏览根打开（无会话取数形态）", () => {
    openFile.mockClear();
    const tool = readFileTool();
    tool.targets = ["/Users/me/.agents/tmp/mock/shots/a.png"];
    const { container } = renderRow(tool);

    // 显示绝对路径（相对 workdir 的口径对根外目标没有意义）
    const link = screen.getByRole("button", { name: "/Users/me/.agents/tmp/mock/shots/a.png" });
    fireEvent.click(link);

    expect(openFile).toHaveBeenCalledTimes(1);
    expect(openFile).toHaveBeenCalledWith({
      kind: "path",
      serverId: "srv_1",
      sessionId: null,
      path: "a.png",
      workdir: "/Users/me/.agents/tmp/mock/shots",
      diff: null,
    });
    // 行头点击展开行为不受影响
    expect(container.querySelector('[class*="toolDetail"]')).toBeNull();
  });

  it("workdir 内目标点击行为不变（会话端点 + 相对路径）", () => {
    openFile.mockClear();
    const { container } = renderRow(readFileTool());

    fireEvent.click(screen.getByRole("button", { name: "src/a/b.ts" }));
    expect(openFile).toHaveBeenCalledWith({
      kind: "path",
      serverId: "srv_1",
      sessionId: "s1",
      path: "src/a/b.ts",
      workdir: "/home/u/proj",
      diff: null,
    });
    expect(container.querySelector('[class*="toolDetail"]')).toBeNull();
  });
});
