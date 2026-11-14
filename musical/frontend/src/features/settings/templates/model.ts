// 编排模板的画布编辑模型：模板 DSL（podium/docs/templates.md，协议 v4）与画布
// 草稿之间的解析 / 序列化 / 客户端校验 / 自动布局。
//
// v4（GitLab #151 定稿）核心变化：
// - 路由是步骤的出向行为——只有步骤级 routing（每步一张有序规则表），条目级
//   routing 已删除。规则 when 三形态：true（只能独占一张表）/ "otherwise"
//   （唯一、居末）/ routingCondition 原子合取列表（每颗原子按名引用本步骤声明
//   的非 object 条目；detector 引用内置布尔条目 loop）；
// - outputs 条目只有结构声明对象（enum/list/number/boolean/string/object），
//   origin 格式与条目级 via 已删除；deliverables 字段已删除；
// - 每个步骤有引擎写入的内置条目 <step_id>.step_response（前端展示为
//   「执行输出」/「提交文本」，编排界面不出现 response 字样），detector 另有
//   <step_id>.loop（boolean）；内置条目可被 extra_inputs / final_response 引用。
//
// 其他设计稿决定的取舍（不变）：
// - DSL 里没有坐标（服务端不存布局），画布节点位置是浏览器本地记忆
//   （conductor.templateLayout，见 lib/storage/templateLayout.ts），首次打开走
//   autoLayout() 的确定性分层布局；
// - 编辑器不暴露的 DSL 字段原样保存在 extra 里，
//   序列化时合回，保证「保存后重新打开，结构与保存前一致」；
// - 客户端不做静态校验（模板校验单点化在 podium，Issue #92），编辑器只负责
//   序列化后 POST /api/templates/validate 并展示结果。环不做提示：返工环是
//   编排模板的正常形态，循环上限由作者用 detector 步骤显式表达。

export type StepType = "agent" | "human" | "loop_count_detector" | "for_each";
export type UpdateMode = "overwrite" | "append";
export type JoinMode = "all" | "any";
export type RunMode = "serial" | "parallel";
export type OnHumanRequest = "terminate" | "pause";
export type OnAbnormalExit = "restart" | "resume";

export type FormatType = "number" | "boolean" | "enum" | "string" | "list" | "object";

/** 条目 format 结构声明（templates.md §6.2）；instruction 为 formatter 的提取意图说明（条目卡可编辑，空值不写键）。object 为字段组。 */
export interface FormatSchema {
  type: FormatType;
  values?: string[];
  /** object 的字段清单（object 条目不做路由条件，字段仅作数据声明）。 */
  fields?: string[];
  min?: number | null;
  max?: number | null;
  maxLength?: number | null;
  /** list 的元素 schema（只允许四种标量，不允许嵌套 list）。 */
  items?: FormatSchema | null;
  instruction?: string;
}

/** 读取行为（写入方声明）：always = 长期可读（缺省）；once = 一批读取方消费后即不可见（按批消费，批次身份带 turn 维度）。 */
export type OutputConsume = "always" | "once";

/**
 * outputs 条目（统一数据模型）：step 产出的一个命名类型化值，供路由条件 /
 * extra_inputs / final_response 三个消费口按名引用。v4 只有结构声明对象
 * （原文由内置条目 <step_id>.step_response 承载，无需再起名）。
 */
export interface OutputEntry {
  name: string;
  format: FormatSchema;
  updateMode: UpdateMode;
  consume?: OutputConsume;
}

/** routingCondition 原子操作符（v4 §4.1）：单值操作数 match / contains 用 value 键，in / contains_any 用 values 键。 */
export type ConditionOperator = "match" | "in" | "contains" | "contains_any";

/**
 * 一颗路由条件原子（编辑稿形态）：output = 本步骤声明的非 object 条目名
 * （detector 为内置 loop）；value / values 是文本编辑稿——序列化时按条目类型
 * 转成 JSON 类型值（number → 数字、boolean → 布尔、enum / string → 字符串）。
 */
export interface RoutingAtom {
  output: string;
  op: ConditionOperator;
  value: string;
  values: string[];
}

/**
 * 规则的 when（v4 三形态）：true = 无条件命中（只能独占一张表）；
 * otherwise = 默认规则（每表至多一条、必须最后）；conditions = 原子合取
 * （列表内全部原子命中才命中，AND；OR 靠多规则 + continue 并集表达）。
 */
export type BranchWhen =
  | { kind: "true" }
  | { kind: "otherwise" }
  | { kind: "conditions"; atoms: RoutingAtom[] };

/** 规则目标："end" = 成功收尾（唯一终态目标），其余为步骤 id 列表。 */
export type ToSpec = { kind: "end" } | { kind: "steps"; ids: string[] };

/**
 * 一条路由规则（= 画布一根线，v4 §4.1）。
 * 命中后 continue=true 继续评估本表后续规则（目标取并集），否则本表停止。
 */
export interface BranchDraft {
  /** 客户端本地 id：画布连线与面板行共用一把 key，不写入请求体。 */
  id: string;
  when: BranchWhen;
  to: ToSpec;
  continue?: boolean;
  /** 计数重置声明（Issue #158）：走这条边进入 watch 步骤时，watch 该目标的
   *  detector 轮内计数归零（新一轮循环开始）。仅单目标且目标是某 detector 的
   *  watch 时合法（服务端校验拒收其余形态）。 */
  reset?: boolean;
}

/** loop-count detector 的声明（v4 §4.4）：扁平 watch / limit。
 *  输出是机制内置的布尔条目 loop（路由条件引用裸名），无 outputs 声明。 */
export interface LoopDetectorSpec {
  watch: string;
  limit: number;
}

/**
 * 一个 provider 候选（agent 步骤 providers 列表的项）：provider 必填非空；
 * agent / model / thought_level 可选覆盖，null / undefined = 用该 provider
 * 自身的缺省行为。声明顺序即执行顺序，第一家是缺省执行者。
 */
export interface ProviderCandidate {
  source?: SourceState;
  provider: string;
  agent?: string | null;
  model?: string | null;
  thoughtLevel?: string | null;
}

/** detector 路由条件引用的内置条目名（templates.md §4.4）。 */
export const DETECTOR_LOOP_ENTRY = "loop";

/** 内置条目键后缀：每个步骤完成时引擎把执行输出写入 <step_id>.step_response。 */
export const BUILTIN_RESPONSE_KEY_SUFFIX = ".step_response";

/** 步骤的内置条目键（数据值形态；界面显示名 StepResponse，见 #154）。 */
export function builtinResponseKey(stepId: string): string {
  return `${stepId}${BUILTIN_RESPONSE_KEY_SUFFIX}`;
}

/** 内置条目的界面显示名（#154）：统一 StepResponse（human / agent 同名）。 */
export function builtinResponseLabel(step: Pick<StepDraft, "type">): string {
  // 非用户输入一律英文（#154）：内置条目显示名统一 StepResponse；human / agent
  // 的类型差异由步骤 id 表达，不再用两个中文词区分。参数保留（调用点已按类型
  // 传参），前缀下划线标注未使用以过 lint。
  void step;
  return "StepResponse";
}

/** 供选择器使用的内置条目选项（extra_inputs / final_response 的 key 空间）。detector 的 loop 不进池（布尔值对注入无意义）。 */
export function builtinArtifactOptions(steps: StepDraft[]): { key: string; label: string }[] {
  return steps.flatMap((step) => [
    { key: builtinResponseKey(step.id), label: `${step.id} · ${builtinResponseLabel(step)}` },
    ...(step.type === "for_each" ? [
      { key: `${step.id}.item`, label: `${step.id} · item` },
      { key: `${step.id}.index`, label: `${step.id} · index` },
      { key: `${step.id}.total`, label: `${step.id} · total` },
    ] : []),
  ]);
}

/** 内置条目键 → 界面显示名（chip 回显用）；非内置键返回 null。 */
export function builtinLabelOf(key: string, steps: StepDraft[]): string | null {
  if (!key.endsWith(BUILTIN_RESPONSE_KEY_SUFFIX)) return null;
  const stepId = key.slice(0, -BUILTIN_RESPONSE_KEY_SUFFIX.length);
  const step = steps.find((item) => item.id === stepId);
  return step ? `${step.id} · ${builtinResponseLabel(step)}` : null;
}

export interface StepDraft {
  source?: SourceState;
  id: string;
  type: StepType;
  /** 以下四组 human / detector 步骤禁声明（templates.md §7 / §4.4）。 */
  provider?: string;
  agent?: string | null;
  thoughtLevel?: string | null;
  /** 步骤级模型（Issue #79）：值透传 baton --model；null = provider 缺省行为。 */
  model?: string | null;
  /**
   * 多 provider 候选列表（agent 步骤专属，两种写法互斥）：声明后引擎按顺序
   * 尝试，第一家失败（额度不足等）切下一家。undefined = 旧单候选写法
   * （上面四个单字段）；非空数组 = 列表写法（序列化只写 providers，不写
   * 四个单字段，与 podium 写入校验的互斥规则一致）。
   */
  providers?: ProviderCandidate[];
  workdir?: string;
  timeoutSeconds?: number | null;
  defaultValue?: string | null;
  /** 两段式补充输入（Issue #219，human 步骤专属）：input_values = 选中后继续
   *  等待补充文本的枚举值（属于第一个 enum 条目的取值域）；input_config = 第二段
   *  等待的提示文案。缺省 / 空 = 单段模式（现状行为）。 */
  inputValues?: string[];
  inputConfig?: string;
  /** loop_count_detector 步骤专属：扁平循环检查声明（watch / limit）。 */
  detector?: LoopDetectorSpec;
  /** for_each 读取的 list 产物。 */
  items?: string;
  /** agent 对话范围：按步骤复用，或按列表项新建。 */
  conversationScope?: "step" | "item";
  /** 步骤指令（agent / human 必填非空；detector 步骤无提示词）。 */
  config: string;
  /** 额外输入声明：读取哪些产物 key，按声明顺序注入（§3）。 */
  extraInputs: string[];
  /** 本步骤唯一的有序路由规则表（v4 §4）；空 = 终态步骤。 */
  routing: BranchDraft[];
  /** 产出条目列表（命名类型化值；不带路由表）。 */
  outputs: OutputEntry[];
  /** 内置原文的读取行为，缺省 always；与自定义 outputs 独立。 */
  stepResponseConsume?: OutputConsume;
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
  finalResponse: FinalResponse;
  timeoutSeconds: number | null;
  maxParallel: number | null;
  onAbnormalExit: OnAbnormalExit;
  maxResumeDepth: number | null;
  formatter: FormatterDraft | null;
  extra: Record<string, unknown>;
}

// ---------- 路由信号（条件可引用的条目词汇表，对齐服务端 step_signal_map） ----------

/** 一颗条件原子可引用的信号：声明的非 object 条目 + detector 的内置 loop。 */
export interface SignalEntry {
  name: string;
  /** 条目类型（object 条目与内置条目 step_response 不做条件）。 */
  kind: "enum" | "number" | "boolean" | "string" | "list";
  /** enum 条目的取值域；非 enum 为 null。 */
  enumValues: string[] | null;
}

/** 本步骤可作路由条件的条目清单（v4 §4.1：detector 只有内置 loop）。 */
export function signalEntries(step: StepDraft | undefined): SignalEntry[] {
  if (!step) return [];
  if (step.type === "loop_count_detector") {
    return [{ name: DETECTOR_LOOP_ENTRY, kind: "boolean", enumValues: null }];
  }
  if (step.type === "for_each") {
    return [{ name: "has_item", kind: "boolean", enumValues: null }];
  }
  const signals: SignalEntry[] = [];
  for (const entry of step.outputs) {
    if (entry.format.type === "object") continue;
    signals.push({
      name: entry.name,
      kind: entry.format.type,
      enumValues: entry.format.type === "enum" ? (entry.format.values ?? []) : null,
    });
  }
  return signals;
}

/** 信号的操作符集：enum / 标量 → match / in；list → contains / contains_any（§4.1）。 */
export function operatorsForSignal(kind: SignalEntry["kind"]): ConditionOperator[] {
  return kind === "list" ? ["contains", "contains_any"] : ["match", "in"];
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

/** 原子操作数统一按文本形态保存（序列化时按条目类型转回 JSON 值）。 */
function asText(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return "";
}

let branchSeq = 0;

/** 本地规则 id：编辑器内部 key，会话内唯一即可。 */
function nextBranchId(): string {
  branchSeq += 1;
  return `br_${Date.now().toString(36)}_${branchSeq}`;
}

const CONDITION_OPERATOR_SET: readonly string[] = ["match", "in", "contains", "contains_any"];

function parseAtom(raw: unknown): RoutingAtom | null {
  const record = asRecord(raw);
  const output = asString(record.output);
  if (!output) return null;
  const op = CONDITION_OPERATOR_SET.includes(record.op as string) ? (record.op as ConditionOperator) : "match";
  // 操作数列表逐项按文本形态保存（数字 / 布尔项序列化时按条目类型转回）
  const values = Array.isArray(record.values) ? record.values.map(asText) : [];
  return {
    output,
    op,
    value: "value" in record ? asText(record.value) : "",
    values,
  };
}

function parseBranchWhen(raw: unknown): BranchWhen {
  if (raw === true) return { kind: "true" };
  if (raw === "otherwise") return { kind: "otherwise" };
  if (Array.isArray(raw)) {
    const atoms = raw.map(parseAtom).filter((atom): atom is RoutingAtom => atom !== null);
    // 空列表在协议里非法（无条件请写 true）；解析容错回退 true，保存由服务端校验兜底
    return atoms.length > 0 ? { kind: "conditions", atoms } : { kind: "true" };
  }
  return { kind: "true" };
}

function parseBranch(raw: unknown): BranchDraft | null {
  const record = asRecord(raw);
  if (!("when" in record)) return null;
  const to = parseTo(record.to);
  const branch: BranchDraft = { id: nextBranchId(), when: parseBranchWhen(record.when), to };
  if (record.continue === true) branch.continue = true;
  if (record.reset === true) branch.reset = true;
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
  const format = parseFormat(record.format);
  // v4 条目只有结构声明对象；origin 字符串等旧形态已由服务端迁移，不应出现——容错丢弃
  if (format === null) return null;
  const entry: OutputEntry = { name, format, updateMode: record.update_mode === "append" ? "append" : "overwrite" };
  if (record.consume === "once") entry.consume = "once";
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

/** Keep the original JSON separate from the form's display values. */
interface SourceState {
  raw: unknown;
  display: Record<string, unknown>;
  edited?: string[];
}

/** Apply only changed or explicitly edited fields to the original JSON. */
function preserveSource(source: SourceState | undefined, current: Record<string, unknown>): unknown {
  if (!source) return current;
  const changed = new Set([
    ...Object.keys(source.display), ...Object.keys(current), ...(source.edited ?? []),
  ].filter((key) => source.edited?.includes(key)
    || JSON.stringify(source.display[key]) !== JSON.stringify(current[key])));
  if (changed.size === 0) return source.raw;
  const result = { ...asRecord(source.raw) };
  for (const key of changed) {
    if (current[key] === undefined) delete result[key];
    else result[key] = current[key];
  }
  return result;
}

const WIRE_FIELDS: Record<string, string[]> = {
  thoughtLevel: ["thought_level"], extraInputs: ["extra_inputs"],
  timeoutSeconds: ["timeout_seconds"], defaultValue: ["default_value"],
  conversationScope: ["conversation_scope"], formatRetries: ["format_retries"],
  onHumanRequest: ["on_human_request"], stepResponseConsume: ["step_response"],
  detector: ["watch", "limit"],
};
const PROVIDER_FIELDS = ["provider", "agent", "model", "thought_level", "providers"];

function editedSource(source: SourceState | undefined, patch: object): SourceState | undefined {
  if (!source) return undefined;
  const edited = Object.keys(patch).flatMap((key) => WIRE_FIELDS[key] ?? [key]);
  return { ...source, edited: [...new Set([...(source.edited ?? []), ...edited])] };
}

/** Apply a form edit, including an explicit choice equal to its display default. */
export function patchStepDraft(step: StepDraft, patch: Partial<StepDraft>): StepDraft {
  const source = editedSource(step.source, patch);
  const next = { ...step, ...patch, source };
  const switchedMode = (Boolean(step.providers?.length) !== Boolean(next.providers?.length));
  if (source && (switchedMode || (patch.type !== undefined && patch.type !== step.type))) {
    source.edited = [...new Set([...(source.edited ?? []), ...PROVIDER_FIELDS])];
  }
  return next;
}

/** Preserve other candidate fields when a single control is edited. */
export function patchProviderCandidate(row: ProviderCandidate, patch: Partial<ProviderCandidate>): ProviderCandidate {
  return { ...row, ...patch, source: editedSource(row.source, patch) };
}

function candidateFields(candidate: ProviderCandidate): Record<string, unknown> {
  return omitEmpty({ provider: candidate.provider, agent: candidate.agent,
    model: candidate.model, thought_level: candidate.thoughtLevel });
}

/** Every received row has a display row, including malformed candidates. */
function parseProviderCandidate(raw: unknown): ProviderCandidate {
  const record = asRecord(raw);
  const candidate: ProviderCandidate = { provider: asString(record.provider) };
  if (typeof record.agent === "string") candidate.agent = record.agent;
  if (typeof record.model === "string") candidate.model = record.model;
  if (typeof record.thought_level === "string") candidate.thoughtLevel = record.thought_level;
  return { ...candidate, source: { raw, display: candidateFields(candidate) } };
}

function parseStep(id: string, raw: unknown): StepDraft {
  const record = asRecord(raw);
  const { type, provider, agent, thought_level, model, providers, config, extra_inputs, outputs, routing, watch, limit, items, conversation_scope, format_retries, on_human_request, join, mode, workdir, timeout_seconds, default_value, input_values, input_config, step_response, ...rest } =
    record;
  const stepType: StepType =
    type === "human" ? "human" : type === "loop_count_detector" ? "loop_count_detector" : type === "for_each" ? "for_each" : "agent";
  const responseConfig = asRecord(step_response);
  const responseConfigValid = step_response !== null && typeof step_response === "object" && !Array.isArray(step_response)
    && Object.keys(responseConfig).every((key) => key === "consume")
    && (!("consume" in responseConfig) || responseConfig.consume === "always" || responseConfig.consume === "once");
  // 非法配置保留给服务端校验，避免编辑器把错误静默改为默认值。
  if ("step_response" in record && !responseConfigValid) rest.step_response = step_response;
  const outputEntries: OutputEntry[] = Array.isArray(outputs)
    ? outputs.map(parseOutputEntry).filter((entry): entry is OutputEntry => entry !== null)
    : [];
  const routingTable: BranchDraft[] = Array.isArray(routing)
    ? routing.map(parseBranch).filter((b): b is BranchDraft => b !== null)
    : [];
  // providers 列表写法（与四个单字段互斥，podium 写入校验的规则）：读到非空
  // 数组即按列表草稿保存；其余形态（缺省 / 非数组）走旧单候选字段
  const providerCandidates: ProviderCandidate[] | undefined = Array.isArray(providers)
    ? providers.map(parseProviderCandidate)
    : undefined;
  const step: StepDraft = {
    id,
    type: stepType,
    provider: typeof provider === "string" ? provider : undefined,
    agent: typeof agent === "string" ? agent : null,
    thoughtLevel: typeof thought_level === "string" ? thought_level : null,
    model: typeof model === "string" ? model : null,
    ...(providerCandidates !== undefined && providerCandidates.length > 0 ? { providers: providerCandidates } : {}),
    workdir: typeof workdir === "string" ? workdir : undefined,
    timeoutSeconds: timeout_seconds !== undefined ? asNumberOrNull(timeout_seconds) : null,
    defaultValue: typeof default_value === "string" ? default_value : null,
    inputValues: Array.isArray(input_values) ? asStringList(input_values) : undefined,
    inputConfig: typeof input_config === "string" ? input_config : undefined,
    detector:
      stepType === "loop_count_detector"
        ? parseDetector({ watch, limit })
        : undefined,
    items: typeof items === "string" ? items : undefined,
    conversationScope: conversation_scope === "item" ? "item" : "step",
    config: asString(config),
    extraInputs: asStringList(extra_inputs),
    routing: routingTable,
    outputs: outputEntries,
    stepResponseConsume: responseConfigValid ? (responseConfig.consume === "once" ? "once" : "always") : undefined,
    formatRetries: typeof format_retries === "number" ? format_retries : undefined,
    onHumanRequest: on_human_request === "pause" || on_human_request === "terminate" ? on_human_request : undefined,
    join: join === "any" || join === "all" ? join : undefined,
    mode: mode === "parallel" || mode === "serial" ? mode : undefined,
    extra: rest,
  };
  step.source = { raw: record, display: serializeStep(step) };
  return step;
}

/** body（api.md §11 的模板 DSL 全文，v4）→ 画布草稿。缺字段按缺省值补。 */
export function parseTemplateBody(body: Record<string, unknown>, nameFallback = ""): TemplateDraft {
  const stepsRecord = asRecord(body.steps);
  const steps = Object.entries(stepsRecord).map(([id, raw]) => parseStep(id, raw));
  const formatterRecord = asRecord(body.formatter);
  // transitions / deliverables 是已废除字段：不进 extra（写回会被服务端 400 拒收）
  const { name, entry, deliverables, transitions, final_response, timeout_seconds, max_parallel, on_abnormal_exit, max_resume_depth, formatter, ...rest } = body;
  void deliverables;
  void transitions;
  const fr = asRecord(final_response);
  return {
    name: asString(name) || nameFallback,
    entry: asString(entry),
    steps,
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

/** 原子操作数的文本编辑稿 → JSON 类型值：number 转数字（空串 / 转不动时原样保留
 *  交给服务端校验点名，不静默变 0）、boolean 转布尔、enum / string 原样。 */
function typedOperand(text: string, kind: SignalEntry["kind"] | undefined): string | number | boolean {
  if (kind === "number") {
    if (text.trim() === "") return text;
    const parsed = Number(text);
    return Number.isFinite(parsed) ? parsed : text;
  }
  if (kind === "boolean") return text === "true";
  return text;
}

function serializeAtom(atom: RoutingAtom, signalBy: Map<string, SignalEntry>): Record<string, unknown> {
  const kind = signalBy.get(atom.output)?.kind;
  if (atom.op === "in" || atom.op === "contains_any") {
    return { output: atom.output, op: atom.op, values: atom.values.map((value) => typedOperand(value, kind)) };
  }
  return { output: atom.output, op: atom.op, value: typedOperand(atom.value, kind) };
}

function serializeBranchWhen(when: BranchWhen, signalBy: Map<string, SignalEntry>): unknown {
  if (when.kind === "true") return true;
  if (when.kind === "otherwise") return "otherwise";
  return when.atoms.map((atom) => serializeAtom(atom, signalBy));
}

function serializeTo(to: ToSpec): unknown {
  if (to.kind === "end") return "end";
  return to.ids.length === 1 ? to.ids[0] : [...to.ids];
}

function serializeBranch(branch: BranchDraft, signalBy: Map<string, SignalEntry>): Record<string, unknown> {
  const record: Record<string, unknown> = { when: serializeBranchWhen(branch.when, signalBy), to: serializeTo(branch.to) };
  if (branch.continue === true) record.continue = true;
  if (branch.reset === true) record.reset = true;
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
  if (schema.instruction !== undefined && schema.instruction !== "") record.instruction = schema.instruction;
  return record;
}

function serializeStep(step: StepDraft): Record<string, unknown> {
  const record: Record<string, unknown> = { ...step.extra };
  if (step.stepResponseConsume !== undefined) delete record.step_response;
  if (step.stepResponseConsume === "once") record.step_response = { consume: "once" };
  if (step.type !== "agent") record.type = step.type;
  // New steps require a provider at write time; the server reports missing values.
  // Changing provider mode is explicit. Reading mixed syntax preserves both forms.
  const agentOnly = step.type === "agent";
  if (agentOnly && step.providers !== undefined && step.providers.length > 0) {
    record.providers = step.providers.map((candidate) => preserveSource(candidate.source, candidateFields(candidate)));
  } else {
    if (agentOnly && typeof step.provider === "string" && step.provider !== "") record.provider = step.provider;
    if (agentOnly && step.agent !== undefined && step.agent !== null) record.agent = step.agent;
    if (agentOnly && step.thoughtLevel !== undefined && step.thoughtLevel !== null) record.thought_level = step.thoughtLevel;
    if (agentOnly && step.model !== undefined && step.model !== null) record.model = step.model;
  }
  if (agentOnly && step.conversationScope === "item") record.conversation_scope = "item";
  if (step.type !== "for_each" && step.workdir !== undefined && step.workdir !== "") record.workdir = step.workdir;
  if (step.type === "agent" && step.timeoutSeconds !== undefined && step.timeoutSeconds !== null) record.timeout_seconds = step.timeoutSeconds;
  if (step.type === "human" && step.defaultValue != null) record.default_value = step.defaultValue;
  // 两段式补充输入（Issue #219）：只在 human 步骤写这两个键；勾选值为空时不写
  // input_values（缺省 = 单段模式），input_config 空串不写（服务端要求两键成对）。
  if (step.type === "human" && step.inputValues !== undefined && step.inputValues.length > 0) {
    record.input_values = [...step.inputValues];
  }
  if (step.type === "human" && step.inputConfig !== undefined && step.inputConfig !== "") {
    record.input_config = step.inputConfig;
  }
  if (step.type === "loop_count_detector" && step.detector) {
    record.watch = step.detector.watch;
    record.limit = step.detector.limit;
  }
  if (step.type === "for_each") record.items = step.items ?? "";
  if (step.type !== "loop_count_detector" && step.type !== "for_each") record.config = step.config;
  if (step.type !== "for_each" && step.extraInputs.length > 0) record.extra_inputs = [...step.extraInputs];
  if (step.routing.length > 0) {
    // 条件原子按名引用本步骤的条目：序列化前建信号表，把文本操作数转回 JSON 类型值
    const signalBy = new Map(signalEntries(step).map((signal) => [signal.name, signal]));
    record.routing = step.routing.map((branch) => serializeBranch(branch, signalBy));
  }
  if (step.type !== "for_each" && step.outputs.length > 0) {
    record.outputs = step.outputs.map((entry) => {
      const outputRecord: Record<string, unknown> = { name: entry.name, format: serializeFormat(entry.format) };
      if (entry.updateMode !== "overwrite") outputRecord.update_mode = entry.updateMode;
      if (entry.consume === "once") outputRecord.consume = "once";
      return outputRecord;
    });
  }
  if (step.type !== "for_each" && step.formatRetries !== undefined) record.format_retries = step.formatRetries;
  if (step.type !== "for_each" && step.onHumanRequest !== undefined) record.on_human_request = step.onHumanRequest;
  if (step.type !== "for_each" && step.join !== undefined) record.join = step.join;
  if (step.type !== "for_each" && step.mode !== undefined) record.mode = step.mode;
  return preserveSource(step.source, record) as Record<string, unknown>;
}

/**
 * 草稿 → 请求体（POST /api/templates、PUT /api/templates/{name} 共用）。
 * 只写有语义差别的字段：缺省值（overwrite / serial / restart / last_step）不落盘，
 * 与 templates.md §10 示例的精简写法保持一致。
 */
export function serializeTemplateDraft(draft: TemplateDraft): Record<string, unknown> {
  const steps: Record<string, unknown> = {};
  for (const step of draft.steps) {
    // 重复 id 显式报错（Issue #165）：对象键赋值会静默覆盖同名步骤（丢数据），
    // 正常路径不会发生（改名提交制 + patchStep 冲突防线），此处兜底拒绝序列化
    if (step.id in steps) {
      throw new Error(`duplicate step id: ${step.id}`);
    }
    steps[step.id] = serializeStep(step);
  }
  const body: Record<string, unknown> = { ...draft.extra };
  body.name = draft.name;
  body.entry = draft.entry;
  body.steps = steps;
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

/** 步骤的全部出向目标步骤 id（图遍历 / 画布连线用；"end" 不算边）。 */
export function stepTargets(step: StepDraft | undefined): string[] {
  if (!step) return [];
  const targets: string[] = [];
  for (const branch of step.routing) {
    if (branch.to.kind === "steps") targets.push(...branch.to.ids);
  }
  return targets;
}

/**
 * 画布节点 / 移动端节点卡的执行者行文案（C/Step Node 定稿：provider · agent）。
 * providers 列表写法显示第一家与候选总数（×N，N = 候选总数；单候选列表与
 * 旧格式不加标记）；human 步骤显示 type: human。
 */
export function stepTargetLine(step: StepDraft): string {
  if (step.type === "human") {
    // 两段式（Issue #219）：声明了 input_values 的 human 步骤在选择后还会收
    // 补充文本，画布节点行加标记区分单段 / 两段形态。
    return step.inputValues && step.inputValues.length > 0
      ? "type: human · choice+input"
      : "type: human";
  }
  if (step.type === "loop_count_detector") return `Loop detector · ${step.detector?.watch ?? "—"}`;
  if (step.type === "for_each") return `For each · ${step.items ?? "—"}`;
  const first = step.providers?.[0];
  if (first) {
    const count = step.providers?.length ?? 0;
    return `Agent · ${first.provider}${first.agent ? ` · ${first.agent}` : ""}${count > 1 ? ` ×${count}` : ""}`;
  }
  return `Agent · ${step.provider ?? "—"}${step.agent ? ` · ${step.agent}` : ""}`;
}

// ---------- 画布辅助 ----------

/** 终态伪节点的画布 id（END = to "end"；FAILED 随 v3 失败终止目标删除）。 */
export const END_NODE_ID = "$end";

/** 一颗条件原子的连线标签片段：match 用 =、in 用集合、contains 用 ∋、contains_any 用 ∩。 */
function atomEdgeLabel(atom: RoutingAtom): string {
  if (atom.op === "match") return `${atom.output}=${atom.value}`;
  if (atom.op === "in") return `${atom.output} in ${atom.values.join("/")}`;
  if (atom.op === "contains") return `${atom.output} ∋ ${atom.value}`;
  return `${atom.output} ∩ ${atom.values.join("/")}`;
}

/** 画布规则的边标签（v4 §4.1 口径）：true / otherwise / 原子合取（∧ 连接，原子自带条目名）。 */
export function branchEdgeLabel(branch: BranchDraft): string {
  let text: string;
  if (branch.when.kind === "true") {
    text = "always";
  } else if (branch.when.kind === "otherwise") {
    text = "otherwise";
  } else if (branch.when.atoms.length === 0) {
    text = "conditions";
  } else {
    text = branch.when.atoms.map(atomEdgeLabel).join(" ∧ ");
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

/** 新步骤的占位名：step_1、human_1、loop_1 … 取第一个未被占用的（设计稿 +ADD STEP 浮层注记）。 */
export function nextStepName(draft: TemplateDraft, type: StepType): string {
  const prefix = type === "human" ? "human_" : type === "loop_count_detector" ? "loop_" : type === "for_each" ? "each_" : "step_";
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
    items: type === "for_each" ? "" : undefined,
    conversationScope: "step",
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
    finalResponse: { kind: "last_step" },
    timeoutSeconds: null,
    maxParallel: null,
    onAbnormalExit: "restart",
    maxResumeDepth: null,
    formatter: null,
    extra: {},
  };
}
