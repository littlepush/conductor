


import { MAX_INPUT_LINES, MIN_INPUT_LINES, inputMaxHeight, inputMinHeight } from "../../components/prompt-input/heights";
import { describe, expect, it } from "vitest";

import type { Draft } from "../../stores/draft";
import { DRAFT_KEY_BLANK } from "../../stores/draft";
import type { LastSelected } from "../../lib/api/lastSelected";
import type { MetadataAgentEntry, MetadataProviderEntry, Template } from "../../lib/api/types";
import {
  SELECT_NONE_OPTION,
  agentSelectValue,
  buildAgentOptions,
  buildTurnParams,
  findOversizedFiles,
  ensurePastedFileName,
  isBlankDraftVisible,
  isDraftSelectsEmpty,
  lastSelectedFromDraft,
  MAX_UPLOAD_BYTES,
  sanitizeLastSelected,
  selectDisabled,
  sendButtonState,
  shouldBackfillLastSelected,
  shouldClearDraftEntirely,
  takeoverButtonState,
  uploadLimitMessage,
} from "./sendLogic";

function makeAgent(patch: Partial<MetadataAgentEntry> = {}): MetadataAgentEntry {
  return {
    id: "a_1",
    name: "agent-1",
    kind: "primary",
    description: "",
    source: "fixture",
    ...patch,
  };
}

function makeDraft(patch: Partial<Draft> = {}): Draft {
  return {
    text: "",
    attachments: [],
    provider: null,
    agent: null,
    thoughtLevel: null,
    model: null,
    template: null,
    workdir: "",
    updatedAt: 0,
    ...patch,
  };
}

describe("shouldClearDraftEntirely / isBlankDraftVisible(Issue #48 blank draft)", () => {
  it("empty success (before without session)→", () => {
    expect(shouldClearDraftEntirely(false)).toBe(true);
  });

  it("with session send → only clear text attachment, (G6: select preserve)", () => {
    expect(shouldClearDraftEntirely(true)).toBe(false);
  });

  it("only with WORKDIR show blank draft ()", () => {
    expect(isBlankDraftVisible(makeDraft({ workdir: "/tmp/project" }))).toBe(true);
  });

  it("clear after show blank draft", () => {
    expect(isBlankDraftVisible(makeDraft())).toBe(false);
  });

  it("text or attachment non-empty still show blank draft (original show)", () => {
    expect(isBlankDraftVisible(makeDraft({ text: "hello" }))).toBe(true);
    expect(
      isBlankDraftVisible(
        makeDraft({ attachments: [{ name: "a.txt", uri: "file:///a.txt", size: 1 }] }),
      ),
    ).toBe(true);
  });
});

describe("buildTurnParams", () => {
  it("text + attachment → resource_link before, text after", () => {
    const draft = makeDraft({
      text: "  hello  ",
      attachments: [{ name: "a.txt", uri: "file:///tmp/a.txt", size: 1 }],
      provider: "opencode",
      workdir: "~/p",
    });
    const params = buildTurnParams(draft);
    expect(params).toEqual({
      prompt: [
        { type: "resource_link", uri: "file:///tmp/a.txt", name: "a.txt" },
        { type: "text", text: "hello" },
      ],
      provider: "opencode",
      workdir: "~/p",
    });
  });

  it("send (without text block)", () => {
    const params = buildTurnParams(makeDraft({ attachments: [{ name: "a", uri: "u", size: 1 }] }));
    expect(params?.prompt).toEqual([{ type: "resource_link", uri: "u", name: "a" }]);
  });

  it("empty text without attachment → null", () => {
    expect(buildTurnParams(makeDraft())).toBeNull();
    expect(buildTurnParams(makeDraft({ text: "   " }))).toBeNull();
  });

  it("select during template when send template and turn of automatic select toggle", () => {
    const params = buildTurnParams(
      makeDraft({ text: "x", provider: "opencode", agent: "build", thoughtLevel: "high", model: "m", template: "dev-pipeline", autoChooseEnabled: true }),
    );
    expect(params).not.toHaveProperty("provider");
    expect(params).not.toHaveProperty("agent");
    expect(params).not.toHaveProperty("thought_level");
    expect(params).not.toHaveProperty("model");
    expect(params?.conductor_template).toBe("dev-pipeline");
    expect(params?.auto_choose_enabled).toBe(true);
    const minimal = buildTurnParams(makeDraft({ text: "x" }));
    expect(minimal).not.toHaveProperty("agent");
    expect(minimal).not.toHaveProperty("thought_level");
    expect(minimal).not.toHaveProperty("conductor_template");
  });

  it("model (TEMPLATE = none) with value when (Issue #21)", () => {

    const single = buildTurnParams(makeDraft({ text: "x", model: "acme/big-one" }));
    expect(single?.model).toBe("acme/big-one");

    const orchestrated = buildTurnParams(
      makeDraft({ text: "x", model: "acme/big-one", template: "dev-pipeline" }),
    );
    expect(orchestrated).not.toHaveProperty("model");

    const omitted = buildTurnParams(makeDraft({ text: "x" }));
    expect(omitted).not.toHaveProperty("model");
  });
});

describe("buildAgentOptions(G5 deduplicate)", () => {
  it("primary in without auto when, auto option", () => {
    const options = buildAgentOptions([makeAgent(), makeAgent({ id: "a_2", name: "agent-2" })]);
    expect(options[0]).toEqual({ value: SELECT_NONE_OPTION, label: "auto" });
    expect(options).toHaveLength(3);
  });

  it("primary id=auto() when auto", () => {
    const options = buildAgentOptions([makeAgent({ id: "auto", name: "Auto" })]);
    expect(options).toEqual([{ value: "auto", label: "Auto" }]);
  });

  it("uses auto as the primary selection when automatic selection is active", () => {
    const options = buildAgentOptions([makeAgent({ id: "a_1", name: "AUTO" })]);
    expect(options).toEqual([{ value: "a_1", label: "AUTO" }]);
  });

  it("subagent option, and auto determine", () => {
    const options = buildAgentOptions([
      makeAgent({ id: "auto", name: "auto", kind: "subagent" }),
      makeAgent({ id: "a_1" }),
    ]);
    expect(options[0]).toEqual({ value: SELECT_NONE_OPTION, label: "auto" });
    expect(options).toHaveLength(2);
  });
});

describe("agentSelectValue(G5 empty state show B)", () => {
  it("draft.agent with value when unchanged return (auto)", () => {
    expect(agentSelectValue([makeAgent({ id: "auto", name: "Auto" })], "build")).toBe("build");
  });

  it("selects the auto entry when no agent is selected", () => {
    const entries = [makeAgent({ id: "auto", name: "Auto" }), makeAgent({ id: "a_2", name: "agent-2" })];
    expect(agentSelectValue(entries, null)).toBe("auto");
  });

  it("resolves an empty state with auto selection to the provider ID", () => {
    expect(agentSelectValue([makeAgent({ id: "a_1", name: "AUTO" })], null)).toBe("a_1");
  });

  it("empty state + without auto → auto", () => {
    expect(agentSelectValue([makeAgent(), makeAgent({ id: "a_2", name: "agent-2" })], null)).toBe(
      SELECT_NONE_OPTION,
    );
  });

  it("empty state + subagent of auto and (and option)", () => {
    const entries = [makeAgent({ id: "auto", name: "auto", kind: "subagent" }), makeAgent()];
    expect(agentSelectValue(entries, null)).toBe(SELECT_NONE_OPTION);
  });

  it("send draft agent null when agent(api.md §4.2)", () => {
    const params = buildTurnParams(makeDraft({ text: "x", provider: "kimi" }));
    expect(params).not.toHaveProperty("agent");
  });
});

describe("ensurePastedFileName", () => {
  it("with file unchanged return", () => {
    const named = new File(["x"], "shot.png", { type: "image/png" });
    expect(ensurePastedFileName(named, 0)).toBe(named);
  });

  it("assigns a generated name and mapped extension when a pasted file has no name", () => {
    const unnamed = new File(["x"], "", { type: "image/png" });
    const renamed = ensurePastedFileName(unnamed, 0);
    expect(renamed.name).toBe("pasted-1.png");
    expect(renamed.type).toBe("image/png");
    const second = ensurePastedFileName(new File(["x"], "", { type: "image/jpeg" }), 1);
    expect(second.name).toBe("pasted-2.jpg");
  });

  it("unknown MIME use.bin", () => {
    const unknown = new File(["x"], "", { type: "application/x-weird" });
    expect(ensurePastedFileName(unknown, 0).name).toBe("pasted-1.bin");
  });
});

describe("findOversizedFiles", () => {
  it("50 MiB of file", () => {
    const ok = new File(["x"], "ok.txt");
    Object.defineProperty(ok, "size", { value: 1024 });
    const big = new File(["x"], "big.bin");
    Object.defineProperty(big, "size", { value: MAX_UPLOAD_BYTES + 1 });
    expect(findOversizedFiles([ok, big])).toEqual(["big.bin"]);
    expect(uploadLimitMessage("big.bin")).toContain("big.bin");
  });

  it("50 MiB", () => {
    const edge = new File(["x"], "edge.bin");
    Object.defineProperty(edge, "size", { value: MAX_UPLOAD_BYTES });
    expect(findOversizedFiles([edge])).toEqual([]);
  });
});

describe("sendButtonState", () => {
  it("without in progress: without input disable, with input SEND", () => {
    expect(sendButtonState(false, false)).toBe("disabled");
    expect(sendButtonState(false, true)).toBe("send");
  });

  it("with in progress: without input STOP, with input QUEUE", () => {
    expect(sendButtonState(true, false)).toBe("stop");
    expect(sendButtonState(true, true)).toBe("queue");
  });
});

describe("inputMaxHeight", () => {
  it("limit = 5 × line-height + above under", () => {
    expect(MAX_INPUT_LINES).toBe(5);
    expect(inputMaxHeight(19.5, 12)).toBe(109.5);
  });

  it("line-height change when ()", () => {
    expect(inputMaxHeight(18.75, 12)).toBe(105.75);
  });
});

describe("inputMinHeight", () => {
  it("default = 3 × line-height + above under (2026-11-03 user decision: default)", () => {
    expect(MIN_INPUT_LINES).toBe(3);
    expect(inputMinHeight(19.5, 12)).toBe(70.5);
  });

  it("line-height change when default height ()", () => {
    expect(inputMinHeight(18.75, 12)).toBe(68.25);
  });
});

describe("selectDisabled template selection rules", () => {
  it("TEMPLATE = none():PROVIDER optional, provider", () => {
    const noProvider = makeDraft();
    expect(selectDisabled("provider", noProvider)).toBe(false);
    expect(selectDisabled("agent", noProvider)).toBe(true);
    expect(selectDisabled("thought", noProvider)).toBe(true);
    expect(selectDisabled("model", noProvider)).toBe(true);
    const picked = makeDraft({ provider: "zcode" });
    expect(selectDisabled("provider", picked)).toBe(false);
    expect(selectDisabled("agent", picked)).toBe(false);
    expect(selectDisabled("thought", picked)).toBe(false);
    expect(selectDisabled("model", picked)).toBe(false);
  });

  it("TEMPLATE = template (): (value preserve clear)", () => {
    const draft = makeDraft({ provider: "zcode", template: "dev-pipeline" });
    expect(selectDisabled("provider", draft)).toBe(true);
    expect(selectDisabled("agent", draft)).toBe(true);
    expect(selectDisabled("thought", draft)).toBe(true);
    expect(selectDisabled("model", draft)).toBe(true);
  });
});

describe("sanitizeLastSelected(server select with check,api.md §4.7)", () => {
  function makeProvider(patch: Partial<MetadataProviderEntry> = {}): MetadataProviderEntry {
    return {
      provider: "opencode",
      ok: true,
      agent: { name: "opencode", version: "1.0.0" },
      scope: { mode: "global", workdir: null },
      duration_ms: 1,
      models: [{ id: "opencode/k2", provider_id: "opencode", model_id: "k2", name: "K2", source: "fixture", variants: [] }],
      agents: [makeAgent({ id: "build" }), makeAgent({ id: "plan", kind: "subagent" })],
      thought_levels: [{ value: "low", name: "Low", source: "fixture" }],
      ...patch,
    };
  }

  function makeTemplate(name: string): Template {
    return { name, body: {}, created_at: "2026-11-07T00:00:00.000Z", updated_at: "2026-11-07T00:00:00.000Z", warnings: [] };
  }

  function makeMemory(patch: Partial<LastSelected> = {}): LastSelected {
    return {
      provider: "opencode",
      agent: "build",
      thought_level: "low",
      model: "opencode/k2",
      template: "dev-pipeline",
      updated_at: "2026-11-07T08:30:12.345Z",
      ...patch,
    };
  }

  it("unchanged output", () => {
    const result = sanitizeLastSelected(makeMemory(), [makeProvider()], [makeTemplate("dev-pipeline")]);
    expect(result).toEqual({
      provider: "opencode",
      agent: "build",
      thoughtLevel: "low",
      model: "opencode/k2",
      template: "dev-pipeline",
    });
  });

  it("clearing the template preserves the remaining selections", () => {
    const result = sanitizeLastSelected(makeMemory(), [makeProvider()], []);
    expect(result.template).toBeNull();
    expect(result.provider).toBe("opencode");
    expect(result.agent).toBe("build");
    expect(result.model).toBe("opencode/k2");
  });

  it("clearing the provider resets dependent selections and preserves the template", () => {
    const result = sanitizeLastSelected(
      makeMemory(),
      [makeProvider({ provider: "kimi" })],
      [makeTemplate("dev-pipeline")],
    );
    expect(result).toEqual({ provider: null, agent: null, thoughtLevel: null, model: null, template: "dev-pipeline" });
  });

  it("provider without (orchestration create provider): null", () => {
    const result = sanitizeLastSelected(
      makeMemory({ provider: null, agent: "build", thought_level: "low", model: "opencode/k2" }),
      [makeProvider()],
      [makeTemplate("dev-pipeline")],
    );
    expect(result).toEqual({ provider: null, agent: null, thoughtLevel: null, model: null, template: "dev-pipeline" });
  });

  it("agent not in primary list (only subagent)→ clear null", () => {
    const result = sanitizeLastSelected(
      makeMemory({ agent: "plan" }),
      [makeProvider()],
      [makeTemplate("dev-pipeline")],
    );
    expect(result.agent).toBeNull();
    expect(result.provider).toBe("opencode");
  });

  it("thought_level / model → null", () => {
    const providers = [makeProvider()];
    const templates = [makeTemplate("dev-pipeline")];
    const badThought = sanitizeLastSelected(makeMemory({ thought_level: "ultra" }), providers, templates);
    expect(badThought.thoughtLevel).toBeNull();
    expect(badThought.agent).toBe("build");
    const badModel = sanitizeLastSelected(makeMemory({ model: "opencode/ghost" }), providers, templates);
    expect(badModel.model).toBeNull();
    expect(badModel.agent).toBe("build");
  });

  it("null(): output full null", () => {
    const result = sanitizeLastSelected(makeMemory({
      provider: null,
      agent: null,
      thought_level: null,
      model: null,
      template: null,
      updated_at: null,
    }), [makeProvider()], [makeTemplate("dev-pipeline")]);
    expect(result).toEqual({ provider: null, agent: null, thoughtLevel: null, model: null, template: null });
  });
});

describe("shouldBackfillLastSelected(Issue #72 A: only empty)", () => {
  it("empty + empty →", () => {
    expect(shouldBackfillLastSelected(DRAFT_KEY_BLANK, makeDraft())).toBe(true);
  });

  it("exists session (draftKey = sid) empty (load window)", () => {


    expect(shouldBackfillLastSelected("cs_01abc", makeDraft())).toBe(false);
  });

  it("empty with (user)→", () => {
    expect(shouldBackfillLastSelected(DRAFT_KEY_BLANK, makeDraft({ provider: "zcode" }))).toBe(false);
    expect(shouldBackfillLastSelected(DRAFT_KEY_BLANK, makeDraft({ thoughtLevel: "max" }))).toBe(false);
    expect(shouldBackfillLastSelected(DRAFT_KEY_BLANK, makeDraft({ model: "kimi/k2" }))).toBe(false);
  });

  it("isDraftSelectsEmpty: non-empty false", () => {
    expect(isDraftSelectsEmpty(makeDraft())).toBe(true);
    expect(isDraftSelectsEmpty(makeDraft({ agent: "yolo" }))).toBe(false);
    expect(isDraftSelectsEmpty(makeDraft({ template: "dev" }))).toBe(false);
  });
});

describe("lastSelectedFromDraft(Issue #72 B: create success after)", () => {
  it("and server", () => {
    const draft = makeDraft({
      provider: "zcode",
      agent: "yolo",
      thoughtLevel: "low",
      model: "acme/k2",
      template: null,
    });
    const result = lastSelectedFromDraft(draft);
    expect(result.provider).toBe("zcode");
    expect(result.agent).toBe("yolo");
    expect(result.thought_level).toBe("low");
    expect(result.model).toBe("acme/k2");
    expect(result.template).toBeNull();
    expect(result.updated_at).toBeTruthy();
  });

  it("(template non-empty):model (and buildTurnParams / server)", () => {

    const draft = makeDraft({
      provider: "zcode",
      agent: "yolo",
      thoughtLevel: "max",
      model: "acme/k2",
      template: "dev-pipeline",
    });
    const result = lastSelectedFromDraft(draft);
    expect(result.model).toBeNull();
    expect(result.template).toBe("dev-pipeline");
    expect(result.thought_level).toBe("max");
    expect(result.provider).toBe("zcode");
  });
});

describe("takeoverButtonState(Issue #204:declared input)", () => {
  it("text non-empty → submit, empty text → disabled(SUBMIT,)", () => {
    expect(takeoverButtonState(true)).toBe("submit");
    expect(takeoverButtonState(false)).toBe("disabled");
  });
});
