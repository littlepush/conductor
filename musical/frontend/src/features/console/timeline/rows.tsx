



import { memo, useMemo, useState } from "react";

import { Markdown } from "../../../components/Markdown";
import { ScrollViewport } from "../../../components/ScrollViewport";
import { Tooltip } from "../../../components/Tooltip";
import { Icon } from "../../../components/icons";
import tipStyles from "../../../components/Tooltip.module.css";
import type { Artifact, Job, ToolCall } from "../../../lib/api/types";
import type { ServerEntry } from "../../../lib/api/types";
import { makePathTarget, useFileViewerStore } from "../../../stores/fileViewer";
import { formatDateTimeWithSeconds, formatTokenCount } from "../../../lib/format";
import {
  executionRow,
  extractContentText,
  FILE_ACTIONS,
  isPlausibleFilePath,
  relativizePath,
  toolCommandText,
  toolUsageFor,
} from "./model";
import { coerceDiffText } from "../../file-viewer/diff";
import type { VerdictRender } from "./model";
import { useTimelineStore } from "./store";
import styles from "./rows.module.css";



export function StatusMark({ status }: { status: string }) {
  if (status === "completed") {
    return (
      <span className={styles.statusOk}>
        <Icon name="check" size={10} />
      </span>
    );
  }
  if (status === "failed" || status === "error") {
    return <span className={styles.statusErr}>✗</span>;
  }
  if (status === "cancelled") {
    return <span className={styles.statusWarn}>■</span>;
  }
  return <span className={statusToneClass(status)}>●</span>;
}


export function statusToneClass(status: string): string {
  if (status === "failed" || status === "error") {
    return styles.statusErr;
  }
  if (status === "waiting_human") {
    return styles.statusWarn;
  }
  if (status === "running" || status === "pending") {
    return styles.statusRunning;
  }
  if (status === "completed") {
    return styles.statusOk;
  }
  return "";
}

function formatSeconds(ms: number | null): string | null {
  return ms != null ? `${(ms / 1000).toFixed(1)}s` : null;
}


export function toolDuration(tool: ToolCall): string | null {
  if (!tool.started_at || !tool.ended_at) {
    return null;
  }
  const ms = new Date(tool.ended_at).getTime() - new Date(tool.started_at).getTime();
  return ms >= 0 ? `${(ms / 1000).toFixed(1)}s` : null;
}

// ---------- ToolCall Row ----------

interface ToolCallRowProps {
  server: ServerEntry;
  sessionId: string;
  turnId: string;
  tool: ToolCall;

  workdir: string;


  note?: string | null;
}

function truncate(text: string, max = 160): string {
  return text.length > max ? `${text.slice(0, max)}…` : text;
}


function summarize(value: unknown): string {
  if (value === null || value === undefined) {
    return "";
  }
  const text = typeof value === "string" ? value : JSON.stringify(value);
  return truncate(text.replace(/\s+/g, " ").trim(), 120);
}


function diffStatsLocal(tool: ToolCall): { added: number; removed: number } | null {
  if (tool.action !== "edit_file") {
    return null;
  }
  const text = extractContentText(tool.content);
  if (!text) {
    return null;
  }
  let added = 0;
  let removed = 0;
  for (const line of text.split("\n")) {
    if (line.startsWith("+") && !line.startsWith("+++")) {
      added += 1;
    } else if (line.startsWith("-") && !line.startsWith("---")) {
      removed += 1;
    }
  }
  return added > 0 || removed > 0 ? { added, removed } : null;
}

function ToolCallRowInner({ server, sessionId, turnId, tool, workdir, note = null }: ToolCallRowProps) {
  const hints = useTimelineStore((s) => s.uiHints);
  const [expandedOverride, setExpandedOverride] = useState<boolean | null>(null);
  const [rawOpen, setRawOpen] = useState(false);

  const expanded = expandedOverride ?? hints.expandedTools.includes(tool.tool_call_id);



  const raw = useMemo<{ input: unknown; output: unknown } | null>(() => {
    const value = tool.raw;
    if (value && typeof value === "object") {
      const record = value as { rawInput?: unknown; rawOutput?: unknown };
      return { input: record.rawInput ?? null, output: record.rawOutput ?? null };
    }
    return null;
  }, [tool.raw]);





  const openFile = useFileViewerStore((s) => s.open);
  const absoluteTarget =
    Array.isArray(tool.targets) && tool.targets.length > 0 ? String(tool.targets[0]) : null;


  const viewableAction =
    absoluteTarget !== null &&
    isPlausibleFilePath(absoluteTarget) &&
    (tool.action === "read_file" || FILE_ACTIONS.has(tool.action));
  const fileTarget = viewableAction && absoluteTarget ? relativizePath(absoluteTarget, workdir) : null;
  const diffText = tool.kind === "edit" ? coerceDiffText(extractContentText(tool.content)) : "";


  const pathTarget =
    viewableAction && absoluteTarget
      ? makePathTarget(
          absoluteTarget,
          workdir,
          { serverId: server.id, sessionId },
          diffText ? { toolCallId: tool.tool_call_id, text: diffText } : null,
        )
      : null;

  const duration = toolDuration(tool);
  const running = tool.status === "in_progress" || tool.status === "pending";
  const failed = tool.status === "failed";







  const startedText = tool.started_at ? formatDateTimeWithSeconds(tool.started_at) : null;
  const turnUsage = useTimelineStore(
    (s) => s.sessions[`${server.id}/${sessionId}`]?.turns[turnId]?.usage,
  );
  const usage = toolUsageFor(turnUsage ?? [], tool);
  const costText =
    usage?.cost == null
      ? null
      : usage.cost.currency === "USD"
        ? `$${usage.cost.amount < 0.01 ? usage.cost.amount.toFixed(4) : usage.cost.amount.toFixed(2)}`
        : `${usage.cost.amount} ${usage.cost.currency}`;
  const tipContent = (
    <>
      <div>
        <span className={tipStyles.tipLabel}>id</span>
        {tool.tool_call_id}
      </div>
      <div>
        <span className={tipStyles.tipLabel}>started</span>
        {startedText ?? "–"}
      </div>
      <div>
        <span className={tipStyles.tipLabel}>duration</span>
        {duration ?? (running ? "running…" : "–")}
      </div>
      {usage && (
        <div>
          <span className={tipStyles.tipLabel}>tokens</span>
          {formatTokenCount(usage.used)}
          {usage.stepDelta !== null && usage.stepDelta !== 0
            ? ` · step +${formatTokenCount(usage.stepDelta)}`
            : ""}
          {costText != null ? ` · ${costText}` : ""}
        </div>
      )}
    </>
  );

  const toggle = () => {
    const next = !expanded;
    setExpandedOverride(next);
  };

  const contentText = extractContentText(tool.content);
  const inputSummary = raw ? summarize(raw.input) : "";
  const outputSummary = raw ? summarize(raw.output) : "";



  const commandText = toolCommandText(tool);
  const nameText = tool.name ?? tool.title ?? "tool";
  const titleText = commandText ? truncate(commandText.split("\n")[0], 140) : (tool.title ?? "");



  const target = Array.isArray(tool.targets) && tool.targets.length > 0 ? String(tool.targets[0]) : null;
  const contentLines = contentText ? contentText.split("\n").length : 0;
  const derivedInput =
    !raw && target
      ? tool.action === "write_file"
        ? `{ path, bytes: ${contentText.length} }`
        : `{ path }`
      : null;
  const stats = diffStatsLocal(tool);  const derivedOutput =
    !raw && target
      ? tool.action === "write_file"
        ? `written · ${contentLines} lines`
        : tool.action === "edit_file" && stats
          ? `edited · +${stats.added} -${stats.removed}`
          : tool.action === "read_file"
            ? `${contentLines} lines`
            : null
      : null;



  const contentLines2 = contentText.split("\n");
  const codePreview = truncate(
    contentLines2.length > 2
      ? `${contentLines2.slice(0, 2).join("\n")} …`
      : contentText,
    600,
  );

  return (
    <div className={styles.card}>
      <Tooltip delayMs={1500} block placement="bottom" multiline content={tipContent}>
        <div className={styles.toolRow} role="button" tabIndex={0} onClick={toggle}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              toggle();
            }
          }}
        >
        <span className={`${styles.toolGlyph} ${running ? styles.toolGlyphRunning : ""} ${failed ? styles.toolGlyphFailed : ""}`}>
          {failed ? "✗" : running ? "●" : <Icon name="check" size={11} />}
        </span>
        <span className={styles.toolName}>{nameText}</span>
        {fileTarget ? (
          <>
            <button
            type="button"
            className={styles.toolFileLink}
            onClick={(event) => {
              event.stopPropagation();
              if (pathTarget) {
                openFile(pathTarget);
              }
            }}
          >
            {


}
            {fileTarget.outsideRoot
              ? fileTarget.display
              : (() => {
                  const base = fileTarget.display.split("/").pop() ?? "";
                  const useful = tool.title && (tool.title.includes("/") || (base !== "" && tool.title.endsWith(base)));
                  return useful ? tool.title : fileTarget.display;
                })()}
          </button>
          {
}
          <span className={styles.toolRowSpacer} />
          </>
        ) : (


          <span className={styles.toolTitle}>
            {

}
            {titleText === nameText ? "" : titleText}
          </span>
        )}
        {duration && <span className={styles.toolTime}>{duration}</span>}
        <span className={styles.toolChevron}>
          <Icon name={expanded ? "chevron-down" : "chevron-right"} size={11} />
        </span>
        </div>
      </Tooltip>
      {expanded && (
        <div className={styles.toolDetail}>
          {(inputSummary || derivedInput) && (
            <div className={styles.toolIo}>
              <span className={styles.toolIoArrow}>↳ input </span>
              {inputSummary || derivedInput}
            </div>
          )}
          {(outputSummary || derivedOutput) && (
            <div className={styles.toolIo}>
              <span className={styles.toolIoArrow}>↳ output </span>
              {outputSummary || derivedOutput}
            </div>
          )}
          {codePreview && <pre className={styles.toolCode}>{codePreview}</pre>}
          <button type="button" className={styles.toolRawToggle} onClick={() => setRawOpen((v) => !v)}>
            {rawOpen ? "▾ raw" : "▸ raw"}
          </button>
    {rawOpen && (
      <ScrollViewport className={styles.toolRawHost}>
        <pre className={styles.toolRaw}>
          {raw === null ? "loading…" : JSON.stringify(raw, null, 2)}
        </pre>
      </ScrollViewport>
    )}
          {note && <div className={styles.toolNote}>ⓘ {note}</div>}
        </div>
      )}
    </div>
  );
}

export const ToolCallRow = memo(ToolCallRowInner);

// ---------- Thinking Row ----------

interface ThinkingRowProps {
  durationSec: number | null;
  live: boolean;
  open: boolean;
  onToggle: () => void;
}




function ThinkingRowInner({ durationSec, live, open, onToggle }: ThinkingRowProps) {
  return (
    <div
      className={styles.thinkingRow}
      role="button"
      tabIndex={-1}
      title={open ? "Click to collapse" : "Click to expand"}
      onClick={onToggle}
    >
      <span className={styles.thinkingGlyph} />
      <span className={styles.thinkingLabel}>THINKING</span>
      {durationSec !== null && <span>· {(durationSec).toFixed(1)}s</span>}
      {


}
      <span className={styles.thinkingSpacer} />
      {live ? <span>●</span> : null}
      <span className={styles.thinkingChevron}>
        <Icon name={open ? "chevron-down" : "chevron-right"} size={11} />
      </span>
    </div>
  );
}

export const ThinkingRow = memo(ThinkingRowInner);



interface ThinkingBlockProps {
  text: string;
  durationSec: number | null;
  live: boolean;



  defaultOpen?: boolean;







  persistKey?: string;

  onFileLink?: (path: string) => void;
}



const thinkingOpenOverrides = new Map<string, boolean>();





const ThinkingBlockInner = function ThinkingBlock({ text, durationSec, live, defaultOpen = false, persistKey, onFileLink }: ThinkingBlockProps) {
  const [open, setOpen] = useState(() =>
    persistKey ? (thinkingOpenOverrides.get(persistKey) ?? defaultOpen) : defaultOpen,
  );
  const toggle = () => {
    setOpen((previous) => {
      const next = !previous;
      if (persistKey) {
        thinkingOpenOverrides.set(persistKey, next);
      }
      return next;
    });
  };
  return (
    <div className={styles.thinkingCard}>
      <ThinkingRow durationSec={durationSec} live={live} open={open} onToggle={toggle} />
      {open && (
        <div className={styles.thinkingBody}>
          <Markdown text={text} trailingCursor={live} onFileLink={onFileLink} />
        </div>
      )}
    </div>
  );
};
export const ThinkingBlock = memo(ThinkingBlockInner);






const AssistantProseInner = function AssistantProse({
  text,
  live,
  onFileLink,
}: {
  text: string;
  live: boolean;
  onFileLink?: (path: string) => void;
}) {
  return (
    <div className={styles.assistantProse}>
      <Markdown text={text} trailingCursor={live} onFileLink={onFileLink} />
    </div>
  );
};
export const AssistantProse = memo(AssistantProseInner);

// ---------- Artifact Row ----------

interface ArtifactRowProps {
  artifact: Artifact;

  viewer: { serverId: string; sessionId: string; workdir: string };
  actionIcon?: "eye" | "download";
  note?: string | null;
}

function formatArtifactSize(artifact: Artifact): string | null {
  const size = artifact.content?.length ?? 0;
  if (size <= 0) {
    return null;
  }
  if (size >= 1024) {
    return `${(size / 1024).toFixed(1)} KB`;
  }
  return `${size} B`;
}

function ArtifactRowInner({ artifact, viewer, actionIcon = "eye", note = null }: ArtifactRowProps) {
  const size = formatArtifactSize(artifact);
  const openFile = useFileViewerStore((s) => s.open);



  const onAction = () => {
    if (actionIcon === "download") {
      const blob = new Blob([artifact.content ?? ""], { type: "application/octet-stream" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = artifact.name;
      anchor.click();
      URL.revokeObjectURL(url);
      return;
    }
    openFile({
      kind: "artifact",
      serverId: viewer.serverId,
      sessionId: viewer.sessionId,
      name: artifact.name,
      content: artifact.content ?? "",
      workdir: viewer.workdir,
    });
  };

  return (
    <div className={styles.artifactCard}>
      <div className={styles.artifactRow}>
        <span className={styles.artifactIcon}>
          <Icon name="database" size={14} />
        </span>
        <span className={styles.artifactKind}>ARTIFACT</span>
        <span className={styles.artifactName}>{artifact.name}</span>
        <span className={styles.artifactMeta}>· {artifact.update_mode}</span>
        {note ? (
          <span className={styles.artifactNote}>· {note}</span>
        ) : (
          size && <span className={styles.artifactSize}>{size}</span>
        )}
        <button
          type="button"
          className={styles.artifactAction}
          aria-label={actionIcon === "download" ? `Download ${artifact.name}` : `Preview ${artifact.name}`}
          onClick={onAction}
        >
          <Icon name={actionIcon} size={13} />
        </button>
      </div>
    </div>
  );
}
export const ArtifactRow = memo(ArtifactRowInner);



interface FormatterRowProps {
  job: Job;
  ordinal: number;

  onOpenDrawer?: (job: Job) => void;
}

function FormatterRowInner({ job, ordinal, onOpenDrawer }: FormatterRowProps) {
  const duration = formatSeconds(job.duration_ms);
  const row = executionRow(job);
  return (
    <div className={`${styles.card} ${styles.formatterRow}`}>
      <span className={styles.formatterGlyph}>⌞</span>
      <span>JOB #{ordinal}</span>
      <span className={styles.formatterName}>{job.step_id ?? job.job_id}</span>
      <span className={styles.formatterKind}>· kind=formatter</span>
      {job.provider && <span className={styles.formatterProvider}>· {job.provider}</span>}
      {row?.lines.map((line) => (
        <span key={line.text} className={styles.formatterSummary}>
          {line.text}
        </span>
      ))}
      <span className={`${styles.formatterStatus} ${statusToneClass(job.status)}`}>
        <StatusMark status={job.status} />
        {job.status}
        {duration && <span>· {duration}</span>}
      </span>
      {row?.detailAction && onOpenDrawer && (
        <button
          type="button"
          className={styles.formatterAction}
          onClick={(event) => {
            event.stopPropagation();
            onOpenDrawer(job);
          }}
        >
          {row.detailAction}
        </button>
      )}
    </div>
  );
}

export const FormatterRow = memo(FormatterRowInner);



interface VerdictRowProps {
  verdict: VerdictRender;
}

function VerdictRowInner({ verdict }: VerdictRowProps) {
  const label =
    verdict.matched !== null && verdict.rule
      ? `${verdict.rule.when} ⇒ ${verdict.rule.to}`
      : verdict.nextStepId
        ? `⇒ ${verdict.nextStepId}`
        : "no rule matched";
  return (
    <div className={styles.verdictRow}>
      <span className={styles.verdictChip}>VERDICT: {verdict.matched !== null && verdict.rule ? verdict.rule.to : "—"}</span>
      <span className={styles.verdictDetail}>· {label}</span>
    </div>
  );
}

export const VerdictRow = memo(VerdictRowInner);
