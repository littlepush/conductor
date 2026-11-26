

//



//



//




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


const fixturePath = "src/features/console/timeline/__fixtures__/turn13-real-frames.json.gz";
const frames: { frame: string; turn_id?: string; [k: string]: unknown }[] = JSON.parse(
  gunzipSync(readFileSync(fixturePath)).toString("utf-8"),
).frames;

describe("(TURN #13 order regression)", () => {
  it("replay after each turn turn, user input turn before", () => {
    const ingest = useTimelineStore.getState().ingestFrame;
    for (const frame of frames) {
      ingest(SERVER, SID, frame as never);
    }

    const tl = useTimelineStore.getState().sessions[`${SERVER.id}/${SID}`];
    expect(tl.order.length).toBe(14);


    const entry13 = tl.turns[TID13];
    expect(entry13.toolCalls.length).toBe(41);
    for (const tool of entry13.toolCalls) {
      expect(tool.turn_id).toBe(TID13);
    }


    const running = tl.turns[TID_RUNNING];
    for (const tool of running.toolCalls) {
      expect(tool.turn_id).toBe(TID_RUNNING);
    }


    const nodes = assemble(entry13);
    console.log(
      "head:",
      nodes.slice(0, 5).map((n) => `${n.type}@[${n.sortTime}] ${n.type === "thinking" ? "dur=null?" + (n.durationSec === null) : ""}`),
    );
    console.log(
      "user node:",
      nodes.filter((n) => n.type === "user_input").map((n) => n.sortTime),
    );
    console.log(
      "all thinking of sortTime before 6:",
      nodes.filter((n) => n.type === "thinking").map((n) => n.sortTime).slice(0, 6),
    );
    expect(nodes[0]?.type).toBe("user_input");


    const userTime = nodes[0]?.sortTime ?? "";
    for (const node of nodes) {
      if (node.type === "tool_call") {
        expect(node.sortTime >= userTime).toBe(true);
      }
    }
  });
});
