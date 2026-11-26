



import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ToolCall } from "../../../lib/api/types";

const openFile = vi.fn();

vi.mock("../../../stores/fileViewer", async (importOriginal) => {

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

describe("documented behavior", () => {
  it("file path only open file", () => {
    const { container } = renderRow(readFileTool());
    expect(container.querySelector('[class*="toolDetail"]')).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "src/a/b.ts" }));
    expect(openFile).toHaveBeenCalledTimes(1);
    expect(container.querySelector('[class*="toolDetail"]')).toBeNull();
  });

  it("handles the documented case", () => {
    const { container } = renderRow(readFileTool());
    const spacer = container.querySelector('[class*="toolRowSpacer"]')!;
    expect(spacer).not.toBeNull();

    fireEvent.click(spacer);
    expect(openFile).not.toHaveBeenCalled();
    expect(container.querySelector('[class*="toolDetail"]')).not.toBeNull();
  });

  it("path after, path only open file", () => {
    const { container } = renderRow(readFileTool());
    fireEvent.click(container.querySelector('[class*="toolRowSpacer"]')!);
    expect(container.querySelector('[class*="toolDetail"]')).not.toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "src/a/b.ts" }));
    expect(openFile).toHaveBeenCalledTimes(1);
    expect(container.querySelector('[class*="toolDetail"]')).not.toBeNull();
  });

  it("content 600 + ()", () => {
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

describe("ToolCallRow name/title render (2026-11-06 user river:kimi same, duplicate show)", () => {
  function otherTool(overrides: Partial<ToolCall> = {}): ToolCall {
    return {
      ...readFileTool(),
      action: "other",
      targets: [],
      raw: null,
      ...overrides,
    };
  }

  it("name and title same when title set empty, only (flex when/pine)", () => {
    const { container } = renderRow(
      otherTool({ name: "Invoke skill glab-cli", title: "Invoke skill glab-cli" }),
    );
    expect(container.querySelector('[class*="toolName"]')?.textContent).toBe("Invoke skill glab-cli");

    expect(container.querySelector('[class*="toolTitle"]')).not.toBeNull();
    expect(container.querySelector('[class*="toolTitle"]')?.textContent).toBe("");
  });

  it("name and title different when", () => {
    const { container } = renderRow(otherTool({ name: "Bash", title: "ls -la" }));
    expect(container.querySelector('[class*="toolName"]')?.textContent).toBe("Bash");
    expect(container.querySelector('[class*="toolTitle"]')?.textContent).toBe("ls -la");
  });
});

describe("ToolCallRow (2026-11-04 user river:id / start / duration tooltip)", () => {
  it("hovered 1.5s content contain id / started / duration", () => {
    vi.useFakeTimers();
    const { container } = renderRow(readFileTool());
    const trigger = container.querySelector('[class*="toolRow"]')!.parentElement!;

    expect(container.querySelector('[role="tooltip"]')).toBeNull();


    fireEvent.mouseOver(trigger);
    act(() => {
      vi.advanceTimersByTime(1400);
    });

    expect(container.querySelector('[role="tooltip"]')).toBeNull();
    act(() => {
      vi.advanceTimersByTime(200);
    });
    const tip = container.querySelector('[role="tooltip"]')!;
    expect(tip.textContent).toContain("tc1");


    const started = new Date("2026-01-01T00:00:00Z");
    const p2 = (n: number) => String(n).padStart(2, "0");
    const startedText = `${started.getFullYear()}-${p2(started.getMonth() + 1)}-${p2(started.getDate())} ${p2(started.getHours())}:${p2(started.getMinutes())}:${p2(started.getSeconds())}`;
    expect(tip.textContent).toContain(startedText);
    expect(tip.textContent).toContain("1.0s");

    fireEvent.mouseOut(trigger);
    expect(container.querySelector('[role="tooltip"]')).toBeNull();
    vi.useRealTimers();
  });

  it("(without ended_at)duration show running…", () => {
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

describe("ToolCallRow Bash (2026-11-04 user river:bash)", () => {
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

  it("without file target when, title", () => {
    const { container } = renderRow(bashTool());
    const title = container.querySelector('[class*="toolTitle"]')!;
    expect(title.textContent).toContain('grep -rn "def main" src/');


    expect(title.getAttribute("title")).toBeNull();
  });

  it("only (heredoc / python -c of after)", () => {
    const tool = bashTool({
      raw: { rawInput: { command: "python3 - <<'PY'\nimport json\ndata = json.load(open('x'))\nPY" } },
    });
    const { container } = renderRow(tool);
    const title = container.querySelector('[class*="toolTitle"]')!;
    expect(title.textContent).toContain("python3 - <<'PY'");
    expect(title.textContent).not.toContain("json.load");
  });

  it("raw without when fall back tool.title;title and name() same when", () => {
    const { container } = renderRow(bashTool({ raw: null, title: "Bash" }));

    expect(container.querySelector('[class*="toolName"]')!.textContent).toBe("Bash");
    expect(container.querySelector('[class*="toolTitle"]')!.textContent).toBe("");
  });

  it("with file (write_file file link)", () => {
    const tool = bashTool({
      action: "write_file",
      targets: ["/home/u/proj/out.txt"],
      raw: { rawInput: { command: "cat a.md > out.txt" } },
    });
    const { container } = renderRow(tool);
    expect(container.querySelector('[class*="toolFileLink"]')!.textContent).toContain("out.txt");
    expect(container.querySelector('[class*="toolTitle"]')).toBeNull();
  });

  it("targets(2>/dev/null wait)", () => {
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

describe("isPlausibleFilePath (targets)", () => {
  it("contain shell / URL / / /dev/null of targets file path", async () => {
    const { isPlausibleFilePath } = await import("./model");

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

    expect(isPlausibleFilePath("/ws/src/a/b.ts")).toBe(true);
    expect(isPlausibleFilePath("musical/frontend/rows.test.tsx")).toBe(true);
    expect(isPlausibleFilePath("/ws/frontend/naïve.tsx")).toBe(true);
    expect(isPlausibleFilePath("out.json")).toBe(true);
  });
});

describe("ThinkingBlock default state", () => {
  it("default collapse: do not render body, with", () => {
    const { container } = render(<ThinkingBlock text="shore linden fir sage body" durationSec={4.1} live={false} />);
    expect(container.querySelector('[class*="thinkingBody"]')).toBeNull();

    const row = container.querySelector('[class*="thinkingRow"]') as HTMLElement;
    expect(row.title).toBe("Click to expand");
    expect(row.querySelector('[class*="thinkingSpacer"]')).not.toBeNull();
  });

  it("handles the documented case", () => {
    const { container } = render(<ThinkingBlock text="shore linden fir sage body" durationSec={4.1} live={false} />);
    const row = container.querySelector('[class*="thinkingRow"]')!;
    fireEvent.click(row);
    expect(container.querySelector('[class*="thinkingBody"]')).not.toBeNull();
    expect(screen.getByText(/shore linden fir sage body/)).toBeTruthy();
    fireEvent.click(row);
    expect(container.querySelector('[class*="thinkingBody"]')).toBeNull();
  });

  it("defaultOpen = true default expand (fixture)", () => {
    const { container } = render(
      <ThinkingBlock text="shore linden fir sage body" durationSec={6.8} live={false} defaultOpen />,
    );
    expect(container.querySelector('[class*="thinkingBody"]')).not.toBeNull();
    expect((container.querySelector('[class*="thinkingRow"]') as HTMLElement).title).toBe("Click to collapse");
  });

  it("persistKey same preserve user under state ()", () => {

    const first = render(
      <ThinkingBlock text="shore linden fir sage body" durationSec={null} live persistKey={"m_x\u0000reasoning\u0000"} />,
    );
    expect(first.container.querySelector('[class*="thinkingBody"]')).toBeNull();
    fireEvent.click(first.container.querySelector('[class*="thinkingRow"]')!);
    expect(first.container.querySelector('[class*="thinkingBody"]')).not.toBeNull();
    first.unmount();

    const second = render(
      <ThinkingBlock text="shore linden fir sage body" durationSec={6.8} live={false} persistKey={"m_x\u0000reasoning\u0000"} />,
    );
    expect(second.container.querySelector('[class*="thinkingBody"]')).not.toBeNull();
    second.unmount();

    const third = render(<ThinkingBlock text="plum vale frost marsh" durationSec={6.8} live={false} />);
    expect(third.container.querySelector('[class*="thinkingBody"]')).toBeNull();
  });
});



describe("documented behavior", () => {
  it("directory open (without session)", () => {
    openFile.mockClear();
    const tool = readFileTool();
    tool.targets = ["/Users/me/.agents/tmp/mock/shots/a.png"];
    const { container } = renderRow(tool);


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

    expect(container.querySelector('[class*="toolDetail"]')).toBeNull();
  });

  it("workdir (session endpoint + relative path)", () => {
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
