// JobSectionHeader：job 分段头（C/Job Section Header 定稿，Issue #51 阶段 A）。
// 时间线改为事件流模型后，job 不再是包着消息的卡片，而是按开始时间插进时间轴
// 的分段标记：分段头之后、下一个分段头之前的条目就属于这个 job（装配层
// assembleSegments 的相邻关系切段）。构成：折叠箭头 + JOB 芯片（accent-soft 底
// accent 字）+ 目标（provider · agent）+ 收起态事件计数 + 状态 + 折叠箭头；
// 分段头可带一条错误附属行（err 12% 透明度底色），呈现这个 job 的失败信息。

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

/** 分段头的执行者文案：human / 内置步骤显示步骤类型（引擎或人工执行，
 *  无 provider），agent / formatter 显示实际 provider · agent。 */
function executorText(job: Job): string {
  // agent / formatter 显示真实执行者（provider · agent）
  if (job.kind === "formatter") {
    const agent = job.agent ? ` · ${job.agent}` : "";
    return `${job.provider ?? ""}${agent}`;
  }
  // 人工 / 内置步骤由引擎或人工执行、没有 provider：显示定稿图标签
  //（Human / For each / Loop count detector）；agent 步骤仍显示真实执行者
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
  /** 分段内条目渲染器（Timeline 提供，避免本组件反向依赖全部行组件） */
  renderNode: (node: TimelineNode) => React.ReactNode;
  /** 打开输入详情抽屉（摘要行 / View prompt 操作触发；Timeline 提供） */
  onOpenDrawer?: (job: Job) => void;
}

function JobSectionInner({ header, nodes, renderNode, onOpenDrawer }: JobSectionProps) {
  const { job, ordinal } = header;
  const hints = useTimelineStore((s) => s.uiHints);
  const [openOverride, setOpenOverride] = useState<boolean | null>(null);
  // fixture 种子可指定默认值；真实态恒为组件缺省（展开）
  const open = openOverride ?? !hints.collapsedJobs.includes(job.job_id);

  // running / waiting 的耗时会走动：订阅时钟（selector 隔离在分段级）
  const live = job.status === "running" || job.status === "waiting_human" || job.status === "pending";
  useElapsed(live);
  const now = useTimelineStore(timelineNow);

  const durationText = jobDurationText(job, now);
  const iteration = job.iteration != null && job.iteration > 1 ? ` · i${job.iteration}` : "";
  // 多 provider 候选的尝试序号（第 1 次尝试不标，与 iteration 同口径）：
  // 时间线上每次尝试是独立 job 行，provider 显示该次尝试的实际执行者
  const attempt = job.attempt_no != null && job.attempt_no > 1 ? ` · a${job.attempt_no}` : "";
  // 执行者展示规则（模板执行可见性定稿）：human / 内置步骤由引擎或人工执行，
  // 没有 provider —— 显示步骤类型；agent / formatter 才显示 provider · agent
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
