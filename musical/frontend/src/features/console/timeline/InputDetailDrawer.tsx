











import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { Icon } from "../../../components/icons";
import { listExecutionRecords } from "../../../lib/api/turns";
import type {
  ExecutionRecord,
  ExecutionRecordsPage,
  ExecutionSummary,
  Job,
  ServerEntry,
} from "../../../lib/api/types";
import { drawerTitle } from "./model";
import styles from "./InputDetailDrawer.module.css";

interface DrawerProps {
  job: Job;
  server: ServerEntry;
  sessionId: string;
  turnId: string;
  onClose: () => void;
}


interface DrawerState {
  phase: "loading" | "ready" | "error";
  items: ExecutionRecord[];
  legacy: ExecutionRecordsPage["legacy"];
  hasMore: boolean;
  nextAfter: number;
  revision: number;

  appendError: boolean;
}

const EMPTY_STATE: DrawerState = {
  phase: "loading",
  items: [],
  legacy: null,
  hasMore: false,
  nextAfter: 0,
  revision: 0,
  appendError: false,
};



function mergePage(state: DrawerState, page: ExecutionRecordsPage): DrawerState {
  const seen = new Set(state.items.map((item) => item.record_index));
  const items = [...state.items];
  for (const record of page.items) {
    if (!seen.has(record.record_index)) {
      items.push(record);
      seen.add(record.record_index);
    }
  }
  return {
    phase: "ready",
    items,
    legacy: items.length === 0 && page.legacy ? page.legacy : state.legacy,
    hasMore: page.has_more,
    nextAfter: page.next_after,
    revision: page.revision,
    appendError: false,
  };
}



function preparedRepairOrdinal(items: ExecutionRecord[], index: number): number | null {
  let retry = 0;
  let isRetry = false;
  for (let order = 0; order <= index && order < items.length; order += 1) {
    const item = items[order];
    if (item.record_type !== "prompt_prepared") {
      continue;
    }
    isRetry = (item.payload as { purpose?: unknown }).purpose === "format_retry";
    if (isRetry) {
      retry += 1;
    }
  }
  return isRetry ? retry : null;
}



function dispatchTitle(items: ExecutionRecord[], index: number): string {
  const record = items[index];
  const preparedIndex = (record.payload as { prepared_record_index?: unknown }).prepared_record_index;
  const preparedOrder = items.findIndex(
    (item) => item.record_type === "prompt_prepared" && item.record_index === preparedIndex,
  );
  if (preparedOrder < 0) {
    return "◆ Dispatch attempted";
  }
  const ordinal = preparedRepairOrdinal(items, preparedOrder);
  if (ordinal === null) {
    return "◆ Dispatch attempted";
  }
  const total = preparedRepairOrdinal(items, items.length - 1) ?? 0;
  return `◆ Dispatch attempted · repair ${ordinal} of ${total}`;
}


function recordTitle(items: ExecutionRecord[], index: number): string {
  const record = items[index];
  if (record.record_type === "prompt_prepared") {
    const purpose = (record.payload as { purpose?: unknown }).purpose;
    const ordinal = preparedRepairOrdinal(items, index);
    return purpose === "format_retry" && ordinal !== null ? `Repair ${ordinal}` : "Initial input";
  }
  if (record.record_type === "prompt_dispatch_attempted") {
    return dispatchTitle(items, index);
  }
  if (record.record_type === "human_requested") {
    return "Question";
  }
  if (record.record_type === "human_answered") {
    return "Answer";
  }
  if (record.record_type === "builtin_completed") {
    return "Result";
  }
  return record.record_type;
}


function nonTextBlockLine(block: Record<string, unknown>): string {
  const type = typeof block.type === "string" && block.type !== "" ? block.type : "unknown";
  const name = typeof block.name === "string" && block.name !== "" ? ` · ${block.name}` : "";
  return `[block · ${type}${name}]`;
}


function humanRequestedLines(payload: Record<string, unknown>): string[] {
  const lines: string[] = [];
  const options = payload.options;
  if (Array.isArray(options) && options.length > 0) {
    lines.push(`options: ${options.filter((o) => typeof o === "string").join(" / ")}`);
  }
  const inputs = payload.inputs;
  if (Array.isArray(inputs) && inputs.length > 0) {
    for (const input of inputs) {
      if (input && typeof input === "object") {
        const record = input as Record<string, unknown>;
        const name = typeof record.name === "string" ? record.name : "input";
        const promptTitle = typeof record.prompt_title === "string" ? record.prompt_title : null;
        const label = promptTitle === null ? name : `${promptTitle} · source: ${name}`;
        const state = typeof record.present === "boolean" ? (record.present ? "present" : "missing") : "";
        lines.push(`input · ${label}${state ? ` · ${state}` : ""}`);
      }
    }
  }
  return lines;
}


function builtinLines(payload: Record<string, unknown>): string[] {
  const lines: string[] = [];
  const inputs = payload.inputs;
  if (Array.isArray(inputs)) {
    for (const input of inputs) {
      if (input && typeof input === "object") {
        for (const [key, value] of Object.entries(input as Record<string, unknown>)) {
          lines.push(`input · ${key}: ${String(value)}`);
        }
      }
    }
  }
  const output = payload.output;
  if (output && typeof output === "object") {
    for (const [key, value] of Object.entries(output as Record<string, unknown>)) {

      const text = value && typeof value === "object" ? JSON.stringify(value) : String(value);
      lines.push(`${key}: ${text}`);
    }
  } else if (output !== null && output !== undefined) {
    lines.push(String(output));
  }
  return lines;
}



function recordBodyLines(record: ExecutionRecord): string[] | null {
  const payload = record.payload as {
    blocks?: unknown;
    text?: unknown;
    title?: unknown;
    options?: unknown;
    inputs?: unknown;
    output?: unknown;
    value?: unknown;
  };
  if (record.record_type === "human_requested") {
    const lines: string[] = [];
    if (typeof payload.title === "string" && payload.title !== "") {
      lines.push(payload.title);
    }
    lines.push(...humanRequestedLines(payload));
    return lines.length > 0 ? lines : null;
  }
  if (record.record_type === "builtin_completed") {
    const lines = builtinLines(payload);
    return lines.length > 0 ? lines : null;
  }
  if (Array.isArray(payload.blocks)) {


    const lines: string[] = [];
    let sawBlock = false;
    for (const block of payload.blocks) {
      sawBlock = true;
      if (block && typeof block === "object") {
        const record = block as Record<string, unknown>;
        if (record.type === "text" && typeof record.text === "string") {
          lines.push(record.text);
        } else {
          lines.push(nonTextBlockLine(record));
        }
      }
    }
    return sawBlock ? lines : null;
  }
  if (typeof payload.text === "string" && payload.text !== "") {
    return [payload.text];
  }
  if (payload.value != null && typeof payload.value !== "object") {
    return [String(payload.value)];
  }
  return null;
}

function InputDetailDrawerInner({ job, server, sessionId, turnId, onClose }: DrawerProps) {
  const [tab, setTab] = useState<"input" | "overview">("input");
  const [state, setState] = useState<DrawerState>(EMPTY_STATE);


  const stateRef = useRef(state);
  useEffect(() => {
    stateRef.current = state;
  }, [state]);



  const inflightRef = useRef(false);
  const queuedAfterRef = useRef<number | null>(null);
  const fetchPageRef = useRef<(after: number, mode: "replace" | "append") => Promise<void>>(undefined);





  const fetchPage = useCallback(
    async (after: number, mode: "replace" | "append") => {
      if (inflightRef.current) {
        queuedAfterRef.current = after;
        return;
      }
      inflightRef.current = true;


      await Promise.resolve();
      try {
        const page = await listExecutionRecords(server, sessionId, turnId, job.job_id, after);
        setState((current) =>
          mode === "replace"
            ? mergePage({ ...EMPTY_STATE, phase: "ready" }, page)
            : mergePage(current, page),
        );
      } catch {
        setState((current) =>
          mode === "replace" ? { ...current, phase: "error" } : { ...current, appendError: true },
        );
      } finally {
        inflightRef.current = false;
        const queued = queuedAfterRef.current;
        queuedAfterRef.current = null;
        if (queued !== null) {
          void fetchPageRef.current?.(queued, "append");
        }
      }
    },
    [server, sessionId, turnId, job.job_id],
  );

  useEffect(() => {
    fetchPageRef.current = fetchPage;
  }, [fetchPage]);


  useEffect(() => {
    void (async () => {
      await fetchPage(0, "replace");
    })();
  }, [fetchPage]);





  //





  const revision = job.execution_revision ?? 0;
  const lastJobRef = useRef(job);
  const pendingZeroRefreshRef = useRef(false);
  useEffect(() => {
    void (async () => {
      const current = stateRef.current;
      const jobChanged = lastJobRef.current !== job;
      lastJobRef.current = job;
      if (current.phase !== "ready") {
        if (jobChanged && revision === 0) {
          pendingZeroRefreshRef.current = true;
        }
        return;
      }
      if (revision > current.revision) {
        pendingZeroRefreshRef.current = false;
        if (current.hasMore) {
          await fetchPage(current.nextAfter, "append");
          return;
        }
        const last = current.items[current.items.length - 1];
        await fetchPage(last ? last.record_index : 0, "append");
        return;
      }


      const needsRefresh =
        (jobChanged || pendingZeroRefreshRef.current) && current.revision === 0;
      pendingZeroRefreshRef.current = false;
      if (needsRefresh) {
        await fetchPage(0, "replace");
      }
    })();
  }, [fetchPage, revision, job, state.phase, state.revision, state.hasMore]);



  const closeButtonRef = useRef<HTMLButtonElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  useEffect(() => {
    previousFocusRef.current = document.activeElement as HTMLElement | null;
    closeButtonRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      previousFocusRef.current?.focus();
    };
  }, [onClose]);

  const summary = job.execution_summary ?? null;
  const title = drawerTitle(job);



  return createPortal(
    <div
      className={styles.overlay}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className={styles.drawer} role="dialog" aria-label={`Input detail · ${title}`}>
        <div className={styles.header}>
          <span className={styles.title}>{title}</span>
          <button
            type="button"
            ref={closeButtonRef}
            className={styles.close}
            aria-label="Close"
            onClick={onClose}
          >
            <Icon name="x" size={12} />
          </button>
        </div>
        <div className={styles.tabs}>
          <button
            type="button"
            className={`${styles.tab} ${tab === "overview" ? styles.tabActive : ""}`}
            onClick={() => setTab("overview")}
          >
            OVERVIEW
          </button>
          <button
            type="button"
            className={`${styles.tab} ${tab === "input" ? styles.tabActive : ""}`}
            onClick={() => setTab("input")}
          >
            INPUT
          </button>
        </div>
        <div className={`${styles.body} overlay-scroll`}>
          {tab === "overview" ? (
            <OverviewTab summary={summary} availability={job.input_availability ?? null} />
          ) : (
            <InputTab
              job={job}
              summary={summary}
              state={state}
              onRetry={() => {
                setState((current) => ({ ...current, phase: "loading" }));
                void fetchPage(0, "replace");
              }}
              onLoadMore={() => void fetchPage(state.nextAfter, "append")}
            />
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}


function OverviewTab({
  summary,
  availability,
}: {
  summary: ExecutionSummary | null;
  availability: string | null;
}) {
  if (!summary) {
    return (
      <div className={styles.sectionBody}>
        <p className={styles.dimLine}>
          Execution summary unavailable · availability {availability ?? "unavailable"}.
        </p>
      </div>
    );
  }
  return (
    <div className={styles.sectionBody}>
      <p className={styles.dimLine}>
        Type: {summary.type} · availability: {summary.availability}
      </p>
      {summary.type === "agent" || summary.type === "formatter" ? (
        <>
          <p className={styles.primaryLine}>Prompt state: {summary.prompt_state}</p>
          {summary.repair_count != null && <p className={styles.dimLine}>Repairs: {summary.repair_count}</p>}
          {summary.input_count != null && (
            <p className={styles.dimLine}>Inputs present: {summary.input_count}</p>
          )}
        </>
      ) : null}
      {summary.type === "human" ? (
        <>
          {summary.request_preview && <p className={styles.primaryLine}>{summary.request_preview}</p>}
          {summary.answer_preview && <p className={styles.primaryLine}>{summary.answer_preview}</p>}
          {summary.outcome && <p className={styles.dimLine}>Outcome: {summary.outcome}</p>}
        </>
      ) : null}
      {summary.type === "loop_count_detector" ? (
        <p className={styles.primaryLine}>
          {summary.watch ?? "—"}: {summary.count ?? "?"} / {summary.limit ?? "?"} ·{" "}
          {summary.reached ? "reached" : "watching"}
        </p>
      ) : null}
      {summary.type === "for_each" ? (
        <p className={styles.primaryLine}>
          {summary.source_name ?? "items"}: {summary.index ?? "?"} / {summary.total ?? "?"}
          {summary.has_item != null ? (summary.has_item ? " · has item" : " · no item") : ""}
        </p>
      ) : null}
    </div>
  );
}



function waitingForInput(job: Job): boolean {
  return job.status !== "completed" && job.status !== "failed" && job.status !== "cancelled";
}


function InputTab({
  job,
  summary,
  state,
  onRetry,
  onLoadMore,
}: {
  job: Job;
  summary: ExecutionSummary | null;
  state: DrawerState;
  onRetry: () => void;
  onLoadMore: () => void;
}) {
  if (state.phase === "loading") {
    return (
      <div className={styles.sectionBody}>
        <p className={styles.dimLine}>Loading input…</p>
      </div>
    );
  }
  if (state.phase === "error") {
    return (
      <div className={styles.sectionBody}>
        <p className={styles.dimLine}>Could not load input.</p>
        <button type="button" className={styles.action} onClick={onRetry}>
          Retry
        </button>
      </div>
    );
  }
  if (state.items.length === 0) {
    if (state.legacy) {
      return <LegacyView legacy={state.legacy} />;
    }


    if (summary && (summary.type === "human" || summary.type === "loop_count_detector" || summary.type === "for_each")) {
      return (
        <div className={styles.sectionBody}>
          {summary.type === "human" && summary.request_preview && (
            <p className={styles.primaryLine}>{summary.request_preview}</p>
          )}
          {summary.type === "human" && summary.answer_preview && (
            <p className={styles.primaryLine}>{summary.answer_preview}</p>
          )}
          {summary.type === "human" && summary.outcome && (
            <p className={styles.dimLine}>Outcome: {summary.outcome}</p>
          )}
          {summary.type === "loop_count_detector" && (
            <p className={styles.primaryLine}>
              {summary.watch ?? "—"}: {summary.count ?? "?"} / {summary.limit ?? "?"} ·{" "}
              {summary.reached ? "reached" : "watching"}
            </p>
          )}
          {summary.type === "for_each" && (
            <p className={styles.primaryLine}>
              {summary.source_name ?? "items"}: {summary.index ?? "?"} / {summary.total ?? "?"}
              {summary.has_item != null ? (summary.has_item ? " · has item" : " · no item") : ""}
            </p>
          )}
        </div>
      );
    }
    if (waitingForInput(job)) {
      return (
        <div className={styles.sectionBody}>
          <p className={styles.dimLine}>Input is not ready.</p>
          <p className={styles.dimLine}>The prompt appears here once the step dispatches.</p>
        </div>
      );
    }
    const availability = job.input_availability ?? "unavailable";
    return (
      <div className={styles.sectionBody}>
        <p className={styles.dimLine}>
          {availability === "unavailable" ? "Input was not recorded." : `Input unavailable (${availability}).`}
        </p>
      </div>
    );
  }
  return (
    <div className={styles.sectionBody}>
      {state.items.map((record, index) => {
        const title = recordTitle(state.items, index);
        const bodyLines = recordBodyLines(record);
        const accent = record.record_type === "prompt_dispatch_attempted";
        return (
          <div key={record.record_index} className={styles.record}>
            <p className={accent ? styles.accentLine : styles.primaryLine}>{title}</p>
            {bodyLines && (
              <pre className={styles.blocks}>{bodyLines.join("\n")}</pre>
            )}
          </div>
        );
      })}
      {state.appendError ? (
        <>
          <p className={styles.dimLine}>Could not load the next page.</p>
          <button type="button" className={styles.action} onClick={onLoadMore}>
            Retry
          </button>
        </>
      ) : (
        state.hasMore && (
          <button type="button" className={styles.action} onClick={onLoadMore}>
            Load more
          </button>
        )
      )}
    </div>
  );
}


function LegacyView({ legacy }: { legacy: NonNullable<ExecutionRecordsPage["legacy"]> }) {
  const initialText = useMemo(() => {
    const blocks = legacy.initial_prompt?.blocks;
    if (!Array.isArray(blocks)) {
      return null;
    }
    return blocks
      .map((block) =>
        block && typeof block === "object" && typeof (block as { text?: unknown }).text === "string"
          ? (block as { text: string }).text
          : "",
      )
      .join("\n")
      .trim();
  }, [legacy.initial_prompt]);
  return (
    <div className={styles.sectionBody}>
      <p className={styles.accentLine}>◆ Historical input · corrections carry their text only</p>
      {initialText ? (
        <>
          <p className={styles.primaryLine}>Initial input</p>
          <pre className={styles.blocks}>{initialText}</pre>
        </>
      ) : legacy.initial_prompt_unavailable_reason ? (
        <p className={styles.dimLine}>Initial input unavailable: {legacy.initial_prompt_unavailable_reason}</p>
      ) : null}
      {legacy.corrections.length > 0 && (
        <>
          <p className={styles.primaryLine}>Corrections</p>
          {legacy.corrections.map((correction) => (
            <pre key={correction.ordinal} className={styles.blocks}>
              {correction.ordinal} · {correction.text}
            </pre>
          ))}
        </>
      )}
    </div>
  );
}

export const InputDetailDrawer = memo(InputDetailDrawerInner);
