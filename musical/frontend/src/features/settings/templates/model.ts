// Canvas model for template DSL v4 (podium/docs/templates.md):
// parse and serialize display drafts, preserve source fields, and arrange nodes.
//
// Protocol v4 (Issue #151):
// - Routing belongs to each step as one ordered table; per-output routing is gone.
//   A rule uses true (the table's only rule), otherwise (unique and last),
//   or a conjunction of conditions referencing the step's non-object outputs.
//   Detectors reference the built-in boolean output loop.
// - Output schemas support enum/list/number/boolean/string/object.
//   The origin format, per-output via, and deliverables are removed.
// - The engine writes <step_id>.step_response, displayed as StepResponse.
//   Detectors additionally write <step_id>.loop (boolean).
//   Built-in outputs may be referenced by extra_inputs and final_response.
//
// Canvas and editing decisions:
// - Coordinates are separate from the DSL. The canvas resource stores layout;
//   conductor.templateLayout is the legacy local storage source.
//   autoLayout() supplies a deterministic initial layout when none is saved.
// - Fields not exposed by the form remain in extra. Source snapshots retain
//   original step values until the corresponding display fields are edited.
// - Podium owns semantic validation. The editor posts the serialized body to
//   /api/templates/validate and displays its report. Cycles are normal workflow
//   structures; authors declare iteration limits with detector steps.

export type StepType = "agent" | "human" | "loop_count_detector" | "for_each" | "sub_template" | "auto_reply";
export type UpdateMode = "overwrite" | "append";
export type JoinMode = "all" | "any";
export type RunMode = "serial" | "parallel";
export type OnHumanRequest = "terminate" | "pause";
export type OnAbnormalExit = "restart" | "resume";
export type NumericDraft = number | string | null;

export type FormatType = "number" | "boolean" | "enum" | "string" | "list" | "object";

/** Output schema (§6.2); instruction guides extraction, and object declares a field group. */
export interface FormatSchema {
  type: FormatType;
  values?: string[];
  /** Object field names. Object outputs cannot be used as routing conditions. */
  fields?: string[];
  min?: NumericDraft;
  max?: NumericDraft;
  maxLength?: NumericDraft;
  /** List element schema: four scalar types only, without nested lists. */
  items?: FormatSchema | null;
  instruction?: string;
}

/** Writer-declared consumption: always remains readable; once is consumed by a turn-specific reader batch. */
export type OutputConsume = "always" | "once";

/** A named typed step output referenced by routing, extra_inputs and final_response. Raw text uses the built-in step_response output. */
export interface OutputEntry {
  name: string;
  format: FormatSchema;
  updateMode: UpdateMode;
  consume?: OutputConsume;
}

/** Condition operators (§4.1): match/contains use value; in/contains_any use values. */
export type ConditionOperator = "match" | "in" | "contains" | "contains_any";

/** A condition draft references a non-object output (or detector loop). Operands are edited as text, then serialized according to the declared output type. */
export interface RoutingAtom {
  output: string;
  op: ConditionOperator;
  value: string;
  values: string[];
}

/** Rule forms: true is exclusive; otherwise is unique and last; conditions are ANDed. Multiple rules with continue express OR through a union of targets. */
export type BranchWhen =
  | { kind: "true" }
  | { kind: "otherwise" }
  | { kind: "conditions"; atoms: RoutingAtom[] };

/** A successful end target, or a list of step IDs. */
export type ToSpec = { kind: "end" } | { kind: "steps"; ids: string[] };

/** One routing rule and canvas edge. continue=true evaluates later rules and combines their targets. */
export interface BranchDraft {
  /** Local edge/panel key; never sent in the request body. */
  id: string;
  when: BranchWhen;
  to: ToSpec;
  continue?: boolean;
  conversation?: "new" | "reuse";
  /** Reset detector counters when entering their watched step through this rule. The server permits only a single watched target without continue. */
  reset?: boolean;
}

/** A loop detector declares watch and limit, and produces the built-in boolean loop without an outputs declaration. */
export interface LoopDetectorSpec {
  watch: string;
  limit: number | string;
}

/** An auto reply step declares the reply limit and text; routing branches on the built-in boolean auto_reply. */
export interface AutoReplySpec {
  /** Maximum auto replies before the limit output; 0 sends the limit output on the first entry. */
  maxReplyCount: NumericDraft;
  /** Reply text sent while under the limit; stored verbatim. */
  content: string;
}

/** One ordered provider candidate. provider is required; null/undefined overrides use provider defaults. The first candidate executes first. */
export interface ProviderCandidate {
  source?: SourceState;
  provider: string;
  agent?: string | null;
  model?: string | null;
  thoughtLevel?: string | null;
}

/** Built-in detector output name used by routing conditions (§4.4). */
export const DETECTOR_LOOP_ENTRY = "loop";

/** Built-in auto-reply output name used by routing conditions (templates.md §4.4.4). */
export const AUTO_REPLY_ENTRY = "auto_reply";

/** Suffix of the raw execution output written by the engine when a step completes. */
export const BUILTIN_RESPONSE_KEY_SUFFIX = ".step_response";
export const ORIGINAL_REQUIREMENT_ARTIFACT = "OriginalRequirement";

/** Return the built-in artifact key; its display label is StepResponse (Issue #154). */
export function builtinResponseKey(stepId: string): string {
  return `${stepId}${BUILTIN_RESPONSE_KEY_SUFFIX}`;
}

/** Shared StepResponse display label for human and agent steps (Issue #154). */
export function builtinResponseLabel(step: Pick<StepDraft, "type">): string {
  // System labels use English. Both step types display StepResponse;
  // the step ID distinguishes their source. Keep the parameter because callers
  // already pass the step type, even though the shared label does not depend on it.
  void step;
  return "StepResponse";
}

/** Built-in artifact choices for extra_inputs/final_response. Detector loop is not offered for prompt injection. */
export function builtinArtifactOptions(steps: StepDraft[]): { key: string; label: string }[] {
  return steps.flatMap((step) => [
    { key: builtinResponseKey(step.id), label: `${step.id} · ${builtinResponseLabel(step)}` },
    ...(step.type === "for_each" ? [
      { key: `${step.id}.item`, label: `${step.id} · item` },
      { key: `${step.id}.index`, label: `${step.id} · index` },
      { key: `${step.id}.total`, label: `${step.id} · total` },
    ] : []),
    ...(step.type === "auto_reply" ? [
      { key: `${step.id}.${AUTO_REPLY_ENTRY}`, label: `${step.id} · ${AUTO_REPLY_ENTRY}` },
    ] : []),
  ]);
}

/** Map a built-in key to its chip label; return null for other keys. */
export function builtinLabelOf(key: string, steps: StepDraft[]): string | null {
  if (key.endsWith(BUILTIN_RESPONSE_KEY_SUFFIX)) {
    const stepId = key.slice(0, -BUILTIN_RESPONSE_KEY_SUFFIX.length);
    const step = steps.find((item) => item.id === stepId);
    return step ? `${step.id} · ${builtinResponseLabel(step)}` : null;
  }
  if (key.endsWith(`.${AUTO_REPLY_ENTRY}`)) {
    const stepId = key.slice(0, -(AUTO_REPLY_ENTRY.length + 1));
    const step = steps.find((item) => item.id === stepId && item.type === "auto_reply");
    return step ? `${step.id} · ${AUTO_REPLY_ENTRY}` : null;
  }
  return null;
}

export interface StepDraft {
  templateRef?: string;
  inputBindings?: Record<string, string>;
  source?: SourceState;
  id: string;
  type: StepType;
  /** These four fields are forbidden on human and detector steps (§7/§4.4). */
  provider?: string;
  agent?: string | null;
  thoughtLevel?: string | null;
  /** Step model passed to baton --model; null uses provider defaults. */
  model?: string | null;
  /** Ordered candidates for an agent step. New drafts write either this list or the singular fields. Existing mixed syntax remains unchanged until explicitly edited. */
  providers?: ProviderCandidate[];
  workdir?: string;
  timeoutSeconds?: NumericDraft;
  defaultValue?: string | null;
  /** Human follow-up input prompts keyed by values from the single enum output. */
  inputPrompts?: Record<string, string>;
  /** Loop detector declaration: watch and limit. */
  detector?: LoopDetectorSpec;
  /** Auto reply declaration: max reply count and reply text. */
  autoReply?: AutoReplySpec;
  /** List artifact read by a for_each step. */
  items?: string;
  /** Reuse an agent conversation per step, or start one per list item. */
  conversationScope?: "step" | "item";
  /** Agent/human instruction; detectors have no prompt. */
  config: string;
  /** Additional artifact keys, injected in declaration order (§3). */
  extraInputs: string[];
  /** Prompt heading text keyed by the selected artifact key. */
  extraInputTitles: Record<string, string>;
  /** The step's ordered routing table; empty means no outgoing routes. */
  routing: BranchDraft[];
  /** Named typed outputs, without individual routing tables. */
  outputs: OutputEntry[];
  /** Consumption of the built-in raw response; defaults to always and is independent of custom outputs. */
  stepResponseConsume?: OutputConsume;
  /** Repair retries after the initial attempt, from 0 through 2 (§6.5). */
  formatRetries?: number | string;
  onHumanRequest?: OnHumanRequest;
  join?: JoinMode;
  mode?: RunMode;
  extra: Record<string, unknown>;
}

export type FinalResponse = { kind: "last_step" } | { kind: "artifact"; key: string };

/** Template-level formatter executor; provider and agent are the only fields (§2.1). */
export interface FormatterDraft {
  provider: string;
  agent: string | null;
}

export interface TemplateDraft {
  inputs?: string[];
  name: string;
  entry: string;
  /** Declaration order follows key order in the body.steps object. */
  steps: StepDraft[];
  finalResponse: FinalResponse;
  timeoutSeconds: NumericDraft;
  maxParallel: NumericDraft;
  onAbnormalExit: OnAbnormalExit;
  maxResumeDepth: NumericDraft;
  formatter: FormatterDraft | null;
  extra: Record<string, unknown>;
}

// ---------- Routing signals (matching the server's step_signal_map) ----------

/** A declared non-object output or the built-in detector loop signal. */
export interface SignalEntry {
  name: string;
  /** Object outputs and raw step_response are not routing signals. */
  kind: "enum" | "number" | "boolean" | "string" | "list";
  /** Enum domain; null for other output types. */
  enumValues: string[] | null;
  /** Scalar element type used by list condition operands. */
  itemKind?: "enum" | "number" | "boolean" | "string";
}

/** Signals available to this step's routing conditions. */
export function signalEntries(step: StepDraft | undefined): SignalEntry[] {
  if (!step) return [];
  if (step.type === "loop_count_detector") {
    return [{ name: DETECTOR_LOOP_ENTRY, kind: "boolean", enumValues: null }];
  }
  if (step.type === "auto_reply") {
    return [{ name: AUTO_REPLY_ENTRY, kind: "boolean", enumValues: null }];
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
      enumValues: entry.format.type === "enum"
        ? (entry.format.values ?? [])
        : entry.format.type === "list" && entry.format.items?.type === "enum"
          ? (entry.format.items.values ?? [])
          : null,
      ...(entry.format.type === "list" && entry.format.items && entry.format.items.type !== "list" && entry.format.items.type !== "object"
        ? { itemKind: entry.format.items.type }
        : {}),
    });
  }
  return signals;
}

/** Scalar/enum signals use match/in; lists use contains/contains_any (§4.1). */
export function operatorsForSignal(kind: SignalEntry["kind"]): ConditionOperator[] {
  return kind === "list" ? ["contains", "contains_any"] : ["match", "in"];
}

// ---------- Parsing (body to display draft) ----------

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

/** Edit operands as text and restore their declared JSON type during serialization. */
function asText(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return "";
}

let branchSeq = 0;

/** Generate a local rule key, unique within this editor session. */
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
  // Keep numeric and boolean operands as display text until serialization.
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
    // Show an empty condition list as true; retain the original step data for server validation.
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
  if (record.conversation === "new" || record.conversation === "reuse") branch.conversation = record.conversation;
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
  // Unsupported legacy formats have no display entry; the original outputs field is retained until edited.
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
  templateRef: ["template_ref"], inputBindings: ["inputs"],
  thoughtLevel: ["thought_level"], extraInputs: ["extra_inputs"], extraInputTitles: ["extra_input_titles"],
  timeoutSeconds: ["timeout_seconds"], defaultValue: ["default_value"],
  inputPrompts: ["input_prompts", "input_values", "input_config"],
  conversationScope: ["conversation_scope"], formatRetries: ["format_retries"],
  onHumanRequest: ["on_human_request"], stepResponseConsume: ["step_response"],
  detector: ["watch", "limit"], autoReply: ["max_reply_count", "auto_reply_content"],
};
const PROVIDER_FIELDS = ["provider", "agent", "model", "thought_level", "providers"];

function editedSource(source: SourceState | undefined, patch: object): SourceState | undefined {
  if (!source) return undefined;
  const edited = Object.keys(patch).flatMap((key) => WIRE_FIELDS[key] ?? [key]);
  return { ...source, edited: [...new Set([...(source.edited ?? []), ...edited])] };
}

function firstEnumValuesForDraft(outputs: OutputEntry[]): string[] {
  const entry = outputs.find((output) => output.format.type === "enum");
  return entry?.format.values ?? [];
}

/** Apply a form edit, including an explicit choice equal to its display default. */
export function patchStepDraft(step: StepDraft, patch: Partial<StepDraft>): StepDraft {
  if (patch.type && patch.type !== step.type) {
    const supportsAdditionalInputs = (type: StepType) => ["agent", "human", "sub_template"].includes(type);
    if (!supportsAdditionalInputs(step.type) || !supportsAdditionalInputs(patch.type)) {
      patch = { ...patch, extraInputs: [], extraInputTitles: {} };
    }
  }
  if (patch.type && patch.type !== step.type && (patch.type === "sub_template" || step.type === "sub_template")) {
    patch = { config: "", extraInputs: ["agent", "human", "sub_template"].includes(patch.type) ? step.extraInputs : [], extraInputTitles: ["agent", "human", "sub_template"].includes(patch.type) ? step.extraInputTitles : {}, outputs: ["agent", "sub_template"].includes(patch.type) ? step.outputs : [], provider: undefined, providers: undefined,
      agent: null, model: null, thoughtLevel: null, workdir: undefined, timeoutSeconds: undefined,
      formatRetries: ["agent", "sub_template"].includes(patch.type) ? step.formatRetries : undefined, onHumanRequest: undefined, conversationScope: undefined,
      items: undefined, detector: undefined, defaultValue: undefined, inputPrompts: undefined,
      templateRef: undefined, inputBindings: undefined, ...patch };
    // Mark all source keys so forbidden historical fields cannot survive a deliberate type change.
    const raw = asRecord(step.source?.raw);
    const common = new Set(["routing", "join", "mode", "step_response"]);
    const extra = Object.fromEntries(Object.entries(step.extra).filter(([key]) => common.has(key)));
    step = { ...step, extra, source: step.source ? { ...step.source,
      edited: [...new Set([...(step.source.edited ?? []), ...Object.keys(raw)])] } : undefined };
  }
  if (patch.outputs && step.type === "human") {
    const previousValues = firstEnumValuesForDraft(step.outputs);
    const nextValues = firstEnumValuesForDraft(patch.outputs);
    // A row edit replaces one value in place. Deletion and reordering must
    // never transfer a prompt or default to the value now occupying that row.
    const changedIndexes = previousValues.flatMap((value, index) => value !== nextValues[index] ? [index] : []);
    const renameIndex = previousValues.length === nextValues.length && changedIndexes.length === 1
      ? changedIndexes[0] : undefined;
    const renamedFrom = renameIndex === undefined ? undefined : previousValues[renameIndex];
    const renamedTo = renameIndex === undefined ? undefined : nextValues[renameIndex];
    if (step.inputPrompts && patch.inputPrompts === undefined) {
      const prompts: Record<string, string> = {};
      for (const value of nextValues) {
        const prompt = step.inputPrompts[value] ?? (value === renamedTo && renamedFrom !== undefined
          ? step.inputPrompts[renamedFrom] : undefined);
        if (prompt !== undefined) prompts[value] = prompt;
      }
      patch = { ...patch, inputPrompts: prompts };
    }
    if (step.defaultValue != null && patch.defaultValue === undefined) {
      const defaultValue = step.defaultValue === renamedFrom ? renamedTo : step.defaultValue;
      patch = { ...patch, defaultValue: defaultValue !== undefined && nextValues.includes(defaultValue) ? defaultValue : null };
    }
  }
  if (step.type === "human" && patch.inputPrompts) {
    // Editing a visible choice also removes stale selections from older drafts.
    const values = firstEnumValuesForDraft(patch.outputs ?? step.outputs);
    patch = { ...patch, inputPrompts: Object.fromEntries(
      Object.entries(patch.inputPrompts).filter(([value]) => values.includes(value)),
    ) };
  }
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
  const { template_ref, inputs, type, provider, agent, thought_level, model, providers, config, extra_inputs, extra_input_titles, outputs, routing, watch, limit, items, conversation_scope, format_retries, on_human_request, join, mode, workdir, timeout_seconds, default_value, input_prompts, input_values, input_config, step_response, max_reply_count, auto_reply_content, ...rest } =
    record;
  const stepType: StepType =
    type === "sub_template" ? "sub_template" : type === "human" ? "human" : type === "loop_count_detector" ? "loop_count_detector" : type === "for_each" ? "for_each" : type === "auto_reply" ? "auto_reply" : "agent";
  const responseConfig = asRecord(step_response);
  const responseConfigValid = step_response !== null && typeof step_response === "object" && !Array.isArray(step_response)
    && Object.keys(responseConfig).every((key) => key === "consume")
    && (!("consume" in responseConfig) || responseConfig.consume === "always" || responseConfig.consume === "once");
  // Keep malformed configuration for server validation instead of silently applying a default.
  if ("step_response" in record && !responseConfigValid) rest.step_response = step_response;
  const outputEntries: OutputEntry[] = Array.isArray(outputs)
    ? outputs.map(parseOutputEntry).filter((entry): entry is OutputEntry => entry !== null)
    : [];
  const routingTable: BranchDraft[] = Array.isArray(routing)
    ? routing.map(parseBranch).filter((b): b is BranchDraft => b !== null)
    : [];
  // Display array candidates as rows, including malformed items.
  // Absent or non-array candidates use singular controls without replacing the source value.
  const providerCandidates: ProviderCandidate[] | undefined = Array.isArray(providers)
    ? providers.map(parseProviderCandidate)
    : undefined;
  const step: StepDraft = {
    id,
    type: stepType,
    templateRef: typeof template_ref === "string" ? template_ref : undefined,
    inputBindings: inputs && typeof inputs === "object" && !Array.isArray(inputs) ? inputs as Record<string, string> : undefined,
    provider: typeof provider === "string" ? provider : undefined,
    agent: typeof agent === "string" ? agent : null,
    thoughtLevel: typeof thought_level === "string" ? thought_level : null,
    model: typeof model === "string" ? model : null,
    ...(providerCandidates !== undefined && providerCandidates.length > 0 ? { providers: providerCandidates } : {}),
    workdir: typeof workdir === "string" ? workdir : undefined,
    timeoutSeconds: timeout_seconds !== undefined ? asNumberOrNull(timeout_seconds) : null,
    defaultValue: typeof default_value === "string" ? default_value : null,
    inputPrompts: input_prompts && typeof input_prompts === "object" && !Array.isArray(input_prompts)
      ? Object.fromEntries(Object.entries(input_prompts).filter((entry): entry is [string, string] => typeof entry[1] === "string"))
      : Array.isArray(input_values) && typeof input_config === "string"
        ? Object.fromEntries(asStringList(input_values).map((value) => [value, input_config]))
        : undefined,
    detector:
      stepType === "loop_count_detector"
        ? parseDetector({ watch, limit })
        : undefined,
    autoReply:
      stepType === "auto_reply"
        ? {
            // Keep non-numeric text so the server can report the exact write-time error.
            maxReplyCount: max_reply_count !== undefined ? (asNumberOrNull(max_reply_count) ?? asText(max_reply_count)) : null,
            content: asString(auto_reply_content),
          }
        : undefined,
    items: typeof items === "string" ? items : undefined,
    conversationScope: conversation_scope === "item" ? "item" : "step",
    config: asString(config),
    extraInputs: asStringList(extra_inputs),
    extraInputTitles: extra_input_titles && typeof extra_input_titles === "object" && !Array.isArray(extra_input_titles)
      ? Object.fromEntries(Object.entries(extra_input_titles).filter((entry): entry is [string, string] => typeof entry[1] === "string"))
      : {},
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

/** Parse a v4 template body into display values; use defaults for missing display fields. */
export function parseTemplateBody(body: Record<string, unknown>, nameFallback = ""): TemplateDraft {
  const stepsRecord = asRecord(body.steps);
  const steps = Object.entries(stepsRecord).map(([id, raw]) => parseStep(id, raw));
  const formatterRecord = asRecord(body.formatter);
  // Legacy transitions/deliverables have been removed from the DSL and are not editable.
  const { inputs, name, entry, deliverables, transitions, final_response, timeout_seconds, max_parallel, on_abnormal_exit, max_resume_depth, formatter, ...rest } = body;
  void deliverables;
  void transitions;
  const fr = asRecord(final_response);
  return {
    name: asString(name) || nameFallback,
    inputs: Array.isArray(inputs) ? inputs as string[] : undefined,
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
    extra: inputs !== undefined && !Array.isArray(inputs) ? { ...rest, inputs } : rest,
  };
}

// ---------- Serialization (display draft to body) ----------

function omitEmpty(record: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(record)) {
    if (value === undefined) continue;
    if (value === null && !["timeout_seconds", "max_parallel", "max_resume_depth"].includes(key)) continue;
    out[key] = value;
  }
  return out;
}

/** Convert operand text by output type. Empty or invalid numeric text remains unchanged for server validation; boolean text becomes a boolean. */
function canonicalDecimal(text: string): string | null {
  const match = text.trim().match(/^([+-]?)([0-9]+)(?:\.([0-9]*))?(?:[eE]([+-]?[0-9]+))?$/);
  if (!match) return null;
  const negative = match[1] === "-";
  const fraction = match[3] ?? "";
  let digits = `${match[2]}${fraction}`.replace(/^0+/, "");
  let exponent = Number(match[4] ?? "0") - fraction.length;
  if (digits === "") return "0";
  while (digits.endsWith("0")) {
    digits = digits.slice(0, -1);
    exponent += 1;
  }
  return `${negative ? "-" : ""}${digits}e${exponent}`;
}

/** Parse only when JavaScript can serialize the same decimal value back to JSON. */
export function parseLosslessNumber(text: string): number | string {
  if (text.trim() === "") return text;
  const parsed = Number(text);
  if (!Number.isFinite(parsed)) return text;
  return canonicalDecimal(text) === canonicalDecimal(String(parsed)) ? parsed : text;
}

function typedOperand(
  text: string,
  kind: Exclude<SignalEntry["kind"], "list"> | undefined,
): string | number | boolean {
  if (kind === "number") {
    return parseLosslessNumber(text);
  }
  if (kind === "boolean") return text === "true" ? true : text === "false" ? false : text;
  return text;
}

function serializeAtom(atom: RoutingAtom, signalBy: Map<string, SignalEntry>): Record<string, unknown> {
  const signal = signalBy.get(atom.output);
  const kind = signal?.kind === "list" ? signal.itemKind : signal?.kind;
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
  if (branch.to.kind === "steps" && branch.conversation !== undefined) record.conversation = branch.conversation;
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

function serializeOutputs(outputs: OutputEntry[]): Record<string, unknown>[] {
  return outputs.map((entry) => {
    const outputRecord: Record<string, unknown> = { name: entry.name, format: serializeFormat(entry.format) };
    if (entry.updateMode !== "overwrite") outputRecord.update_mode = entry.updateMode;
    if (entry.consume === "once") outputRecord.consume = "once";
    return outputRecord;
  });
}

function serializeStep(step: StepDraft): Record<string, unknown> {
  const record: Record<string, unknown> = { ...step.extra };
  if (step.type === "sub_template") {
    record.type = "sub_template";
    record.template_ref = step.templateRef ?? "";
    if (step.inputBindings && Object.keys(step.inputBindings).length) record.inputs = { ...step.inputBindings };
    if (step.extraInputs.length > 0) record.extra_inputs = [...step.extraInputs];
    if (Object.keys(step.extraInputTitles).length > 0) record.extra_input_titles = { ...step.extraInputTitles };
    if (step.stepResponseConsume === "once") record.step_response = { consume: "once" };
    if (step.join !== undefined) record.join = step.join;
    if (step.mode !== undefined) record.mode = step.mode;
    if (step.routing.length) record.routing = step.routing.map((branch) => serializeBranch(branch, new Map(signalEntries(step).map((signal) => [signal.name, signal]))));
    if (step.outputs.length) record.outputs = serializeOutputs(step.outputs);
    if (step.formatRetries !== undefined) record.format_retries = step.formatRetries;
    return preserveSource(step.source, record) as Record<string, unknown>;
  }
  // auto_reply accepts only type / max_reply_count / auto_reply_content /
  // step_response / routing (templates.md §4.4.4): build the record from scratch
  // so fields of a previous type cannot survive a type switch.
  if (step.type === "auto_reply") {
    record.type = "auto_reply";
    const autoReply = step.autoReply;
    if (autoReply && autoReply.maxReplyCount !== null && autoReply.maxReplyCount !== "") {
      record.max_reply_count = autoReply.maxReplyCount;
    }
    if (autoReply && autoReply.content !== "") record.auto_reply_content = autoReply.content;
    if (step.stepResponseConsume === "once") record.step_response = { consume: "once" };
    if (step.routing.length) {
      record.routing = step.routing.map((branch) => serializeBranch(branch, new Map(signalEntries(step).map((signal) => [signal.name, signal]))));
    }
    return preserveSource(step.source, record) as Record<string, unknown>;
  }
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
  if (step.type === "human" && step.inputPrompts && Object.keys(step.inputPrompts).length > 0) {
    record.input_prompts = { ...step.inputPrompts };
  }
  if (step.type === "loop_count_detector" && step.detector) {
    record.watch = step.detector.watch;
    record.limit = step.detector.limit;
  }
  if (step.type === "for_each") record.items = step.items ?? "";
  if (step.type !== "loop_count_detector" && step.type !== "for_each") record.config = step.config;
  if (step.type !== "for_each" && step.extraInputs.length > 0) record.extra_inputs = [...step.extraInputs];
  if (step.type !== "loop_count_detector" && step.type !== "for_each" && Object.keys(step.extraInputTitles).length > 0) record.extra_input_titles = { ...step.extraInputTitles };
  if (step.routing.length > 0) {
    // Build the signal map to convert operand text to declared JSON types.
    const signalBy = new Map(signalEntries(step).map((signal) => [signal.name, signal]));
    record.routing = step.routing.map((branch) => serializeBranch(branch, signalBy));
  }
  if (step.type !== "for_each" && step.outputs.length > 0) {
    record.outputs = serializeOutputs(step.outputs);
  }
  if (step.type !== "for_each" && step.formatRetries !== undefined) record.format_retries = step.formatRetries;
  if (step.type !== "for_each" && step.onHumanRequest !== undefined) record.on_human_request = step.onHumanRequest;
  if (step.type !== "for_each" && step.join !== undefined) record.join = step.join;
  if (step.type !== "for_each" && step.mode !== undefined) record.mode = step.mode;
  return preserveSource(step.source, record) as Record<string, unknown>;
}

/** Serialize create/update requests. New drafts omit redundant defaults; parsed steps retain their original fields until edited. */
export function serializeTemplateDraft(draft: TemplateDraft): Record<string, unknown> {
  const steps: Record<string, unknown> = {};
  for (const step of draft.steps) {
    // Reject duplicate IDs before object assignment could overwrite another step.
    // Rename controls prevent conflicts, but serialization also protects other callers.
    if (step.id in steps) {
      throw new Error(`duplicate step id: ${step.id}`);
    }
    steps[step.id] = serializeStep(step);
  }
  const body: Record<string, unknown> = { ...draft.extra };
  if (draft.inputs !== undefined) {
    delete body.inputs;
    if (draft.inputs.length) body.inputs = [...draft.inputs];
  }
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

// ---------- Routing helpers ----------

/** Return outgoing step IDs for graph traversal and canvas edges; omit end targets. */
export function stepTargets(step: StepDraft | undefined): string[] {
  if (!step) return [];
  const targets: string[] = [];
  for (const branch of step.routing) {
    if (branch.to.kind === "steps") targets.push(...branch.to.ids);
  }
  return targets;
}

/** Dragging a route out of a step is rejected only for auto_reply tables that
 * already hold the two required rules (templates.md §4.4.4); every other step
 * type keeps the existing drag-out behavior. */
export function acceptsOutgoingRule(step: StepDraft): boolean {
  return step.type !== "auto_reply" || step.routing.length < 2;
}

/** Canvas/mobile executor label: first provider plus candidate count when multiple candidates exist. Human steps display type: human. */
export function stepTargetLine(step: StepDraft): string {
  if (step.type === "sub_template") return `Sub-template · ${step.templateRef || "Select a template"}`;
  if (step.type === "human") {
    // Mark human steps that request additional text after a selected choice.
    return step.inputPrompts && Object.keys(step.inputPrompts).length > 0
      ? "type: human · choice+input"
      : "type: human";
  }
  if (step.type === "loop_count_detector") return `Loop detector · ${step.detector?.watch ?? "—"}`;
  if (step.type === "for_each") return `For each · ${step.items ?? "—"}`;
  if (step.type === "auto_reply") return `Auto reply · max ${step.autoReply?.maxReplyCount ?? "—"}`;
  const first = step.providers?.[0];
  if (first) {
    const count = step.providers?.length ?? 0;
    return `Agent · ${first.provider}${first.agent ? ` · ${first.agent}` : ""}${count > 1 ? ` ×${count}` : ""}`;
  }
  return `Agent · ${step.provider ?? "—"}${step.agent ? ` · ${step.agent}` : ""}`;
}

// ---------- Canvas helpers ----------

/** Canvas ID of the end pseudo-node; the old failed termination target is removed. */
export const END_NODE_ID = "$end";

/** Condition label symbols: match =, in set notation, contains ∋, contains_any ∩. */
function atomEdgeLabel(atom: RoutingAtom): string {
  if (atom.op === "match") return `${atom.output}=${atom.value}`;
  if (atom.op === "in") return `${atom.output} in ${atom.values.join("/")}`;
  if (atom.op === "contains") return `${atom.output} ∋ ${atom.value}`;
  return `${atom.output} ∩ ${atom.values.join("/")}`;
}

/** Edge label: true, otherwise, or output-named conditions joined with ∧ (§4.1). */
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

/** Deterministic initial layout: longest-path columns from entry, ignoring back edges. Order nodes by declaration and place end after the last column. */
export function autoLayout(draft: TemplateDraft): NodeLayout {
  const stepById = new Map(draft.steps.map((step) => [step.id, step]));

  // 1) Find nodes reachable from entry, using a visited set to handle cycles.
  const reachable = new Set<string>();
  const walk = (id: string) => {
    if (reachable.has(id)) return;
    reachable.add(id);
    stepTargets(stepById.get(id)).forEach(walk);
  };
  if (draft.entry && stepById.has(draft.entry)) {
    walk(draft.entry);
  }

  // 2) Rank nodes by longest entry path (maximum predecessor rank + 1).
  //    Keep entry at zero, ignore back edges, and place unreachable nodes last.
  const rank = new Map<string, number>();
  const visiting = new Set<string>();
  const relax = (id: string): number => {
    const known = rank.get(id);
    if (known !== undefined) return known;
    if (visiting.has(id)) return 0; // Ignore back edges when assigning depth.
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
    if (!reachable.has(step.id)) continue; // Unreachable nodes are assigned a column in step 3.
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

/** Return the first unused default step name: step_1, human_1, loop_1, etc. */
export function nextStepName(draft: TemplateDraft, type: StepType): string {
  const prefix = type === "human" ? "human_" : type === "loop_count_detector" ? "loop_" : type === "for_each" ? "each_" : type === "auto_reply" ? "reply_" : "step_";
  const taken = new Set(draft.steps.map((step) => step.id));
  for (let index = 1; index < 1000; index += 1) {
    const candidate = `${prefix}${index}`;
    if (!taken.has(candidate)) return candidate;
  }
  return `${prefix}${Date.now().toString(36)}`;
}

/** Create the required fields for a new step; the author fills other controls in the inspector. */
export function newStepDraft(id: string, type: StepType, provider: string | undefined): StepDraft {
  return {
    id,
    type,
    provider: type === "agent" ? (provider ?? "") : undefined,
    agent: null,
    thoughtLevel: null,
    model: null,
    detector: type === "loop_count_detector" ? { watch: "", limit: 3 } : undefined,
    autoReply: type === "auto_reply" ? { maxReplyCount: 1, content: "" } : undefined,
    items: type === "for_each" ? "" : undefined,
    conversationScope: "step",
    config: "",
    extraInputs: [],
    extraInputTitles: {},
    routing: [],
    outputs: [],
    extra: {},
  };
}

/** Create an empty draft for the New template action. */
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

/** Rename structural references without changing user text or named outputs. */
export function renameTemplateStep(draft: TemplateDraft, from: string, to: string): TemplateDraft {
  const owner = draft.steps.find((step) => step.id === from);
  if (!owner || from === to || draft.steps.some((step) => step.id === to)) return draft;
  const suffixes = ["step_response", ...(owner.type === "loop_count_detector" ? ["loop"] : []),
    ...(owner.type === "auto_reply" ? [AUTO_REPLY_ENTRY] : []),
    ...(owner.type === "for_each" ? ["item", "index", "total", "has_item", "snapshot"] : [])];
  const keys = new Map(suffixes.map((suffix) => [`${from}.${suffix}`, `${to}.${suffix}`]));
  const renameKey = (key: string) => keys.get(key) ?? key;
  return {
    ...draft,
    entry: draft.entry === from ? to : draft.entry,
    finalResponse: draft.finalResponse.kind === "artifact"
      ? { kind: "artifact", key: renameKey(draft.finalResponse.key) } : draft.finalResponse,
    steps: draft.steps.map((step) => {
      const patch: Partial<StepDraft> = {};
      if (step.id === from) patch.id = to;
      if (step.extraInputs.some((key) => keys.has(key))) patch.extraInputs = step.extraInputs.map(renameKey);
      if (Object.keys(step.extraInputTitles).some((key) => keys.has(key))) {
        patch.extraInputTitles = Object.fromEntries(
          Object.entries(step.extraInputTitles).map(([key, title]) => [renameKey(key), title]),
        );
      }
      if (step.inputBindings && Object.values(step.inputBindings).some((key) => keys.has(key))) patch.inputBindings = Object.fromEntries(Object.entries(step.inputBindings).map(([name, key]) => [name, renameKey(key)]));
      if (step.items && keys.has(step.items)) patch.items = renameKey(step.items);
      if (step.detector?.watch === from) patch.detector = { ...step.detector, watch: to };
      if (step.routing.some((branch) => branch.to.kind === "steps" && branch.to.ids.includes(from))) {
        patch.routing = step.routing.map((branch) => branch.to.kind === "steps"
          ? { ...branch, to: { kind: "steps", ids: branch.to.ids.map((id) => id === from ? to : id) } } : branch);
      }
      return Object.keys(patch).length ? patchStepDraft(step, patch) : step;
    }),
  };
}

/** Sources available to template consumers; stored names remain the wire values. */
export function templateArtifactOptions(draft: TemplateDraft): { value: string; label: string; hint?: string }[] {
  const options = [
    ...(draft.inputs ?? []).map((value) => ({ value, label: value, hint: "Template input" })),
    ...draft.steps.flatMap((step) => step.outputs.map((entry) => ({ value: entry.name, label: entry.name, hint: step.id }))),
    ...builtinArtifactOptions(draft.steps).map(({ key, label }) => ({ value: key, label })),
    ...draft.steps.filter((step) => step.type === "for_each").map((step) => ({ value: `${step.id}.has_item`, label: `${step.id} · has_item` })),
  ];
  return options.filter((option, index) => options.findIndex((item) => item.value === option.value) === index);
}
