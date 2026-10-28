// S2 时间线的一等条目行（design-spec §一.3：thinking / tool_call / message /
// formatter / artifact 同级平铺）：ToolCall Row / Thinking Row / Artifact Row /
// Formatter 行 / VERDICT 行。全部 React.memo：流式高频更新只重渲染受影响行。

import { memo, useState } from "react";

import { Icon } from "../../../components/icons";
import type { Artifact, Job, ToolCall } from "../../../lib/api/types";
import { listToolCalls } from "../../../lib/api/turns";
import type { ServerEntry } from "../../../lib/api/types";
import { extractContentText } from "./model";
import type { VerdictRender } from "./model";
import { useTimelineStore } from "./store";
import styles from "./rows.module.css";

// ---------- 状态小图标 ----------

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

/** 状态文字色调（running accent / waiting warn / failed err / 其余 dim）。 */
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

/** 工具耗时（ended - started）。 */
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
}

function truncate(text: string, max = 160): string {
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

/** rawInput / rawOutput → 单行摘要。 */
function summarize(value: unknown): string {
  if (value === null || value === undefined) {
    return "";
  }
  const text = typeof value === "string" ? value : JSON.stringify(value);
  return truncate(text.replace(/\s+/g, " ").trim(), 120);
}

/** edit 类动作的 +/- 行数（与 model.ts fileRows 同口径的局部实现）。 */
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

function ToolCallRowInner({ server, sessionId, turnId, tool }: ToolCallRowProps) {
  const hints = useTimelineStore((s) => s.uiHints);
  const [expandedOverride, setExpandedOverride] = useState<boolean | null>(null);
  const [raw, setRaw] = useState<{ input: unknown; output: unknown } | null>(null);
  const [rawOpen, setRawOpen] = useState(false);
  // fixture 种子可指定默认展开；真实态默认收起
  const expanded = expandedOverride ?? hints.expandedTools.includes(tool.tool_call_id);

  const duration = toolDuration(tool);
  const running = tool.status === "in_progress" || tool.status === "pending";
  const failed = tool.status === "failed";

  const toggle = () => {
    const next = !expanded;
    setExpandedOverride(next);
    // 首次展开时拉 raw（api.md §5：显式 include=raw 才含）
    if (next && raw === null && server && sessionId && turnId) {
      void listToolCalls(server, sessionId, turnId, true)
        .then((result) => {
          const full = result.items.find((item) => item.tool_call_id === tool.tool_call_id);
          if (full?.raw && typeof full.raw === "object") {
            const record = full.raw as { rawInput?: unknown; rawOutput?: unknown };
            setRaw({ input: record.rawInput ?? null, output: record.rawOutput ?? null });
          } else {
            setRaw({ input: null, output: null });
          }
        })
        .catch(() => setRaw({ input: null, output: null }));
    }
  };

  const contentText = extractContentText(tool.content);
  const inputSummary = raw ? summarize(raw.input) : "";
  const outputSummary = raw ? summarize(raw.output) : "";

  // 无 raw 时的按动作推导摘要（raw 到达后以其为准）：
  // write/edit/read 的 input/output 一句话（设计稿 S2 展开形态）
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

  // 内容代码块预览：前 2 行（定稿图形态），超出补省略号
  const contentLines2 = contentText.split("\n");
  const codePreview =
    contentLines2.length > 2
      ? `${contentLines2.slice(0, 2).join("\n")} …`
      : contentText;

  return (
    <div className={styles.card}>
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
        <span className={styles.toolName}>{tool.name ?? tool.title ?? "tool"}</span>
        <span className={styles.toolTitle}>{tool.title ?? ""}</span>
        {duration && <span className={styles.toolTime}>{duration}</span>}
        <span className={styles.toolChevron}>
          <Icon name={expanded ? "chevron-down" : "chevron-right"} size={11} />
        </span>
      </div>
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
            <pre className={styles.toolRaw}>
              {raw === null ? "loading…" : JSON.stringify(raw, null, 2)}
            </pre>
          )}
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
    <div className={styles.thinkingCard}>
      <div
        className={styles.thinkingRow}
        role="button"
        tabIndex={-1}
        onClick={onToggle}
      >
        <span className={styles.thinkingLabel}>THINKING</span>
        {durationSec !== null && <span>· {(durationSec).toFixed(1)}s</span>}
        <span className={styles.thinkingHint}>
          {open ? "click to collapse" : "collapsed · click to expand"}
        </span>
        <span className={styles.thinkingChevron}>
          <Icon name={open ? "chevron-down" : "chevron-right"} size={11} />
        </span>
        {live ? <span>●</span> : null}
      </div>
    </div>
  );
}

export const ThinkingRow = memo(ThinkingRowInner);

// ---------- Artifact Row ----------

interface ArtifactRowProps {
  artifact: Artifact;
  actionIcon?: "eye" | "download";
  note?: string | null;
  defaultOpen?: boolean;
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

function ArtifactRowInner({ artifact, actionIcon = "eye", note = null, defaultOpen = false }: ArtifactRowProps) {
  const [open, setOpen] = useState(defaultOpen);
  const size = formatArtifactSize(artifact);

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
          aria-label={`Preview ${artifact.name}`}
          onClick={() => setOpen((v) => !v)}
        >
          <Icon name={actionIcon} size={13} />
        </button>
      </div>
      {open && (
        <div className={styles.artifactPreview}>
          <pre>{artifact.content || "(empty)"}</pre>
        </div>
      )}
    </div>
  );
}
export const ArtifactRow = memo(ArtifactRowInner);

// ---------- Formatter 行 ----------

interface FormatterRowProps {
  job: Job;
  ordinal: number;
}

function FormatterRowInner({ job, ordinal }: FormatterRowProps) {
  const duration = formatSeconds(job.duration_ms);
  return (
    <div className={`${styles.card} ${styles.formatterRow}`}>
      <span className={styles.formatterGlyph}>⌞</span>
      <span>JOB #{ordinal}</span>
      <span className={styles.formatterName}>{job.step_id ?? job.job_id}</span>
      <span className={styles.formatterKind}>· kind=formatter</span>
      <span className={`${styles.formatterStatus} ${statusToneClass(job.status)}`}>
        <StatusMark status={job.status} />
        {job.status}
        {duration && <span>· {duration}</span>}
      </span>
    </div>
  );
}

export const FormatterRow = memo(FormatterRowInner);

// ---------- VERDICT 行 ----------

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
