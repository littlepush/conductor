// 编排模板的画布编辑模型：模板 DSL（podium/docs/templates.md，协议 v3）与画布
// 草稿之间的解析 / 序列化 / 客户端校验 / 自动布局。
//
// v3（Issue #134）核心变化：路由表声明在结果上——step.routing 是 response 结果
// 的表，结构化 outputs 条目用 routing 键声明自己的表；一条分支 = 画布一根线。
// 顶层 transitions 数组、status 条件、to:"failed"、规则级 max_loops / message
// 已从协议删除。
//
// 其他设计稿决定的取舍（不变）：
// - DSL 里没有坐标（服务端不存布局），画布节点位置是浏览器本地记忆
//   （conductor.templateLayout，见 lib/storage/templateLayout.ts），首次打开走
//   autoLayout() 的确定性分层布局；
// - 编辑器不暴露的 DSL 字段（如 format.instruction）原样保存在 extra 里，
//   序列化时合回，保证「保存后重新打开，结构与保存前一致」；
// - 客户端校验与 templates.md §9 对齐：硬违例阻止保存；覆盖缺口（enum 缺值 /
//   开放取值无默认分支）与不可达是运行期风险，只告警不阻止。环不做提示：
//   返工环是编排模板的正常形态，循环上限由作者用 condition 步骤显式表达。

export type StepType = "agent" | "human" | "loop_count_detector";
export type UpdateMode = "overwrite" | "append";
export type JoinMode = "all" | "any";
export type RunMode = "serial" | "parallel";
export type OnHumanRequest = "terminate" | "pause";
export type OnAbnormalExit = "restart" | "resume";

export type FormatType = "number" | "boolean" | "enum" | "string" | "list" | "object";

/** 条目 format 结构声明（templates.md §6.2）；instruction 编辑器不暴露但往返保留。object 为字段组。 */
export interface FormatSchema {
  type: FormatType;
  values?: string[];
  /** object 的字段清单（object 条目不支持路由，字段仅作数据声明）。 */
  fields?: string[];
  min?: number | null;
  max?: number | null;
  maxLength?: number | null;
  /** list 的元素 schema（只允许四种标量，不允许嵌套 list）。 */
  items?: FormatSchema | null;
  minItems?: number | null;
  maxItems?: number | null;
  instruction?: string;
}

/** 加工通道：formatter_job = 起 baton job 由 agent HTTP 提交（缺省）；llm_endpoint = podium 直连 tool_call。 */
export type OutputVia = "formatter_job" | "llm_endpoint";

/** 读取行为（写入方声明）：always = 长期可读（缺省）；once = 一批读取方消费后即不可见（按批消费，批次身份带 turn 维度）。 */
export type OutputConsume = "always" | "once";

/**
 * outputs 条目（统一数据模型）：step 产出的一个命名值。
 * format = "origin" 表示不加工，回复原文即值；其余为结构声明。
 * 结构化条目可携带 routing（该结果的分支出向）；origin / object 条目不带。
 */
export interface OutputEntry {
  name: string;
  format: "origin" | FormatSchema;
  via?: OutputVia;
  updateMode: UpdateMode;
  consume?: OutputConsume;
  /** 该结果的路由表（v3 §4.1；分支按声明序评估）。 */
  routing?: BranchDraft[];
}

/** 分支条件操作符（v3 §4.1）：分支条件作用于所属结果自身的取值。 */
export type WhenOperator = "match" | "in" | "contains" | "contains_any";

/**
 * 分支的 when（v3）：true = 无条件命中；otherwise = 默认分支（表内最后、
 * 此前全不命中时生效）；value = 对所属结果取值的条件（match/in 标量，
 * contains/contains_any 清单）。
 */
export type BranchWhen =
  | { kind: "true" }
  | { kind: "otherwise" }
  | { kind: "value"; op: WhenOperator; value: string; values: string[] };

/** 分支目标："end" = 成功收尾（唯一终态目标），其余为步骤 id 列表。 */
export type ToSpec = { kind: "end" } | { kind: "steps"; ids: string[] };

/**
 * 一条路由分支（= 画布一根线，v3 §4.1）。
 * 命中后 continue=true 继续评估本表后续分支（目标取并集），否则本表停止。
 */
export interface BranchDraft {
  /** 客户端本地 id：画布连线与面板行共用一把 key，不写入请求体。 */
  id: string;
  when: BranchWhen;
  to: ToSpec;
  continue?: boolean;
}

/** loop-count detector 的声明（v3 §4.4；Issue #137 正名）：扁平 watch / limit。
 *  输出是机制内置的二值 Result（名 = 步骤 id，值 "true"/"false"），无 outputs 声明。 */
export interface LoopDetectorSpec {
  watch: string;
  limit: number;
}

export interface StepDraft {
  id: string;
  type: StepType;
  /** 以下四组 human / condition 步骤禁声明（templates.md §7 / §4.4）。 */
  provider?: string;
  agent?: string | null;
  thoughtLevel?: string | null;
  /** 步骤级模型（Issue #79）：值透传 baton --model；null = provider 缺省行为。 */
  model?: string | null;
  workdir?: string;
  timeoutSeconds?: number | null;
  /** loop_count_detector 步骤专属：扁平循环检查声明（watch / limit）。 */
  detector?: LoopDetectorSpec;
  /** 步骤指令（agent / human 必填非空；condition 步骤无提示词）。 */
  config: string;
  /** 额外输入声明：读取哪些产物 key，按声明顺序注入（§3）。 */
  extraInputs: string[];
  /** response 结果（最终回复全文 / human 提交文本）的路由表。 */
  routing: BranchDraft[];
  /** 产出条目列表（结构化条目可带自己的路由表）。 */
  outputs: OutputEntry[];
  /** 格式修复重试 0–2（§6.5）。 */
  formatRetries?: number;
  onHumanRequest?: OnHumanRequest;
  join?: JoinMode;
  mode?: RunMode;
  extra: Record<string, unknown>;
}

export type FinalResponse = { kind: "last_step" } | { kind: "artifact"; key: string };

/** 模板级 formatter 执行者（§2.1：只允许 provider 与 agent 两个键）。 */
export interface FormatterDraft {
  provider: string;
  agent: string | null;
}

export interface TemplateDraft {
  name: string;
  entry: string;
  /** 声明顺序 = body 里 steps 对象的键序（对象键序即作者顺序）。 */
  steps: StepDraft[];
  deliverables: string[];
  finalResponse: FinalResponse;
  timeoutSeconds: number | null;
  maxParallel: number | null;
  onAbnormalExit: OnAbnormalExit;
  maxResumeDepth: number | null;
  formatter: FormatterDraft | null;
  extra: Record<string, unknown>;
}

// ---------- 解析（body → 草稿） ----------

function asRecord(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function asString(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function asStringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === "string");
}

function asNumberOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** 条件裸值统一按文本形态保存（数字 / 布尔按文本比较）。 */
function asText(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return "";
}

let branchSeq = 0;

/** 本地分支 id：编辑器内部 key，会话内唯一即可。 */
function nextBranchId(): string {
  branchSeq += 1;
  return `br_${Date.now().toString(36)}_${branchSeq}`;
}

function parseBranchWhen(raw: unknown): BranchWhen {
  if (raw === true) return { kind: "true" };
  if (raw === "otherwise") return { kind: "otherwise" };
  if (typeof raw === "object" && raw !== null && !Array.isArray(raw)) {
    const record = raw as Record<string, unknown>;
    if (typeof record.match === "string" || typeof record.match === "number") {
      return { kind: "value", op: "match", value: asText(record.match), values: [] };
    }
    if ("in" in record) return { kind: "value", op: "in", value: "", values: asStringList(record.in) };
    if ("contains" in record) {
      return { kind: "value", op: "contains", value: asText(record.contains), values: [] };
    }
    if ("contains_any" in record) {
      return { kind: "value", op: "contains_any", value: "", values: asStringList(record.contains_any) };
    }
  }
  // 裸字面量（等值简写）
  if (typeof raw === "string" || typeof raw === "number" || typeof raw === "boolean") {
    return { kind: "value", op: "match", value: asText(raw), values: [] };
  }
  return { kind: "true" };
}

function parseBranch(raw: unknown): BranchDraft | null {
  const record = asRecord(raw);
  if (!("when" in record)) return null;
  const to = parseTo(record.to);
  const branch: BranchDraft = { id: nextBranchId(), when: parseBranchWhen(record.when), to };
  if (record.continue === true) branch.continue = true;
  return branch;
}

function parseTo(raw: unknown): ToSpec {
  if (raw === "end" || raw === null) return { kind: "end" };
  if (typeof raw === "string") return { kind: "steps", ids: [raw] };
  if (Array.isArray(raw)) {
    const ids = raw.filter((item): item is string => typeof item === "string");
    return { kind: "steps", ids };
  }
  return { kind: "end" };
}

function parseOutputEntry(raw: unknown): OutputEntry | null {
  const record = asRecord(raw);
  const name = asString(record.name);
  if (!name) return null;
  const consume: OutputConsume | undefined =
    record.consume === "once" ? "once" : undefined;
  const routing: BranchDraft[] | undefined = Array.isArray(record.routing)
    ? record.routing.map(parseBranch).filter((b): b is BranchDraft => b !== null)
    : undefined;
  if (record.format === "origin") {
    const origin: OutputEntry = {
      name,
      format: "origin",
      updateMode: record.update_mode === "append" ? "append" : "overwrite",
    };
    if (consume) origin.consume = consume;
    return origin;
  }
  const format = parseFormat(record.format);
  if (format === null) return null;
  const entry: OutputEntry = { name, format, updateMode: record.update_mode === "append" ? "append" : "overwrite" };
  if (record.via === "formatter_job" || record.via === "llm_endpoint") entry.via = record.via;
  if (consume) entry.consume = consume;
  if (routing && routing.length > 0) entry.routing = routing;
  return entry;
}

function parseFormat(raw: unknown): FormatSchema | null {
  const record = asRecord(raw);
  const type = asString(record.type);
  if (!["number", "boolean", "enum", "string", "list", "object"].includes(type)) return null;
  const schema: FormatSchema = { type: type as FormatType };
  if (Array.isArray(record.values)) schema.values = asStringList(record.values);
  if (Array.isArray(record.fields)) schema.fields = asStringList(record.fields);
  if ("min" in record) schema.min = asNumberOrNull(record.min);
  if ("max" in record) schema.max = asNumberOrNull(record.max);
  if ("max_length" in record) schema.maxLength = asNumberOrNull(record.max_length);
  if ("min_items" in record) schema.minItems = asNumberOrNull(record.min_items);
  if ("max_items" in record) schema.maxItems = asNumberOrNull(record.max_items);
  if (typeof record.instruction === "string") schema.instruction = record.instruction;
  if (record.items !== undefined) {
    const items = parseFormat(record.items);
    schema.items = items && items.type !== "list" ? items : null;
  }
  return schema;
}

function parseDetector(raw: unknown): LoopDetectorSpec | undefined {
  const record = asRecord(raw);
  const limit = asNumberOrNull(record.limit);
  if (limit === null) return undefined;
  return { watch: asString(record.watch), limit };
}

function parseStep(id: string, raw: unknown): StepDraft {
  const record = asRecord(raw);
  const { type, provider, agent, thought_level, model, config, extra_inputs, outputs, routing, watch, limit, format_retries, on_human_request, join, mode, workdir, timeout_seconds, ...rest } =
    record;
  const stepType: StepType =
    type === "human" ? "human" : type === "loop_count_detector" ? "loop_count_detector" : "agent";
  const outputEntries: OutputEntry[] = Array.isArray(outputs)
    ? outputs.map(parseOutputEntry).filter((entry): entry is OutputEntry => entry !== null)
    : [];
  const responseRouting: BranchDraft[] = Array.isArray(routing)
    ? routing.map(parseBranch).filter((b): b is BranchDraft => b !== null)
    : [];
  return {
    id,
    type: stepType,
    provider: typeof provider === "string" ? provider : undefined,
    agent: typeof agent === "string" ? agent : null,
    thoughtLevel: typeof thought_level === "string" ? thought_level : null,
    model: typeof model === "string" ? model : null,
    workdir: typeof workdir === "string" ? workdir : undefined,
    timeoutSeconds: timeout_seconds !== undefined ? asNumberOrNull(timeout_seconds) : null,
    detector:
      stepType === "loop_count_detector"
        ? parseDetector({ watch, limit })
        : undefined,
    config: asString(config),
    extraInputs: asStringList(extra_inputs),
    routing: responseRouting,
    outputs: outputEntries,
    formatRetries: typeof format_retries === "number" ? format_retries : undefined,
    onHumanRequest: on_human_request === "pause" || on_human_request === "terminate" ? on_human_request : undefined,
    join: join === "any" || join === "all" ? join : undefined,
    mode: mode === "parallel" || mode === "serial" ? mode : undefined,
    extra: rest,
  };
}

/** body（api.md §11 的模板 DSL 全文，v3）→ 画布草稿。缺字段按缺省值补。 */
export function parseTemplateBody(body: Record<string, unknown>, nameFallback = ""): TemplateDraft {
  const stepsRecord = asRecord(body.steps);
  const steps = Object.entries(stepsRecord).map(([id, raw]) => parseStep(id, raw));
  const formatterRecord = asRecord(body.formatter);
  const { name, entry, deliverables, final_response, timeout_seconds, max_parallel, on_abnormal_exit, max_resume_depth, formatter, ...rest } = body;
  const fr = asRecord(final_response);
  return {
    name: asString(name) || nameFallback,
    entry: asString(entry),
    steps,
    deliverables: asStringList(deliverables),
    finalResponse: typeof fr.artifact === "string" ? { kind: "artifact", key: fr.artifact } : { kind: "last_step" },
    timeoutSeconds: timeout_seconds !== undefined ? asNumberOrNull(timeout_seconds) : null,
    maxParallel: asNumberOrNull(max_parallel),
    onAbnormalExit: on_abnormal_exit === "resume" ? "resume" : "restart",
    maxResumeDepth: asNumberOrNull(max_resume_depth),
    formatter:
      formatter !== undefined && Object.keys(formatterRecord).length > 0
        ? { provider: asString(formatterRecord.provider), agent: typeof formatterRecord.agent === "string" ? formatterRecord.agent : null }
        : null,
    extra: rest,
  };
}

// ---------- 序列化（草稿 → body） ----------

function omitEmpty(record: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(record)) {
    if (value === undefined) continue;
    if (value === null && !["timeout_seconds", "max_parallel", "max_resume_depth"].includes(key)) continue;
    out[key] = value;
  }
  return out;
}

function serializeBranchWhen(when: BranchWhen): unknown {
  if (when.kind === "true") return true;
  if (when.kind === "otherwise") return "otherwise";
  if (when.op === "match") return when.value;
  if (when.op === "in") return { in: [...when.values] };
  if (when.op === "contains") return { contains: when.value };
  return { contains_any: [...when.values] };
}

function serializeTo(to: ToSpec): unknown {
  if (to.kind === "end") return "end";
  return to.ids.length === 1 ? to.ids[0] : [...to.ids];
}

function serializeBranch(branch: BranchDraft): Record<string, unknown> {
  const record: Record<string, unknown> = { when: serializeBranchWhen(branch.when), to: serializeTo(branch.to) };
  if (branch.continue === true) record.continue = true;
  return record;
}

function serializeFormat(schema: FormatSchema): Record<string, unknown> {
  const record: Record<string, unknown> = { type: schema.type };
  if (schema.values !== undefined) record.values = [...schema.values];
  if (schema.fields !== undefined) record.fields = [...schema.fields];
  if (schema.min !== undefined && schema.min !== null) record.min = schema.min;
  if (schema.max !== undefined && schema.max !== null) record.max = schema.max;
  if (schema.maxLength !== undefined && schema.maxLength !== null) record.max_length = schema.maxLength;
  if (schema.items !== undefined && schema.items !== null) record.items = serializeFormat(schema.items);
  if (schema.minItems !== undefined && schema.minItems !== null) record.min_items = schema.minItems;
  if (schema.maxItems !== undefined && schema.maxItems !== null) record.max_items = schema.maxItems;
  if (schema.instruction !== undefined && schema.instruction !== "") record.instruction = schema.instruction;
  return record;
}

function serializeStep(step: StepDraft): Record<string, unknown> {
  const record: Record<string, unknown> = { ...step.extra };
  if (step.type !== "agent") record.type = step.type;
  if (step.provider !== undefined) record.provider = step.provider;
  if (step.agent !== undefined && step.agent !== null) record.agent = step.agent;
  if (step.thoughtLevel !== undefined && step.thoughtLevel !== null) record.thought_level = step.thoughtLevel;
  if (step.model !== undefined && step.model !== null) record.model = step.model;
  if (step.workdir !== undefined && step.workdir !== "") record.workdir = step.workdir;
  if (step.timeoutSeconds !== undefined && step.timeoutSeconds !== null) record.timeout_seconds = step.timeoutSeconds;
  if (step.type === "loop_count_detector" && step.detector) {
    record.watch = step.detector.watch;
    record.limit = step.detector.limit;
  }
  if (step.type !== "loop_count_detector") record.config = step.config;
  if (step.extraInputs.length > 0) record.extra_inputs = [...step.extraInputs];
  if (step.routing.length > 0) record.routing = step.routing.map(serializeBranch);
  if (step.outputs.length > 0) {
    record.outputs = step.outputs.map((entry) => {
      const outputRecord: Record<string, unknown> = { name: entry.name, format: entry.format === "origin" ? "origin" : serializeFormat(entry.format) };
      if (entry.via !== undefined && entry.format !== "origin") outputRecord.via = entry.via;
      if (entry.updateMode !== "overwrite") outputRecord.update_mode = entry.updateMode;
      if (entry.consume === "once") outputRecord.consume = "once";
      if (entry.routing && entry.routing.length > 0) outputRecord.routing = entry.routing.map(serializeBranch);
      return outputRecord;
    });
  }
  if (step.formatRetries !== undefined) record.format_retries = step.formatRetries;
  if (step.onHumanRequest !== undefined) record.on_human_request = step.onHumanRequest;
  if (step.join !== undefined) record.join = step.join;
  if (step.mode !== undefined) record.mode = step.mode;
  return record;
}

/**
 * 草稿 → 请求体（POST /api/templates、PUT /api/templates/{name} 共用）。
 * 只写有语义差别的字段：缺省值（overwrite / serial / restart / last_step）不落盘，
 * 与 templates.md §10 示例的精简写法保持一致。
 */
export function serializeTemplateDraft(draft: TemplateDraft): Record<string, unknown> {
  const steps: Record<string, unknown> = {};
  for (const step of draft.steps) {
    steps[step.id] = serializeStep(step);
  }
  const body: Record<string, unknown> = { ...draft.extra };
  body.name = draft.name;
  body.entry = draft.entry;
  body.steps = steps;
  if (draft.deliverables.length > 0) body.deliverables = [...draft.deliverables];
  if (draft.finalResponse.kind === "artifact") body.final_response = { artifact: draft.finalResponse.key };
  if (draft.timeoutSeconds !== null) body.timeout_seconds = draft.timeoutSeconds;
  if (draft.maxParallel !== null) body.max_parallel = draft.maxParallel;
  if (draft.onAbnormalExit !== "restart") body.on_abnormal_exit = draft.onAbnormalExit;
  if (draft.maxResumeDepth !== null) body.max_resume_depth = draft.maxResumeDepth;
  if (draft.formatter !== null) {
    body.formatter = omitEmpty({ provider: draft.formatter.provider, agent: draft.formatter.agent });
  }
  return body;
}

// ---------- 路由表辅助 ----------

/** 步骤的全部路由表（评估序）：detector 的隐式二值表在前，agent/human 的 response 表在后，带路由的结构化条目按声明序。 */
export function routingTables(step: StepDraft | undefined): { result: string; branches: BranchDraft[]; listDomain: boolean }[] {
  if (!step) return [];
  const tables: { result: string; branches: BranchDraft[]; listDomain: boolean }[] = [];
  if (step.routing.length > 0) {
    tables.push(
      step.type === "loop_count_detector"
        ? { result: step.id, branches: step.routing, listDomain: false } // 隐式二值结果（true/false），名 = 步骤 id
        : { result: "response", branches: step.routing, listDomain: false },
    );
  }
  for (const entry of step.outputs) {
    if (entry.format === "origin" || typeof entry.format !== "object") continue;
    if (entry.routing && entry.routing.length > 0) {
      tables.push({ result: entry.name, branches: entry.routing, listDomain: entry.format.type === "list" });
    }
  }
  return tables;
}

/** 步骤的全部出向目标步骤 id（图遍历 / 画布连线用；"end" 不算边）。 */
export function stepTargets(step: StepDraft | undefined): string[] {
  const targets: string[] = [];
  for (const table of routingTables(step)) {
    for (const branch of table.branches) {
      if (branch.to.kind === "steps") targets.push(...branch.to.ids);
    }
  }
  return targets;
}

/**
 * 一张路由表的编辑归属键：response 表用 "response"，条目表用条目名。
 * （面板按这个键定位到正在编辑哪张表。）
 */
export function routingTableKey(result: string): string {
  return result;
}

// ---------- 画布辅助 ----------

/** 终态伪节点的画布 id（END = to "end"；FAILED 随 v3 失败终止目标删除）。 */
export const END_NODE_ID = "$end";

/** 画布分支的边标签（v3 §4.1 口径）：true / otherwise / 值条件（含结果名前缀）。 */
export function branchEdgeLabel(result: string, branch: BranchDraft): string {
  let text: string;
  if (branch.when.kind === "true") {
    text = "always";
  } else if (branch.when.kind === "otherwise") {
    text = "otherwise";
  } else {
    const { op, value, values } = branch.when;
    if (op === "match") text = `${result}=${value}`;
    else if (op === "in") text = `${result} in ${values.join("/")}`;
    else if (op === "contains") text = `${result} ∋ ${value}`;
    else text = `${result} ∩ ${values.join("/")}`;
  }
  if (branch.continue === true) text += " ·→";
  return text;
}

export type NodeLayout = Record<string, { x: number; y: number }>;

/**
 * 确定性分层布局（首次打开、无本地记忆时用）：
 * 列 = 从 entry 出发的最长路径深度（回边不参与定深），列内按步骤声明顺序排行；
 * END 伪节点排在最后一列之后。间距定值，保证同一模板在任何机器上首次打开长得一样。
 */
export function autoLayout(draft: TemplateDraft): NodeLayout {
  const stepById = new Map(draft.steps.map((step) => [step.id, step]));

  // 1) 从 entry 可达集合（visited 守卫，环安全）
  const reachable = new Set<string>();
  const walk = (id: string) => {
    if (reachable.has(id)) return;
    reachable.add(id);
    stepTargets(stepById.get(id)).forEach(walk);
  };
  if (draft.entry && stepById.has(draft.entry)) {
    walk(draft.entry);
  }

  // 2) rank = 从 entry 到本节点的最长路径深度（前驱最大 rank + 1；entry 钉 0；
  //    回边不参与加深；不可达步骤统一排到最后一列之后）
  const rank = new Map<string, number>();
  const visiting = new Set<string>();
  const relax = (id: string): number => {
    const known = rank.get(id);
    if (known !== undefined) return known;
    if (visiting.has(id)) return 0; // 回边：不给本节点加深
    visiting.add(id);
    let best = 0;
    for (const step of draft.steps) {
      if (!stepTargets(step).includes(id)) continue;
      best = Math.max(best, relax(step.id) + 1);
    }
    visiting.delete(id);
    rank.set(id, best);
    return best;
  };
  let maxRank = 0;
  for (const step of draft.steps) {
    if (step.id === draft.entry) {
      rank.set(step.id, 0);
      continue;
    }
    if (!reachable.has(step.id)) continue; // 不可达：第 3 步统一归列
    maxRank = Math.max(maxRank, relax(step.id));
  }
  const unreachableRank = maxRank + 1;
  const rows = new Map<number, number>();
  const layout: NodeLayout = {};
  for (const step of draft.steps) {
    const stepRank = step.id === draft.entry ? 0 : reachable.has(step.id) ? (rank.get(step.id) ?? 0) : unreachableRank;
    const row = rows.get(stepRank) ?? 0;
    rows.set(stepRank, row + 1);
    layout[step.id] = { x: 56 + stepRank * 248, y: 56 + row * 116 };
  }
  const terminalRank = unreachableRank + 1;
  layout[END_NODE_ID] = { x: 56 + terminalRank * 248, y: 56 };
  return layout;
}

/** 新步骤的占位名：step_1、human_1、condition_1 … 取第一个未被占用的（设计稿 +ADD STEP 浮层注记）。 */
export function nextStepName(draft: TemplateDraft, type: StepType): string {
  const prefix = type === "human" ? "human_" : type === "loop_count_detector" ? "loop_" : "step_";
  const taken = new Set(draft.steps.map((step) => step.id));
  for (let index = 1; index < 1000; index += 1) {
    const candidate = `${prefix}${index}`;
    if (!taken.has(candidate)) return candidate;
  }
  return `${prefix}${Date.now().toString(36)}`;
}

/** 新步骤草稿（+ADD STEP 落画布时的初始形态：只有必填骨架，其余字段作者在 Inspector 里补）。 */
export function newStepDraft(id: string, type: StepType, provider: string | undefined): StepDraft {
  return {
    id,
    type,
    provider: type === "agent" ? (provider ?? "") : undefined,
    agent: null,
    thoughtLevel: null,
    model: null,
    detector: type === "loop_count_detector" ? { watch: "", limit: 3 } : undefined,
    config: "",
    extraInputs: [],
    routing: [],
    outputs: [],
    extra: {},
  };
}

/** 空的新模板草稿（NEW TEMPLATE 进画布时的起点）。 */
export function newTemplateDraft(): TemplateDraft {
  return {
    name: "",
    entry: "",
    steps: [],
    deliverables: [],
    finalResponse: { kind: "last_step" },
    timeoutSeconds: null,
    maxParallel: null,
    onAbnormalExit: "restart",
    maxResumeDepth: null,
    formatter: null,
    extra: {},
  };
}
