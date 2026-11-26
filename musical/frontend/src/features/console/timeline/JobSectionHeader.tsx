






import { memo, useState } from "react";

import { Icon } from "../../../components/icons";
import type { Job } from "../../../lib/api/types";
import { STEP_TYPE_LABELS, executionRow, type TimelineNode } from "./model";
import { StatusMark, statusToneClass } from "./rows";
import { useTimelineStore, timelineNow } from "./store";
import { useElapsed } from "./useElapsed";
import styles from "./JobSectionHeader.module.css";

function formatElapsed(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const mm = String(Math.floor(total / 60)).padStart(2, "0");
  const ss = String(total % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}



function executorText(job: Job): string {

  if (job.kind === "formatter") {
    const agent = job.agent ? ` · ${job.agent}` : "";
    return `${job.provider ?? ""}${agent}`;
  }


  if (job.step_type === "sub_template" || job.provider === "sub_template") {
    return "Sub-template";
  }
  if (job.step_type === "human") {
    return STEP_TYPE_LABELS.human;
  }
  if (job.step_type === "for_each") {
    return STEP_TYPE_LABELS.for_each;
  }
  if (job.step_type === "loop_count_detector") {
    return STEP_TYPE_LABELS.loop_count_detector;
  }
  if (job.step_type === "auto_reply") {
    return STEP_TYPE_LABELS.auto_reply;
  }
  return `${job.provider ?? ""}${job.agent ? ` · ${job.agent}` : ""}`;
}

function jobDurationText(job: Job, now: number): string | null {
  if (job.duration_ms != null) {
    return `${(job.duration_ms / 1000).toFixed(1)}s`;
  }
  if (job.started_at) {
    const end = job.finished_at ? new Date(job.finished_at).getTime() : now;
    return formatElapsed(end - new Date(job.started_at).getTime());
  }
  return null;
}

interface JobSectionProps {
  header: Extract<TimelineNode, { type: "job_header" }>;
  nodes: TimelineNode[];

  renderNode: (node: TimelineNode) => React.ReactNode;

  onOpenDrawer?: (job: Job) => void;
}

function JobSectionInner({ header, nodes, renderNode, onOpenDrawer }: JobSectionProps) {
  const { job, ordinal } = header;
  const hints = useTimelineStore((s) => s.uiHints);
  const [openOverride, setOpenOverride] = useState<boolean | null>(null);

  const open = openOverride ?? !hints.collapsedJobs.includes(job.job_id);


  const live = job.status === "running" || job.status === "waiting_human" || job.status === "pending";
  useElapsed(live);
  const now = useTimelineStore(timelineNow);

  const durationText = jobDurationText(job, now);
  const iteration = job.iteration != null && job.iteration > 1 ? ` · i${job.iteration}` : "";


  const attempt = job.attempt_no != null && job.attempt_no > 1 ? ` · a${job.attempt_no}` : "";


  const executor = executorText(job);
  const row = executionRow(job);

  return (
    <div className={styles.section} data-job-id={job.job_id}>
      <div
        className={styles.head}
        role="button"
        tabIndex={-1}
        onClick={() => setOpenOverride(!open)}
      >
        <span className={styles.chevron}>
          <Icon name={open ? "chevron-down" : "chevron-right"} size={11} />
        </span>
        <span className={styles.chip}>
          JOB #{ordinal} · {job.step_id ?? job.job_id}
          {iteration}
          {attempt}
        </span>
        <span className={styles.agent}>{executor}</span>
        {!open && <span className={styles.count}>· {nodes.length} events</span>}
        <span className={styles.spacer} />
        <span className={`${styles.status} ${statusToneClass(job.status)}`}>
          <StatusMark status={job.status} />
          {job.status}
          {durationText && <span>· {durationText}</span>}
        </span>
      </div>

      {row && (
        <div className={styles.summary}>
          {row.lines.map((line) => (
            <span key={line.text} className={styles[`summary_${line.tone}`]}>
              {line.text}
            </span>
          ))}
          {row.detailAction && onOpenDrawer && (
            <button
              type="button"
              className={styles.summaryAction}
              onClick={(event) => {
                event.stopPropagation();
                onOpenDrawer(job);
              }}
            >
              {row.detailAction}
            </button>
          )}
        </div>
      )}

      {job.error_message && (
        <div className={styles.errorRow}>
          <span className={styles.errorMark}>✗</span>
          <span className={styles.errorMessage}>
            {job.error_code ? `error_code: ${job.error_code}` : job.error_message}
            {job.format_retry_count != null && (
              <span> · format_retry_count {job.format_retry_count}/2 exhausted</span>
            )}
          </span>
          <span className={styles.errorHint}>prompt history → job.prompt_history_json</span>
        </div>
      )}

      {open && <div className={styles.body}>{nodes.map(renderNode)}</div>}
    </div>
  );
}

export const JobSection = memo(JobSectionInner);
