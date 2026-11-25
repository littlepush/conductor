const TEMPLATE_FILE_KEYS = [
  "format_version",
  "include_provider_settings",
  "body",
  "canvas",
] as const;
const STEP_PROVIDER_FIELDS = [
  "provider",
  "agent",
  "model",
  "thought_level",
] as const;
const CANDIDATE_PROVIDER_FIELDS = new Set<string>(STEP_PROVIDER_FIELDS);
const FORMATTER_PROVIDER_FIELDS = new Set(["provider", "agent"]);

/** Current template JSON file format written by the web application. */
export const TEMPLATE_FILE_FORMAT_VERSION = 1;

/** Suggested suffix for one exported template. Imports accept every .json file. */
export const TEMPLATE_FILE_SUFFIX = ".template.json";

type JsonRecord = Record<string, unknown>;
type TemplateFilePath = Array<string | number>;

/** One portable template file. Server identity, credentials, and metadata are never included. */
export interface TemplateFile {
  format_version: number;
  include_provider_settings: boolean;
  body: JsonRecord;
  canvas: JsonRecord | null;
}

/** Full template data read from the template detail endpoint. */
export interface TemplateFileSource {
  body: JsonRecord;
  canvas: JsonRecord | null;
}

export type TemplateFileErrorCode =
  | "file_extension"
  | "file_read"
  | "utf8"
  | "json_syntax"
  | "file_shape"
  | "unsupported_version"
  | "provider_config"
  | "provider_selection";

/** An import error with a stable code and a JSON field path for display. */
export interface TemplateFileError {
  code: TemplateFileErrorCode;
  message: string;
  path: TemplateFilePath;
}

export type TemplateFileParseResult =
  | { kind: "ok"; file: TemplateFile }
  | { kind: "error"; error: TemplateFileError };

/** Source settings for one provider row. Optional properties distinguish a missing value from null. */
export interface TemplateProviderRow {
  source_index: number;
  provider: string | null;
  agent?: string | null;
  model?: string | null;
  thought_level?: string | null;
}

export type TemplateProviderRequirement =
  | {
      kind: "step";
      step_id: string;
      mode: "single" | "candidates";
      path: TemplateFilePath;
      rows: TemplateProviderRow[];
    }
  | {
      kind: "formatter";
      path: TemplateFilePath;
      rows: [TemplateProviderRow];
    };

export interface TemplateProviderSelectionRow {
  source_index: number;
  provider: string;
}

export type TemplateProviderSelection =
  | {
      kind: "step";
      step_id: string;
      mode: "single" | "candidates";
      rows: TemplateProviderSelectionRow[];
    }
  | {
      kind: "formatter";
      provider: string | null;
    };

/** Template content ready for server validation and creation after provider choices are applied. */
export interface TemplateImportContent {
  body: JsonRecord;
  canvas: JsonRecord | null;
}

export type TemplateProviderSelectionResult =
  | { kind: "ok"; content: TemplateImportContent }
  | { kind: "error"; error: TemplateFileError };

/** Minimal file input used by readTemplateFile. File and test doubles both satisfy this interface. */
export interface TemplateFileInput {
  name: string;
  arrayBuffer(): Promise<ArrayBuffer>;
}

function isRecord(value: unknown): value is JsonRecord {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function hasOwn(record: JsonRecord, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(record, key);
}

function cloneJson<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function fail(
  code: TemplateFileErrorCode,
  message: string,
  path: TemplateFilePath = [],
): TemplateFileParseResult {
  return { kind: "error", error: { code, message, path } };
}

function selectionFail(
  message: string,
  path: TemplateFilePath,
): TemplateProviderSelectionResult {
  return {
    kind: "error",
    error: { code: "provider_selection", message, path },
  };
}

function validateOptionalStringOrNull(
  record: JsonRecord,
  key: string,
  path: TemplateFilePath,
): TemplateFileParseResult | null {
  if (!hasOwn(record, key)) return null;
  const value = record[key];
  if (typeof value === "string" || value === null) return null;
  return fail("provider_config", `Expected ${key} to be a string or null.`, [
    ...path,
    key,
  ]);
}

function validateProviderObjectKeys(
  record: JsonRecord,
  allowed: ReadonlySet<string>,
  path: TemplateFilePath,
): TemplateFileParseResult | null {
  const unknown = Object.keys(record).find((key) => !allowed.has(key));
  if (unknown === undefined) return null;
  return fail("provider_config", `Unexpected provider setting: ${unknown}.`, [
    ...path,
    unknown,
  ]);
}

function validateProviderCandidate(
  record: JsonRecord,
  includeSettings: boolean,
  path: TemplateFilePath,
): TemplateFileParseResult | null {
  const keyError = validateProviderObjectKeys(
    record,
    CANDIDATE_PROVIDER_FIELDS,
    path,
  );
  if (keyError) return keyError;
  if (!includeSettings) {
    if (Object.keys(record).length === 0) return null;
    return fail(
      "provider_config",
      "Expected an empty provider candidate when provider settings are not included.",
      path,
    );
  }
  if (typeof record.provider !== "string" || record.provider.length === 0) {
    return fail("provider_config", "Expected a non-empty provider name.", [
      ...path,
      "provider",
    ]);
  }
  for (const key of ["agent", "model", "thought_level"] as const) {
    const fieldError = validateOptionalStringOrNull(record, key, path);
    if (fieldError) return fieldError;
  }
  return null;
}

function validateAgentStep(
  step: JsonRecord,
  includeSettings: boolean,
  path: TemplateFilePath,
): TemplateFileParseResult | null {
  const hasCandidates = hasOwn(step, "providers") && step.providers !== null;
  const singularFields = STEP_PROVIDER_FIELDS.filter((key) =>
    hasOwn(step, key),
  );
  if (hasCandidates && singularFields.length > 0) {
    return fail(
      "provider_config",
      "Do not mix provider with providers on one agent step.",
      [...path, singularFields[0]],
    );
  }
  if (hasCandidates) {
    const providers = step.providers;
    if (!Array.isArray(providers) || providers.length === 0) {
      return fail(
        "provider_config",
        "Expected providers to be a non-empty array.",
        [...path, "providers"],
      );
    }
    for (const [index, candidate] of providers.entries()) {
      const candidatePath = [...path, "providers", index];
      if (!isRecord(candidate)) {
        return fail(
          "provider_config",
          "Expected a provider candidate object.",
          candidatePath,
        );
      }
      const candidateError = validateProviderCandidate(
        candidate,
        includeSettings,
        candidatePath,
      );
      if (candidateError) return candidateError;
    }
    return null;
  }
  if (!includeSettings) {
    if (singularFields.length === 0) return null;
    return fail(
      "provider_config",
      "Expected provider settings to be omitted when include_provider_settings is false.",
      [...path, singularFields[0]],
    );
  }
  if (typeof step.provider !== "string" || step.provider.length === 0) {
    return fail(
      "provider_config",
      "Expected provider or providers for this agent step.",
      path,
    );
  }
  for (const key of ["agent", "model", "thought_level"] as const) {
    const fieldError = validateOptionalStringOrNull(step, key, path);
    if (fieldError) return fieldError;
  }
  return null;
}

function validateFormatter(
  body: JsonRecord,
  includeSettings: boolean,
): TemplateFileParseResult | null {
  if (!hasOwn(body, "formatter")) return null;
  const path = ["body", "formatter"];
  if (body.formatter === null) return null;
  if (!isRecord(body.formatter)) {
    return fail("provider_config", "Expected formatter to be an object.", path);
  }
  const formatter = body.formatter;
  const keyError = validateProviderObjectKeys(
    formatter,
    FORMATTER_PROVIDER_FIELDS,
    path,
  );
  if (keyError) return keyError;
  if (!includeSettings) {
    if (Object.keys(formatter).length === 0) return null;
    return fail(
      "provider_config",
      "Expected an empty formatter when provider settings are not included.",
      path,
    );
  }
  if (
    typeof formatter.provider !== "string" ||
    formatter.provider.length === 0
  ) {
    return fail("provider_config", "Expected a non-empty formatter provider.", [
      ...path,
      "provider",
    ]);
  }
  return validateOptionalStringOrNull(formatter, "agent", path);
}

function validateBody(
  body: JsonRecord,
  includeSettings: boolean,
): TemplateFileParseResult | null {
  if (typeof body.name !== "string" || body.name.trim().length === 0) {
    return fail("file_shape", "Expected body.name to be a non-empty string.", [
      "body",
      "name",
    ]);
  }
  if (typeof body.entry !== "string") {
    return fail("file_shape", "Expected body.entry to be a string.", [
      "body",
      "entry",
    ]);
  }
  if (!isRecord(body.steps) || Object.keys(body.steps).length === 0) {
    return fail("file_shape", "Expected body.steps to be a non-empty object.", [
      "body",
      "steps",
    ]);
  }
  for (const [stepId, rawStep] of Object.entries(body.steps)) {
    const path = ["body", "steps", stepId];
    if (!isRecord(rawStep)) {
      return fail("file_shape", "Expected a step object.", path);
    }
    const isAgent = rawStep.type === undefined || rawStep.type === "agent";
    if (isAgent) {
      const stepError = validateAgentStep(rawStep, includeSettings, path);
      if (stepError) return stepError;
      continue;
    }
    const providerField = [...STEP_PROVIDER_FIELDS, "providers"].find(
      (key) =>
        hasOwn(rawStep, key) && (key !== "providers" || rawStep[key] !== null),
    );
    if (providerField !== undefined) {
      return fail(
        "provider_config",
        "Provider settings are only allowed on agent steps.",
        [...path, providerField],
      );
    }
  }
  return validateFormatter(body, includeSettings);
}

/** Parse and check one UTF-8 template JSON document. Template business rules remain on the server. */
export function parseTemplateFile(text: string): TemplateFileParseResult {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return fail("json_syntax", "The file is not valid JSON.");
  }
  if (!isRecord(parsed)) {
    return fail("file_shape", "Expected the top level to be an object.");
  }
  const missing = TEMPLATE_FILE_KEYS.find((key) => !hasOwn(parsed, key));
  if (missing !== undefined) {
    return fail("file_shape", `Missing required field: ${missing}.`, [missing]);
  }
  const unknown = Object.keys(parsed).find(
    (key) => !(TEMPLATE_FILE_KEYS as readonly string[]).includes(key),
  );
  if (unknown !== undefined) {
    return fail("file_shape", `Unexpected top-level field: ${unknown}.`, [
      unknown,
    ]);
  }
  if (!Number.isInteger(parsed.format_version)) {
    return fail("file_shape", "Expected format_version to be an integer.", [
      "format_version",
    ]);
  }
  if (parsed.format_version !== TEMPLATE_FILE_FORMAT_VERSION) {
    return fail(
      "unsupported_version",
      `Unsupported template file version: ${String(parsed.format_version)}.`,
      ["format_version"],
    );
  }
  if (typeof parsed.include_provider_settings !== "boolean") {
    return fail(
      "file_shape",
      "Expected include_provider_settings to be a boolean.",
      ["include_provider_settings"],
    );
  }
  if (!isRecord(parsed.body)) {
    return fail("file_shape", "Expected body to be an object.", ["body"]);
  }
  if (parsed.canvas !== null && !isRecord(parsed.canvas)) {
    return fail("file_shape", "Expected canvas to be an object or null.", [
      "canvas",
    ]);
  }
  const bodyError = validateBody(parsed.body, parsed.include_provider_settings);
  if (bodyError) return bodyError;
  return {
    kind: "ok",
    file: {
      format_version: TEMPLATE_FILE_FORMAT_VERSION,
      include_provider_settings: parsed.include_provider_settings,
      body: parsed.body,
      canvas: parsed.canvas,
    },
  };
}

/** Check the extension, decode strict UTF-8, and parse one selected file. */
export async function readTemplateFile(
  input: TemplateFileInput,
): Promise<TemplateFileParseResult> {
  if (!input.name.toLowerCase().endsWith(".json")) {
    return fail("file_extension", "Choose a JSON file.");
  }
  let bytes: ArrayBuffer;
  try {
    bytes = await input.arrayBuffer();
  } catch {
    return fail("file_read", "The selected file could not be read.");
  }
  let text: string;
  try {
    text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return fail("utf8", "The selected file is not valid UTF-8.");
  }
  return parseTemplateFile(text);
}

function isAgentStep(step: JsonRecord): boolean {
  return step.type === undefined || step.type === "agent";
}

function removeProviderSettings(body: JsonRecord): void {
  if (isRecord(body.steps)) {
    for (const rawStep of Object.values(body.steps)) {
      if (!isRecord(rawStep) || !isAgentStep(rawStep)) continue;
      if (Array.isArray(rawStep.providers)) {
        rawStep.providers = rawStep.providers.map(() => ({}));
      } else {
        for (const key of STEP_PROVIDER_FIELDS) delete rawStep[key];
      }
    }
  }
  if (hasOwn(body, "formatter") && body.formatter !== null) body.formatter = {};
}

/** Build a portable file object from the detail response without changing the source objects. */
export function createTemplateFile(
  source: TemplateFileSource,
  includeProviderSettings: boolean,
): TemplateFile {
  const body = cloneJson(source.body);
  if (!includeProviderSettings) removeProviderSettings(body);
  return {
    format_version: TEMPLATE_FILE_FORMAT_VERSION,
    include_provider_settings: includeProviderSettings,
    body,
    canvas: cloneJson(source.canvas),
  };
}

/** Serialize a template file with two-space JSON indentation. */
export function templateFileText(file: TemplateFile): string {
  return JSON.stringify(file, null, 2);
}

/** Return a safe suggested file name while keeping the template name inside the JSON unchanged. */
export function templateFileName(name: string): string {
  const replaced = Array.from(name.trim(), (character) => {
    const codePoint = character.codePointAt(0) ?? 0;
    return codePoint <= 31 ||
      codePoint === 127 ||
      '<>:"/\\|?*'.includes(character)
      ? "_"
      : character;
  })
    .join("")
    .replace(/[ .]+$/g, "_");
  const safe = replaced.trim() || "template";
  return `${safe}${TEMPLATE_FILE_SUFFIX}`;
}

/** Start a browser download for one serialized template file. */
export function downloadTemplateFile(file: TemplateFile): void {
  const blob = new Blob([templateFileText(file)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = templateFileName(String(file.body.name ?? ""));
  anchor.dataset.templateFileDownload = "";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

function providerRow(
  record: JsonRecord,
  sourceIndex: number,
): TemplateProviderRow {
  const row: TemplateProviderRow = {
    source_index: sourceIndex,
    provider: typeof record.provider === "string" ? record.provider : null,
  };
  for (const key of ["agent", "model", "thought_level"] as const) {
    if (hasOwn(record, key)) row[key] = record[key] as string | null;
  }
  return row;
}

/** List provider choices in step declaration order, followed by the explicit formatter. */
export function collectTemplateProviderRequirements(
  file: TemplateFile,
): TemplateProviderRequirement[] {
  const requirements: TemplateProviderRequirement[] = [];
  const steps = file.body.steps;
  if (isRecord(steps)) {
    for (const [stepId, rawStep] of Object.entries(steps)) {
      if (!isRecord(rawStep) || !isAgentStep(rawStep)) continue;
      const path = ["body", "steps", stepId];
      if (Array.isArray(rawStep.providers)) {
        requirements.push({
          kind: "step",
          step_id: stepId,
          mode: "candidates",
          path,
          rows: rawStep.providers.map((candidate, index) =>
            providerRow(candidate as JsonRecord, index),
          ),
        });
      } else {
        requirements.push({
          kind: "step",
          step_id: stepId,
          mode: "single",
          path,
          rows: [providerRow(rawStep, 0)],
        });
      }
    }
  }
  if (hasOwn(file.body, "formatter") && isRecord(file.body.formatter)) {
    requirements.push({
      kind: "formatter",
      path: ["body", "formatter"],
      rows: [providerRow(file.body.formatter, 0)],
    });
  }
  return requirements;
}

function requirementKey(requirement: TemplateProviderRequirement): string {
  return requirement.kind === "formatter"
    ? "formatter"
    : `step:${requirement.step_id}`;
}

function selectionKey(selection: TemplateProviderSelection): string {
  return selection.kind === "formatter"
    ? "formatter"
    : `step:${selection.step_id}`;
}

function copyMatchingFields(source: JsonRecord, target: JsonRecord): void {
  for (const key of STEP_PROVIDER_FIELDS) {
    if (hasOwn(source, key)) target[key] = cloneJson(source[key]);
  }
  if (source.providers === null) target.providers = null;
}

/** Apply all choices to a new body. Matching provider names retain overrides; changed names use provider defaults. */
export function applyTemplateProviderSelections(
  file: TemplateFile,
  selections: TemplateProviderSelection[],
): TemplateProviderSelectionResult {
  const requirements = collectTemplateProviderRequirements(file);
  const selectionMap = new Map<string, TemplateProviderSelection>();
  for (const selection of selections) {
    const key = selectionKey(selection);
    if (selectionMap.has(key)) {
      return selectionFail(
        "Expected one provider selection for each template location.",
        [],
      );
    }
    selectionMap.set(key, selection);
  }
  if (selectionMap.size !== requirements.length) {
    return selectionFail(
      "Complete every provider selection before importing.",
      [],
    );
  }
  const body = cloneJson(file.body);
  for (const requirement of requirements) {
    const selection = selectionMap.get(requirementKey(requirement));
    if (selection === undefined || selection.kind !== requirement.kind) {
      return selectionFail(
        "Complete every provider selection before importing.",
        requirement.path,
      );
    }
    if (requirement.kind === "formatter") {
      if (selection.kind !== "formatter") {
        return selectionFail(
          "Expected a formatter provider selection.",
          requirement.path,
        );
      }
      if (selection.provider === null) {
        delete body.formatter;
        continue;
      }
      if (selection.provider.length === 0) {
        return selectionFail(
          "Choose a formatter provider or use the template default.",
          requirement.path,
        );
      }
      const source = file.body.formatter as JsonRecord;
      body.formatter =
        source.provider === selection.provider
          ? cloneJson(source)
          : { provider: selection.provider };
      continue;
    }
    if (selection.kind !== "step" || selection.mode !== requirement.mode) {
      return selectionFail(
        "Provider selection mode does not match the template file.",
        requirement.path,
      );
    }
    const expectedRows = new Map(
      requirement.rows.map((row) => [row.source_index, row]),
    );
    if (
      selection.rows.length === 0 ||
      (requirement.mode === "single" && selection.rows.length !== 1)
    ) {
      return selectionFail(
        "Choose at least one provider for this agent step.",
        requirement.path,
      );
    }
    const usedIndexes = new Set<number>();
    const usedProviders = new Set<string>();
    let previousSourceIndex = -1;
    for (const row of selection.rows) {
      if (
        !expectedRows.has(row.source_index) ||
        usedIndexes.has(row.source_index)
      ) {
        return selectionFail(
          "Provider selection does not match a source row.",
          requirement.path,
        );
      }
      if (row.provider.length === 0) {
        return selectionFail(
          "Choose a provider for every retained row.",
          requirement.path,
        );
      }
      if (usedProviders.has(row.provider)) {
        return selectionFail(
          "Choose each provider only once for this step.",
          requirement.path,
        );
      }
      if (
        requirement.mode === "candidates" &&
        row.source_index <= previousSourceIndex
      ) {
        return selectionFail(
          "Retained provider candidates must keep their original order.",
          requirement.path,
        );
      }
      usedIndexes.add(row.source_index);
      usedProviders.add(row.provider);
      previousSourceIndex = row.source_index;
    }
    const bodySteps = body.steps as JsonRecord;
    const sourceSteps = file.body.steps as JsonRecord;
    const targetStep = bodySteps[requirement.step_id] as JsonRecord;
    const sourceStep = sourceSteps[requirement.step_id] as JsonRecord;
    if (requirement.mode === "single") {
      for (const key of [...STEP_PROVIDER_FIELDS, "providers"] as const)
        delete targetStep[key];
      const selectedProvider = selection.rows[0].provider;
      if (sourceStep.provider === selectedProvider)
        copyMatchingFields(sourceStep, targetStep);
      else targetStep.provider = selectedProvider;
      continue;
    }
    for (const key of STEP_PROVIDER_FIELDS) delete targetStep[key];
    const sourceCandidates = sourceStep.providers as JsonRecord[];
    targetStep.providers = selection.rows.map((row) => {
      const source = sourceCandidates[row.source_index];
      return source.provider === row.provider
        ? cloneJson(source)
        : { provider: row.provider };
    });
  }
  return { kind: "ok", content: { body, canvas: cloneJson(file.canvas) } };
}
