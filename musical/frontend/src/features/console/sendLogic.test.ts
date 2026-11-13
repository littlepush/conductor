// S2 输入区发送链路纯函数（sendLogic.ts）：发布参数构造、50 MiB 前置拦截、
// 按钮五态（Issue #204 增补 SUBMIT 接管态）、输入盒自动长高上限（5 行）。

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

describe("shouldClearDraftEntirely / isBlankDraftVisible（Issue #48 blank draft 残留）", () => {
  it("空白草稿首发成功（此前无会话）→ 草稿要整份清掉", () => {
    expect(shouldClearDraftEntirely(false)).toBe(true);
  });

  it("已有会话追加发送 → 只清文本附件，草稿不整份清（G6：选择框保留）", () => {
    expect(shouldClearDraftEntirely(true)).toBe(false);
  });

  it("只有 WORKDIR 的草稿会在侧栏显示 blank draft 条目（复现残留场景）", () => {
    expect(isBlankDraftVisible(makeDraft({ workdir: "/tmp/project" }))).toBe(true);
  });

  it("草稿整份清空后侧栏不再显示 blank draft 条目", () => {
    expect(isBlankDraftVisible(makeDraft())).toBe(false);
  });

  it("文本或附件非空仍然显示 blank draft 条目（原显示条件不变）", () => {
    expect(isBlankDraftVisible(makeDraft({ text: "hello" }))).toBe(true);
    expect(
      isBlankDraftVisible(
        makeDraft({ attachments: [{ name: "a.txt", uri: "file:///a.txt", size: 1 }] }),
      ),
    ).toBe(true);
  });
});

describe("buildTurnParams", () => {
  it("文本 + 附件 → resource_link 块在前、文本块在后", () => {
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

  it("仅附件也可发送（无文本块）", () => {
    const params = buildTurnParams(makeDraft({ attachments: [{ name: "a", uri: "u", size: 1 }] }));
    expect(params?.prompt).toEqual([{ type: "resource_link", uri: "u", name: "a" }]);
  });

  it("空文本且无附件 → null", () => {
    expect(buildTurnParams(makeDraft())).toBeNull();
    expect(buildTurnParams(makeDraft({ text: "   " }))).toBeNull();
  });

  it("选中模板时仅发送模板与本次 turn 的自动选择开关", () => {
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

  it("model 仅在单一模式（TEMPLATE = none）且草稿有值时带上（Issue #21）", () => {
    // single 模式：带上（值 = metadata models 条目 id）
    const single = buildTurnParams(makeDraft({ text: "x", model: "acme/big-one" }));
    expect(single?.model).toBe("acme/big-one");
    // 选中具体模板：不带（编排 turn 模型由步骤配置承载，服务端忽略发布参数）
    const orchestrated = buildTurnParams(
      makeDraft({ text: "x", model: "acme/big-one", template: "dev-pipeline" }),
    );
    expect(orchestrated).not.toHaveProperty("model");
    // 未选模型：不带（服务端回退会话缺省值 / provider 缺省行为）
    const omitted = buildTurnParams(makeDraft({ text: "x" }));
    expect(omitted).not.toHaveProperty("model");
  });
});

describe("buildAgentOptions（G5 去重）", () => {
  it("primary 里无 auto 条目时，头部合成一个 auto 选项", () => {
    const options = buildAgentOptions([makeAgent(), makeAgent({ id: "a_2", name: "agent-2" })]);
    expect(options[0]).toEqual({ value: SELECT_NONE_OPTION, label: "auto" });
    expect(options).toHaveLength(3);
  });

  it("primary 已含 id=auto（忽略大小写）时不合成额外 auto", () => {
    const options = buildAgentOptions([makeAgent({ id: "auto", name: "Auto" })]);
    expect(options).toEqual([{ value: "auto", label: "Auto" }]);
  });

  it("primary 已含名称=auto（忽略大小写）时不合成额外 auto", () => {
    const options = buildAgentOptions([makeAgent({ id: "a_1", name: "AUTO" })]);
    expect(options).toEqual([{ value: "a_1", label: "AUTO" }]);
  });

  it("subagent 条目不进选项、也不参与 auto 判定", () => {
    const options = buildAgentOptions([
      makeAgent({ id: "auto", name: "auto", kind: "subagent" }),
      makeAgent({ id: "a_1" }),
    ]);
    expect(options[0]).toEqual({ value: SELECT_NONE_OPTION, label: "auto" });
    expect(options).toHaveLength(2);
  });
});

describe("agentSelectValue（G5 空态显示映射，拍板方案 B）", () => {
  it("draft.agent 有值时原样返回（不受 auto 条目影响）", () => {
    expect(agentSelectValue([makeAgent({ id: "auto", name: "Auto" })], "build")).toBe("build");
  });

  it("空态 + 服务商自带 id=auto 条目 → 映射到该条目 id（显示「Auto」）", () => {
    const entries = [makeAgent({ id: "auto", name: "Auto" }), makeAgent({ id: "a_2", name: "agent-2" })];
    expect(agentSelectValue(entries, null)).toBe("auto");
  });

  it("空态 + 服务商仅名称=auto（忽略大小写）→ 映射到该条目 id", () => {
    expect(agentSelectValue([makeAgent({ id: "a_1", name: "AUTO" })], null)).toBe("a_1");
  });

  it("空态 + 无自带 auto 条目 → 维持合成 auto 占位值", () => {
    expect(agentSelectValue([makeAgent(), makeAgent({ id: "a_2", name: "agent-2" })], null)).toBe(
      SELECT_NONE_OPTION,
    );
  });

  it("空态 + subagent 的 auto 不参与映射（与选项去重同一口径）", () => {
    const entries = [makeAgent({ id: "auto", name: "auto", kind: "subagent" }), makeAgent()];
    expect(agentSelectValue(entries, null)).toBe(SELECT_NONE_OPTION);
  });

  it("发送语义不变：草稿 agent 为 null 时发布参数不带 agent（api.md §4.2）", () => {
    const params = buildTurnParams(makeDraft({ text: "x", provider: "kimi" }));
    expect(params).not.toHaveProperty("agent");
  });
});

describe("ensurePastedFileName", () => {
  it("有名字的文件原样返回", () => {
    const named = new File(["x"], "shot.png", { type: "image/png" });
    expect(ensurePastedFileName(named, 0)).toBe(named);
  });

  it("无名字的截图按 MIME 给备用名 pasted-<序号>.<扩展名>", () => {
    const unnamed = new File(["x"], "", { type: "image/png" });
    const renamed = ensurePastedFileName(unnamed, 0);
    expect(renamed.name).toBe("pasted-1.png");
    expect(renamed.type).toBe("image/png");
    const second = ensurePastedFileName(new File(["x"], "", { type: "image/jpeg" }), 1);
    expect(second.name).toBe("pasted-2.jpg");
  });

  it("未知 MIME 用 .bin 备用扩展名", () => {
    const unknown = new File(["x"], "", { type: "application/x-weird" });
    expect(ensurePastedFileName(unknown, 0).name).toBe("pasted-1.bin");
  });
});

describe("findOversizedFiles", () => {
  it("超过 50 MiB 的文件被挑出", () => {
    const ok = new File(["x"], "ok.txt");
    Object.defineProperty(ok, "size", { value: 1024 });
    const big = new File(["x"], "big.bin");
    Object.defineProperty(big, "size", { value: MAX_UPLOAD_BYTES + 1 });
    expect(findOversizedFiles([ok, big])).toEqual(["big.bin"]);
    expect(uploadLimitMessage("big.bin")).toContain("big.bin");
  });

  it("恰好 50 MiB 不拦截", () => {
    const edge = new File(["x"], "edge.bin");
    Object.defineProperty(edge, "size", { value: MAX_UPLOAD_BYTES });
    expect(findOversizedFiles([edge])).toEqual([]);
  });
});

describe("sendButtonState", () => {
  it("无在途：无输入禁用、有输入 SEND", () => {
    expect(sendButtonState(false, false)).toBe("disabled");
    expect(sendButtonState(false, true)).toBe("send");
  });

  it("有在途：无输入 STOP、有输入 QUEUE", () => {
    expect(sendButtonState(true, false)).toBe("stop");
    expect(sendButtonState(true, true)).toBe("queue");
  });
});

describe("inputMaxHeight", () => {
  it("上限 = 5 行 × line-height + 上下内边距", () => {
    expect(MAX_INPUT_LINES).toBe(5);
    expect(inputMaxHeight(19.5, 12)).toBe(109.5);
  });

  it("line-height 变化时上限跟着变（行高参数化；密度档已移除）", () => {
    expect(inputMaxHeight(18.75, 12)).toBe(105.75);
  });
});

describe("inputMinHeight", () => {
  it("默认 = 3 行 × line-height + 上下内边距（2026-11-03 用户决策：默认三行高）", () => {
    expect(MIN_INPUT_LINES).toBe(3);
    expect(inputMinHeight(19.5, 12)).toBe(70.5);
  });

  it("line-height 变化时默认高度跟着变（行高参数化；密度档已移除）", () => {
    expect(inputMinHeight(18.75, 12)).toBe(68.25);
  });
});

describe("selectDisabled（TEMPLATE 总开关，2026-11-04 用户定稿）", () => {
  it("TEMPLATE = none（单一模式）：PROVIDER 可选，其余三框看 provider 是否已选", () => {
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

  it("TEMPLATE = 具体模板（编排模式）：其余四框全禁用（值保留不清空）", () => {
    const draft = makeDraft({ provider: "zcode", template: "dev-pipeline" });
    expect(selectDisabled("provider", draft)).toBe(true);
    expect(selectDisabled("agent", draft)).toBe(true);
    expect(selectDisabled("thought", draft)).toBe(true);
    expect(selectDisabled("model", draft)).toBe(true);
  });
});

describe("sanitizeLastSelected（服务端上次选择记忆的有效性检查，api.md §4.7）", () => {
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

  it("记忆值全部合法：原样输出", () => {
    const result = sanitizeLastSelected(makeMemory(), [makeProvider()], [makeTemplate("dev-pipeline")]);
    expect(result).toEqual({
      provider: "opencode",
      agent: "build",
      thoughtLevel: "low",
      model: "opencode/k2",
      template: "dev-pipeline",
    });
  });

  it("模板已不在清单：template 清 null，其余合法值保留", () => {
    const result = sanitizeLastSelected(makeMemory(), [makeProvider()], []);
    expect(result.template).toBeNull();
    expect(result.provider).toBe("opencode");
    expect(result.agent).toBe("build");
    expect(result.model).toBe("opencode/k2");
  });

  it("provider 已不在清单：provider 与三个依附值全部清 null，template 保留", () => {
    const result = sanitizeLastSelected(
      makeMemory(),
      [makeProvider({ provider: "kimi" })],
      [makeTemplate("dev-pipeline")],
    );
    expect(result).toEqual({ provider: null, agent: null, thoughtLevel: null, model: null, template: "dev-pipeline" });
  });

  it("provider 无记忆（编排创建可不带 provider）：三个依附值一并清 null", () => {
    const result = sanitizeLastSelected(
      makeMemory({ provider: null, agent: "build", thought_level: "low", model: "opencode/k2" }),
      [makeProvider()],
      [makeTemplate("dev-pipeline")],
    );
    expect(result).toEqual({ provider: null, agent: null, thoughtLevel: null, model: null, template: "dev-pipeline" });
  });

  it("agent 不在 primary 清单（只剩 subagent 条目）→ 清 null", () => {
    const result = sanitizeLastSelected(
      makeMemory({ agent: "plan" }),
      [makeProvider()],
      [makeTemplate("dev-pipeline")],
    );
    expect(result.agent).toBeNull();
    expect(result.provider).toBe("opencode");
  });

  it("thought_level / model 各自不在所属清单 → 仅该项清 null", () => {
    const providers = [makeProvider()];
    const templates = [makeTemplate("dev-pipeline")];
    const badThought = sanitizeLastSelected(makeMemory({ thought_level: "ultra" }), providers, templates);
    expect(badThought.thoughtLevel).toBeNull();
    expect(badThought.agent).toBe("build");
    const badModel = sanitizeLastSelected(makeMemory({ model: "opencode/ghost" }), providers, templates);
    expect(badModel.model).toBeNull();
    expect(badModel.agent).toBe("build");
  });

  it("记忆全 null（从未记录）：输出全 null，等同不回填", () => {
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

describe("shouldBackfillLastSelected（Issue #72 根因 A：记忆回填只作用空白草稿页签）", () => {
  it("空白草稿页签 + 五框全空 → 允许回填", () => {
    expect(shouldBackfillLastSelected(DRAFT_KEY_BLANK, makeDraft())).toBe(true);
  });

  it("已存在会话页（draftKey = sid）即使五框全空（加载窗口期）也不回填", () => {
    // 根因 A：已存在会话页在会话详情未返回时 session 也是 null，但 draftKey
    // 是该 sid，绝不能被全局记忆污染，否则 G6 的全空门槛被关死
    expect(shouldBackfillLastSelected("cs_01abc", makeDraft())).toBe(false);
  });

  it("空白草稿页签但五框已有任一值（用户手选）→ 不回填", () => {
    expect(shouldBackfillLastSelected(DRAFT_KEY_BLANK, makeDraft({ provider: "zcode" }))).toBe(false);
    expect(shouldBackfillLastSelected(DRAFT_KEY_BLANK, makeDraft({ thoughtLevel: "max" }))).toBe(false);
    expect(shouldBackfillLastSelected(DRAFT_KEY_BLANK, makeDraft({ model: "kimi/k2" }))).toBe(false);
  });

  it("isDraftSelectsEmpty：五框任一非空即为 false", () => {
    expect(isDraftSelectsEmpty(makeDraft())).toBe(true);
    expect(isDraftSelectsEmpty(makeDraft({ agent: "yolo" }))).toBe(false);
    expect(isDraftSelectsEmpty(makeDraft({ template: "dev" }))).toBe(false);
  });
});

describe("lastSelectedFromDraft（Issue #72 根因 B：创建成功后写缓存的对象）", () => {
  it("单一模式：五个字段按草稿取值，与服务端记录一致", () => {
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

  it("编排模式（template 非空）：model 不计入（与 buildTurnParams / 服务端记录同口径）", () => {
    // 编排创建不带 model，服务端记为 null，缓存不能比服务端多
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

describe("takeoverButtonState（Issue #204：declared input 形态接管）", () => {
  it("文本非空 → submit，空文本 → disabled（文案恒为 SUBMIT，由接管态决定）", () => {
    expect(takeoverButtonState(true)).toBe("submit");
    expect(takeoverButtonState(false)).toBe("disabled");
  });
});
