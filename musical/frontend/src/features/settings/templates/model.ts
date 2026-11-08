// 编排模板的画布编辑模型：模板 DSL（podium/docs/templates.md）与画布草稿之间的
// 解析 / 序列化 / 客户端校验 / 自动布局。
//
// 设计稿决定的取舍：
// - DSL 里没有坐标（服务端不存布局），画布节点位置是浏览器本地记忆
//   （conductor.templateLayout，见 lib/storage/templateLayout.ts），首次打开走
//   autoLayout() 的确定性分层布局；
// - 编辑器不暴露的 DSL 字段（如 format.instruction）原样保存在 extra 里，
//   序列化时合回，保证「保存后重新打开，结构与保存前一致」；
// - 客户端校验与 templates.md §9 对齐：硬违例（结构 / 命名 / 超限）阻止保存，
//   环与缺 otherwise 是运行期风险（§4.1 循环预算与 otherwise 语义），只告警不阻止
//   ——设计稿自带的 dev-pipeline 示例本身就含环（clara_review → archer）与
//   无 otherwise 的步骤（saber），把它们判成禁存会与定稿图冲突。

export type StepType = "agent" | "human";
export type UpdateMode = "overwrite" | "append";
export type JoinMode = "all" | "any";
export type RunMode = "serial" | "parallel";
export type OnHumanRequest = "terminate" | "pause";
export type OnAbnormalExit = "restart" | "resume";

/** 清单字段判定：`issues[]` 这类 object 条目字段是清单字段（§4.1.1）。 */
export function isListField(field: string): boolean {
  return field.endsWith("[]");
}

export type FormatType = "number" | "boolean" | "enum" | "string" | "list" | "object";

/** 条目 format 结构声明（templates.md §6.3）；instruction 编辑器不暴露但往返保留。object 为字段组。 */
export interface FormatSchema {
  type: FormatType;
  values?: string[];
  /** object 的字段清单，`[]` 后缀 = 清单字段。 */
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

/** 读取行为（写入方声明）：always = 长期可读（缺省）；once = 一批读取方消费后即不可见（按批消费）。 */
export type OutputConsume = "always" | "once";

/**
 * outputs 条目（统一数据模型）：step 产出的一个命名值。
 * format = "origin" 表示不加工，回复原文即值；其余为结构声明（enum / object / number / boolean / string / list）。
 * human 步骤只允许 enum / origin 条目。
 */
export interface OutputEntry {
  name: string;
  format: "origin" | FormatSchema;
  via?: OutputVia;
  updateMode: UpdateMode;
  consume?: OutputConsume;
}

/** 转移条件操作符（templates.md §4.1.1）。 */
export type WhenOperator = "match" | "in" | "contains" | "contains_any";

/**
 * 单条转移条件。field 为 "status" 或 "output.<契约名>"；
 * match / contains 用 value（单值），in / contains_any 用 values（值清单）。
 * 多条件是 AND 关系（§4.1）。
 */
export interface WhenCondition {
  field: string;
  op: WhenOperator;
  value: string;
  values: string[];
}

export type WhenSpec =
  | { kind: "always" }
  | { kind: "otherwise" }
  | { kind: "conditions"; conditions: WhenCondition[] };

/** 转移目标：END = to null（成功收尾），FAILED = to "failed"，其余为步骤 id 列表。 */
export type ToSpec = { kind: "end" } | { kind: "failed" } | { kind: "steps"; ids: string[] };

export interface TransitionDraft {
  /** 客户端本地 id：画布连线与 ROUTES 行共用一把 key，不写入请求体。 */
  id: string;
  from: string;
  when: WhenSpec;
  to: ToSpec;
  /** to = failed 时的错误信息（§4.2）。 */
  message?: string;
  /** 命中后继续评估后续规则（连续评估，§4.1.2）。 */
  continue?: boolean;
  /** 循环预算 1–10（§4.1）。 */
  maxLoops?: number;
  /** 编辑器不暴露的字段往返保留。 */
  extra: Record<string, unknown>;
}

export interface StepDraft {
  id: string;
  type: StepType;
  /** 以下四组 human 步骤禁声明（templates.md §7）。 */
  provider?: string;
  agent?: string | null;
  thoughtLevel?: string | null;
  /** 步骤级模型（Issue #79）：值透传 baton --model；null = provider 缺省行为。 */
  model?: string | null;
  workdir?: string;
  timeoutSeconds?: number | null;
  /** 步骤指令，必填非空（§2.2 / §9）。 */
  config: string;
  /** 额外输入声明：读取哪些产物 key，按声明顺序注入（§3）。 */
  extraInputs: string[];
  /** 产出条目列表（统一模型，取代旧 output 契约与 artifact）。 */
  outputs: OutputEntry[];
  /** 格式修复重试 0–2（§6.1）。 */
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
  transitions: TransitionDraft[];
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

const TERMINAL_STATUSES = ["completed", "failed", "error", "cancelled"] as const;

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

/** 条件裸值统一按文本形态保存（§4.1.1：数字 / 布尔按文本比较）。 */
function asText(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return "";
}

let transitionSeq = 0;

/** 本地转移 id：编辑器内部 key，会话内唯一即可。 */
function nextTransitionId(): string {
  transitionSeq += 1;
  return `tr_${Date.now().toString(36)}_${transitionSeq}`;
}

function parseConditionEntry(field: string, raw: unknown): WhenCondition | null {
  if (typeof raw === "object" && raw !== null && !Array.isArray(raw)) {
    const opRecord = raw as Record<string, unknown>;
    const op = (["match", "in", "contains", "contains_any"] as const).find((key) => key in opRecord);
    if (!op) return null;
    if (op === "match") {
      return { field, op, value: asText(opRecord.match), values: [] };
    }
    return { field, op, value: "", values: asStringList(opRecord[op]) };
  }
  return { field, op: "match", value: asText(raw), values: [] };
}

function parseWhen(raw: unknown): WhenSpec {
  if (raw === "always") return { kind: "always" };
  if (raw === "otherwise") return { kind: "otherwise" };
  const record = asRecord(raw);
  const conditions: WhenCondition[] = [];
  for (const [field, value] of Object.entries(record)) {
    if (field !== "status" && !field.startsWith("output.")) continue;
    const condition = parseConditionEntry(field, value);
    if (condition) conditions.push(condition);
  }
  return { kind: "conditions", conditions };
}

function parseTo(raw: unknown): ToSpec {
  if (raw === null) return { kind: "end" };
  if (raw === "failed") return { kind: "failed" };
  if (typeof raw === "string") return { kind: "steps", ids: [raw] };
  if (Array.isArray(raw)) {
    const ids = raw.filter((item): item is string => typeof item === "string" && item !== "failed");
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

function parseStep(id: string, raw: unknown): StepDraft {
  const record = asRecord(raw);
  const { type, provider, agent, thought_level, model, config, extra_inputs, outputs, format_retries, on_human_request, join, mode, workdir, timeout_seconds, ...rest } =
    record;
  const outputEntries: OutputEntry[] = Array.isArray(outputs)
    ? outputs.map(parseOutputEntry).filter((entry): entry is OutputEntry => entry !== null)
    : [];
  return {
    id,
    type: type === "human" ? "human" : "agent",
    provider: typeof provider === "string" ? provider : undefined,
    agent: typeof agent === "string" ? agent : null,
    thoughtLevel: typeof thought_level === "string" ? thought_level : null,
    model: typeof model === "string" ? model : null,
    workdir: typeof workdir === "string" ? workdir : undefined,
    timeoutSeconds: timeout_seconds !== undefined ? asNumberOrNull(timeout_seconds) : null,
    config: asString(config),
    extraInputs: asStringList(extra_inputs),
    outputs: outputEntries,
    formatRetries: typeof format_retries === "number" ? format_retries : undefined,
    onHumanRequest: on_human_request === "pause" || on_human_request === "terminate" ? on_human_request : undefined,
    join: join === "any" || join === "all" ? join : undefined,
    mode: mode === "parallel" || mode === "serial" ? mode : undefined,
    extra: rest,
  };
}

function parseTransition(raw: unknown): TransitionDraft | null {
  const record = asRecord(raw);
  const from = asString(record.from);
  if (!from) return null;
  const { when, to, message, continue: cont, max_loops, ...rest } = record;
  return {
    id: nextTransitionId(),
    from,
    when: parseWhen(when),
    to: parseTo(to),
    message: typeof message === "string" ? message : undefined,
    continue: typeof cont === "boolean" ? cont : undefined,
    maxLoops: typeof max_loops === "number" ? max_loops : undefined,
    extra: rest,
  };
}

/** body（api.md §11 的模板 DSL 全文）→ 画布草稿。缺字段按缺省值补。 */
export function parseTemplateBody(body: Record<string, unknown>, nameFallback = ""): TemplateDraft {
  const stepsRecord = asRecord(body.steps);
  const steps = Object.entries(stepsRecord).map(([id, raw]) => parseStep(id, raw));
  const transitions = (Array.isArray(body.transitions) ? body.transitions : [])
    .map(parseTransition)
    .filter((item): item is TransitionDraft => item !== null);
  const formatterRecord = asRecord(body.formatter);
  const { name, entry, deliverables, final_response, timeout_seconds, max_parallel, on_abnormal_exit, max_resume_depth, formatter, ...rest } = body;
  const fr = asRecord(final_response);
  return {
    name: asString(name) || nameFallback,
    entry: asString(entry),
    steps,
    transitions,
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

function serializeCondition(condition: WhenCondition): Record<string, unknown> {
  if (condition.op === "match") {
    return { [condition.field]: condition.value };
  }
  if (condition.op === "in") {
    return { [condition.field]: { in: condition.values } };
  }
  if (condition.op === "contains") {
    return { [condition.field]: { contains: condition.value } };
  }
  return { [condition.field]: { contains_any: condition.values } };
}

function serializeWhen(when: WhenSpec): unknown {
  if (when.kind === "always") return "always";
  if (when.kind === "otherwise") return "otherwise";
  const merged: Record<string, unknown> = {};
  for (const condition of when.conditions) {
    Object.assign(merged, serializeCondition(condition));
  }
  return merged;
}

function serializeTo(to: ToSpec): unknown {
  if (to.kind === "end") return null;
  if (to.kind === "failed") return "failed";
  return to.ids.length === 1 ? to.ids[0] : [...to.ids];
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
  record.config = step.config;
  if (step.extraInputs.length > 0) record.extra_inputs = [...step.extraInputs];
  if (step.outputs.length > 0) {
    record.outputs = step.outputs.map((entry) => {
      const record: Record<string, unknown> = { name: entry.name, format: entry.format === "origin" ? "origin" : serializeFormat(entry.format) };
      if (entry.via !== undefined && entry.format !== "origin") record.via = entry.via;
      if (entry.updateMode !== "overwrite") record.update_mode = entry.updateMode;
      if (entry.consume === "once") record.consume = "once";
      return record;
    });
  }
  if (step.formatRetries !== undefined) record.format_retries = step.formatRetries;
  if (step.onHumanRequest !== undefined) record.on_human_request = step.onHumanRequest;
  if (step.join !== undefined) record.join = step.join;
  if (step.mode !== undefined) record.mode = step.mode;
  return record;
}

function serializeTransition(transition: TransitionDraft): Record<string, unknown> {
  const record: Record<string, unknown> = { ...transition.extra };
  record.from = transition.from;
  record.when = serializeWhen(transition.when);
  record.to = serializeTo(transition.to);
  if (transition.message !== undefined && transition.message !== "") record.message = transition.message;
  if (transition.continue !== undefined) record.continue = transition.continue;
  if (transition.maxLoops !== undefined) record.max_loops = transition.maxLoops;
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
  if (draft.transitions.length > 0) {
    body.transitions = draft.transitions.map(serializeTransition);
  }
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

// ---------- 校验（templates.md §9；error 阻止保存，warning 只提示） ----------

export interface ValidationIssue {
  severity: "error" | "warning";
  message: string;
}

/** 步骤名命名规则（§9）：小写字母开头，数字下划线，≤32 字符，保留字拒收。 */
export const STEP_NAME_PATTERN = /^[a-z][a-z0-9_]{0,31}$/;
const RESERVED_STEP_NAMES = new Set(["main", "_main", "failed"]);

export function isValidStepName(name: string): boolean {
  return STEP_NAME_PATTERN.test(name) && !RESERVED_STEP_NAMES.has(name) && !name.endsWith("__formatter");
}

/** 模板名规则（§2.1）：不得以 __ 开头（系统隐式模板命名空间）。 */
export function isValidTemplateName(name: string): boolean {
  return name.length > 0 && !name.startsWith("__");
}

function stepById(draft: TemplateDraft, id: string): StepDraft | undefined {
  return draft.steps.find((step) => step.id === id);
}

/** from 步骤 outputs 条目可引用的名字：enum / number / boolean / string 条目按条目名，object 条目按字段名（字段提升）。 */
export function contractFields(step: StepDraft | undefined): { scalars: string[]; lists: string[] } {
  if (!step) return { scalars: [], lists: [] };
  const scalars: string[] = [];
  const lists: string[] = [];
  for (const entry of step.outputs) {
    if (entry.format === "origin") continue;
    if (entry.format.type === "object") {
      for (const field of entry.format.fields ?? []) {
        (isListField(field) ? lists : scalars).push(field.replace(/\[\]$/, ""));
      }
    } else if (entry.format.type === "list") {
      lists.push(entry.name);
    } else {
      scalars.push(entry.name);
    }
  }
  return { scalars, lists };
}

function validateCondition(draft: TemplateDraft, transition: TransitionDraft, condition: WhenCondition, issues: ValidationIssue[]): void {
  if (condition.field === "status") {
    const pool = condition.op === "in" ? condition.values : [condition.value];
    for (const status of pool) {
      if (!(TERMINAL_STATUSES as readonly string[]).includes(status)) {
        issues.push({ severity: "error", message: `${transition.from}: status must be one of completed/failed/error/cancelled` });
      }
    }
    if (condition.op === "contains" || condition.op === "contains_any") {
      issues.push({ severity: "error", message: `${transition.from}: contains operators do not apply to status` });
    }
    return;
  }
  if (!condition.field.startsWith("output.")) {
    issues.push({ severity: "error", message: `${transition.from}: condition key must be status or output.<name>` });
    return;
  }
  const name = condition.field.slice("output.".length);
  const { scalars, lists } = contractFields(stepById(draft, transition.from));
  if (!scalars.includes(name) && !lists.includes(name)) {
    issues.push({ severity: "error", message: `${transition.from}: output.${name} is not declared in its response requirement` });
    return;
  }
  const isList = lists.includes(name);
  if (isList && (condition.op === "match" || condition.op === "in")) {
    issues.push({ severity: "error", message: `${transition.from}: output.${name} is a list field, use contains/contains_any` });
  }
  if (!isList && (condition.op === "contains" || condition.op === "contains_any")) {
    issues.push({ severity: "error", message: `${transition.from}: output.${name} is a scalar field, use match/in` });
  }
  const operandCount = condition.op === "match" || condition.op === "contains" ? (condition.value === "" ? 0 : 1) : condition.values.length;
  if (operandCount === 0) {
    issues.push({ severity: "error", message: `${transition.from}: condition on output.${name} needs a value` });
  }
  if ((condition.op === "in" || condition.op === "contains_any") && condition.values.length > 32) {
    issues.push({ severity: "error", message: `${transition.from}: ${condition.op} operand list is limited to 32 items` });
  }
}

function detectCycle(draft: TemplateDraft, from: string): string[] | null {
  // 沿步骤间出边找环；null / failed 目标不入图。返回环上的步骤链（含起点两次）或 null。
  const visited = new Set<string>();
  const stack: string[] = [];
  const dfs = (current: string): string[] | null => {
    if (stack.includes(current)) {
      return [...stack.slice(stack.indexOf(current)), current];
    }
    if (visited.has(current)) return null;
    visited.add(current);
    stack.push(current);
    for (const transition of draft.transitions) {
      if (transition.from !== current || transition.to.kind !== "steps") continue;
      for (const target of transition.to.ids) {
        const cycle = dfs(target);
        if (cycle) return cycle;
      }
    }
    stack.pop();
    return null;
  };
  return dfs(from);
}

/**
 * 全量校验。error = 服务端 400 会同款拒收（保存拦截）；warning = 运行期风险
 * （环缺循环预算意识 / 无 otherwise 兜底 / 从 entry 不可达），不阻断。
 */
export function validateTemplate(draft: TemplateDraft): ValidationIssue[] {
  const issues: ValidationIssue[] = [];

  // 模板名与 entry
  if (!isValidTemplateName(draft.name)) {
    issues.push({ severity: "error", message: "template name is required and must not start with __" });
  }
  if (draft.steps.length === 0) {
    issues.push({ severity: "error", message: "add at least one step" });
  }
  if (draft.steps.length > 16) {
    issues.push({ severity: "error", message: `step limit exceeded: ${draft.steps.length} / 16` });
  }
  if (draft.transitions.length > 64) {
    issues.push({ severity: "error", message: `transition limit exceeded: ${draft.transitions.length} / 64` });
  }
  if (draft.steps.length > 0 && !stepById(draft, draft.entry)) {
    issues.push({ severity: "error", message: `entry step "${draft.entry || "?"}" is not declared` });
  }

  // 步骤级
  const artifactKeys = new Map<string, string>();
  for (const step of draft.steps) {
    if (!isValidStepName(step.id)) {
      issues.push({ severity: "error", message: `step name "${step.id}" is invalid (lowercase a-z0-9_, not reserved)` });
    }
    if (step.config.trim() === "") {
      issues.push({ severity: "error", message: `${step.id}: instruction (config) is required` });
    }
    if (step.type === "human") {
      if (step.provider !== undefined || (step.agent !== undefined && step.agent !== null) || (step.thoughtLevel !== undefined && step.thoughtLevel !== null)) {
        issues.push({ severity: "error", message: `${step.id}: human steps must not declare provider/agent/thought_level` });
      }
      for (const entry of step.outputs) {
        if (entry.format !== "origin" && entry.format.type !== "enum") {
          issues.push({ severity: "error", message: `${step.id}: human steps allow enum / origin output entries only` });
        }
      }
      if (step.onHumanRequest !== undefined) {
        issues.push({ severity: "error", message: `${step.id}: human steps must not declare on_human_request` });
      }
    }
    if (step.type === "agent" && (step.provider === undefined || step.provider === "")) {
      issues.push({ severity: "error", message: `${step.id}: agent steps require a provider` });
    }
    if (step.timeoutSeconds !== undefined && step.timeoutSeconds !== null && step.timeoutSeconds <= 0) {
      issues.push({ severity: "error", message: `${step.id}: timeout_seconds must be positive` });
    }
    if (step.formatRetries !== undefined && (!Number.isInteger(step.formatRetries) || step.formatRetries < 0 || step.formatRetries > 2)) {
      issues.push({ severity: "error", message: `${step.id}: format_retries must be 0-2` });
    }
    for (const entry of step.outputs) {
      if (entry.name === "") {
        issues.push({ severity: "error", message: `${step.id}: output entry name is required` });
      } else if (artifactKeys.has(entry.name)) {
        issues.push({ severity: "error", message: `output key "${entry.name}" is written by both ${artifactKeys.get(entry.name)} and ${step.id}` });
      } else {
        artifactKeys.set(entry.name, step.id);
      }
      if (entry.format !== "origin") {
        if (entry.format.type === "enum" && (entry.format.values ?? []).length === 0) {
          issues.push({ severity: "error", message: `${step.id}: enum entry "${entry.name}" needs at least one value` });
        }
        if (entry.format.type === "object" && (entry.format.fields ?? []).length === 0) {
          issues.push({ severity: "error", message: `${step.id}: object entry "${entry.name}" needs at least one field` });
        }
        if (step.type === "human" && entry.format.type !== "enum") {
          issues.push({ severity: "error", message: `${step.id}: human steps only allow enum / origin output entries` });
        }
      }
    }
    for (const key of step.extraInputs) {
      if (!artifactKeys.has(key)) {
        issues.push({ severity: "error", message: `${step.id}: extra input "${key}" has no writer step` });
      }
    }
  }

  // deliverables / final_response 引用的 key 必须有写入声明（§9）
  for (const key of draft.deliverables) {
    if (!artifactKeys.has(key)) {
      issues.push({ severity: "error", message: `deliverable "${key}" has no writer step` });
    }
  }
  if (draft.finalResponse.kind === "artifact" && !artifactKeys.has(draft.finalResponse.key)) {
    issues.push({ severity: "error", message: `final_response key "${draft.finalResponse.key}" has no writer step` });
  }

  // 模板级数值范围（§9 分流 / 接续 / 超时类规则）
  if (draft.timeoutSeconds !== null && draft.timeoutSeconds <= 0) {
    issues.push({ severity: "error", message: "timeout_seconds must be positive" });
  }
  if (draft.maxParallel !== null && (!Number.isInteger(draft.maxParallel) || draft.maxParallel < 1 || draft.maxParallel > 8)) {
    issues.push({ severity: "error", message: "max_parallel must be 1-8" });
  }
  if (draft.maxResumeDepth !== null && (!Number.isInteger(draft.maxResumeDepth) || draft.maxResumeDepth < 1 || draft.maxResumeDepth > 10)) {
    issues.push({ severity: "error", message: "max_resume_depth must be 1-10" });
  }
  if (draft.formatter !== null && draft.formatter.provider.trim() === "") {
    issues.push({ severity: "error", message: "formatter provider is required" });
  }
  if (draft.onAbnormalExit === "resume" && draft.steps.some((step) => step.mode === "parallel")) {
    issues.push({ severity: "error", message: "parallel templates cannot use resume (use restart or serial mode)" });
  }

  // 转移级
  const byFrom = new Map<string, TransitionDraft[]>();
  for (const transition of draft.transitions) {
    if (!stepById(draft, transition.from)) {
      issues.push({ severity: "error", message: `transition from undeclared step "${transition.from}"` });
      continue;
    }
    if (transition.to.kind === "steps") {
      for (const target of transition.to.ids) {
        if (!stepById(draft, target)) {
          issues.push({ severity: "error", message: `${transition.from}: transition target "${target}" is not declared` });
        }
      }
      if (transition.to.ids.length === 0) {
        issues.push({ severity: "error", message: `${transition.from}: transition target list is empty` });
      }
      if (new Set(transition.to.ids).size !== transition.to.ids.length) {
        issues.push({ severity: "error", message: `${transition.from}: transition target list has duplicates` });
      }
    }
    if (transition.continue === true && transition.to.kind !== "steps") {
      issues.push({ severity: "error", message: `${transition.from}: continue rules must target steps` });
    }
    if (transition.when.kind === "otherwise" && transition.continue === true) {
      issues.push({ severity: "error", message: `${transition.from}: otherwise cannot declare continue` });
    }
    if (transition.maxLoops !== undefined && (transition.maxLoops < 1 || transition.maxLoops > 10)) {
      issues.push({ severity: "error", message: `${transition.from}: max_loops must be 1-10` });
    }
    if (transition.when.kind === "conditions") {
      if (transition.when.conditions.length === 0) {
        issues.push({ severity: "error", message: `${transition.from}: condition rule needs at least one condition` });
      }
      const fields = new Set<string>();
      for (const condition of transition.when.conditions) {
        if (fields.has(condition.field)) {
          issues.push({ severity: "error", message: `${transition.from}: duplicate condition on ${condition.field}` });
        }
        fields.add(condition.field);
        validateCondition(draft, transition, condition, issues);
      }
    }
    const list = byFrom.get(transition.from) ?? [];
    list.push(transition);
    byFrom.set(transition.from, list);
  }

  // 环：合法（配 max_loops），但提醒作者确认循环预算——排在 otherwise 之前，
  // 状态栏一句话口径里环的优先级更高（画布上更直观）
  if (draft.entry && stepById(draft, draft.entry)) {
    const cycle = detectCycle(draft, draft.entry);
    if (cycle) {
      issues.push({ severity: "warning", message: `cycle detected: ${cycle.join(" → ")} (check max_loops budget)` });
    }
    // 从 entry 不可达的步骤
    const reachable = new Set<string>();
    const walk = (current: string) => {
      if (reachable.has(current)) return;
      reachable.add(current);
      for (const transition of draft.transitions) {
        if (transition.from !== current || transition.to.kind !== "steps") continue;
        transition.to.ids.forEach(walk);
      }
    };
    walk(draft.entry);
    for (const step of draft.steps) {
      if (!reachable.has(step.id)) {
        issues.push({ severity: "warning", message: `${step.id} is unreachable from entry ${draft.entry}` });
      }
    }
  }

  // otherwise 至多一条且必须位列最后（§4.1）；always 的约束（§4.1.1）
  for (const [from, list] of byFrom) {
    const otherwiseRules = list.filter((t) => t.when.kind === "otherwise");
    if (otherwiseRules.length > 1) {
      issues.push({ severity: "error", message: `${from}: at most one otherwise rule` });
    }
    const last = list[list.length - 1];
    if (otherwiseRules.length === 1 && last.when.kind !== "otherwise") {
      issues.push({ severity: "error", message: `${from}: otherwise must be the last rule` });
    }
    const alwaysRules = list.filter((t) => t.when.kind === "always");
    if (alwaysRules.length > 0 && otherwiseRules.length > 0) {
      issues.push({ severity: "error", message: `${from}: cannot mix always and otherwise` });
    }
    for (const rule of alwaysRules) {
      const index = list.indexOf(rule);
      if (rule.continue !== true && index < list.length - 1) {
        issues.push({ severity: "error", message: `${from}: always without continue must be the last rule` });
      }
    }
    // 缺 otherwise 兜底：有出向规则但无 otherwise → 运行期 no_transition 风险（§4.1.2）
    if (list.length > 0 && otherwiseRules.length === 0 && alwaysRules.length === 0) {
      issues.push({ severity: "warning", message: `${from} has no otherwise fallback (runtime no_transition risk)` });
    }
  }

  return issues;
}

/** 取阻止保存的第一条 error（状态栏一句话口径）；没有 error 时取第一条 warning。 */
export function firstIssue(issues: ValidationIssue[]): ValidationIssue | null {
  return issues.find((issue) => issue.severity === "error") ?? issues[0] ?? null;
}

// ---------- 画布辅助 ----------

/** 终态伪节点的画布 id（END = to null，FAILED = to "failed"）。 */
export const END_NODE_ID = "$end";
export const FAILED_NODE_ID = "$failed";

/** 画布转移的边标签（S3.3 定稿图口径）：status 条件只显示值，output 条件显示 name = value。 */
export function transitionEdgeLabel(transition: TransitionDraft): string {
  let text: string;
  if (transition.when.kind === "always") {
    text = "always";
  } else if (transition.when.kind === "otherwise") {
    text = "otherwise";
  } else {
    const parts = transition.when.conditions.map((condition) => {
      if (condition.field === "status") {
        return condition.op === "in" ? `status in ${condition.values.join("/")}` : condition.value;
      }
      const name = condition.field.slice("output.".length);
      if (condition.op === "match") return `${name}=${condition.value}`;
      if (condition.op === "in") return `${name} in ${condition.values.join("/")}`;
      if (condition.op === "contains") return `${name} ∋ ${condition.value}`;
      return `${name} ∩ ${condition.values.join("/")}`;
    });
    text = parts[0] ?? "";
    if (transition.when.conditions.length > 1) {
      text += ` +${transition.when.conditions.length - 1}`;
    }
  }
  if (transition.maxLoops !== undefined) {
    text += ` · ⟳${transition.maxLoops}`;
  }
  return text;
}

/** ROUTES 页签的规则行摘要（S3.3 / S3.3.1 口径，与边标签不同：带空格、target 后缀）。 */
export function transitionRowSummary(transition: TransitionDraft): string {
  let head: string;
  if (transition.when.kind === "always") {
    head = "always";
  } else if (transition.when.kind === "otherwise") {
    head = "otherwise";
  } else {
    head = transition.when.conditions
      .map((condition) => {
        if (condition.field === "status") {
          return condition.op === "in" ? `status ∈ ${condition.values.join(", ")}` : `status = ${condition.value}`;
        }
        const name = condition.field.slice("output.".length);
        if (condition.op === "match") return `${name} = ${condition.value}`;
        if (condition.op === "in") return `${name} ∈ ${condition.values.join(", ")}`;
        if (condition.op === "contains") return `${name} contains ${condition.value}`;
        return `${name} contains any of ${condition.values.join(", ")}`;
      })
      .join(" ∧ ");
  }
  const target =
    transition.to.kind === "end" ? "END" : transition.to.kind === "failed" ? "FAILED" : transition.to.ids.join(", ");
  const loops = transition.maxLoops !== undefined ? ` ⟳${transition.maxLoops}` : "";
  return `${head} → ${target}${loops}`;
}

export type NodeLayout = Record<string, { x: number; y: number }>;

/**
 * 确定性分层布局（首次打开、无本地记忆时用）：
 * 列 = 从 entry 出发的最长路径深度（回边不参与定深），列内按步骤声明顺序排行；
 * END / FAILED 伪节点排在最后一列之后，上下叠放。间距定值，保证同一模板
 * 在任何机器上首次打开长得一样。
 */
export function autoLayout(draft: TemplateDraft): NodeLayout {
  // 1) 从 entry 可达集合（visited 守卫，环安全）
  const reachable = new Set<string>();
  const walk = (id: string) => {
    if (reachable.has(id)) return;
    reachable.add(id);
    for (const transition of draft.transitions) {
      if (transition.from !== id || transition.to.kind !== "steps") continue;
      transition.to.ids.forEach(walk);
    }
  };
  if (draft.entry && draft.steps.some((step) => step.id === draft.entry)) {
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
    for (const transition of draft.transitions) {
      if (transition.to.kind !== "steps" || !transition.to.ids.includes(id)) continue;
      if (!draft.steps.some((step) => step.id === transition.from)) continue;
      best = Math.max(best, relax(transition.from) + 1);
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
  layout[FAILED_NODE_ID] = { x: 56 + terminalRank * 248, y: 56 + 116 };
  return layout;
}

/** 新步骤的占位名：step_1、step_2 … 取第一个未被占用的（设计稿 +ADD STEP 浮层注记）。 */
export function nextStepName(draft: TemplateDraft, type: StepType): string {
  const prefix = type === "human" ? "human_" : "step_";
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
    config: "",
    extraInputs: [],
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
    transitions: [],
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
