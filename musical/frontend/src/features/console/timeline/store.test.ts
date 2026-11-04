// 时间线 store 的选中态（selection）单元测试：
// - seedSession 显式选中最新 turn（fixture 确定性，防同 key 旧选中残留）；
// - selectTurn 记录点击的 turn（右栏 TURN / FILES 随之切换）；
// - ingestFrame 新 turn 到达的跟随规则：未选或选中原最新 → 跟随新 turn，
//   用户特意回看历史 turn → 不打断；
// - resetSession 连选中态一起丢弃。

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Job, Turn } from "../../../lib/api/types";
import type { ServerEntry } from "../../../lib/api/types";
import type { TurnTimeline } from "./model";
import { useTimelineStore } from "./store";

const SERVER: ServerEntry = {
  id: "srv_local",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-10-27T10:00:00",
};

let seq = 0;
function makeTurn(overrides: Partial<Turn> = {}): Turn {
  seq += 1;
  return {
    turn_id: `tn_${seq}`,
    session_id: "cs_1",
    provider: "opencode",
    agent: null,
    thought_level: null,
    model: null,
    workdir: "/repo",
    status: "running",
    stop_reason: null,
    exit_code: null,
    baton_instance: null,
    baton_version: null,
    agent_session_id: null,
    error_code: null,
    error_message: null,
    created_at: `2026-10-25T14:0${seq % 10}:00`,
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

function makeEntry(turn: Turn): TurnTimeline {
  return {
    turn,
    jobs: [] as Job[],
    messages: [],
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

beforeEach(() => {
  // hydrateTurn 会异步拉 jobs / tool_calls；测试里桩掉 fetch 返回空列表
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({ items: [] }) })));
});

afterEach(() => {
  vi.unstubAllGlobals();
  useTimelineStore.setState({
    sessions: {},
    selection: {},
    hydrated: {},
    inflight: {},
    enriched: {},
    followRequests: {},
  });
});

describe("timeline store selection", () => {
  it("seedSession 显式选中最新 turn", () => {
    const older = makeEntry(makeTurn({ turn_id: "tn_old", created_at: "2026-10-25T14:00:00" }));
    const newer = makeEntry(makeTurn({ turn_id: "tn_new", created_at: "2026-10-25T14:01:00" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [older, newer], []);
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_new");
  });

  it("selectTurn 记录点击的 turn", () => {
    const older = makeEntry(makeTurn({ turn_id: "tn_old", created_at: "2026-10-25T14:00:00" }));
    const newer = makeEntry(makeTurn({ turn_id: "tn_new", created_at: "2026-10-25T14:01:00" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [older, newer], []);
    useTimelineStore.getState().selectTurn("srv_local", "cs_1", "tn_old");
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_old");
  });

  it("未显式选择时新 turn 到达 → 跟随最新", () => {
    const first = makeEntry(makeTurn({ turn_id: "tn_1", created_at: "2026-10-25T14:00:00" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [first], []);
    useTimelineStore.setState({ selection: {} });
    const second = makeTurn({ turn_id: "tn_2", created_at: "2026-10-25T14:02:00" });
    useTimelineStore.getState().ingestFrame(SERVER, "cs_1", { frame: "turn", turn_id: "tn_2", turn: second });
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_2");
  });

  it("选中原最新 turn 时新 turn 到达 → 跟随最新", () => {
    const first = makeEntry(makeTurn({ turn_id: "tn_1", created_at: "2026-10-25T14:00:00" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [first], []);
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_1");
    const second = makeTurn({ turn_id: "tn_2", created_at: "2026-10-25T14:02:00" });
    useTimelineStore.getState().ingestFrame(SERVER, "cs_1", { frame: "turn", turn_id: "tn_2", turn: second });
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_2");
  });

  it("回看历史 turn 时新 turn 到达 → 不打断用户选择", () => {
    const older = makeEntry(makeTurn({ turn_id: "tn_old", created_at: "2026-10-25T14:00:00" }));
    const newer = makeEntry(makeTurn({ turn_id: "tn_new", created_at: "2026-10-25T14:01:00" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [older, newer], []);
    useTimelineStore.getState().selectTurn("srv_local", "cs_1", "tn_old");
    const third = makeTurn({ turn_id: "tn_3", created_at: "2026-10-25T14:03:00" });
    useTimelineStore.getState().ingestFrame(SERVER, "cs_1", { frame: "turn", turn_id: "tn_3", turn: third });
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_old");
  });

  it("resetSession 连选中态一起丢弃", () => {
    const first = makeEntry(makeTurn({ turn_id: "tn_1" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [first], []);
    useTimelineStore.getState().resetSession("srv_local", "cs_1");
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBeUndefined();
  });

  it("resetSession 一并清同会话的 hydrated / enriched / inflight 补拉缓存（hugo 复现：重开会话 JOBS 为空）", () => {
    const first = makeEntry(makeTurn({ turn_id: "tn_1" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [first], []);
    // 模拟该会话两个 turn 已补拉 / 在拉，另一个会话的缓存不受影响
    useTimelineStore.setState({
      hydrated: { "srv_local/cs_1/tn_1": true, "srv_local/cs_1/tn_2": true, "srv_local/cs_9/tn_x": true },
      enriched: { "srv_local/cs_1/tn_1": true },
      inflight: { "srv_local/cs_1/tn_2": true },
    });
    useTimelineStore.getState().resetSession("srv_local", "cs_1");
    expect(useTimelineStore.getState().hydrated).toEqual({ "srv_local/cs_9/tn_x": true });
    expect(useTimelineStore.getState().enriched).toEqual({});
    expect(useTimelineStore.getState().inflight).toEqual({});
    // 重开后 hydrateTurn 不再被缓存挡下（inflight 复位，可重新触发补拉）
    expect(useTimelineStore.getState().inflight["srv_local/cs_1/tn_1"]).toBeUndefined();
  });
});

describe("timeline store 贴底跟随请求", () => {
  it("requestFollow → consumeFollowRequest 命中并清除（一次性）", () => {
    useTimelineStore.getState().requestFollow("srv_local", "cs_new");
    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_new")).toBe(true);
    // 第二次消费：请求已清，返回 false
    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_new")).toBe(false);
  });

  it("过期的请求消费返回 false（防导航失败后残留影响同 key 的后续打开）", () => {
    useTimelineStore.getState().requestFollow("srv_local", "cs_new");
    // 时间戳拨回 11 秒前（TTL 10 秒）
    const stale = { ...useTimelineStore.getState().followRequests };
    for (const key of Object.keys(stale)) {
      stale[key] -= 11_000;
    }
    useTimelineStore.setState({ followRequests: stale });
    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_new")).toBe(false);
  });

  it("不同会话的请求互不影响", () => {
    useTimelineStore.getState().requestFollow("srv_local", "cs_a");
    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_b")).toBe(false);
    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_a")).toBe(true);
  });

  it("resetSession 一并清除该会话的贴底请求", () => {
    useTimelineStore.getState().requestFollow("srv_local", "cs_new");
    useTimelineStore.getState().resetSession("srv_local", "cs_new");
    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_new")).toBe(false);
  });
});
