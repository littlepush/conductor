// 时间线渲染隔离回归测试（2026-11-09 Issue #86 性能项）：
// - 任何增量 chunk 只应重渲染发生变化的 turn：未变化 turn 的 Markdown 不重新
//   执行（react-markdown 全量重新解析是最贵的隐藏成本）；
// - 流式 turn 内未变化的行（已闭合消息）同样跳过，只有文本变化的行重渲染；
// - memo 包装是隔离的前提，导出组件逐一断言 memo 类型。
//
// react-markdown 换成计数桩：Markdown 每次重渲染（= 一次全量重新解析）计数
// +1，桩渲染为 null（计数与解析成本才是被测对象，渲染产物由其余测试覆盖）。

import { act, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import React from "react";

// 计数桩需要 createElement：通过全局引用交给 mock 工厂（工厂内不能直接闭包
// 测试模块的导入绑定）
(globalThis as { __probe_react__?: typeof React }).__probe_react__ = React;

// vi.hoisted 让计数器在 mock 工厂执行前就存在（工厂在模块导入期运行）
const { state } = vi.hoisted(() => ({ state: { markdownRenders: 0 } }));
vi.mock("react-markdown", () => ({
  default: () => {
    state.markdownRenders += 1;
    const React = (globalThis as { __probe_react__?: typeof import("react") }).__probe_react__;
    if (React) {
      return React.createElement("div", { "data-probe": state.markdownRenders });
    }
    return null;
  },
}));

// jsdom 缺 ResizeObserver / IntersectionObserver：Timeline 的贴底跟随与视口
// 懒加载需要，桩成空实现（与 Timeline.test.tsx 同一口径，不触发回调）
class ObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.IntersectionObserver = ObserverStub as unknown as typeof IntersectionObserver;
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  },
);

import type { ServerEntry } from "../../../lib/api/types";
import type { Job, MessageItem, Turn } from "../../../lib/api/types";
import type { SessionTimeline, TurnTimeline } from "./model";
import { Markdown } from "../../../components/Markdown";
import { AssistantProse, ThinkingBlock } from "./rows";
import { Timeline } from "./Timeline";

const SERVER: ServerEntry = {
  id: "srv_local",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-11-09T10:00:00",
};

function makeTurn(overrides: Partial<Turn>): Turn {
  return {
    turn_id: "tn_x",
    session_id: "cs_1",
    provider: "opencode",
    agent: null,
    thought_level: null,
    model: null,
    workdir: "/repo",
    status: "completed",
    stop_reason: null,
    exit_code: 0,
    baton_instance: null,
    baton_version: null,
    agent_session_id: null,
    error_code: null,
    error_message: null,
    created_at: "2026-11-09T10:00:00",
    started_at: null,
    finished_at: null,
    duration_ms: null,
    usage: null,
    prompt_summary: null,
    open_tool_calls: null,
    mode: "",
    template_name: null,
    template_version: null,
    response: null,
    resumed_from: null,
    wait_kind: null,
    waiting_request: null,
    steps_total: 1,
    ...overrides,
  };
}

function makeMessage(id: number, turnId: string, text: string): MessageItem {
  return {
    id,
    turn_id: turnId,
    session_id: "cs_1",
    message_id: `m_${id}`,
    role: "assistant",
    subagent: null,
    origin: "agent",
    content: [],
    text,
    synthetic_message_id: false,
    started_at: "2026-11-09T10:00:00",
    ended_at: "2026-11-09T10:00:01",
  };
}

function makeEntry(turn: Turn, messages: MessageItem[]): TurnTimeline {
  return {
    turn,
    jobs: [] as Job[],
    messages,
    toolCalls: [],
    live: {},
    humanRequestId: null,
    humanRequests: [],
    usage: [],
    artifacts: null,
    transitions: null,
    collapsed: false,
  };
}

function makeTimeline(entries: TurnTimeline[]): SessionTimeline {
  const turns: Record<string, TurnTimeline> = {};
  const order: string[] = [];
  for (const entry of entries) {
    turns[entry.turn.turn_id] = entry;
    order.push(entry.turn.turn_id);
  }
  return { turns, order, queue: [] };
}

// memo 包装是隔离的前提：导出组件逐一断言 memo 类型（react.memo 内部标记）
describe("渲染隔离前提：导出组件已 memo 包装", () => {
  it("Markdown / ThinkingBlock / AssistantProse 都是 memo 组件", () => {
    const memoType = Symbol.for("react.memo");
    for (const component of [Markdown, ThinkingBlock, AssistantProse]) {
      expect((component as unknown as { $$typeof: symbol }).$$typeof).toBe(memoType);
    }
  });
});

describe("时间线渲染隔离", () => {
  it("增量只重渲染变化的 turn：未变化 turn 的 Markdown 不重新执行", () => {
    // turn A：completed + 两条已闭合消息；turn B：running + 一条流式消息
    const entryA = makeEntry(
      makeTurn({ turn_id: "tn_a", status: "completed" }),
      [makeMessage(1, "tn_a", "A 的第一段正文"), makeMessage(2, "tn_a", "A 的第二段正文")],
    );
    const entryB = makeEntry(makeTurn({ turn_id: "tn_b", status: "running" }), []);
    entryB.live = {
      "m_live_b/assistant/null": {
        messageId: "m_live_b",
        role: "assistant",
        subagent: null,
        text: "B 的流式正文",
        startedAt: "2026-11-09T10:00:02",
        appliedEventIds: { ev_1: true },
      },
    };
    const view = render(<Timeline server={SERVER} sessionId="cs_1" timeline={makeTimeline([entryA, entryB])} draftKey="draft" visible onQueueChanged={() => undefined} onError={() => undefined} />);
    // 首帧：A 两条 + B 一条流式 = 3 次 Markdown 渲染
    expect(state.markdownRenders).toBe(3);

    // 模拟一个增量 chunk：只有 turn B 的 entry 被替换（live 文本增长），
    // turn A 的 entry 引用保持不变——这正是时间线 store 的不可变更新方式
    const grownEntryB = {
      ...entryB,
      live: {
        "m_live_b/assistant/null": {
          messageId: "m_live_b",
          role: "assistant",
          subagent: null,
          text: "B 的流式正文又长了一段",
          startedAt: "2026-11-09T10:00:02",
          appliedEventIds: { ev_1: true, ev_2: true },
        },
      },
    };
    act(() => {
      view.rerender(
        <Timeline
          server={SERVER}
          sessionId="cs_1"
          timeline={makeTimeline([entryA, grownEntryB as TurnTimeline])}
          draftKey="draft"
          visible
          onQueueChanged={() => undefined}
          onError={() => undefined}
        />,
      );
    });
    // 只有 B 的流式消息重渲染：A 的两条消息零重解析
    expect(state.markdownRenders).toBe(4);
    view.unmount();
  });

  it("流式 turn 内未变化的行跳过：只有文本变化的行重渲染", () => {
    // turn B：一条已闭合消息 + 一条流式消息。实例键 / 消息 id 与上一用例完全
    // 隔离（store 是模块级全局的，键相同会跨用例串状态）
    const entryB = makeEntry(makeTurn({ turn_id: "tn_b2", status: "running" }), [
      makeMessage(3, "tn_b2", "B 已闭合的正文"),
    ]);
    entryB.live = {
      "m_live_b2/assistant/null": {
        messageId: "m_live_b2",
        role: "assistant",
        subagent: null,
        text: "B 的流式正文",
        startedAt: "2026-11-09T10:00:02",
        appliedEventIds: { ev_1: true },
      },
    };
    // 计数器跨用例共享，用相对增量断言；基线取在渲染前
    const baseline = state.markdownRenders;
    const view = render(<Timeline server={SERVER} sessionId="cs_2" timeline={makeTimeline([entryB])} draftKey="draft" visible onQueueChanged={() => undefined} onError={() => undefined} />);
    // 首帧：已闭合 + 流式 = 2 次
    expect(state.markdownRenders - baseline).toBe(2);

    const grownEntryB = {
      ...entryB,
      live: {
        "m_live_b2/assistant/null": {
          messageId: "m_live_b2",
          role: "assistant",
          subagent: null,
          text: "B 的流式正文又长了一段",
          startedAt: "2026-11-09T10:00:02",
          appliedEventIds: { ev_1: true, ev_2: true },
        },
      },
    };
    act(() => {
      view.rerender(
        <Timeline
          server={SERVER}
          sessionId="cs_2"
          timeline={makeTimeline([grownEntryB as TurnTimeline])}
          draftKey="draft"
          visible
          onQueueChanged={() => undefined}
          onError={() => undefined}
        />,
      );
    });
    // 只有流式那条重渲染（AssistantProse memo 拦住已闭合消息的重新解析）
    expect(state.markdownRenders).toBe(baseline + 3);
    view.unmount();
  });
});
