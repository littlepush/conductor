// 时间线滚动行为测试（2026-11-03 缺陷修复）：
// - 打开会话从顶部开始：贴底默认关，首帧填充（0→1 / 历史同步）不跳动；
// - 流式跟随由内容列高度变化驱动（ResizeObserver）：流式增量追加进同一节点
//   （model.applyChunk），节点数不变，依赖条目数不会触发——这是「持续输出
//   不滚动」的缺陷根因；贴底时跟随，用户上翻停住，回到底部附近恢复；
// - 新 turn 到达（追加发送 / 出队）：强制贴底并恢复跟随；
// - 发送方一次性信号（空白草稿首发跳转新会话页）：首帧填充也贴底跟随；
// - 测试数据配置（uiHints）固定 thinking 默认展开（对齐定稿图演示块），真实态默认收起。
//
// ResizeObserver 是 jsdom 缺的浏览器 API：打桩后由用例手动触发回调。
// jsdom 没有布局，scrollTop / scrollHeight / clientHeight 恒 0，在视口
// 元素上用 defineProperty 桩掉（可写几何对象模拟内容增长与用户滚动）。

import { act, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ensureTurnHistoryFor } from "../../../lib/ws/client";

// 懒加载入口打桩：用例断言「滚到哪个 turn 组就装谁的详情」
vi.mock("../../../lib/ws/client", () => ({
  ensureTurnHistoryFor: vi.fn(),
}));
const ensureTurnHistoryForMock = vi.mocked(ensureTurnHistoryFor);

import type { Job, MessageItem, Turn } from "../../../lib/api/types";
import type { ServerEntry } from "../../../lib/api/types";
import type { SessionTimeline, TurnTimeline } from "./model";
import type { UiHints } from "./store";
import { useTimelineStore } from "./store";
import { Timeline } from "./Timeline";
import { useInstanceUiStore } from "../../../stores/instanceUi";

const SERVER: ServerEntry = {
  id: "srv_local",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-11-03T10:00:00",
};

let turnSeq = 0;
function makeTurn(overrides: Partial<Turn> = {}): Turn {
  turnSeq += 1;
  return {
    turn_id: `tn_${turnSeq}`,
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
    created_at: `2026-11-03T10:0${turnSeq % 10}:00`,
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

function makeEntry(turn: Turn, messages: MessageItem[] = []): TurnTimeline {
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

function makeMessage(id: number, overrides: Partial<MessageItem> = {}): MessageItem {
  return {
    id,
    turn_id: "tn_1",
    session_id: "cs_1",
    message_id: `m_${id}`,
    role: "assistant",
    subagent: null,
    origin: "agent",
    content: [],
    text: "正文",
    synthetic_message_id: false,
    started_at: "2026-11-03T10:00:00",
    ended_at: "2026-11-03T10:00:01",
    ...overrides,
  };
}

function makeJob(overrides: Partial<Job> = {}): Job {
  return {
    job_id: "jb_1",
    turn_id: "tn_a",
    session_id: "cs_1",
    kind: "step",
    step_id: "archer",
    iteration: null,
    seq: 1,
    provider: "opencode",
    agent: null,
    conversation: null,
    status: "completed",
    exit_code: 0,
    error_code: null,
    error_message: null,
    output: null,
    usage: null,
    format_retry_count: null,
    duration_ms: 39000,
    started_at: "2026-11-03T10:00:01",
    finished_at: "2026-11-03T10:00:40",
    created_at: "2026-11-03T10:00:00",
    wait_kind: null,
    waiting_request: null,
  inputs: null,
    attempt_no: null,
    previous_job_id: null,
    ...overrides,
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

// ---------- ResizeObserver 打桩 ----------

const roObservers: { callback: ResizeObserverCallback; elements: Set<Element> }[] = [];

class ResizeObserverStub {
  callback: ResizeObserverCallback;
  elements = new Set<Element>();
  constructor(callback: ResizeObserverCallback) {
    this.callback = callback;
    roObservers.push(this);
  }
  observe(el: Element): void {
    this.elements.add(el);
  }
  unobserve(el: Element): void {
    this.elements.delete(el);
  }
  disconnect(): void {
    this.elements.clear();
  }
}

/** 触发全部观察目标的高度变化回调（模拟流式增量让内容列长高后的通知）。 */
function fireResize(): void {
  for (const observer of roObservers) {
    const targets = observer.elements.size;
    for (let i = 0; i < targets; i += 1) {
      observer.callback([], observer as unknown as ResizeObserver);
    }
  }
}

// ---------- IntersectionObserver 打桩（视口懒加载） ----------

interface IOStub {
  callback: IntersectionObserverCallback;
  elements: Set<Element>;
}

const ioObservers: IOStub[] = [];

class IntersectionObserverStub {
  callback: IntersectionObserverCallback;
  elements = new Set<Element>();
  constructor(callback: IntersectionObserverCallback) {
    this.callback = callback;
    ioObservers.push(this);
  }
  observe(el: Element): void {
    this.elements.add(el);
  }
  unobserve(el: Element): void {
    this.elements.delete(el);
  }
  disconnect(): void {
    this.elements.clear();
  }
}

/** 把全部观察目标报告为进入视口（模拟滚动让 turn 组进入预读带）。 */
function fireIntersection(): void {
  for (const observer of ioObservers) {
    const entries = [...observer.elements].map(
      (target) =>
        ({
          target,
          isIntersecting: true,
        }) as IntersectionObserverEntry,
    );
    if (entries.length > 0) {
      observer.callback(entries, observer as unknown as IntersectionObserver);
    }
  }
}

// jsdom 没有 IntersectionObserver：Timeline 的视口懒加载需要它
globalThis.IntersectionObserver =
  IntersectionObserverStub as unknown as typeof IntersectionObserver;

// ---------- 滚动几何打桩 ----------

interface ScrollGeometry {
  scrollTop: number;
  scrollHeight: number;
  clientHeight: number;
}

function stubScrollGeometry(el: HTMLElement, geometry: ScrollGeometry): void {
  for (const key of ["scrollTop", "scrollHeight", "clientHeight"] as const) {
    Object.defineProperty(el, key, {
      get: () => geometry[key],
      set: (value: number) => {
        geometry[key] = value;
      },
      configurable: true,
    });
  }
}

function renderTimeline(timeline: SessionTimeline, waitingDetailsPending = false) {
  return render(
    <Timeline
      server={SERVER}
      sessionId="cs_1"
      timeline={timeline}
      draftKey="draft"
      visible
      waitingDetailsPending={waitingDetailsPending}
      onQueueChanged={() => undefined}
      onError={() => undefined}
    />,
  );
}

it("renders a focusable wait target before job details arrive", () => {
  const { container, getByText } = renderTimeline(makeTimeline([makeEntry(makeTurn())]), true);

  expect(container.querySelector("[data-human-wait]")).toBeTruthy();
  expect(getByText("WAITING FOR DETAILS")).toBeTruthy();
});

/** 挂载并桩好视口几何，返回可操作的几何对象与视口元素。
    视口用 overlay-scroll 全局类定位——timelineWrap（按钮的相对定位容器）
    的类名含 timeline 子串，[class*="timeline"] 会先命中它。 */
function mountWithGeometry(timeline: SessionTimeline, geometry: ScrollGeometry) {
  const { container, rerender } = renderTimeline(timeline);
  const viewport = container.querySelector('[class*="overlay-scroll"]') as HTMLElement;
  stubScrollGeometry(viewport, geometry);
  return { container, viewport, rerender };
}

const EMPTY_HINTS: UiHints = {
  collapsedJobs: [],
  expandedTools: [],
  expandedThinking: [],
  menuOpen: false,
  inspectorTab: "turn",
  downloadArtifacts: [],
};

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
  roObservers.length = 0;
  turnSeq = 0;
  useTimelineStore.setState({
    sessions: {},
    hydrated: {},
    enriched: {},
    inflight: {},
    followRequests: {},
    locateRequests: {},
    uiHints: EMPTY_HINTS,
  });
  // Timeline now reads and writes instanceUi timelineScroll across mounts
  // (save on unmount + restore on remount, Issue #277 item 5); reset it
  // between tests so one test's position cannot pollute the next
  useInstanceUiStore.setState({ byKey: {} });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Timeline 滚动行为", () => {
it("视口懒加载：turn 组进入视口才装载详情（事件 / jobs），且每组只装一次", () => {
    const a = makeEntry(makeTurn({ turn_id: "tn_a" }));
    const b = makeEntry(makeTurn({ turn_id: "tn_b" }));
    // 时间线经 store 提供（与生产一致：懒加载入口从 store 取 entry）
    const timeline = makeTimeline([a, b]);
    useTimelineStore.setState({ sessions: { [`${SERVER.id}/cs_1`]: timeline } });
    renderTimeline(timeline);
    // 渲染即观察；进入视口 → 两组各触发一次懒加载入口
    fireIntersection();
    const ensured = ensureTurnHistoryForMock.mock.calls.map((call) => call[2]?.turn_id);
    expect(ensured).toContain("tn_a");
    expect(ensured).toContain("tn_b");
    // 再次触发（滚动抖动）不重复装载
    fireIntersection();
    expect(ensureTurnHistoryForMock.mock.calls.length).toBe(2);
  });

  it("首次装载贴底：turn 列表整批到达（0→N 填充）触发贴底请求并消费", () => {
    // store 侧：空时间线批量入栈 turn 帧 → followRequests 置位；consume 一次性取走
    const store = useTimelineStore.getState();
    store.ingestFrames(SERVER, "cs_1", [
      { frame: "turn", turn_id: "tn_a", turn: makeTurn({ turn_id: "tn_a" }) },
      { frame: "turn", turn_id: "tn_b", turn: makeTurn({ turn_id: "tn_b" }) },
    ]);
    const key = `${SERVER.id}/cs_1`;
    expect(useTimelineStore.getState().followRequests[key]).toBeDefined();
    // Timeline 挂载消费后清掉（一次性信号）
    renderTimeline(useTimelineStore.getState().sessions[key]);
    expect(useTimelineStore.getState().followRequests[key]).toBeUndefined();
  });

  it("remount restores the reading position: no bottom jump, restore once content is tall enough, no follow after", () => {
    // Issue #277 item 5: the mobile single instance unmounts on session
    // switch and remounts on return; the history reload (0->N fill) used
    // to overwrite the saved reading position with the bottom
    const key = `${SERVER.id}/cs_1`;
    useInstanceUiStore.getState().save(key, { timelineScroll: 180 });
    try {
      // store side: returning to the session reloads it -> follow request set
      useTimelineStore.getState().ingestFrames(SERVER, "cs_1", [
        { frame: "turn", turn_id: "tn_a", turn: makeTurn({ turn_id: "tn_a" }) },
      ]);
      // at remount the viewport is still empty (history not read back yet,
      // scrollHeight == clientHeight)
      const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 400, clientHeight: 400 };
      mountWithGeometry(useTimelineStore.getState().sessions[key], geometry);
      // the follow request is consumed without jumping to the bottom (a
      // session with a saved reading position is not treated as a first open)
      expect(useTimelineStore.getState().followRequests[key]).toBeUndefined();
      // history read back: once the content grows the position lands on the
      // saved value (not the bottom 600)
      geometry.scrollHeight = 1000;
      fireResize();
      expect(geometry.scrollTop).toBe(180);
      // no bottom-sticking after the restore: further content growth must
      // not pull the reading position back to the bottom
      geometry.scrollHeight = 1400;
      fireResize();
      expect(geometry.scrollTop).toBe(180);
    } finally {
      useInstanceUiStore.getState().clear(key);
    }
  });

  it("打开会话从顶部开始：首帧填充不跳，未贴底时高度增长不跟随", () => {
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 600, clientHeight: 400 };
    mountWithGeometry(makeTimeline([makeEntry(makeTurn())]), geometry);
    // 用户没有滚动过（贴底默认关）：内容长高也不跟随（停在顶部）
    geometry.scrollHeight = 900;
    fireResize();
    expect(geometry.scrollTop).toBe(0);
  });

  it("贴底时内容高度增长跟随到底（流式增量追加同一节点也要滚）", () => {
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 600, clientHeight: 400 };
    const { viewport } = mountWithGeometry(makeTimeline([makeEntry(makeTurn())]), geometry);
    // 用户在底部（600-200-400=0 < 40）：滚动事件置位贴底
    geometry.scrollTop = 200;
    fireEvent.scroll(viewport);
    // 流式增量：内容长高 200，ResizeObserver 跟随
    geometry.scrollHeight = 800;
    fireResize();
    expect(geometry.scrollTop).toBe(800);
  });

  it("用户上翻停住跟随，回到底部附近恢复", () => {
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 600, clientHeight: 400 };
    const { viewport } = mountWithGeometry(makeTimeline([makeEntry(makeTurn())]), geometry);
    geometry.scrollTop = 200;
    fireEvent.scroll(viewport);
    // 上翻到 100（距底 100 ≥ 40）：贴底断开，高度增长不跟随
    geometry.scrollTop = 100;
    fireEvent.scroll(viewport);
    geometry.scrollHeight = 900;
    fireResize();
    expect(geometry.scrollTop).toBe(100);
    // 主动滚回底部附近（距底 5 < 40）：恢复跟随
    geometry.scrollTop = 495;
    fireEvent.scroll(viewport);
    geometry.scrollHeight = 1100;
    fireResize();
    expect(geometry.scrollTop).toBe(1100);
  });

  it("新 turn 到达（追加发送 / 出队）强制贴底并恢复跟随", () => {
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 600, clientHeight: 400 };
    const one = makeTimeline([makeEntry(makeTurn())]);
    const { viewport, rerender } = mountWithGeometry(one, geometry);
    // 用户正在回看历史（距底 150）：新 turn 到达也要跳底
    geometry.scrollTop = 50;
    fireEvent.scroll(viewport);
    const two = makeTimeline([makeEntry(makeTurn({ turn_id: "tn_old" })), makeEntry(makeTurn())]);
    rerender(
      <Timeline
        server={SERVER}
        sessionId="cs_1"
        timeline={two}
        draftKey="draft"
        visible
        onQueueChanged={() => undefined}
        onError={() => undefined}
      />,
    );
    expect(geometry.scrollTop).toBe(geometry.scrollHeight);
    // 强制贴底后流式增量继续跟随
    geometry.scrollHeight = 1200;
    fireResize();
    expect(geometry.scrollTop).toBe(1200);
  });

  it("发送方一次性信号：空白草稿首发的首帧填充也贴底跟随", () => {
    useTimelineStore.getState().requestFollow("srv_local", "cs_1");
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 0, clientHeight: 400 };
    // 新会话实例挂载：时间线还空着（首帧未到），挂载时消费信号置位贴底
    mountWithGeometry({ turns: {}, order: [], queue: [] }, geometry);
    // 首帧填充（0→1 turn，填充场景不跳）后内容长高，ResizeObserver 跟随
    geometry.scrollHeight = 500;
    fireResize();
    expect(geometry.scrollTop).toBe(500);
    // 信号一次性：残留请求已消费，其他会话不受影响
    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_1")).toBe(false);
  });

  it("测试数据配置固定 thinking 默认展开；真实态（无配置）默认收起", () => {
    const entry = makeEntry(makeTurn(), [
      makeMessage(5, { role: "reasoning", text: "推理正文", started_at: "2026-11-03T10:00:00", ended_at: "2026-11-03T10:00:06" }),
    ]);
    // 真实态：hints 空 → 收起
    const first = renderTimeline(makeTimeline([entry]));
    expect(first.container.querySelector('[class*="thinkingBody"]')).toBeNull();
    first.unmount();
    // 测试数据：expandedThinking 按节点键（m<消息id>）固定展开
    useTimelineStore.setState({ uiHints: { ...EMPTY_HINTS, expandedThinking: ["m5"] } });
    const second = renderTimeline(makeTimeline([entry]));
    expect(second.container.querySelector('[class*="thinkingBody"]')).not.toBeNull();
  });

  it("排队区固定在滚动视口之外（不随消息流滚动，S2 定稿图输入区上方独立队列）", () => {
    const entry = makeEntry(makeTurn());
    const withQueue: SessionTimeline = {
      ...makeTimeline([entry]),
      queue: [
        {
          queue_id: "qu_1",
          session_id: "cs_1",
          created_at: "2026-11-03T10:00:00",
          provider: "opencode",
          agent: null,
          thought_level: null,
          model: null,
          workdir: "/repo",
          prompt: [{ type: "text", text: "排队的消息" }],
          conductor_template: null,
          preferred: false,
        },
      ],
    };
    const { container } = renderTimeline(withQueue);
    const viewport = container.querySelector('[class*="overlay-scroll"]');
    const queueSection = container.querySelector('[class*="queueSection"], [class*="section"]');
    expect(queueSection).not.toBeNull();
    // 队列是视口的兄弟节点（固定条），不在滚动内容列内
    expect(viewport?.contains(queueSection as Node)).toBe(false);
  });
});

describe("Timeline 回到底部浮动按钮（2026-11-07 用户反馈）", () => {
  const findButton = (container: HTMLElement) => container.querySelector('[class*="scrollToBottom"]');

  /** jsdom 无布局：挂载时几何 stub 还没打上（全 0 视为贴底），打桩后补一次
      滚动事件让显隐状态与 stub 几何对齐（真实浏览器里首帧 layoutEffect
      读到真实布局，无需这一步）。 */
  function mountButtonCase(geometry: ScrollGeometry) {
    const mounted = mountWithGeometry(makeTimeline([makeEntry(makeTurn())]), geometry);
    fireEvent.scroll(mounted.viewport);
    return mounted;
  }

  it("距底 ≥40px 显示（打开会话从顶部开始 → 按钮可见），滚近底部隐藏", () => {
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 1000, clientHeight: 300 };
    const { container, viewport } = mountButtonCase(geometry);
    // 距底 700 ≥ 40：按钮可见
    expect(findButton(container)).not.toBeNull();
    expect(findButton(container)?.className).not.toContain("Hidden");
    // 滚动跨越阈值（距底 5 < 40）：隐藏
    geometry.scrollTop = 695;
    fireEvent.scroll(viewport);
    expect(findButton(container)?.className).toContain("Hidden");
    // 滚回离开底部（距底 200 ≥ 40）：重新显示
    geometry.scrollTop = 500;
    fireEvent.scroll(viewport);
    expect(findButton(container)?.className).not.toContain("Hidden");
  });

  it("贴底时不显示（scrollHeight == scrollTop + clientHeight）", () => {
    const geometry: ScrollGeometry = { scrollTop: 700, scrollHeight: 1000, clientHeight: 300 };
    const { container } = mountButtonCase(geometry);
    expect(findButton(container)?.className).toContain("Hidden");
  });

  it("空时间线不显示（scrollHeight == clientHeight，距底为 0）", () => {
    const { container } = mountWithGeometry({ turns: {}, order: [], queue: [] }, {
      scrollTop: 0,
      scrollHeight: 0,
      clientHeight: 400,
    });
    fireEvent.scroll(container.querySelector('[class*="overlay-scroll"]') as HTMLElement);
    expect(findButton(container)?.className).toContain("Hidden");
  });

  it("点击平滑滚到内容末尾（回底并恢复贴底跟随的入口）", () => {
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 1000, clientHeight: 300 };
    const { container, viewport } = mountButtonCase(geometry);
    const scrollTo = vi.fn();
    viewport.scrollTo = scrollTo;
    fireEvent.click(findButton(container) as Element);
    expect(scrollTo).toHaveBeenCalledWith({ top: 1000, behavior: "smooth" });
  });
});

describe("Timeline 消费右栏定位请求（locateRequests 一次性通道）", () => {
  beforeEach(() => {
    // 消费端会预装载目标 turn 详情（hydrateTurn → REST），桩掉 fetch 返回空列表
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({ items: [] }) })));
  });

  it("turn 定位：实例内查询目标 turn 组，顶部对齐滚动（block:\"start\"）", async () => {
    const a = makeEntry(makeTurn({ turn_id: "tn_a" }));
    const timeline = makeTimeline([a]);
    useTimelineStore.setState({ sessions: { "srv_local/cs_1": timeline } });
    const { container } = mountWithGeometry(timeline, { scrollTop: 0, scrollHeight: 1000, clientHeight: 300 });
    const section = container.querySelector('[data-turn-id="tn_a"]') as HTMLElement;
    const scrollIntoView = vi.fn();
    section.scrollIntoView = scrollIntoView;
    act(() => {
      useTimelineStore.getState().requestLocate("srv_local", "cs_1", "turn", "tn_a");
    });
    await act(async () => {
      await new Promise((resolve) => requestAnimationFrame(resolve));
    });
    expect(scrollIntoView).toHaveBeenCalledWith({ behavior: "smooth", block: "start" });
    // 一次性：请求已消费
    expect(useTimelineStore.getState().locateRequests["srv_local/cs_1"]).toBeUndefined();
  });

  it("job 定位：查询 job 分段头，居中滚动（既有口径不变）", async () => {
    // 多 job 轮次才渲染分段头（决策 D5）；空分段（无节点且已终态）不渲染，
    // 用 running 状态保住分段头行
    const a = makeEntry(makeTurn({ turn_id: "tn_a" }));
    a.jobs = [
      makeJob({ job_id: "jb_1", seq: 1, status: "running", started_at: "2026-11-03T10:00:01", finished_at: null }),
      makeJob({ job_id: "jb_2", seq: 2, status: "running", started_at: "2026-11-03T10:00:41", finished_at: null }),
    ];
    const timeline = makeTimeline([a]);
    useTimelineStore.setState({ sessions: { "srv_local/cs_1": timeline } });
    const { container } = mountWithGeometry(timeline, { scrollTop: 0, scrollHeight: 1000, clientHeight: 300 });
    const jobHeader = container.querySelector('[data-job-id="jb_1"]') as HTMLElement;
    expect(jobHeader).not.toBeNull();
    const scrollIntoView = vi.fn();
    jobHeader.scrollIntoView = scrollIntoView;
    act(() => {
      useTimelineStore.getState().requestLocate("srv_local", "cs_1", "job", "jb_1");
    });
    await act(async () => {
      await new Promise((resolve) => requestAnimationFrame(resolve));
    });
    expect(scrollIntoView).toHaveBeenCalledWith({ behavior: "smooth", block: "center" });
  });

  it("隐藏实例（visible=false）不消费定位请求", () => {
    const a = makeEntry(makeTurn({ turn_id: "tn_a" }));
    const timeline = makeTimeline([a]);
    useTimelineStore.setState({ sessions: { "srv_local/cs_1": timeline } });
    render(
      <Timeline
        server={SERVER}
        sessionId="cs_1"
        timeline={timeline}
        draftKey="draft"
        visible={false}
        onQueueChanged={() => undefined}
        onError={() => undefined}
      />,
    );
    act(() => {
      useTimelineStore.getState().requestLocate("srv_local", "cs_1", "turn", "tn_a");
    });
    // visible=false 时 effect 直接 return：请求保留不消费（隐藏实例没有可滚的视口）
    expect(useTimelineStore.getState().locateRequests["srv_local/cs_1"]).toBeDefined();
  });
});
