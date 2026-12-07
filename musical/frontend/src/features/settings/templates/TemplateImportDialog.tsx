import { useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "../../../components/Button";
import { Icon } from "../../../components/icons";
import { IconButton } from "../../../components/IconButton";
import { Input } from "../../../components/Input";
import { Modal } from "../../../components/Modal";
import { ScrollViewport } from "../../../components/ScrollViewport";
import { Select, type SelectOption } from "../../../components/Select";
import { fetchMetadata } from "../../../lib/api/providers";
import { saveTemplate } from "../../../lib/api/templates";
import { ApiError } from "../../../lib/api/request";
import type { MetadataEnvelope, ServerEntry } from "../../../lib/api/types";
import { queryKeys } from "../../../lib/query";
import { createUuid } from "../../../lib/uuid";
import {
  applyTemplateProviderSelections,
  collectTemplateProviderRequirements,
  type TemplateFile,
  type TemplateFileError,
  type TemplateImportContent,
  type TemplateProviderRequirement,
  type TemplateProviderSelection,
} from "./templateFile";
import { useTemplateValidation } from "./useTemplateValidation";
import styles from "./TemplateImportDialog.module.css";

const TEMPLATE_DEFAULT_VALUE = "__template_default__";

export type TemplateImportDraft =
  | {
      id: number;
      serverId: string;
      fileName: string;
      kind: "error";
      error: TemplateFileError;
    }
  | {
      id: number;
      serverId: string;
      fileName: string;
      kind: "file";
      file: TemplateFile;
    };

interface SelectionRowDraft {
  sourceIndex: number;
  provider: string | undefined;
  touched: boolean;
}

type RequirementDraft =
  | {
      kind: "step";
      stepId: string;
      mode: "single" | "candidates";
      rows: SelectionRowDraft[];
    }
  | {
      kind: "formatter";
      provider: string | null | undefined;
      touched: boolean;
    };

interface TemplateImportDialogProps {
  draft: TemplateImportDraft | null;
  server: ServerEntry | null;
  onCancel: () => void;
  onChooseAnotherFile: () => void;
  onImported: (serverId: string, importId: number) => void;
}

function requirementKey(requirement: TemplateProviderRequirement): string {
  return requirement.kind === "formatter"
    ? "formatter"
    : `step:${requirement.step_id}`;
}

function createRequirementDrafts(
  requirements: TemplateProviderRequirement[],
): Map<string, RequirementDraft> {
  const drafts = new Map<string, RequirementDraft>();
  for (const requirement of requirements) {
    if (requirement.kind === "formatter") {
      drafts.set(requirementKey(requirement), {
        kind: "formatter",
        provider: requirement.rows[0].provider ?? undefined,
        touched: false,
      });
      continue;
    }
    drafts.set(requirementKey(requirement), {
      kind: "step",
      stepId: requirement.step_id,
      mode: requirement.mode,
      rows: requirement.rows.map((row) => ({
        sourceIndex: row.source_index,
        provider: row.provider ?? undefined,
        touched: false,
      })),
    });
  }
  return drafts;
}

function filePath(path: Array<string | number>): string {
  if (path.length === 0) return "file";
  return path.reduce<string>((result, part, index) => {
    if (typeof part === "number") return `${result}[${part}]`;
    return index === 0 ? part : `${result}.${part}`;
  }, "");
}

function sourceSummary(
  requirement: TemplateProviderRequirement,
  sourceIndex: number,
): string {
  const source = requirement.rows.find(
    (row) => row.source_index === sourceIndex,
  );
  if (!source) return "Use provider defaults";
  const values = [
    source.agent ? `Agent · ${source.agent}` : null,
    source.model ? `Model · ${source.model}` : null,
    source.thought_level ? `Thought · ${source.thought_level}` : null,
  ].filter((value): value is string => value !== null);
  return values.length > 0 ? values.join("  ") : "Use provider defaults";
}

function metadataErrorText(error: unknown): string {
  if (error instanceof ApiError) return `${error.code} · ${error.message}`;
  return error instanceof Error ? error.message : String(error);
}

function selectionsFromDrafts(
  requirements: TemplateProviderRequirement[],
  drafts: Map<string, RequirementDraft>,
): TemplateProviderSelection[] | null {
  const selections: TemplateProviderSelection[] = [];
  for (const requirement of requirements) {
    const draft = drafts.get(requirementKey(requirement));
    if (!draft || draft.kind !== requirement.kind) return null;
    if (requirement.kind === "formatter") {
      if (draft.kind !== "formatter" || draft.provider === undefined)
        return null;
      selections.push({ kind: "formatter", provider: draft.provider });
      continue;
    }
    if (draft.kind !== "step") return null;
    const rows = draft.rows.map((row) => {
      if (row.provider === undefined) return null;
      return { source_index: row.sourceIndex, provider: row.provider };
    });
    if (rows.some((row) => row === null)) return null;
    selections.push({
      kind: "step",
      step_id: requirement.step_id,
      mode: requirement.mode,
      rows: rows as Array<{ source_index: number; provider: string }>,
    });
  }
  return selections;
}

function requirementIsComplete(
  requirement: TemplateProviderRequirement,
  draft: RequirementDraft | null | undefined,
  availableProviders: Set<string>,
): boolean {
  if (!draft || draft.kind !== requirement.kind) return false;
  if (requirement.kind === "formatter") {
    return (
      draft.kind === "formatter" &&
      draft.provider !== undefined &&
      (draft.provider === null || availableProviders.has(draft.provider))
    );
  }
  return (
    draft.kind === "step" &&
    draft.rows.length > 0 &&
    draft.rows.every(
      (row) =>
        row.provider !== undefined && availableProviders.has(row.provider),
    )
  );
}

export function TemplateImportDialog({
  draft,
  server,
  onCancel,
  onChooseAnotherFile,
  onImported,
}: TemplateImportDialogProps) {
  const queryClient = useQueryClient();
  const file = draft?.kind === "file" ? draft.file : null;
  const requirements = useMemo(
    () => (file ? collectTemplateProviderRequirements(file) : []),
    [file],
  );
  const [pageIndex, setPageIndex] = useState(0);
  const [selectionDrafts, setSelectionDrafts] = useState(() =>
    createRequirementDrafts(requirements),
  );
  const [refreshing, setRefreshing] = useState(false);
  const [selectionError, setSelectionError] = useState<string | null>(null);
  const [readyContent, setReadyContent] =
    useState<TemplateImportContent | null>(() => {
      if (!file || requirements.length !== 0) return null;
      const result = applyTemplateProviderSelections(file, []);
      return result.kind === "ok" ? result.content : null;
    });
  const [templateName, setTemplateName] = useState(() =>
    file && typeof file.body.name === "string" ? file.body.name : "",
  );
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [nameConflict, setNameConflict] = useState(false);
  const [requestResultUnknown, setRequestResultUnknown] = useState(false);
  const nameInputRef = useRef<HTMLInputElement>(null);
  const pendingSaveRef = useRef<{
    key: string;
    requestId: string;
  } | null>(null);

  const reviewBody = useMemo(
    () => (readyContent ? { ...readyContent.body, name: templateName } : null),
    [readyContent, templateName],
  );
  const validation = useTemplateValidation(
    server,
    reviewBody,
    readyContent !== null,
  );

  const metadataQuery = useQuery({
    queryKey: queryKeys.metadata(server?.id ?? "", undefined),
    enabled:
      draft?.kind === "file" && server !== null && requirements.length > 0,
    staleTime: 60_000,
    retry: 0,
    queryFn: async (): Promise<MetadataEnvelope> => {
      if (!server) throw new Error("Server not found.");
      return (await fetchMetadata(server)).data;
    },
  });

  const availableProviders = useMemo(() => {
    const result: string[] = [];
    const seen = new Set<string>();
    for (const provider of metadataQuery.data?.providers ?? []) {
      if (!provider.ok || !provider.provider || seen.has(provider.provider))
        continue;
      seen.add(provider.provider);
      result.push(provider.provider);
    }
    return result;
  }, [metadataQuery.data]);
  const availableSet = useMemo(
    () => new Set(availableProviders),
    [availableProviders],
  );

  if (!draft) return null;

  if (draft.kind === "error") {
    return (
      <Modal
        open
        onClose={onCancel}
        title="Import template"
        className={styles.fileErrorModal}
        footer={
          <>
            <Button variant="ghost" onClick={onCancel}>
              Cancel
            </Button>
            <Button onClick={onChooseAnotherFile}>Choose another file</Button>
          </>
        }
      >
        <div className={styles.fileError}>
          <strong>Choose a valid template JSON file.</strong>
          <div className={styles.errorBox} role="alert">
            <span>{filePath(draft.error.path)}</span>
            <span>{draft.error.message}</span>
          </div>
          <span className={styles.fileMeta}>{draft.fileName}</span>
          <p>Only UTF-8 JSON files using format version 1 are accepted.</p>
        </div>
      </Modal>
    );
  }

  const currentRequirement = requirements[pageIndex] ?? null;
  const currentDraft = currentRequirement
    ? selectionDrafts.get(requirementKey(currentRequirement))
    : null;
  const collecting = metadataQuery.data?.collecting ?? [];

  const updateStepRow = (
    requirement: Extract<TemplateProviderRequirement, { kind: "step" }>,
    sourceIndex: number,
    provider: string,
  ) => {
    const key = requirementKey(requirement);
    setSelectionDrafts((current) => {
      const item = current.get(key);
      if (!item || item.kind !== "step") return current;
      const next = new Map(current);
      next.set(key, {
        ...item,
        rows: item.rows.map((row) =>
          row.sourceIndex === sourceIndex
            ? { ...row, provider, touched: true }
            : row,
        ),
      });
      return next;
    });
    setSelectionError(null);
  };

  const removeStepRow = (
    requirement: Extract<TemplateProviderRequirement, { kind: "step" }>,
    sourceIndex: number,
  ) => {
    const key = requirementKey(requirement);
    setSelectionDrafts((current) => {
      const item = current.get(key);
      if (!item || item.kind !== "step" || item.rows.length <= 1)
        return current;
      const next = new Map(current);
      next.set(key, {
        ...item,
        rows: item.rows.filter((row) => row.sourceIndex !== sourceIndex),
      });
      return next;
    });
    setSelectionError(null);
  };

  const updateFormatter = (provider: string | null) => {
    setSelectionDrafts((current) => {
      const next = new Map(current);
      next.set("formatter", { kind: "formatter", provider, touched: true });
      return next;
    });
    setSelectionError(null);
  };

  const selectedProviders =
    currentDraft?.kind === "step"
      ? new Set(
          currentDraft.rows
            .map((row) => row.provider)
            .filter((provider): provider is string => provider !== undefined),
        )
      : new Set<string>();

  const providerOptions = (
    selected: string | undefined,
    touched: boolean,
    includeDefault = false,
  ): SelectOption[] => {
    const options: SelectOption[] = includeDefault
      ? [{ value: TEMPLATE_DEFAULT_VALUE, label: "Use template default" }]
      : [];
    if (selected && touched && !availableSet.has(selected)) {
      options.push({
        value: selected,
        label: `${selected} (unavailable)`,
        disabled: true,
      });
    }
    options.push(
      ...availableProviders.map((provider) => ({
        value: provider,
        label: provider,
        disabled: provider !== selected && selectedProviders.has(provider),
      })),
    );
    return options;
  };

  const currentComplete = currentRequirement
    ? requirementIsComplete(currentRequirement, currentDraft, availableSet)
    : false;

  const finishSelections = () => {
    if (!file) return;
    const invalidPageIndex = requirements.findIndex(
      (requirement) =>
        !requirementIsComplete(
          requirement,
          selectionDrafts.get(requirementKey(requirement)),
          availableSet,
        ),
    );
    if (invalidPageIndex >= 0) {
      setPageIndex(invalidPageIndex);
      setSelectionError(
        "A selected provider is no longer available. Choose an available provider before continuing.",
      );
      return;
    }
    const selections = selectionsFromDrafts(requirements, selectionDrafts);
    if (!selections) {
      setSelectionError("Complete every provider selection before continuing.");
      return;
    }
    const result = applyTemplateProviderSelections(file, selections);
    if (result.kind === "error") {
      setSelectionError(result.error.message);
      return;
    }
    setReadyContent(result.content);
  };

  const changeTemplateName = (name: string) => {
    if (requestResultUnknown) return;
    setTemplateName(name);
    setNameConflict(false);
    setSaveError(null);
    pendingSaveRef.current = null;
  };

  const importTemplate = async () => {
    if (!server || !readyContent || !reviewBody || saving) return;
    const invalidRequirementIndex = requirements.findIndex(
      (requirement) =>
        !requirementIsComplete(
          requirement,
          selectionDrafts.get(requirementKey(requirement)),
          availableSet,
        ),
    );
    if (!requestResultUnknown && invalidRequirementIndex >= 0) {
      setPageIndex(invalidRequirementIndex);
      setReadyContent(null);
      setSelectionError(
        "A selected provider is no longer available. Choose an available provider before continuing.",
      );
      return;
    }
    let report = validation.report;
    if (validation.reportBody !== validation.serializedBody) {
      report = await validation.refresh();
    }
    if (report === null || report.errors.length > 0) return;

    const payloadKey = JSON.stringify({
      body: reviewBody,
      canvas: readyContent.canvas,
    });
    if (pendingSaveRef.current?.key !== payloadKey) {
      try {
        pendingSaveRef.current = {
          key: payloadKey,
          requestId: createUuid(),
        };
      } catch (error) {
        pendingSaveRef.current = null;
        setRequestResultUnknown(false);
        setSaveError(
          `Could not prepare the import request. ${
            error instanceof Error ? error.message : String(error)
          }`,
        );
        return;
      }
    }

    setSaving(true);
    setSaveError(null);
    setNameConflict(false);
    try {
      await saveTemplate(server, {
        request_id: pendingSaveRef.current.requestId,
        original_name: null,
        original: null,
        body: reviewBody,
        canvas: readyContent.canvas,
      });
      pendingSaveRef.current = null;
      onImported(server.id, draft.id);
    } catch (error) {
      if (error instanceof ApiError) {
        pendingSaveRef.current = null;
        setRequestResultUnknown(false);
        if (error.status === 409 && error.code === "template_exists") {
          setNameConflict(true);
          setSaveError(
            "A template with this name already exists. Choose another name.",
          );
          requestAnimationFrame(() => nameInputRef.current?.focus());
        } else {
          setSaveError(`${error.code} · ${error.message}`);
        }
      } else {
        setRequestResultUnknown(true);
        setSaveError(
          `The import request result is unknown. Retry without changing the template. ${
            error instanceof Error ? error.message : String(error)
          }`,
        );
      }
    } finally {
      setSaving(false);
    }
  };

  const refreshProviders = async () => {
    if (!server || refreshing || collecting.length > 0) return;
    setRefreshing(true);
    try {
      const result = await fetchMetadata(server, undefined, true);
      queryClient.setQueryData(
        queryKeys.metadata(server.id, undefined),
        result.data,
      );
    } catch {
      // The ordinary query remains available for Retry after a refresh failure.
    } finally {
      setRefreshing(false);
    }
  };

  if (readyContent) {
    const invalidRequirementIndex = requirements.findIndex(
      (requirement) =>
        !requirementIsComplete(
          requirement,
          selectionDrafts.get(requirementKey(requirement)),
          availableSet,
        ),
    );
    const providersStillAvailable = invalidRequirementIndex < 0;
    const validationCurrent =
      validation.reportBody === validation.serializedBody;
    const validationErrors = validationCurrent
      ? (validation.report?.errors ?? [])
      : [];
    const validationWarnings = validationCurrent
      ? (validation.report?.warnings ?? [])
      : [];
    const canImport =
      validationCurrent &&
      validation.report !== null &&
      validationErrors.length === 0 &&
      (providersStillAvailable || requestResultUnknown) &&
      !nameConflict &&
      !validation.pending &&
      !saving;

    return (
      <Modal
        open
        onClose={() => {
          if (!saving && !requestResultUnknown) onCancel();
        }}
        title="Import template"
        className={styles.readyModal}
        footer={
          <div className={styles.wizardFooter}>
            <Button
              variant="ghost"
              disabled={saving || requestResultUnknown}
              onClick={() => {
                if (requirements.length === 0) onChooseAnotherFile();
                else {
                  setReadyContent(null);
                  setPageIndex(
                    invalidRequirementIndex >= 0
                      ? invalidRequirementIndex
                      : requirements.length - 1,
                  );
                  setSelectionError(
                    invalidRequirementIndex >= 0
                      ? "A selected provider is no longer available. Choose an available provider before continuing."
                      : null,
                  );
                  setSaveError(null);
                  setNameConflict(false);
                  pendingSaveRef.current = null;
                }
              }}
            >
              Back
            </Button>
            <span className={styles.footerSpacer} />
            <Button
              variant="ghost"
              disabled={saving || requestResultUnknown}
              onClick={onCancel}
            >
              Cancel
            </Button>
            <Button disabled={!canImport} onClick={() => void importTemplate()}>
              {saving ? "Importing…" : "Import"}
            </Button>
          </div>
        }
      >
        <div className={styles.wizardHeading}>
          <span className={styles.fileName}>{draft.fileName}</span>
          <span className={styles.targetServer}>
            Target server · {server?.name ?? "—"}
          </span>
          <span className={styles.progressLabel}>Review</span>
        </div>
        <div className={styles.progressTrack}>
          <span className={styles.progressValue} style={{ width: "100%" }} />
        </div>
        <ScrollViewport className={styles.reviewScroll}>
          <div className={styles.reviewState}>
            <label className={styles.nameField}>
              <span className={styles.fieldLabel}>TEMPLATE NAME</span>
              <Input
                ref={nameInputRef}
                value={templateName}
                disabled={saving || requestResultUnknown}
                error={nameConflict ? saveError : null}
                errorPrefix=""
                ariaLabel="Template name"
                onChange={changeTemplateName}
              />
            </label>

            <section className={styles.reviewSection}>
              <h2>Provider selections</h2>
              <div className={styles.reviewTable}>
                {requirements.length === 0 && (
                  <span>No provider choices are required.</span>
                )}
                {requirements.map((requirement) => {
                  const item = selectionDrafts.get(requirementKey(requirement));
                  const target =
                    item?.kind === "formatter"
                      ? item.provider === null
                        ? "Use template default"
                        : (item.provider ?? "—")
                      : item?.kind === "step"
                        ? item.rows
                            .map((row) => row.provider ?? "—")
                            .join(" → ")
                        : "—";
                  return (
                    <div
                      className={styles.reviewRow}
                      key={requirementKey(requirement)}
                    >
                      <strong>
                        {requirement.kind === "formatter"
                          ? "Template formatter"
                          : requirement.step_id}
                      </strong>
                      <span>{target}</span>
                    </div>
                  );
                })}
              </div>
            </section>

            <section className={styles.validationSection}>
              {!providersStillAvailable && !requestResultUnknown && (
                <div className={styles.validationErrors} role="alert">
                  <strong>Provider selection changed</strong>
                  <span>
                    A selected provider is no longer available. Go back and
                    choose an available provider before importing.
                  </span>
                </div>
              )}
              {validation.pending && <span>Validating template…</span>}
              {validation.unavailable && !validation.pending && (
                <div className={styles.validationUnavailable} role="alert">
                  <span>Could not validate the template.</span>
                  <Button onClick={() => void validation.refresh()}>
                    Retry
                  </Button>
                </div>
              )}
              {validationErrors.length > 0 && (
                <div className={styles.validationErrors} role="alert">
                  <strong>
                    {validationErrors.length}{" "}
                    {validationErrors.length === 1 ? "error" : "errors"}
                  </strong>
                  {validationErrors.map((message, index) => (
                    <span key={index}>{message}</span>
                  ))}
                </div>
              )}
              {validationWarnings.length > 0 && (
                <div className={styles.validationWarnings}>
                  <strong>
                    {validationWarnings.length}{" "}
                    {validationWarnings.length === 1 ? "warning" : "warnings"}
                  </strong>
                  {validationWarnings.map((message, index) => (
                    <span key={index}>{message}</span>
                  ))}
                </div>
              )}
              {validationCurrent &&
                validation.report !== null &&
                validationErrors.length === 0 && (
                  <div className={styles.validationPassed}>
                    <Icon name="check" size={11} />
                    Template body passed validation ·{" "}
                    {readyContent.canvas ? "canvas included" : "no canvas"}
                  </div>
                )}
            </section>

            {saveError && !nameConflict && (
              <div className={styles.selectionError} role="alert">
                {saveError}
              </div>
            )}
          </div>
        </ScrollViewport>
      </Modal>
    );
  }

  return (
    <Modal
      open
      onClose={onCancel}
      title="Import template"
      className={styles.wizardModal}
      footer={
        <div className={styles.wizardFooter}>
          <Button
            variant="ghost"
            onClick={() => {
              if (pageIndex === 0) onChooseAnotherFile();
              else setPageIndex((index) => index - 1);
            }}
          >
            Back
          </Button>
          <span className={styles.footerSpacer} />
          <Button variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
          <Button
            disabled={!currentComplete}
            onClick={() => {
              if (pageIndex + 1 < requirements.length) {
                setPageIndex((index) => index + 1);
                setSelectionError(null);
              } else {
                finishSelections();
              }
            }}
          >
            Next
          </Button>
        </div>
      }
    >
      <div className={styles.wizardHeading}>
        <span className={styles.fileName}>{draft.fileName}</span>
        <span className={styles.targetServer}>
          Target server · {server?.name ?? "—"}
        </span>
        <span className={styles.progressLabel}>
          Provider {pageIndex + 1} of {requirements.length}
        </span>
      </div>
      <div className={styles.progressTrack}>
        <span
          className={styles.progressValue}
          style={{
            width: `${((pageIndex + 1) / Math.max(1, requirements.length)) * 100}%`,
          }}
        />
      </div>
      <ScrollViewport className={styles.wizardScroll}>
        {currentRequirement && currentDraft && (
          <div className={styles.providerPage}>
            <h2>
              {currentRequirement.kind === "formatter"
                ? "Choose a provider for the template formatter"
                : `Choose providers for step “${currentRequirement.step_id}”`}
            </h2>
            <p className={styles.pageHelp}>
              Candidate providers run in order. Each target provider must be
              available on {server?.name ?? "the target server"}.
            </p>

            {currentRequirement.kind === "step" &&
              currentDraft.kind === "step" && (
                <>
                  <div className={styles.pageBadges}>
                    <span>AGENT STEP</span>
                    <span>
                      {currentDraft.rows.length}{" "}
                      {currentDraft.rows.length === 1
                        ? "CANDIDATE"
                        : "CANDIDATES"}
                    </span>
                  </div>
                  <div className={styles.candidateList}>
                    {currentDraft.rows.map((row, index) => {
                      const source = currentRequirement.rows.find(
                        (item) => item.source_index === row.sourceIndex,
                      );
                      const matched =
                        row.provider !== undefined &&
                        row.provider === source?.provider &&
                        availableSet.has(row.provider);
                      const unavailable =
                        row.provider !== undefined &&
                        !availableSet.has(row.provider);
                      return (
                        <div className={styles.candidate} key={row.sourceIndex}>
                          <span className={styles.candidateNumber}>
                            {index + 1}
                          </span>
                          <div className={styles.sourceColumn}>
                            <span className={styles.fieldLabel}>SOURCE</span>
                            <span>{source?.provider ?? "Not specified"}</span>
                          </div>
                          <div className={styles.providerColumn}>
                            <span className={styles.fieldLabel}>
                              TARGET PROVIDER
                            </span>
                            <Select
                              value={
                                row.provider &&
                                (availableSet.has(row.provider) || row.touched)
                                  ? row.provider
                                  : null
                              }
                              options={providerOptions(
                                row.provider,
                                row.touched,
                              )}
                              forceDropUp={index > 0}
                              placeholder="Choose provider"
                              onChange={(provider) =>
                                updateStepRow(
                                  currentRequirement,
                                  row.sourceIndex,
                                  provider,
                                )
                              }
                            />
                          </div>
                          <div className={styles.rowAction}>
                            {matched && (
                              <span className={styles.matched}>MATCHED</span>
                            )}
                            {currentDraft.rows.length > 1 && (
                              <IconButton
                                icon="x"
                                size={12}
                                label={`Remove provider candidate ${index + 1}`}
                                onClick={() =>
                                  removeStepRow(
                                    currentRequirement,
                                    row.sourceIndex,
                                  )
                                }
                              />
                            )}
                          </div>
                          <div className={styles.overrideSummary}>
                            <span>
                              {sourceSummary(
                                currentRequirement,
                                row.sourceIndex,
                              )}
                            </span>
                            <span>
                              {matched
                                ? "Existing overrides are kept because the provider name matches."
                                : "Agent, model and thought level are cleared when the provider changes."}
                            </span>
                            {unavailable && (
                              <strong role="alert">
                                Selected provider is no longer available. Choose
                                another provider.
                              </strong>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </>
              )}

            {currentRequirement.kind === "formatter" &&
              currentDraft.kind === "formatter" && (
                <div className={styles.formatterCard}>
                  <div className={styles.sourceColumn}>
                    <span className={styles.fieldLabel}>SOURCE</span>
                    <span>
                      {currentRequirement.rows[0].provider ??
                        "Template default"}
                    </span>
                  </div>
                  <div className={styles.providerColumn}>
                    <span className={styles.fieldLabel}>TARGET PROVIDER</span>
                    <Select
                      value={
                        currentDraft.provider === null
                          ? TEMPLATE_DEFAULT_VALUE
                          : (currentDraft.provider ?? null)
                      }
                      options={providerOptions(
                        currentDraft.provider ?? undefined,
                        currentDraft.touched,
                        true,
                      )}
                      placeholder="Choose provider"
                      onChange={(provider) =>
                        updateFormatter(
                          provider === TEMPLATE_DEFAULT_VALUE ? null : provider,
                        )
                      }
                    />
                  </div>
                  <p>
                    Choosing a different provider clears the formatter agent
                    override.
                  </p>
                </div>
              )}

            <div className={styles.metadataStatus}>
              {metadataQuery.isPending && (
                <span>Loading provider metadata…</span>
              )}
              {metadataQuery.isError && (
                <div className={styles.metadataError} role="alert">
                  <strong>Could not load providers.</strong>
                  <span>{metadataErrorText(metadataQuery.error)}</span>
                  <Button onClick={() => void metadataQuery.refetch()}>
                    Retry
                  </Button>
                </div>
              )}
              {metadataQuery.isSuccess && collecting.length > 0 && (
                <>
                  <span>
                    Collecting provider metadata… {collecting.join(", ")}
                  </span>
                  <Button
                    variant="ghost"
                    onClick={() => void metadataQuery.refetch()}
                  >
                    Retry
                  </Button>
                </>
              )}
              {metadataQuery.isSuccess &&
                collecting.length === 0 &&
                availableProviders.length > 0 && (
                  <span>
                    <Icon name="check" size={11} /> {availableProviders.length}{" "}
                    providers available
                  </span>
                )}
              {metadataQuery.isSuccess &&
                collecting.length === 0 &&
                availableProviders.length === 0 && (
                  <div className={styles.noProviders}>
                    <span>No providers available.</span>
                    <Button
                      variant="ghost"
                      onClick={() => void metadataQuery.refetch()}
                    >
                      Retry
                    </Button>
                    <Button
                      variant="ghost"
                      disabled={refreshing}
                      onClick={() => void refreshProviders()}
                    >
                      {refreshing ? "Refreshing…" : "Refresh providers"}
                    </Button>
                  </div>
                )}
            </div>

            {selectionError && (
              <div className={styles.selectionError} role="alert">
                {selectionError}
              </div>
            )}
          </div>
        )}
      </ScrollViewport>
    </Modal>
  );
}
