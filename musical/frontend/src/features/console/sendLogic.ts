// S2 输入区发送链路纯函数（api.md §4.1 / §4.2 / §6.3 / §15）：
// - 由草稿构造创建会话 / 追加 turn 的发布参数（text + resource_link 块，附件在前）；
// - 附件 50 MiB 前置拦截判定（超限文件不发起上传请求，输入区行内提示）。
// 纯函数便于 vitest 覆盖；网络侧在 Composer 组件里接线。

import type { MetadataAgentEntry, MetadataProviderEntry, PromptBlock, Template, TurnParams } from "../../lib/api/types";
import type { LastSelected } from "../../lib/api/lastSelected";
import { buildPrimaryAgentOptions, primaryAgentEntries } from "../../lib/providerOptions";
import { DRAFT_KEY_BLANK, type Draft } from "../../stores/draft";

/** 单文件大小上限（api.md §15 服务端 50 MiB；前端前置拦截，设计稿 S2 输入区）。 */
export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;

/** 剪贴板 MIME → 备用扩展名（粘贴的截图常不带文件名，multipart 上传需要）。 */
const PASTE_MIME_TO_EXT: Record<string, string> = {
  "image/png": "png",
  "image/jpeg": "jpg",
  "image/gif": "gif",
  "image/webp": "webp",
  "text/plain": "txt",
  "application/pdf": "pdf",
};

/**
 * 粘贴文件的文件名备用方案（2026-11-03 用户反馈：截图后 ⌘V 直接粘贴进输入
 * 框）：macOS 等系统剪贴板里的截图 File 常没有名字（name 为空），multipart
 * 上传需要文件名——给可读的备用名 pasted-<序号>.<扩展名>。有名字的原样返回。
 */
export function ensurePastedFileName(file: File, index: number): File {
  if (file.name && file.name.trim() !== "") {
    return file;
  }
  const ext = PASTE_MIME_TO_EXT[file.type] ?? "bin";
  const name = `pasted-${index + 1}.${ext}`;
  try {
    return new File([file], name, { type: file.type, lastModified: file.lastModified });
  } catch {
    // File 构造器不可用的极端环境：原样返回（上传端会拿到 blob 名，不阻塞）
    return file;
  }
}

/** 下拉「none 类」合成选项的 value（AGENT 的 auto、TEMPLATE 的 none 共用同一占位值）。 */
export const SELECT_NONE_OPTION = "__none__";

/** 附件超过上限时的行内提示文案。 */
export function uploadLimitMessage(fileName: string): string {
  return `${fileName} exceeds the 50 MiB limit`;
}

/** 过滤出超限的待传文件（返回文件名列表；空 = 全部合法）。 */
export function findOversizedFiles(files: File[]): string[] {
  return files.filter((file) => file.size > MAX_UPLOAD_BYTES).map((file) => file.name);
}

/**
 * 空白草稿发送成功后的草稿处理方式（Issue #48）：
 * - 空白草稿首发成功（此前还没有会话）：会话已经建立，草稿要整份清掉
 *   （含 WORKDIR），否则侧栏会残留一条 "(blank draft)"；
 * - 已有会话追加发送：只清文本与附件，五个选择框保持选中（走查批 G6 定稿规则）。
 */
export function shouldClearDraftEntirely(hasSession: boolean): boolean {
  return !hasSession;
}

/**
 * 侧栏「blank draft 置顶条」的显示条件：WORKDIR、文本、附件任一非空
 * 就显示。空白草稿整份清空后（见 shouldClearDraftEntirely），这条必须
 * 消失（Issue #48）。
 */
export function isBlankDraftVisible(draft: Draft): boolean {
  return draft.workdir.trim() !== "" || draft.text.trim() !== "" || draft.attachments.length > 0;
}

/**
 * 由草稿构造发布参数：
 * - prompt 块 = 附件 resource_link 块在前（api.md §6.3 拼接段口径）+ 文本块；
 * - 无文本且无附件 → null（发送按钮此时为禁用态，不该走到这里）；
 * - provider / agent / thought_level / conductor_template 仅在草稿有值时带上
 *   （服务端缺省回退会话缺省值，api.md §4.2）。
 */
export function buildTurnParams(draft: Draft): TurnParams | null {
  const text = draft.text.trim();
  if (!text && draft.attachments.length === 0) {
    return null;
  }
  const prompt: PromptBlock[] = [
    ...draft.attachments.map(
      (item) => ({ type: "resource_link", uri: item.uri, name: item.name }) as PromptBlock,
    ),
    ...(text ? [{ type: "text", text } as PromptBlock] : []),
  ];
  const params: TurnParams = { prompt };
  if (draft.provider && !draft.template) {
    params.provider = draft.provider;
  }
  if (draft.workdir.trim()) {
    params.workdir = draft.workdir.trim();
  }
  if (draft.agent && !draft.template) {
    params.agent = draft.agent;
  }
  if (draft.thoughtLevel && !draft.template) {
    params.thought_level = draft.thoughtLevel;
  }
  // model 仅在单一模式（TEMPLATE = none）下带：编排 turn 由步骤配置承载模型，
  // 发布参数下发也会被服务端忽略（api.md §4.2，Issue #21）
  if (draft.model && !draft.template) {
    params.model = draft.model;
  }
  if (draft.template) {
    params.conductor_template = draft.template;
    params.auto_choose_enabled = draft.autoChooseEnabled;
  }
  return params;
}

/** sanitizeLastSelected 输出：可直接 patch 进草稿的五选择框取值（api.md §4.7）。 */
export type LastSelectedDraft = Pick<Draft, "provider" | "agent" | "thoughtLevel" | "model" | "template">;

/**
 * 服务端「上次选择」记忆的有效性检查（2026-11-07 用户反馈配套：新建会话的
 * 五个选择框自动恢复成上次创建会话时选用的值）。记忆是最近一次创建会话时
 * 记下的，之后模板可能被删、服务商清单可能变化，读取时对照当前清单逐项
 * 校验，失效项清成 null（不回填出一个选不出来的值）：
 * - template 不在当前模板清单 → null；
 * - provider 不在当前服务商清单 → null，且 agent / thoughtLevel / model 一并
 *   清 null（三个值都依附于具体服务商，provider 失效它们没有意义）；
 * - agent 不在该服务商的 primary agent 清单（kind === "primary"，与下拉选项
 *   口径一致）→ null；
 * - thoughtLevel 不在该服务商的 reasoning 档位清单 → null；
 * - model 不在该服务商的模型清单 → null。
 * 记忆本身全 null（从未记录）时输出自然全 null，调用方按「无记忆」跳过回填。
 */
export function sanitizeLastSelected(
  memory: LastSelected,
  providers: MetadataProviderEntry[],
  templates: Template[],
): LastSelectedDraft {
  const template =
    memory.template !== null && templates.some((item) => item.name === memory.template)
      ? memory.template
      : null;
  const entry = providers.find((item) => item.provider === memory.provider) ?? null;
  const provider = memory.provider !== null && entry !== null ? memory.provider : null;
  const agents = entry?.agents ?? [];
  const thoughtLevels = entry?.thought_levels ?? [];
  const models = entry?.models ?? [];
  return {
    provider,
    agent:
      provider !== null && memory.agent !== null && primaryAgentEntries(agents).some((item) => item.id === memory.agent)
        ? memory.agent
        : null,
    thoughtLevel:
      provider !== null && memory.thought_level !== null && thoughtLevels.some((item) => item.value === memory.thought_level)
        ? memory.thought_level
        : null,
    model:
      provider !== null && memory.model !== null && models.some((item) => item.id === memory.model)
        ? memory.model
        : null,
    template,
  };
}

/** 五选择框全空判定（G6 回填与「上次选择」回填共用的门槛）。 */
export function isDraftSelectsEmpty(draft: Draft): boolean {
  return (
    draft.provider === null &&
    draft.agent === null &&
    draft.thoughtLevel === null &&
    draft.template === null &&
    draft.model === null
  );
}

/**
 * 「上次选择」记忆回填的作用域判定（Issue #72 根因 A 修复）：只在**真正的空白
 * 草稿页签**（draftKey 为 DRAFT_KEY_BLANK）且五框全空时回填。已存在会话页在
 * 会话详情未返回的加载窗口期 session 也是 null，但 draftKey 是该 sid，绝不能
 * 在这里被全局记忆污染——否则 G6 的全空门槛被关死，会话自己的最近 turn 不再回填。
 */
export function shouldBackfillLastSelected(draftKey: string, draft: Draft): boolean {
  return draftKey === DRAFT_KEY_BLANK && isDraftSelectsEmpty(draft);
}

/**
 * 创建会话成功后写入 lastSelected 查询缓存的对象（Issue #72 根因 B 修复：
 * 用本次创建参数直接写缓存，而不是仅失效，避免回到任何页面读到创建前的旧值）。
 * 字段包含口径与 buildTurnParams / 服务端记录一致：model 仅单一模式（template
 * 为空）才计入——编排创建不带 model，服务端记为 null，缓存不能比服务端多。
 */
export function lastSelectedFromDraft(draft: Draft): LastSelected {
  return {
    provider: draft.provider,
    agent: draft.agent,
    thought_level: draft.thoughtLevel,
    model: draft.template ? null : draft.model,
    template: draft.template,
    updated_at: new Date().toISOString(),
  };
}

/**
 * 找出服务商 primary agents 里自带的 auto 条目：id 或名称等于 auto
 * （忽略大小写），如 kimi 的 id=auto / name=Auto。没有则返回 null。
 * G5 去重（buildAgentOptions）与空态显示映射（agentSelectValue）共用这一条判定。
 */
export function findProviderAutoEntry(entries: MetadataAgentEntry[]): MetadataAgentEntry | null {
  const primary = primaryAgentEntries(entries);
  return (
    primary.find((a) => a.id.toLowerCase() === "auto" || a.name.toLowerCase() === "auto") ?? null
  );
}

/**
 * AGENT 下拉选项（走查批 G5 去重）：只取 primary 条目（候选与模板步骤检查器
 * 同一来源，lib/providerOptions.ts，Issue #207）；当服务商自带的 primary
 * agents 已含 auto 条目时，不再合成额外的 auto 选项，保留服务商自带条目
 * （语义相同，避免下拉里并列出现 auto 与 Auto 两项）。
 */
export function buildAgentOptions(
  entries: MetadataAgentEntry[],
): { value: string; label: string }[] {
  const autoEntry = findProviderAutoEntry(entries);
  const head = autoEntry ? [] : [{ value: SELECT_NONE_OPTION, label: "auto" }];
  return head.concat(buildPrimaryAgentOptions(entries));
}

/**
 * AGENT 下拉的空态显示值（G5 拍板方案 B）：
 * - draft.agent 有值 → 原样返回；
 * - draft.agent 为 null 且服务商自带 auto 条目 → 映射到该条目的 id，
 *   下拉里显示「Auto」，看起来总是选中的；
 * - 其余情况 → SELECT_NONE_OPTION（命中合成的 auto 选项，或交给 Select 占位符）。
 * 仅影响显示与选中态：草稿里的 agent 仍是 null，发送时不带 agent 参数，
 * 由服务端回退缺省行为（api.md §4.2），发送语义不变。
 */
export function agentSelectValue(entries: MetadataAgentEntry[], draftAgent: string | null): string {
  if (draftAgent !== null) {
    return draftAgent;
  }
  return findProviderAutoEntry(entries)?.id ?? SELECT_NONE_OPTION;
}

/**
 * 五下拉禁用推导（2026-11-04 用户定稿，TEMPLATE 是总开关）：
 * - PROVIDER：仅在选中具体模板（编排模式）时禁用——none（单一模式）才进入
 *   选 provider 的环节；
 * - AGENT / THOUGHT / MODELS：编排模式禁用；单一模式下选项全部随 PROVIDER
 *   派生，provider 未选时同样禁用。
 * 禁用只锁交互，已选值保留不清空（编排参数由模板步骤配置承载）。
 */
export function selectDisabled(
  field: "provider" | "agent" | "thought" | "model",
  draft: Draft,
): boolean {
  const templateLocked = draft.template !== null;
  if (field === "provider") {
    return templateLocked;
  }
  return templateLocked || draft.provider === null;
}

/** 发送按钮五态（design-spec §二：同一个槽位定宽 88×29 单槽变形；Issue #204
 *  增补 SUBMIT——declared 等待 input 形态接管主输入区时的人工应答提交态）。 */
export type SendButtonState = "disabled" | "send" | "stop" | "queue" | "submit";

/**
 * 发送按钮状态推导（非接管形态）：
 * - 有在途 turn：输入框有内容 → QUEUE（发送进排队），无内容 → STOP；
 * - 无在途 turn：有内容 → SEND，无内容 → SEND（禁用）。
 * 「有内容」= 文本或附件至少其一。
 */
export function sendButtonState(hasRunningTurn: boolean, hasInput: boolean): SendButtonState {
  if (hasRunningTurn) {
    return hasInput ? "queue" : "stop";
  }
  return hasInput ? "send" : "disabled";
}

/**
 * 接管形态的按钮状态推导（Issue #204：declared 等待 input 形态，主输入区
 * 输入的是人工步骤应答文本）：文本非空 → SUBMIT，空文本 → 禁用。按钮文案
 * 由接管态决定（恒为 SUBMIT），state 只管可用性。附件不参与——human-input
 * 端点只收文本，接管期间 📎 与附件行一并隐藏。
 */
export function takeoverButtonState(hasText: boolean): SendButtonState {
  return hasText ? "submit" : "disabled";
}
