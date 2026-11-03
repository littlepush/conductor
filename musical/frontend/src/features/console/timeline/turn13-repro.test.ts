// 真实会话帧重放回归测试（2026-11-03 用户反馈：TURN #13 刷新后用户输入被挤到
// 一大段陌生 tool_call 后面）。
//
// 数据：cs_01m6fksf 会话（14 个 turn）的完整帧序列，按 lib/ws/client.ts
// syncSession 的真实投递顺序录制（全部 turn 帧先行 → 逐 turn events 分页 →
// messages 分页），gzip 压缩存放。
//
// 旧实现缺陷：tool_call 事件缺少 turn 归属时一律挂到"当时的最新 turn"，
// 重放时全部 turn 的工具调用堆进最新 turn，其余 turn 只剩消息、用户输入
// 被挤到一堆陌生工具调用后面。
//
// 断言：重放后 TURN #13（tn_01m6g05v）保留自己的 41 个工具调用、用户输入
// 排在本 turn 最前；最新运行中 turn（tn_01m6g2cc）不被堆入别的 turn 的工
// 具调用。

import { readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";

import { describe, expect, it } from "vitest";

import { assemble } from "./model";
import { useTimelineStore } from "./store";

const SERVER = {
  id: "srv_local",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" as const },
  createdAt: "2026-11-03T00:00:00Z",
};

const SID = "cs_01m6fksf1n0v2v5646bva8bwdx";
const TID13 = "tn_01m6g05v296z7d6pn4j83841vv";
const TID_RUNNING = "tn_01m6g2ccdx86bjwrptnfmwbwbk";

// vitest jsdom 环境下 import.meta.url 不是 file 协议，用仓库根相对路径解析
const fixturePath = "src/features/console/timeline/__fixtures__/turn13-real-frames.json.gz";
const frames: { frame: string; turn_id?: string; [k: string]: unknown }[] = JSON.parse(
  gunzipSync(readFileSync(fixturePath)).toString("utf-8"),
).frames;

describe("真实帧重放（TURN #13 顺序回归）", () => {
  it("重放后各 turn 的工具调用各归各 turn，用户输入排在本 turn 最前", () => {
    const ingest = useTimelineStore.getState().ingestFrame;
    for (const frame of frames) {
      ingest(SERVER, SID, frame as never);
    }

    const tl = useTimelineStore.getState().sessions[`${SERVER.id}/${SID}`];
    expect(tl.order.length).toBe(14);

    // TURN #13：自己的 41 个工具调用在自己的 turn 里，不丢也不串
    const entry13 = tl.turns[TID13];
    expect(entry13.toolCalls.length).toBe(41);
    for (const tool of entry13.toolCalls) {
      expect(tool.turn_id).toBe(TID13);
    }

    // 运行中 turn 不被堆入其他 turn 的工具调用
    const running = tl.turns[TID_RUNNING];
    for (const tool of running.toolCalls) {
      expect(tool.turn_id).toBe(TID_RUNNING);
    }

    // 装配顺序：用户输入排在本 turn 第一个节点
    const nodes = assemble(entry13);
    console.log(
      "head:",
      nodes.slice(0, 5).map((n) => `${n.type}@[${n.sortTime}] ${n.type === "thinking" ? "dur=null?" + (n.durationSec === null) : ""}`),
    );
    console.log(
      "user 节点:",
      nodes.filter((n) => n.type === "user_input").map((n) => n.sortTime),
    );
    console.log(
      "全部 thinking 的 sortTime 前 6:",
      nodes.filter((n) => n.type === "thinking").map((n) => n.sortTime).slice(0, 6),
    );
    expect(nodes[0]?.type).toBe("user_input");

    // 工具调用按时间升序且都在用户输入之后
    const userTime = nodes[0]?.sortTime ?? "";
    for (const node of nodes) {
      if (node.type === "tool_call") {
        expect(node.sortTime >= userTime).toBe(true);
      }
    }
  });
});
