// S2 侧栏会话条目的状态圆点映射（sessionStatus.ts）。

import { describe, expect, it } from "vitest";

import type { SessionItem, Turn } from "../../lib/api/types";
import { sessionDot, sessionMetaFirstLabel } from "./sessionStatus";
import { shortId, turnStatusRender } from "./SessionHeader";

function makeSession(activeTurn: Partial<Turn> | null): SessionItem {
  return {
    session_id: "cs_x",
    title: "t",
    default_provider: "opencode",
    default_workdir: "~/p",
    default_model: null,
    created_at: "2026-10-27T10:00:00",
    updated_at: "2026-10-27T10:00:00",
    active_turn: activeTurn ? ({ status: "running", ...activeTurn } as Turn) : null,
  };
}

/** 带服务端权威字段 last_turn_status 的会话（Issue #12 新口径）。 */
function makeSessionWithLastStatus(
  lastTurnStatus: string | null,
  activeTurn: Partial<Turn> | null = null,
): SessionItem {
  return { ...makeSession(activeTurn), last_turn_status: lastTurnStatus };
}

describe("sessionDot", () => {
  it("空白草稿 → warn（设计稿 S2.4 橙色圆点）", () => {
    expect(sessionDot(null, true)).toBe("warn");
  });

  it("在途 turn running → warn", () => {
    expect(sessionDot(makeSession({ status: "running" }), false)).toBe("warn");
  });

  it("在途 turn waiting_human → wait（橙色空心圆环 + 呼吸动画，与在途实心橙点区分）", () => {
    expect(sessionDot(makeSession({ status: "waiting_human" }), false)).toBe("wait");
  });

  it("在途快照 failed / error → err", () => {
    expect(sessionDot(makeSession({ status: "failed" }), false)).toBe("err");
    expect(sessionDot(makeSession({ status: "error" }), false)).toBe("err");
  });

  it("无在途 turn → ok", () => {
    expect(sessionDot(makeSession(null), false)).toBe("ok");
  });
});

describe("sessionDot · last_turn_status 服务端权威口径（Issue #12）", () => {
  it("最新 turn 终态 failed → err（失败回绿修复：不再因无在途推导回绿）", () => {
    expect(sessionDot(makeSessionWithLastStatus("failed"), false)).toBe("err");
  });

  it("最新 turn 终态 error / incomplete（异常收尾）→ err", () => {
    expect(sessionDot(makeSessionWithLastStatus("error"), false)).toBe("err");
    expect(sessionDot(makeSessionWithLastStatus("incomplete"), false)).toBe("err");
  });

  it("最新 turn 终态 completed → ok", () => {
    expect(sessionDot(makeSessionWithLastStatus("completed"), false)).toBe("ok");
  });

  it("最新 turn 终态 cancelled → dim（Issue #53：取消后无活动，不再亮绿）", () => {
    expect(sessionDot(makeSessionWithLastStatus("cancelled"), false)).toBe("dim");
  });

  it("最新 turn 在途 pending / running → warn，waiting_human → wait", () => {
    expect(sessionDot(makeSessionWithLastStatus("pending"), false)).toBe("warn");
    expect(sessionDot(makeSessionWithLastStatus("running"), false)).toBe("warn");
    expect(sessionDot(makeSessionWithLastStatus("waiting_human"), false)).toBe("wait");
  });

  it("waiting_human 字段（服务端等待读数）命中 → wait：等待期间 turn 行保持 running", () => {
    // 生产实证（2026-11-08）：等待中的会话 last_turn_status 仍是 running（等待是 job
    // 级状态，api.md §4.3），waiting_human 字段是等待态的服务端读数
    const waiting = { ...makeSessionWithLastStatus("running"), waiting_human: true };
    expect(sessionDot(waiting, false)).toBe("wait");
    // 老服务端口径（无 last_turn_status）：active_turn 快照 + waiting_human 字段同样命中
    const legacy = { ...makeSession({ status: "running" }), waiting_human: true };
    expect(sessionDot(legacy, false)).toBe("wait");
    // 显式 false / 缺省不命中，维持 warn
    expect(sessionDot({ ...makeSessionWithLastStatus("running"), waiting_human: false }, false)).toBe("warn");
  });

  it("waiting_human 字段不覆盖终态：failed + 陈旧标记 → err", () => {
    expect(sessionDot({ ...makeSessionWithLastStatus("failed"), waiting_human: true }, false)).toBe("err");
  });

  it("在途时与 active_turn 快照一致（双口径对齐）", () => {
    const session = makeSessionWithLastStatus("running", { status: "running" });
    expect(session.active_turn?.status).toBe("running");
    expect(sessionDot(session, false)).toBe("warn");
  });

  it("last_turn_status 优先于 active_turn：终态 failed + 在途快照缺失不回绿", () => {
    // 快照滞后场景：列表项的 active_turn 已清空、last_turn_status 仍为 failed
    const session = makeSessionWithLastStatus("failed", null);
    expect(session.active_turn).toBeNull();
    expect(sessionDot(session, false)).toBe("err");
  });

  it("无 turn 的会话（last_turn_status 为 null）→ ok", () => {
    expect(sessionDot(makeSessionWithLastStatus(null), false)).toBe("ok");
  });
});

describe("sessionDot · 未读蓝点（2026-11-06 用户需求，状态源 stores/unreadSessions.ts）", () => {
  it("未读 + 最新 turn 终态 completed → info（后台收工没看过，绿换蓝）", () => {
    expect(sessionDot(makeSessionWithLastStatus("completed"), false, true)).toBe("info");
  });

  it("未读 + 无 turn 的会话（本来是绿）→ info", () => {
    expect(sessionDot(makeSessionWithLastStatus(null), false, true)).toBe("info");
    expect(sessionDot(makeSession(null), false, true)).toBe("info");
  });

  it("未读不覆盖在途橙：running → warn", () => {
    expect(sessionDot(makeSessionWithLastStatus("running"), false, true)).toBe("warn");
  });

  it("未读不覆盖等待圆环：waiting_human → wait", () => {
    expect(sessionDot(makeSessionWithLastStatus("waiting_human"), false, true)).toBe("wait");
  });

  it("未读不覆盖失败红：failed → err", () => {
    expect(sessionDot(makeSessionWithLastStatus("failed"), false, true)).toBe("err");
  });

  it("未读不覆盖取消灰：cancelled → dim（取消是用户自己触发的动作）", () => {
    expect(sessionDot(makeSessionWithLastStatus("cancelled"), false, true)).toBe("dim");
  });

  it("已读的收工会话保持绿（unread 默认 false，旧调用不受影响）", () => {
    expect(sessionDot(makeSessionWithLastStatus("completed"), false)).toBe("ok");
  });
});

describe("sessionMetaFirstLabel · 元信息行首段（Issue #115）", () => {
  it("普通会话显示 default_provider", () => {
    expect(sessionMetaFirstLabel(makeSession(null))).toBe("opencode");
  });

  it("模板模式会话没有会话级服务商，回退到首个模板名", () => {
    // 模板模式锁死服务商选择，default_provider 恒为 null（创建请求不带 provider）
    const templateSession = { ...makeSession(null), default_provider: null, first_template_name: "Archetector" };
    expect(sessionMetaFirstLabel(templateSession)).toBe("Archetector");
  });

  it("default_provider 优先：模板会话后来发过普通 turn 也不改显示服务商", () => {
    const both = { ...makeSession(null), first_template_name: "Archetector" };
    expect(sessionMetaFirstLabel(both)).toBe("opencode");
  });

  it("纯普通 turn 会话（两者皆 null）显示「—」占位", () => {
    const plain = { ...makeSession(null), default_provider: null, first_template_name: null };
    expect(sessionMetaFirstLabel(plain)).toBe("—");
  });

  it("无元数据（侧栏没拉到条目 / 老版本 podium 无该字段）显示「—」占位", () => {
    expect(sessionMetaFirstLabel(null)).toBe("—");
    expect(sessionMetaFirstLabel(undefined)).toBe("—");
    const legacy = { ...makeSession(null), default_provider: null };
    delete (legacy as Partial<SessionItem>).first_template_name;
    expect(sessionMetaFirstLabel(legacy)).toBe("—");
  });
});

describe("会话头状态文（Issue #11：头部展示 session_id 而非 turn_id）", () => {
  it("shortId 截成前缀 + 8 位（设计稿 cs_01J9X4KM 口径）", () => {
    expect(shortId("cs_01jbj0q4wfhp4s8f6pz87jmvy3")).toBe("cs_01jbj0q4");
    expect(shortId("tn_01J9X4KM8W2H3J4K5L6M7N8")).toBe("tn_01J9X4KM");
  });

  it("状态文前缀 = session_id 短格式，不含 turn_id", () => {
    const base = makeSession({}).active_turn as Turn;
    const entry = {
      turn: {
        ...base,
        turn_id: "tn_zzzzzz999",
        status: "waiting_human",
        wait_kind: "agent_question" as const,
        started_at: "2026-10-25T14:00:00",
      },
      jobs: [],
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
    const render = turnStatusRender(entry, new Date("2026-10-25T14:01:12").getTime(), "cs_01jbj0q4wfhp4s8f6pz87jmvy3");
    expect(render?.text.startsWith("cs_01jbj0q4 · WAITING HUMAN")).toBe(true);
    expect(render?.text).not.toContain("tn_");
  });

  it("终态 turn 的状态文同样带 session_id 前缀", () => {
    const base = makeSession({}).active_turn as Turn;
    const entry = {
      turn: {
        ...base,
        turn_id: "tn_x",
        status: "completed",
        started_at: "2026-10-25T14:00:00",
        finished_at: "2026-10-25T14:04:12",
        duration_ms: 252000,
      },
      jobs: [],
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
    const render = turnStatusRender(entry, Date.now(), "cs_abc");
    expect(render?.text).toBe("cs_abc · COMPLETED · 04:12");
  });
});
